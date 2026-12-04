"""
Discovery Tools - Read generated Markdown files for API endpoints and DB schema.
"""

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from mcp_server.config import get_app_names, load_app_config

ROOT = Path(__file__).parent.parent


def _get_generated_dir(app: str) -> Path:
    """Get the generated directory for an app."""
    return ROOT / "apps" / app / "generated"


def _read_md_file(app: str, relative_path: str) -> str:
    """Read a markdown file from the app's generated directory."""
    path = _get_generated_dir(app) / relative_path
    if not path.exists():
        raise FileNotFoundError(f"Generated file not found: {path}. Run generator refresh first.")
    return path.read_text()


def list_apps() -> List[Dict[str, str]]:
    """List all configured apps."""
    apps = []
    for app_name in get_app_names():
        try:
            cfg = load_app_config(app_name)
            apps.append({
                "name": app_name,
                "base_url": cfg.get("base_url", ""),
                "openapi_url": cfg.get("openapi_url", "")
            })
        except Exception as e:
            apps.append({"name": app_name, "error": str(e)})
    return apps


def list_endpoints(app: str) -> List[Dict[str, str]]:
    """List all endpoints from endpoints_index.md."""
    content = _read_md_file(app, "endpoints_index.md")
    endpoints = []
    
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("| Method") or line.startswith("|---") or line.startswith("*last refreshed"):
            continue
        if line.startswith("|"):
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 4:
                endpoints.append({
                    "method": parts[1],
                    "path": parts[2],
                    "summary": parts[3]
                })
    return endpoints


def get_endpoint_details(app: str, method: str, path: str) -> str:
    """Get the full endpoint details from its .md file."""
    # Convert method/path to filename
    safe_name = f"{method.upper()}_{path.strip('/').replace('/', '_').replace('{', '').replace('}', '')}"
    if not safe_name:
        safe_name = f"{method.upper()}_root"
    
    return _read_md_file(app, f"endpoints/{safe_name}.md")


def get_db_overview(app: str) -> str:
    """Get database overview: schema_index.md + notes.md."""
    schema_index = _read_md_file(app, "schema_index.md")
    notes_path = ROOT / "apps" / app / "notes.md"
    notes = notes_path.read_text() if notes_path.exists() else "# Notes\n\nNo notes.md found."
    
    return f"{schema_index}\n\n---\n\n{notes}"


def get_table_schema(app: str, table: str) -> str:
    """Get the schema for a specific table."""
    return _read_md_file(app, f"tables/{table}.md")