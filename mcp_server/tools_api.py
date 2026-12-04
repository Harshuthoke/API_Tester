"""
API Tool - Call the application's REST API.
"""

import time
import httpx
from typing import Any, Dict, Optional
from urllib.parse import urljoin

from mcp_server.config import load_app_config
from mcp_server.evidence import log_step


def call_api(
    app: str,
    method: str,
    path: str,
    body: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None
) -> Dict[str, Any]:
    """
    Call an API endpoint on the app under test.
    
    Args:
        app: App name (e.g., "payments")
        method: HTTP method (GET, POST, PUT, DELETE, etc.)
        path: API path (e.g., "/api/register")
        body: Request body as dict (for POST/PUT)
        headers: Additional headers (Authorization will be added if provided)
    
    Returns:
        Dict with status_code, response_body, duration_ms
    """
    cfg = load_app_config(app)
    base_url = cfg.get("base_url")
    
    if not base_url:
        raise ValueError(f"No base_url configured for app '{app}'")
    
    # Build full URL
    url = urljoin(base_url.rstrip('/') + '/', path.lstrip('/'))
    
    # Validate URL is within the app's base_url (security)
    if not url.startswith(base_url.rstrip('/')):
        raise ValueError(f"URL {url} is not within allowed base_url {base_url}")
    
    # Prepare headers
    request_headers = {"Content-Type": "application/json"}
    if headers:
        request_headers.update(headers)
    
    # Log request for evidence (before call)
    request_log = {
        "method": method.upper(),
        "url": url,
        "headers": request_headers,
        "body": body
    }
    
    start_time = time.perf_counter()
    
    try:
        with httpx.Client(timeout=30.0) as client:
            if method.upper() == "GET":
                resp = client.get(url, headers=request_headers, params=body)
            elif method.upper() == "POST":
                resp = client.post(url, headers=request_headers, json=body)
            elif method.upper() == "PUT":
                resp = client.put(url, headers=request_headers, json=body)
            elif method.upper() == "PATCH":
                resp = client.patch(url, headers=request_headers, json=body)
            elif method.upper() == "DELETE":
                resp = client.delete(url, headers=request_headers, json=body)
            else:
                raise ValueError(f"Unsupported HTTP method: {method}")
        
        duration_ms = (time.perf_counter() - start_time) * 1000
        
        # Parse response
        try:
            response_body = resp.json()
        except Exception:
            response_body = resp.text
        
        # Truncate large responses
        if isinstance(response_body, str) and len(response_body) > 2000:
            response_body = response_body[:2000] + "... [truncated]"
        elif isinstance(response_body, dict):
            response_body = _truncate_dict(response_body, 2000)
        
        result = {
            "status_code": resp.status_code,
            "response_body": response_body,
            "duration_ms": round(duration_ms, 2)
        }
        
        # Log to evidence
        response_log = {
            "status_code": resp.status_code,
            "response_body": response_body,
            "duration_ms": round(duration_ms, 2)
        }
        log_step("call_api", request_log, response_log, duration_ms)
        
        return result
    
    except httpx.TimeoutException:
        duration_ms = (time.perf_counter() - start_time) * 1000
        error_result = {
            "status_code": 0,
            "response_body": "Request timeout",
            "duration_ms": round(duration_ms, 2)
        }
        log_step("call_api", request_log, error_result, duration_ms)
        return error_result
    except Exception as e:
        duration_ms = (time.perf_counter() - start_time) * 1000
        error_result = {
            "status_code": 0,
            "response_body": f"Error: {str(e)}",
            "duration_ms": round(duration_ms, 2)
        }
        log_step("call_api", request_log, error_result, duration_ms)
        return error_result


def _truncate_dict(obj: Dict, max_chars: int) -> Dict:
    """Truncate dict values to keep total size under max_chars."""
    import json
    result = {}
    current_size = 0
    for key, value in obj.items():
        value_str = json.dumps(value, default=str)
        if current_size + len(value_str) > max_chars:
            result[key] = "[truncated]"
        else:
            result[key] = value
            current_size += len(value_str)
    return result