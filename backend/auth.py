"""
JWT Authentication - Simple token-based auth with roles.
"""

import os
import time
import jwt
from typing import Optional, Dict, Any, List
from functools import wraps
from fastapi import Header, HTTPException, Depends, Request

# JWT Configuration
JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-in-production")
JWT_ALGORITHM = "HS256"
JWT_EXPIRY_HOURS = int(os.getenv("JWT_EXPIRY_HOURS", "24"))

# Default users (in production, use a proper user store)
# Format: username -> {password, role}
DEFAULT_USERS = {
    "admin": {"password": "admin123", "role": "admin"},
    "qa": {"password": "qa123", "role": "qa_lead"},
    "viewer": {"password": "view123", "role": "viewer"},
}

# Allow override from environment
def load_users_from_env() -> Dict[str, Dict[str, str]]:
    """Load users from DEFAULT_USERS_JSON env var if set."""
    import json
    env_users = os.getenv("DEFAULT_USERS_JSON")
    if env_users:
        try:
            return json.loads(env_users)
        except Exception:
            pass
    return DEFAULT_USERS

USERS = load_users_from_env()


def create_token(username: str, role: str) -> str:
    """Create a JWT token for a user."""
    payload = {
        "sub": username,
        "role": role,
        "iat": int(time.time()),
        "exp": int(time.time()) + JWT_EXPIRY_HOURS * 3600
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def verify_token(token: str) -> Optional[Dict[str, Any]]:
    """Verify a JWT token and return payload if valid."""
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None


def authenticate_user(username: str, password: str) -> Optional[Dict[str, Any]]:
    """Authenticate user credentials."""
    user = USERS.get(username)
    if user and user["password"] == password:
        return {"username": username, "role": user["role"]}
    return None


def get_current_user(authorization: str = Header(None)) -> Dict[str, Any]:
    """FastAPI dependency to get current user from Authorization header."""
    if not authorization:
        raise HTTPException(status_code=401, detail="Missing Authorization header")
    
    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(status_code=401, detail="Invalid Authorization format. Use: Bearer <token>")
    
    token = parts[1]
    payload = verify_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    
    return {
        "username": payload.get("sub"),
        "role": payload.get("role", "viewer")
    }


def require_role(*allowed_roles: str):
    """FastAPI dependency factory for role-based access control."""
    def role_checker(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        user_role = current_user.get("role", "viewer")
        if user_role not in allowed_roles:
            raise HTTPException(
                status_code=403, 
                detail=f"Insufficient permissions. Required: {', '.join(allowed_roles)}, got: {user_role}"
            )
        return current_user
    return role_checker


# Convenience dependencies
require_admin = require_role("admin")
require_qa_or_admin = require_role("qa_lead", "admin")
require_viewer_or_above = require_role("viewer", "qa_lead", "admin")


# For backward compatibility
from fastapi import HTTPException