"""
Demo "Payments app" backend  (FastAPI + PostgreSQL)
---------------------------------------------------
A tiny app for practising API + database test automation.

Endpoints
  GET  /health             -> is the app + database up?
  POST /api/register       -> create a user         (writes to: users)
  POST /api/login          -> log in, get a token   (writes to: login_audit, auth_tokens)
  GET  /api/users/{id}     -> read a user           (needs a Bearer token)

Swagger UI:    http://127.0.0.1:8000/docs
OpenAPI JSON:  http://127.0.0.1:8000/openapi.json
"""

import os
import secrets
from contextlib import contextmanager
from typing import Optional

import bcrypt
import psycopg2
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel, Field

load_dotenv()
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://postgres:postgres@localhost:5432/payments_demo",
)

STATUS_ACTIVE = 1  # users.status: 1 = active, 2 = locked, 3 = deleted
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"

app = FastAPI(
    title="Demo Payments App",
    version="1.0.0",
    description="Small demo API used to practise API + database test automation.",
)
bearer_scheme = HTTPBearer(auto_error=False)


# ----------------------------------------------------------------------------
# Database helper
# ----------------------------------------------------------------------------
@contextmanager
def get_conn():
    """Open a connection, commit if all went well, roll back on error."""
    conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ----------------------------------------------------------------------------
# Password helpers (bcrypt only uses the first 72 bytes)
# ----------------------------------------------------------------------------
def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode()[:72], bcrypt.gensalt()).decode()


def check_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode()[:72], hashed.encode())
    except ValueError:
        return False


# ----------------------------------------------------------------------------
# Request / response models (these become the OpenAPI/Swagger documentation)
# ----------------------------------------------------------------------------
class RegisterRequest(BaseModel):
    email: str = Field(..., pattern=EMAIL_PATTERN, examples=["john.test01@test.com"])
    fullName: str = Field(..., min_length=2, max_length=100, examples=["John Test"])
    password: str = Field(..., min_length=8, max_length=72, examples=["Test@1234"])


class RegisterResponse(BaseModel):
    userId: int
    message: str


class LoginRequest(BaseModel):
    email: str = Field(..., pattern=EMAIL_PATTERN, examples=["john.test01@test.com"])
    password: str = Field(..., min_length=1, examples=["Test@1234"])


class LoginResponse(BaseModel):
    userId: int
    token: str
    message: str


class UserResponse(BaseModel):
    id: int
    email: str
    fullName: str
    status: int
    createdAt: str


class ErrorResponse(BaseModel):
    detail: str


# ----------------------------------------------------------------------------
# Auth dependency: reads "Authorization: Bearer <token>" and checks the DB
# ----------------------------------------------------------------------------
def require_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> int:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Missing bearer token")
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT user_id FROM auth_tokens WHERE token = %s",
            (credentials.credentials,),
        )
        row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Invalid token")
    return row["user_id"]


# ----------------------------------------------------------------------------
# Endpoints
# ----------------------------------------------------------------------------
@app.get("/health", tags=["System"], summary="Health check")
def health():
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
    except Exception:
        raise HTTPException(status_code=503, detail="Database not reachable")
    return {"status": "ok", "database": "connected"}


@app.post(
    "/api/register",
    status_code=201,
    response_model=RegisterResponse,
    tags=["Auth"],
    summary="Register a new user",
    responses={409: {"model": ErrorResponse, "description": "Email already registered"}},
)
def register(body: RegisterRequest):
    # Business rule: emails are stored in lower case.
    email = body.email.lower()
    password_hash = hash_password(body.password)
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (email, full_name, password_hash) "
                "VALUES (%s, %s, %s) RETURNING id",
                (email, body.fullName, password_hash),
            )
            user_id = cur.fetchone()["id"]
    except psycopg2.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail="Email already registered")
    return {"userId": user_id, "message": "User registered successfully"}


@app.post(
    "/api/login",
    response_model=LoginResponse,
    tags=["Auth"],
    summary="Log in and get a bearer token",
    responses={401: {"model": ErrorResponse, "description": "Invalid credentials"}},
)
def login(body: LoginRequest):
    email = body.email.lower()
    token = None
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, password_hash, status FROM users WHERE email = %s", (email,)
        )
        user = cur.fetchone()
        ok = bool(
            user
            and user["status"] == STATUS_ACTIVE
            and check_password(body.password, user["password_hash"])
        )

        # Every attempt (success or failure) is written to login_audit.
        cur.execute(
            "INSERT INTO login_audit (user_id, email_attempted, success) "
            "VALUES (%s, %s, %s)",
            (user["id"] if user else None, email, ok),
        )

        if ok:
            token = secrets.token_urlsafe(32)
            cur.execute(
                "INSERT INTO auth_tokens (token, user_id) VALUES (%s, %s)",
                (token, user["id"]),
            )

    # Raise only AFTER the with-block so the audit row is committed.
    if not ok:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    return {"userId": user["id"], "token": token, "message": "Login successful"}


@app.get(
    "/api/users/{user_id}",
    response_model=UserResponse,
    tags=["Users"],
    summary="Get a user by id (requires bearer token)",
    responses={
        401: {"model": ErrorResponse, "description": "Missing or invalid token"},
        404: {"model": ErrorResponse, "description": "User not found"},
    },
)
def get_user(user_id: int, _caller: int = Depends(require_user)):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, email, full_name, status, created_at FROM users WHERE id = %s",
            (user_id,),
        )
        row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="User not found")
    return {
        "id": row["id"],
        "email": row["email"],
        "fullName": row["full_name"],
        "status": row["status"],
        "createdAt": row["created_at"].isoformat(),
    }