#!/usr/bin/env python3
"""
Phase 1: Generator - Refreshes generated Markdown files from OpenAPI spec and PostgreSQL.

Usage:
    python -m generator.refresh payments
"""

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import psycopg2
import yaml
from psycopg2.extras import RealDictCursor

# Add project root to path for imports
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from mcp_server.config import load_app_config  # noqa: E402


def load_env_file(env_path: Path) -> Dict[str, str]:
    """Load .env file into a dict."""
    env = {}
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip()
    return env


def get_db_connection(app_name: str) -> psycopg2.extensions.connection:
    """Create a PostgreSQL connection using app config and .env."""
    cfg = load_app_config(app_name)
    env = load_env_file(ROOT / ".env")

    # Get values from env vars (with fallback to defaults in app.yaml)
    db_cfg = cfg.get("db", {})
    defaults = cfg.get("db_defaults", {})

    host = env.get(db_cfg.get("host_env", ""), defaults.get("host", "localhost"))
    port = int(env.get(db_cfg.get("port_env", ""), defaults.get("port", 5432)))
    database = env.get(db_cfg.get("database_env", ""), defaults.get("database", "payments_demo"))
    user = env.get(db_cfg.get("user_env", ""))
    password = env.get(db_cfg.get("password_env", ""))

    if not user or not password:
        raise RuntimeError(
            f"Database credentials not found in .env. "
            f"Set {db_cfg.get('user_env')} and {db_cfg.get('password_env')}"
        )

    return psycopg2.connect(
        host=host,
        port=port,
        database=database,
        user=user,
        password=password,
        cursor_factory=RealDictCursor,
    )


def fetch_openapi(app_name: str) -> Dict[str, Any]:
    """Download OpenAPI JSON from the app's openapi_url."""
    cfg = load_app_config(app_name)
    openapi_url = cfg.get("openapi_url")
    if not openapi_url:
        raise RuntimeError(f"No openapi_url configured for app '{app_name}'")

    with httpx.Client(timeout=30.0) as client:
        resp = client.get(openapi_url)
        resp.raise_for_status()
        return resp.json()


def format_endpoint_summary(openapi: Dict[str, Any]) -> List[str]:
    """Create one-line summaries for endpoints_index.md."""
    lines = []
    paths = openapi.get("paths", {})
    for path, methods in sorted(paths.items()):
        for method, details in sorted(methods.items()):
            if method.lower() not in ("get", "post", "put", "patch", "delete", "head", "options"):
                continue
            summary = details.get("summary", "").strip()
            if not summary:
                summary = details.get("description", "").strip().split("\n")[0]
            lines.append(f"{method.upper()} {path} - {summary}")
    return lines


