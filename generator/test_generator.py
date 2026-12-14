#!/usr/bin/env python3
"""
Phase 5: Auto Test Case Generator

Parses generated endpoint files to generate test suite JSON.
Run: python -m generator.test_generator payments
"""

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# Add project root to path
ROOT = Path(__file__).parent.parent
import sys
sys.path.insert(0, str(ROOT))

from mcp_server.config import load_app_config


def load_openapi(app: str) -> Dict[str, Any]:
    """Load OpenAPI spec - prefer generated files (have parsed inline data) over live API."""
    # First, try to load from generated markdown files (they have inline parsed data)
    try:
        return load_openapi_from_generated(app)
    except Exception as e:
        print(f"Warning: Could not load from generated files: {e}")
    
    # Fallback: fetch from live API
    import httpx
    cfg = load_app_config(app)
    openapi_url = cfg.get("openapi_url")
    if not openapi_url:
        raise RuntimeError(f"No openapi_url for app '{app}'")
    
    with httpx.Client(timeout=5.0) as client:
        resp = client.get(openapi_url)
        resp.raise_for_status()
        return resp.json()


def load_openapi_from_generated(app: str) -> Dict[str, Any]:
    """Reconstruct OpenAPI-like structure from generated markdown files."""
    from mcp_server.config import load_app_config
    cfg = load_app_config(app)
    gen_dir = Path(cfg.get("base_url", "")).parent.parent / "apps" / app / "generated" if False else ROOT / "apps" / app / "generated"
    gen_dir = ROOT / "apps" / app / "generated"
    
    endpoints_dir = gen_dir / "endpoints"
    if not endpoints_dir.exists():
        raise RuntimeError(f"Generated endpoints not found. Run generator.refresh first.")
    
    # Build a minimal OpenAPI-like structure from endpoint .md files
    paths = {}
    
    for md_file in endpoints_dir.glob("*.md"):
        content = md_file.read_text()
        ep = parse_endpoint_md(content)
        if ep:
            path = ep["path"]
            method = ep["method"].lower()
            if path not in paths:
                paths[path] = {}
            paths[path][method] = ep
    
    return {
        "openapi": "3.0.0",
        "info": {"title": f"{app} API", "version": "1.0.0"},
        "paths": paths,
        "components": {"securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer"}}}
    }


def parse_endpoint_md(content: str) -> Optional[Dict[str, Any]]:
    """Parse endpoint markdown file to extract details."""
    lines = content.split('\n')
    if not lines or not lines[0].startswith('# '):
        return None
    
    # Parse header: "# POST /api/register"
    header = lines[0][2:].strip()
    parts = header.split(' ', 1)
    if len(parts) != 2:
        return None
    method, path = parts
    
    ep = {"method": method.upper(), "path": path}
    
    # Parse simple fields first (before ## sections)
    for line in lines[1:]:
        line_stripped = line.strip()
        if line_stripped.startswith('**Summary:**'):
            ep["summary"] = line_stripped.replace('**Summary:**', '').strip()
        elif line_stripped.startswith('**Auth Required:**'):
            ep["auth_required"] = "Yes" in line_stripped
        elif line_stripped.startswith('## '):
            break  # Stop at first ## section
    
    # Parse sections
    current_section = None
    for line in lines[1:]:
        line_stripped = line.strip()
        if line_stripped.startswith('## '):
            current_section = line_stripped[3:].strip()
            continue
        
        if current_section == "Request Body":
            if '|' in line and 'Field' not in line and '---' not in line:
                parts = [p.strip() for p in line.split('|')]
                if len(parts) >= 4 and parts[1] not in ('Field', ''):
                    field_name = parts[1]
                    field_type = parts[2]
                    field_required = parts[3] == 'True'
                    ep.setdefault("request_fields", []).append({
                        "name": field_name,
                        "type": field_type,
                        "required": field_required
                    })
        elif current_section == "Responses":
            if line_stripped.startswith('- **'):
                match = re.match(r'-\s*\*\*(\d+)\*\*:\s*(.+)', line_stripped)
                if match:
                    code, desc = match.groups()
                    ep.setdefault("response_codes", []).append(code)
    
    return ep


