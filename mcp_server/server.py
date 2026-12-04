"""
MCP Server - MCP server exposing tools for AI-driven API + DB testing.
"""

from mcp.server import MCPServer

# Import all tool functions
from mcp_server.tools_discovery import (
    list_apps,
    list_endpoints,
    get_endpoint_details,
    get_db_overview,
    get_table_schema,
)
from mcp_server.tools_api import call_api
from mcp_server.tools_db import run_db_query
from mcp_server.evidence import finish_evidence

# Create the MCP server
mcp = MCPServer("API Tester")


# ============================================================
# Discovery Tools
# ============================================================

@mcp.tool()
def list_apps_tool() -> list[dict]:
    """List all configured applications under test."""
    return list_apps()


@mcp.tool()
def list_endpoints_tool(app: str) -> list[dict]:
    """
    List all API endpoints for an app.
    
    Args:
        app: App name (e.g., "payments")
    """
    return list_endpoints(app)


@mcp.tool()
def get_endpoint_details_tool(app: str, method: str, path: str) -> str:
    """
    Get detailed information about a specific endpoint.
    
    Args:
        app: App name (e.g., "payments")
        method: HTTP method (GET, POST, etc.)
        path: API path (e.g., "/api/register")
    """
    return get_endpoint_details(app, method, path)


@mcp.tool()
def get_db_overview_tool(app: str) -> str:
    """
    Get database overview including schema index and business notes.
    
    Args:
        app: App name (e.g., "payments")
    """
    return get_db_overview(app)


@mcp.tool()
def get_table_schema_tool(app: str, table: str) -> str:
    """
    Get detailed schema for a specific table.
    
    Args:
        app: App name (e.g., "payments")
        table: Table name (e.g., "users")
    """
    return get_table_schema(app, table)


# ============================================================
# Action Tools
# ============================================================

@mcp.tool()
def call_api_tool(
    app: str,
    method: str,
    path: str,
    body: dict | None = None,
    headers: dict | None = None
) -> dict:
    """
    Call an API endpoint on the application under test.
    
    Args:
        app: App name (e.g., "payments")
        method: HTTP method (GET, POST, PUT, DELETE, PATCH)
        path: API path (e.g., "/api/register")
        body: Request body as JSON object (for POST/PUT/PATCH)
        headers: Additional headers (e.g., {"Authorization": "Bearer <token>"})
    
    Returns:
        Dict with status_code, response_body, duration_ms
    """
    return call_api(app, method, path, body, headers)


@mcp.tool()
def run_db_query_tool(app: str, sql: str, limit: int = 20) -> dict:
    """
    Run a read-only SQL query on the application's database.
    
    Args:
        app: App name (e.g., "payments")
        sql: SELECT query (only single SELECT statements allowed)
        limit: Maximum rows to return (default 20, max 100)
    
    Returns:
        Dict with columns, rows, row_count, duration_ms
    """
    return run_db_query(app, sql, limit)


# ============================================================
# Evidence Tool
# ============================================================

@mcp.tool()
def save_evidence_tool(summary: str, verdict: str) -> dict:
    """
    Save the AI's summary and final verdict for the test run.
    Call this at the end of your test to record the outcome.
    
    Args:
        summary: AI-written summary of what was tested and results
        verdict: "PASS" or "FAIL" - overall test verdict
    
    Returns:
        Confirmation dict
    """
    finish_evidence(summary, verdict)
    return {"status": "saved", "verdict": verdict.upper()}


# For direct script execution
if __name__ == "__main__":
    mcp.run()