def extract_request_body(schema: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extract request body field info from a JSON schema."""
    fields = []
    props = schema.get("properties", {})
    required = set(schema.get("required", []))

    for name, prop in props.items():
        field_info = {
            "name": name,
            "type": prop.get("type", "unknown"),
            "required": name in required,
        }
        # Add constraints
        constraints = []
        for constraint in ("minLength", "maxLength", "minimum", "maximum", "pattern", "format", "enum"):
            if constraint in prop:
                constraints.append(f"{constraint}={prop[constraint]}")
        if constraints:
            field_info["constraints"] = ", ".join(constraints)
        fields.append(field_info)
    return fields


def format_endpoint_details(openapi: Dict[str, Any], method: str, path: str) -> str:
    """Generate compact Markdown for a single endpoint."""
    details = openapi["paths"][path][method.lower()]
    lines = []

    # Header
    lines.append(f"# {method.upper()} {path}")
    lines.append("")

    # Summary / description
    summary = details.get("summary", "")
    if summary:
        lines.append(f"**Summary:** {summary}")
    desc = details.get("description", "")
    if desc:
        lines.append(f"**Description:** {desc.strip()}")
    lines.append("")

    # Auth required?
    security = details.get("security", [])
    if security:
        auth_schemes = []
        for sec in security:
            for scheme_name in sec.keys():
                auth_schemes.append(scheme_name)
        lines.append(f"**Auth Required:** Yes ({', '.join(auth_schemes)})")
    else:
        lines.append("**Auth Required:** No")
    lines.append("")

    # Request body
    request_body = details.get("requestBody", {})
    if request_body:
        lines.append("## Request Body")
        content = request_body.get("content", {})
        for media_type, media in content.items():
            if media_type == "application/json":
                schema = media.get("schema", {})
                if "$ref" in schema:
                    # Resolve reference
                    ref_path = schema["$ref"].split("/")[-1]
                    schemas = openapi.get("components", {}).get("schemas", {})
                    if ref_path in schemas:
                        schema = schemas[ref_path]
                fields = extract_request_body(schema)
                if fields:
                    lines.append("")
                    lines.append("| Field | Type | Required | Constraints |")
                    lines.append("|-------|------|----------|-------------|")
                    for f in fields:
                        constraints = f.get("constraints", "")
                        lines.append(f"| {f['name']} | {f['type']} | {f['required']} | {constraints} |")
                break
        lines.append("")

    # Responses
    lines.append("## Responses")
    responses = details.get("responses", {})
    for code, resp in sorted(responses.items(), key=lambda x: int(x[0]) if x[0].isdigit() else 999):
        desc = resp.get("description", "")
        lines.append(f"- **{code}**: {desc}")
        content = resp.get("content", {})
        for media_type, media in content.items():
            if media_type == "application/json":
                schema = media.get("schema", {})
                if "$ref" in schema:
                    ref_path = schema["$ref"].split("/")[-1]
                    schemas = openapi.get("components", {}).get("schemas", {})
                    if ref_path in schemas:
                        schema = schemas[ref_path]
                fields = extract_request_body(schema)  # reuse for response schema
                if fields:
                    lines.append("  - Fields:")
                    for f in fields:
                        constraints = f.get("constraints", "")
                        cstr = f" ({constraints})" if constraints else ""
                        lines.append(f"    - `{f['name']}`: {f['type']}{cstr}")
    lines.append("")

    # Timestamp
    lines.append(f"*last refreshed: {datetime.now().isoformat(timespec='seconds')}*")
    return "\n".join(lines)


def get_table_row_count(conn: psycopg2.extensions.connection, table: str) -> int:
    """Get approximate row count for a table."""
    with conn.cursor() as cur:
        cur.execute(f"SELECT reltuples::bigint AS estimate FROM pg_class WHERE relname = %s", (table,))
        row = cur.fetchone()
        return row["estimate"] if row else 0


def get_table_comment(conn: psycopg2.extensions.connection, table: str) -> Optional[str]:
    """Get table comment from pg_description."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT obj_description(c.oid) AS comment
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relname = %s AND n.nspname = 'public'
        """, (table,))
        row = cur.fetchone()
        return row["comment"] if row and row["comment"] else None


def get_column_comments(conn: psycopg2.extensions.connection, table: str) -> Dict[str, str]:
    """Get column comments from pg_description."""
    comments = {}
    with conn.cursor() as cur:
        cur.execute("""
            SELECT a.attname AS column_name, pg_catalog.col_description(c.oid, a.attnum) AS comment
            FROM pg_class c
            JOIN pg_attribute a ON a.attrelid = c.oid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relname = %s AND n.nspname = 'public' AND a.attnum > 0 AND NOT a.attisdropped
        """, (table,))
        for row in cur.fetchall():
            if row["comment"]:
                comments[row["column_name"]] = row["comment"]
    return comments


def get_table_schema_info(conn: psycopg2.extensions.connection, table: str) -> Dict[str, Any]:
    """Get detailed schema info for a table."""
    with conn.cursor() as cur:
        # Columns
        cur.execute("""
            SELECT
                column_name,
                data_type,
                is_nullable,
                column_default,
                character_maximum_length,
                numeric_precision,
                numeric_scale
            FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s
            ORDER BY ordinal_position
        """, (table,))
        columns = cur.fetchall()

        # Primary key
        cur.execute("""
            SELECT kcu.column_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
            WHERE tc.table_schema = 'public'
                AND tc.table_name = %s
                AND tc.constraint_type = 'PRIMARY KEY'
            ORDER BY kcu.ordinal_position
        """, (table,))
        pk_columns = [row["column_name"] for row in cur.fetchall()]

        # Foreign keys
        cur.execute("""
            SELECT
                kcu.column_name,
                ccu.table_name AS foreign_table_name,
                ccu.column_name AS foreign_column_name,
                tc.constraint_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
            JOIN information_schema.constraint_column_usage ccu
                ON tc.constraint_name = ccu.constraint_name
            WHERE tc.table_schema = 'public'
                AND tc.table_name = %s
                AND tc.constraint_type = 'FOREIGN KEY'
        """, (table,))
        foreign_keys = cur.fetchall()

        # Unique constraints
        cur.execute("""
            SELECT
                kcu.column_name,
                tc.constraint_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
            WHERE tc.table_schema = 'public'
                AND tc.table_name = %s
                AND tc.constraint_type = 'UNIQUE'
            ORDER BY tc.constraint_name, kcu.ordinal_position
        """, (table,))
        unique_constraints = cur.fetchall()

    # Group unique constraints by name
    uniques = {}
    for uc in unique_constraints:
        uniques.setdefault(uc["constraint_name"], []).append(uc["column_name"])

    # Format column type with length/precision
    def format_col_type(col: Dict) -> str:
        dt = col["data_type"]
        if col["character_maximum_length"]:
            return f"{dt}({col['character_maximum_length']})"
        if col["numeric_precision"] and col["numeric_scale"]:
            return f"{dt}({col['numeric_precision']},{col['numeric_scale']})"
        if col["numeric_precision"]:
            return f"{dt}({col['numeric_precision']})"
        return dt

    col_comments = get_column_comments(conn, table)

    return {
        "columns": [
            {
                "name": c["column_name"],
                "type": format_col_type(c),
                "nullable": c["is_nullable"] == "YES",
                "default": c["column_default"],
                "comment": col_comments.get(c["column_name"]),
                "is_pk": c["column_name"] in pk_columns,
            }
            for c in columns
        ],
        "primary_key": pk_columns,
        "foreign_keys": [
            {
                "column": fk["column_name"],
                "references_table": fk["foreign_table_name"],
                "references_column": fk["foreign_column_name"],
                "constraint_name": fk["constraint_name"],
            }
            for fk in foreign_keys
        ],
        "unique_constraints": [
            {"name": name, "columns": cols}
            for name, cols in uniques.items()
        ],
    }


def format_table_details(
    conn: psycopg2.extensions.connection,
    table: str,
    schema_info: Dict[str, Any],
    table_comment: Optional[str],
    row_count: int,
) -> str:
    """Generate compact Markdown for a single table."""
    lines = []
    lines.append(f"# Table: {table}")
    lines.append("")

    if table_comment:
        lines.append(f"**Description:** {table_comment}")
    lines.append(f"**Row Count (estimate):** {row_count:,}")
    lines.append("")

    # Columns
    lines.append("## Columns")
    lines.append("")
    lines.append("| Column | Type | Nullable | Default | PK | Comment |")
    lines.append("|--------|------|----------|---------|----|---------|")
    for col in schema_info["columns"]:
        pk_marker = "✓" if col["is_pk"] else ""
        default = col["default"] or ""
        comment = col["comment"] or ""
        lines.append(f"| {col['name']} | {col['type']} | {col['nullable']} | {default} | {pk_marker} | {comment} |")
    lines.append("")

    # Primary Key
    if schema_info["primary_key"]:
        lines.append(f"**Primary Key:** {', '.join(schema_info['primary_key'])}")
        lines.append("")

    # Foreign Keys
    if schema_info["foreign_keys"]:
        lines.append("## Foreign Keys")
        lines.append("")
        lines.append("| Column | References | Constraint |")
        lines.append("|--------|------------|------------|")
        for fk in schema_info["foreign_keys"]:
            lines.append(f"| {fk['column']} | {fk['references_table']}.{fk['references_column']} | {fk['constraint_name']} |")
        lines.append("")

    # Unique Constraints
    if schema_info["unique_constraints"]:
        lines.append("## Unique Constraints")
        lines.append("")
        for uc in schema_info["unique_constraints"]:
            lines.append(f"- **{uc['name']}**: {', '.join(uc['columns'])}")
        lines.append("")

    # Timestamp
    lines.append(f"*last refreshed: {datetime.now().isoformat(timespec='seconds')}*")
    return "\n".join(lines)


def get_all_foreign_keys(conn: psycopg2.extensions.connection) -> List[Dict[str, str]]:
    """Get all foreign keys in the database for the Relationships section."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT
                tc.table_name,
                kcu.column_name,
                ccu.table_name AS foreign_table_name,
                ccu.column_name AS foreign_column_name,
                tc.constraint_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
            JOIN information_schema.constraint_column_usage ccu
                ON tc.constraint_name = ccu.constraint_name
            WHERE tc.table_schema = 'public'
                AND tc.constraint_type = 'FOREIGN KEY'
            ORDER BY tc.table_name, kcu.ordinal_position
        """)
        return cur.fetchall()


def format_schema_index(
    conn: psycopg2.extensions.connection,
    tables: List[str],
    table_comments: Dict[str, Optional[str]],
    row_counts: Dict[str, int],
    all_fks: List[Dict[str, str]],
) -> str:
    """Generate schema_index.md with table list and relationships."""
    lines = []
    lines.append("# Database Schema Index")
    lines.append("")
    lines.append("## Tables")
    lines.append("")
    lines.append("| Table | Description | Row Count |")
    lines.append("|-------|-------------|-----------|")
    for table in sorted(tables):
        comment = table_comments.get(table) or ""
        count = row_counts.get(table, 0)
        lines.append(f"| {table} | {comment} | {count:,} |")
    lines.append("")

    # Relationships section
    lines.append("## Relationships (JOIN Hints)")
    lines.append("")
    if all_fks:
        lines.append("| From Table | Column | To Table | Column | Constraint |")
        lines.append("|------------|--------|----------|--------|------------|")
        for fk in all_fks:
            lines.append(
                f"| {fk['table_name']} | {fk['column_name']} | "
                f"{fk['foreign_table_name']} | {fk['foreign_column_name']} | {fk['constraint_name']} |"
            )
    else:
        lines.append("*No foreign keys found.*")
    lines.append("")

    lines.append(f"*last refreshed: {datetime.now().isoformat(timespec='seconds')}*")
    return "\n".join(lines)


def format_endpoints_index(endpoint_lines: List[str]) -> str:
    """Generate endpoints_index.md."""
    content = "# API Endpoints Index\n\n"
    content += "| Method | Path | Summary |\n"
    content += "|--------|------|---------|\n"
    for line in endpoint_lines:
        # Parse "METHOD path - summary"
        parts = line.split(" - ", 1)
        if len(parts) == 2:
            method_path, summary = parts
            method, path = method_path.split(" ", 1)
            content += f"| {method} | {path} | {summary} |\n"
    content += f"\n*last refreshed: {datetime.now().isoformat(timespec='seconds')}*\n"
    return content


def wipe_generated_dir(gen_dir: Path) -> None:
    """Remove all contents of generated/ but keep the directory."""
    if gen_dir.exists():
        for item in gen_dir.iterdir():
            if item.is_dir():
                import shutil
                shutil.rmtree(item)
            else:
                item.unlink()
    (gen_dir / "endpoints").mkdir(parents=True, exist_ok=True)
    (gen_dir / "tables").mkdir(parents=True, exist_ok=True)


def read_previous_files(gen_dir: Path) -> Tuple[set, set, Dict[str, str]]:
    """Read previous generated files to detect changes."""
    prev_endpoints = set()
    prev_tables = set()
    prev_table_cols = {}

    endpoints_dir = gen_dir / "endpoints"
    if endpoints_dir.exists():
        for f in endpoints_dir.glob("*.md"):
            prev_endpoints.add(f.stem)

    tables_dir = gen_dir / "tables"
    if tables_dir.exists():
        for f in tables_dir.glob("*.md"):
            prev_tables.add(f.stem)
            # Parse columns from previous file
            content = f.read_text()
            cols = set()
            for line in content.splitlines():
                if line.startswith("| ") and not line.startswith("| Column") and not line.startswith("|---"):
                    parts = [p.strip() for p in line.split("|")]
                    if len(parts) >= 3:
                        col_name = parts[1]
                        if col_name and col_name != "Column":
                            cols.add(col_name)
            prev_table_cols[f.stem] = cols

    return prev_endpoints, prev_tables, prev_table_cols


def print_changes(
    app_name: str,
    prev_endpoints: set,
    new_endpoints: set,
    prev_tables: set,
    new_tables: set,
    prev_table_cols: Dict[str, set],
    new_table_cols: Dict[str, set],
) -> None:
    """Print a summary of what changed."""
    print(f"\n=== Refresh Summary for '{app_name}' ===")

    # Endpoints
    added_eps = new_endpoints - prev_endpoints
    removed_eps = prev_endpoints - new_endpoints
    if added_eps:
        print(f"  New endpoints: {', '.join(sorted(added_eps))}")
    if removed_eps:
        print(f"  Removed endpoints: {', '.join(sorted(removed_eps))}")
    if not added_eps and not removed_eps:
        print("  Endpoints: no changes")

    # Tables
    added_tables = new_tables - prev_tables
    removed_tables = prev_tables - new_tables
    if added_tables:
        print(f"  New tables: {', '.join(sorted(added_tables))}")
    if removed_tables:
        print(f"  Removed tables: {', '.join(sorted(removed_tables))}")

    # Column changes per table
    for table in sorted(new_tables & prev_tables):
        old_cols = prev_table_cols.get(table, set())
        new_cols = new_table_cols.get(table, set())
        added_cols = new_cols - old_cols
        removed_cols = old_cols - new_cols
        if added_cols:
            print(f"  Table '{table}' - new columns: {', '.join(sorted(added_cols))}")
        if removed_cols:
            print(f"  Table '{table}' - removed columns: {', '.join(sorted(removed_cols))}")

    if not added_tables and not removed_tables:
        all_cols_same = all(
            prev_table_cols.get(t, set()) == new_table_cols.get(t, set())
            for t in new_tables
        )
        if all_cols_same:
            print("  Tables: no changes")

    print("=" * 40)


def refresh_generated(app_name: str) -> None:
    """Main function to refresh all generated files for an app."""
    cfg = load_app_config(app_name)
    gen_dir = ROOT / "apps" / app_name / "generated"
    wipe_generated_dir(gen_dir)

    # Read previous state for change detection
    prev_endpoints, prev_tables, prev_table_cols = read_previous_files(gen_dir)

    # --- Fetch OpenAPI and generate endpoint files ---
    print(f"Fetching OpenAPI spec for '{app_name}'...")
    openapi = fetch_openapi(app_name)

    endpoint_lines = format_endpoint_summary(openapi)
    endpoints_index = format_endpoints_index(endpoint_lines)
    (gen_dir / "endpoints_index.md").write_text(endpoints_index)

    new_endpoints = set()
    paths = openapi.get("paths", {})
    for path, methods in paths.items():
        for method, details in methods.items():
            if method.lower() not in ("get", "post", "put", "patch", "delete", "head", "options"):
                continue
            # Create a safe filename
            safe_name = f"{method.upper()}_{path.strip('/').replace('/', '_').replace('{', '').replace('}', '')}"
            if not safe_name:
                safe_name = f"{method.upper()}_root"
            new_endpoints.add(safe_name)
            content = format_endpoint_details(openapi, method.upper(), path)
            (gen_dir / "endpoints" / f"{safe_name}.md").write_text(content)

    # --- Connect to DB and generate schema files ---
    print(f"Connecting to database for '{app_name}'...")
    conn = get_db_connection(app_name)

    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
                ORDER BY table_name
            """)
            tables = [row["table_name"] for row in cur.fetchall()]

        table_comments = {}
        row_counts = {}
        schema_infos = {}
        new_table_cols = {}

        for table in tables:
            table_comments[table] = get_table_comment(conn, table)
            row_counts[table] = get_table_row_count(conn, table)
            schema_infos[table] = get_table_schema_info(conn, table)
            new_table_cols[table] = {c["name"] for c in schema_infos[table]["columns"]}

            # Write individual table file
            content = format_table_details(
                conn, table, schema_infos[table], table_comments[table], row_counts[table]
            )
            (gen_dir / "tables" / f"{table}.md").write_text(content)

        # Write schema index
        all_fks = get_all_foreign_keys(conn)
        schema_index = format_schema_index(conn, tables, table_comments, row_counts, all_fks)
        (gen_dir / "schema_index.md").write_text(schema_index)

        new_tables = set(tables)

    finally:
        conn.close()

    # --- Print change summary ---
    print_changes(
        app_name,
        prev_endpoints,
        new_endpoints,
        prev_tables,
        new_tables,
        prev_table_cols,
        new_table_cols,
    )

    print(f"\nGenerated files written to: {gen_dir}")


def main():
    parser = argparse.ArgumentParser(description="Refresh generated Markdown files for an app")
    parser.add_argument("app", help="App name (e.g., 'payments')")
    args = parser.parse_args()

    try:
        refresh_generated(args.app)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()