"""
Database Tool - Run read-only SQL queries with safety guards.
"""

import time
import psycopg2
from psycopg2.extras import RealDictCursor
from typing import Any, Dict, List, Optional

from mcp_server.config import get_db_connection_params
from mcp_server.sql_guard import validate_and_clean, SQLGuardError
from mcp_server.evidence import log_step


# Columns to mask in results
MASK_COLUMNS = {
    'password', 'password_hash', 'token', 'access_token', 'refresh_token',
    'secret', 'api_key', 'authorization', 'auth_token'
}


def run_db_query(app: str, sql: str, limit: int = 20) -> Dict[str, Any]:
    """
    Run a read-only SQL query on the app's database.
    
    Args:
        app: App name (e.g., "payments")
        sql: SELECT query (validated by sql_guard)
        limit: Maximum rows to return (default 20, max 100)
    
    Returns:
        Dict with columns, rows, row_count, duration_ms
    """
    # Validate SQL
    try:
        safe_sql = validate_and_clean(sql)
    except SQLGuardError as e:
        error_result = {
            "columns": [],
            "rows": [],
            "row_count": 0,
            "duration_ms": 0,
            "error": f"SQL validation failed: {e}"
        }
        log_step("run_db_query", {"sql": sql, "limit": limit}, error_result, 0)
        return error_result
    
    # Enforce limit
    limit = min(max(1, limit), 100)
    
    # Get connection params
    params = get_db_connection_params(app)
    
    # Add LIMIT if not present
    sql_upper = safe_sql.upper().strip()
    if not sql_upper.endswith("LIMIT") and " LIMIT " not in sql_upper:
        safe_sql = f"{safe_sql} LIMIT {limit}"
    
    request_log = {"sql": safe_sql, "limit": limit}
    start_time = time.perf_counter()
    
    try:
        # Connect with read-only transaction
        conn = psycopg2.connect(
            host=params["host"],
            port=params["port"],
            database=params["database"],
            user=params["user"],
            password=params["password"],
            cursor_factory=RealDictCursor
        )
        conn.set_session(readonly=True, autocommit=True)
        
        with conn.cursor() as cur:
            # Set statement timeout (5 seconds)
            cur.execute("SET LOCAL statement_timeout = '5s'")
            cur.execute(safe_sql)
            rows = cur.fetchall()
        
        duration_ms = (time.perf_counter() - start_time) * 1000
        
        # Convert to list of dicts and mask sensitive columns
        columns = [desc[0] for desc in cur.description] if cur.description else []
        masked_rows = []
        for row in rows:
            masked_row = {}
            for col in columns:
                value = row[col]
                if col.lower() in MASK_COLUMNS:
                    if isinstance(value, str) and len(value) > 6:
                        masked_row[col] = value[:6] + "..."
                    else:
                        masked_row[col] = "***MASKED***"
                else:
                    masked_row[col] = value
            masked_rows.append(masked_row)
        
        result = {
            "columns": columns,
            "rows": masked_rows,
            "row_count": len(masked_rows),
            "duration_ms": round(duration_ms, 2)
        }
        
        # Log to evidence (with masked rows)
        response_log = {
            "columns": columns,
            "rows": masked_rows,
            "row_count": len(masked_rows),
            "duration_ms": round(duration_ms, 2)
        }
        log_step("run_db_query", request_log, response_log, duration_ms)
        
        return result
    
    except psycopg2.errors.InsufficientPrivilege as e:
        duration_ms = (time.perf_counter() - start_time) * 1000
        error_result = {
            "columns": [],
            "rows": [],
            "row_count": 0,
            "duration_ms": round(duration_ms, 2),
            "error": "Permission denied: read-only user cannot execute this query"
        }
        log_step("run_db_query", request_log, error_result, duration_ms)
        return error_result
    except psycopg2.errors.QueryCanceled as e:
        duration_ms = (time.perf_counter() - start_time) * 1000
        error_result = {
            "columns": [],
            "rows": [],
            "row_count": 0,
            "duration_ms": round(duration_ms, 2),
            "error": "Query timeout (5s limit exceeded)"
        }
        log_step("run_db_query", request_log, error_result, duration_ms)
        return error_result
    except Exception as e:
        duration_ms = (time.perf_counter() - start_time) * 1000
        error_result = {
            "columns": [],
            "rows": [],
            "row_count": 0,
            "duration_ms": round(duration_ms, 2),
            "error": f"Database error: {str(e)}"
        }
        log_step("run_db_query", request_log, error_result, duration_ms)
        return error_result
    finally:
        try:
            conn.close()
        except Exception:
            pass