"""
Tests for generator formatting helpers.
Run with: python -m pytest tests/test_generator.py -v
"""

import pytest
from generator.refresh import (
    extract_request_body,
    format_endpoint_details,
    format_endpoints_index,
    format_table_details,
    format_schema_index,
)


# Sample OpenAPI spec for testing
SAMPLE_OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "Test API", "version": "1.0.0"},
    "paths": {
        "/api/register": {
            "post": {
                "summary": "Register a new user",
                "description": "Creates a new user account",
                "security": [],
                "requestBody": {
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["email", "fullName", "password"],
                                "properties": {
                                    "email": {
                                        "type": "string",
                                        "format": "email",
                                        "pattern": "^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$"
                                    },
                                    "fullName": {
                                        "type": "string",
                                        "minLength": 2,
                                        "maxLength": 100
                                    },
                                    "password": {
                                        "type": "string",
                                        "minLength": 8,
                                        "maxLength": 72
                                    }
                                }
                            }
                        }
                    }
                },
                "responses": {
                    "201": {
                        "description": "User registered successfully",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "userId": {"type": "integer"},
                                        "message": {"type": "string"}
                                    }
                                }
                            }
                        }
                    },
                    "409": {
                        "description": "Email already registered",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "detail": {"type": "string"}
                                    }
                                }
                            }
                        }
                    },
                    "422": {
                        "description": "Validation error"
                    }
                }
            }
        },
        "/api/users/{id}": {
            "get": {
                "summary": "Get a user by id",
                "security": [{"bearerAuth": []}],
                "responses": {
                    "200": {
                        "description": "User found",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {
                                        "id": {"type": "integer"},
                                        "email": {"type": "string"},
                                        "fullName": {"type": "string"},
                                        "status": {"type": "integer"},
                                        "createdAt": {"type": "string", "format": "date-time"}
                                    }
                                }
                            }
                        }
                    },
                    "401": {"description": "Missing or invalid token"},
                    "404": {"description": "User not found"}
                }
            }
        }
    },
    "components": {
        "securitySchemes": {
            "bearerAuth": {"type": "http", "scheme": "bearer"}
        }
    }
}


class TestExtractRequestBody:
    def test_extracts_fields_with_constraints(self):
        schema = {
            "type": "object",
            "required": ["email", "password"],
            "properties": {
                "email": {"type": "string", "format": "email", "pattern": "^[^@]+@[^@]+$"},
                "password": {"type": "string", "minLength": 8, "maxLength": 72},
                "fullName": {"type": "string", "minLength": 2}
            }
        }
        fields = extract_request_body(schema)
        assert len(fields) == 3

        email_field = next(f for f in fields if f["name"] == "email")
        assert email_field["type"] == "string"
        assert email_field["required"] is True
        assert "pattern" in email_field["constraints"]

        password_field = next(f for f in fields if f["name"] == "password")
        assert password_field["required"] is True
        assert "minLength=8" in password_field["constraints"]
        assert "maxLength=72" in password_field["constraints"]

        fullname_field = next(f for f in fields if f["name"] == "fullName")
        assert fullname_field["required"] is False

    def test_handles_empty_schema(self):
        fields = extract_request_body({})
        assert fields == []

    def test_handles_schema_without_required(self):
        schema = {
            "type": "object",
            "properties": {"name": {"type": "string"}}
        }
        fields = extract_request_body(schema)
        assert len(fields) == 1
        assert fields[0]["required"] is False


class TestFormatEndpointsIndex:
    def test_formats_index_correctly(self):
        endpoint_lines = [
            "POST /api/register - Register a new user",
            "GET /api/users/{id} - Get a user by id"
        ]
        result = format_endpoints_index(endpoint_lines)
        assert "| POST | /api/register | Register a new user |" in result
        assert "| GET | /api/users/{id} | Get a user by id |" in result
        assert "last refreshed:" in result