def parse_endpoints(openapi: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract endpoint info from OpenAPI spec."""
    endpoints = []
    paths = openapi.get("paths", {})
    
    for path, methods in paths.items():
        for method, details in methods.items():
            if method.lower() not in ("get", "post", "put", "patch", "delete", "head", "options"):
                continue
            
            summary = details.get("summary", "")
            description = details.get("description", "")
            security = details.get("security", [])
            auth_required = len(security) > 0
            
            # Extract response codes
            responses = details.get("responses", {})
            response_codes = list(responses.keys())
            
            # Extract request body schema
            request_body = details.get("requestBody", {})
            request_schema = None
            if request_body:
                content = request_body.get("content", {})
                for media_type, media in content.items():
                    if media_type == "application/json":
                        request_schema = media.get("schema", {})
                        break
            
            endpoints.append({
                "method": method.upper(),
                "path": path,
                "summary": summary,
                "description": description,
                "auth_required": auth_required,
                "response_codes": response_codes,
                "request_schema": request_schema
            })
    
    return endpoints


def generate_test_cases(endpoints: List[Dict[str, Any]], app: str) -> List[Dict[str, Any]]:
    """Generate test cases from endpoints."""
    test_cases = []
    
    for ep in endpoints:
        method = ep["method"]
        path = ep["path"]
        summary = ep.get("summary", "")
        auth_required = ep.get("auth_required", False)
        response_codes = ep.get("response_codes", [])
        request_fields = ep.get("request_fields", [])
        
        # Convert request_fields to schema-like structure
        request_schema = {
            "required": [f["name"] for f in request_fields if f.get("required")],
            "properties": {f["name"]: {"type": f["type"]} for f in request_fields}
        }
        
        # Skip health check
        if path == "/health":
            continue
        
        # Determine test data template
        if "register" in path.lower():
            body_template = {
                "email": "autotest_{{timestamp}}@test.com",
                "fullName": "Auto Test User",
                "password": "Test@1234"
            }
        elif "login" in path.lower():
            body_template = {
                "email": "{{registered_email}}",
                "password": "Test@1234"
            }
        else:
            body_template = {}
        
        # 1. Happy Path Test
        success_codes = [c for c in response_codes if c.startswith("2")]
        if success_codes:
            test_cases.append({
                "id": f"{method.lower()}-{path.strip('/').replace('/', '-').replace('{', '').replace('}', '')}-happy",
                "name": f"{summary} - Happy Path",
                "endpoint": f"{method} {path}",
                "type": "positive",
                "description": f"Valid request to {method} {path}, verify {success_codes[0]} and DB state",
                "prerequisites": [] if not auth_required else ["register-happy-path"],
                "steps": build_happy_path_steps(method, path, body_template, success_codes[0], auth_required)
            })
        
        # 2. Validation Error Tests (422)
        if "422" in response_codes and request_schema:
            required_fields = request_schema.get("required", [])
            properties = request_schema.get("properties", {})
            
            # Missing required field
            if required_fields:
                field = required_fields[0]
                test_cases.append({
                    "id": f"{method.lower()}-{path.strip('/').replace('/', '-').replace('{', '').replace('}', '')}-missing-{field}",
                    "name": f"{summary} - Missing Required Field: {field}",
                    "endpoint": f"{method} {path}",
                    "type": "negative",
                    "description": f"Request missing required field '{field}', expect 422",
                    "prerequisites": [],
                    "steps": build_validation_error_steps(method, path, body_template, "missing_field", field)
                })
            
            # Invalid format (email)
            for prop_name, prop_schema in properties.items():
                if prop_schema.get("format") == "email" or "email" in prop_name.lower():
                    test_cases.append({
                        "id": f"{method.lower()}-{path.strip('/').replace('/', '-').replace('{', '').replace('}', '')}-invalid-email",
                        "name": f"{summary} - Invalid Email Format",
                        "endpoint": f"{method} {path}",
                        "type": "negative",
                        "description": f"Invalid email format, expect 422",
                        "prerequisites": [],
                        "steps": build_validation_error_steps(method, path, body_template, "invalid_email", prop_name)
                    })
                    break
        
        # 3. Auth Error Tests (401)
        if auth_required and "401" in response_codes:
            # No token
            test_cases.append({
                "id": f"{method.lower()}-{path.strip('/').replace('/', '-').replace('{', '').replace('}', '')}-no-token",
                "name": f"{summary} - No Token",
                "endpoint": f"{method} {path}",
                "type": "negative",
                "description": f"Request without Authorization header, expect 401",
                "prerequisites": [] if method == "POST" else ["register-happy-path"],
                "steps": build_auth_error_steps(method, path, body_template, "no_token")
            })
            
            # Invalid token
            test_cases.append({
                "id": f"{method.lower()}-{path.strip('/').replace('/', '-').replace('{', '').replace('}', '')}-invalid-token",
                "name": f"{summary} - Invalid Token",
                "endpoint": f"{method} {path}",
                "type": "negative",
                "description": f"Request with invalid token, expect 401",
                "prerequisites": [] if method == "POST" else ["register-happy-path"],
                "steps": build_auth_error_steps(method, path, body_template, "invalid_token")
            })
        
        # 4. Conflict Error (409) - for register with duplicate email
        if "409" in response_codes and "register" in path.lower():
            test_cases.append({
                "id": f"{method.lower()}-{path.strip('/').replace('/', '-').replace('{', '').replace('}', '')}-duplicate",
                "name": f"{summary} - Duplicate Email",
                "endpoint": f"{method} {path}",
                "type": "negative",
                "description": f"Register with existing email, expect 409, verify only one user in DB",
                "prerequisites": ["register-happy-path"],
                "steps": build_conflict_steps(method, path, body_template)
            })
        
        # 5. Not Found (404) - for GET with invalid ID
        if "404" in response_codes and method == "GET" and "{" in path:
            test_cases.append({
                "id": f"{method.lower()}-{path.strip('/').replace('/', '-').replace('{', '').replace('}', '')}-not-found",
                "name": f"{summary} - Not Found",
                "endpoint": f"{method} {path}",
                "type": "negative",
                "description": f"GET with non-existent ID, expect 404",
                "prerequisites": ["register-happy-path"],
                "steps": build_not_found_steps(method, path)
            })
    
    return test_cases


def build_happy_path_steps(method: str, path: str, body_template: Dict, expected_code: str, auth_required: bool) -> List[Dict[str, Any]]:
    """Build steps for happy path test."""
    steps = []
    
    # Prepare request
    request_body = body_template.copy()
    if "{{timestamp}}" in str(request_body):
        # Will be rendered at runtime
        pass
    
    headers = {"Content-Type": "application/json"}
    if auth_required:
        headers["Authorization"] = "Bearer {{auth_token}}"
    
    steps.append({
        "action": "call_api",
        "method": method,
        "path": path,
        "body_template": request_body if request_body else None,
        "headers": headers
    })
    
    steps.append({
        "action": "verify_status",
        "expected": int(expected_code)
    })
    
    # Extract user_id if register
    if "register" in path.lower():
        steps.append({
            "action": "extract",
            "from": "response",
            "field": "userId",
            "save_as": "user_id"
        })
        steps.append({
            "action": "extract",
            "from": "response_body",
            "field": "email",
            "save_as": "registered_email"
        })
    
    # Extract token if login
    if "login" in path.lower():
        steps.append({
            "action": "extract",
            "from": "response",
            "field": "token",
            "save_as": "auth_token"
        })
        steps.append({
            "action": "extract",
            "from": "response_body",
            "field": "userId",
            "save_as": "user_id"
        })
        steps.append({
            "action": "extract",
            "from": "response_body",
            "field": "email",
            "save_as": "registered_email"
        })
    
    # DB verification
    if "register" in path.lower():
        steps.append({
            "action": "run_db_query",
            "sql_template": "SELECT id, email, full_name, password_hash, status FROM users WHERE email = '{{registered_email}}'",
            "verify": {
                "email": "{{registered_email | lower}}",
                "full_name": "{{fullName}}",
                "password_hash": {"not_null": True, "not_equal": "{{password}}"},
                "status": 1
            }
        })
    elif "login" in path.lower():
        steps.append({
            "action": "run_db_query",
            "sql_template": "SELECT * FROM login_audit WHERE email_attempted = '{{registered_email}}' ORDER BY login_time DESC LIMIT 1",
            "verify": {"success": True}
        })
        steps.append({
            "action": "run_db_query",
            "sql_template": "SELECT * FROM auth_tokens WHERE user_id = (SELECT id FROM users WHERE email = '{{registered_email}}')",
            "verify": {"row_count": 1}
        })
    elif method == "GET" and "users" in path:
        steps.append({
            "action": "run_db_query",
            "sql_template": "SELECT * FROM users WHERE id = {{user_id}}",
            "verify": {"match_response": True}
        })
    
    return steps


def build_validation_error_steps(method: str, path: str, body_template: Dict, error_type: str, field: str) -> List[Dict[str, Any]]:
    """Build steps for validation error test."""
    steps = []
    
    body = body_template.copy()
    if error_type == "missing_field":
        body.pop(field, None)
    elif error_type == "invalid_email":
        body[field] = "not-an-email"
    
    steps.append({
        "action": "call_api",
        "method": method,
        "path": path,
        "body_template": body,
        "headers": {"Content-Type": "application/json"}
    })
    
    steps.append({
        "action": "verify_status",
        "expected": 422
    })
    
    # Verify DB unchanged (for register)
    if "register" in path.lower():
        steps.append({
            "action": "run_db_query",
            "sql_template": "SELECT COUNT(*) as cnt FROM users WHERE email = '{{registered_email}}'",
            "verify": {"cnt": 0}
        })
    
    return steps


def build_auth_error_steps(method: str, path: str, body_template: Dict, error_type: str) -> List[Dict[str, Any]]:
    """Build steps for auth error test."""
    steps = []
    
    headers = {"Content-Type": "application/json"}
    if error_type == "invalid_token":
        headers["Authorization"] = "Bearer invalid-token-12345"
    # no_token: no Authorization header
    
    steps.append({
        "action": "call_api",
        "method": method,
        "path": path,
        "body_template": body_template if method != "GET" else None,
        "headers": headers
    })
    
    steps.append({
        "action": "verify_status",
        "expected": 401
    })
    
    # Verify no token created (for login)
    if "login" in path.lower() and method == "POST":
        steps.append({
            "action": "run_db_query",
            "sql_template": "SELECT * FROM auth_tokens WHERE user_id = (SELECT id FROM users WHERE email = '{{registered_email}}')",
            "verify": {"row_count": 0}
        })
        steps.append({
            "action": "run_db_query",
            "sql_template": "SELECT * FROM login_audit WHERE email_attempted = '{{registered_email}}' ORDER BY login_time DESC LIMIT 1",
            "verify": {"success": False}
        })
    
    return steps


def build_conflict_steps(method: str, path: str, body_template: Dict) -> List[Dict[str, Any]]:
    """Build steps for duplicate email test."""
    steps = []
    
    # Use same email as registered
    body = body_template.copy()
    body["email"] = "{{registered_email}}"
    
    steps.append({
        "action": "call_api",
        "method": method,
        "path": path,
        "body_template": body,
        "headers": {"Content-Type": "application/json"}
    })
    
    steps.append({
        "action": "verify_status",
        "expected": 409
    })
    
    # Verify only one user in DB
    steps.append({
        "action": "run_db_query",
        "sql_template": "SELECT COUNT(*) as cnt FROM users WHERE email = '{{registered_email}}'",
        "verify": {"cnt": 1}
    })
    
    return steps


def build_not_found_steps(method: str, path: str) -> List[Dict[str, Any]]:
    """Build steps for 404 test."""
    steps = []
    
    # Use a non-existent ID (999999)
    test_path = path.replace("{user_id}", "999999").replace("{id}", "999999")
    
    steps.append({
        "action": "call_api",
        "method": method,
        "path": test_path,
        "headers": {"Authorization": "Bearer {{auth_token}}"}
    })
    
    steps.append({
        "action": "verify_status",
        "expected": 404
    })
    
    return steps


def save_test_suite(app: str, test_cases: List[Dict[str, Any]]) -> Path:
    """Save test suite to generated folder."""
    gen_dir = ROOT / "apps" / app / "generated"
    gen_dir.mkdir(parents=True, exist_ok=True)
    
    suite = {
        "app": app,
        "generated_at": datetime.now().isoformat(timespec='seconds'),
        "test_cases": test_cases
    }
    
    file_path = gen_dir / "test_suite.json"
    with file_path.open('w') as f:
        json.dump(suite, f, indent=2)
    
    return file_path


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Generate test suite from OpenAPI spec")
    parser.add_argument("app", help="App name (e.g., payments)")
    args = parser.parse_args()
    
    print(f"Loading OpenAPI spec for '{args.app}'...")
    openapi = load_openapi(args.app)
    
    print("Parsing endpoints...")
    # Check if we have the fallback format (with pre-parsed endpoints)
    if "paths" in openapi:
        paths = openapi.get("paths", {})
        endpoints = []
        for path, methods in paths.items():
            for method, details in methods.items():
                if method.lower() not in ("get", "post", "put", "patch", "delete", "head", "options"):
                    continue
                # The fallback format already has the parsed data
                endpoints.append({
                    "method": method.upper(),
                    "path": path,
                    "summary": details.get("summary", ""),
                    "description": details.get("description", ""),
                    "auth_required": details.get("auth_required", False),
                    "response_codes": details.get("response_codes", []),
                    "request_fields": details.get("request_fields", []),
                })
    else:
        endpoints = parse_endpoints(openapi)
    
    print(f"Found {len(endpoints)} endpoints")
    
    print("Generating test cases...")
    test_cases = generate_test_cases(endpoints, args.app)
    print(f"Generated {len(test_cases)} test cases")
    
    file_path = save_test_suite(args.app, test_cases)
    print(f"Saved test suite to {file_path}")
    
    # Print summary
    by_type = {}
    for tc in test_cases:
        by_type[tc["type"]] = by_type.get(tc["type"], 0) + 1
    
    print("\nTest Case Summary:")
    for t, count in by_type.items():
        print(f"  {t}: {count}")


if __name__ == "__main__":
    main()