class TestFormatEndpointDetails:
    def test_includes_method_and_path(self):
        result = format_endpoint_details(SAMPLE_OPENAPI, "POST", "/api/register")
        assert "# POST /api/register" in result

    def test_includes_auth_info(self):
        result = format_endpoint_details(SAMPLE_OPENAPI, "POST", "/api/register")
        assert "**Auth Required:** No" in result

        result = format_endpoint_details(SAMPLE_OPENAPI, "GET", "/api/users/{id}")
        assert "**Auth Required:** Yes (bearerAuth)" in result

    def test_includes_request_body_fields(self):
        result = format_endpoint_details(SAMPLE_OPENAPI, "POST", "/api/register")
        assert "## Request Body" in result
        assert "| email | string | True |" in result
        assert "| password | string | True |" in result
        assert "minLength=8" in result

    def test_includes_all_responses(self):
        result = format_endpoint_details(SAMPLE_OPENAPI, "POST", "/api/register")
        assert "## Responses" in result
        assert "**201**: User registered successfully" in result
        assert "**409**: Email already registered" in result
        assert "**422**: Validation error" in result

    def test_includes_timestamp(self):
        result = format_endpoint_details(SAMPLE_OPENAPI, "POST", "/api/register")
        assert "last refreshed:" in result


# Mock connection-like object for table formatting tests
class MockCursor:
    def __init__(self, rows):
        self.rows = rows
        self.index = 0

    def fetchall(self):
        return self.rows

    def fetchone(self):
        if self.index < len(self.rows):
            row = self.rows[self.index]
            self.index += 1
            return row
        return None

    def execute(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class MockConn:
    def __init__(self, table_rows_map):
        self.table_rows_map = table_rows_map

    def cursor(self):
        # This is simplified - in real tests we'd need to handle different queries
        return MockCursor([])


class TestFormatTableDetails:
    def test_formats_basic_table(self):
        schema_info = {
            "columns": [
                {"name": "id", "type": "integer", "nullable": False, "default": "nextval('users_id_seq'::regclass)", "comment": None, "is_pk": True},
                {"name": "email", "type": "character varying(150)", "nullable": False, "default": None, "comment": "User email", "is_pk": False},
                {"name": "password_hash", "type": "text", "nullable": False, "default": None, "comment": "bcrypt hash", "is_pk": False},
            ],
            "primary_key": ["id"],
            "foreign_keys": [
                {"column": "user_id", "references_table": "users", "references_column": "id", "constraint_name": "fk_login_audit_user"}
            ],
            "unique_constraints": [
                {"name": "users_email_key", "columns": ["email"]}
            ]
        }

        result = format_table_details(None, "users", schema_info, "Registered users", 42)

        assert "# Table: users" in result
        assert "**Description:** Registered users" in result
        assert "**Row Count (estimate):** 42" in result
        assert "| id | integer | False | nextval(" in result
        assert "| email | character varying(150) | False |  |  | User email |" in result
        assert "**Primary Key:** id" in result
        assert "## Foreign Keys" in result
        assert "| user_id | users.id | fk_login_audit_user |" in result
        assert "## Unique Constraints" in result
        assert "**users_email_key**: email" in result
        assert "last refreshed:" in result


class TestFormatSchemaIndex:
    def test_formats_schema_index_with_relationships(self):
        tables = ["users", "login_audit", "auth_tokens"]
        table_comments = {
            "users": "Registered users",
            "login_audit": "Login attempts",
            "auth_tokens": "Bearer tokens"
        }
        row_counts = {"users": 10, "login_audit": 25, "auth_tokens": 8}
        all_fks = [
            {"table_name": "login_audit", "column_name": "user_id", "foreign_table_name": "users", "foreign_column_name": "id", "constraint_name": "fk_login_audit_user"},
            {"table_name": "auth_tokens", "column_name": "user_id", "foreign_table_name": "users", "foreign_column_name": "id", "constraint_name": "fk_auth_tokens_user"}
        ]

        result = format_schema_index(None, tables, table_comments, row_counts, all_fks)

        assert "# Database Schema Index" in result
        assert "| users | Registered users | 10 |" in result
        assert "| login_audit | Login attempts | 25 |" in result
        assert "## Relationships (JOIN Hints)" in result
        assert "| login_audit | user_id | users | id | fk_login_audit_user |" in result
        assert "| auth_tokens | user_id | users | id | fk_auth_tokens_user |" in result
        assert "last refreshed:" in result


if __name__ == "__main__":
    pytest.main([__file__, "-v"])