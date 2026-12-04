"""
SQL Guard - Validates that SQL is a single safe SELECT statement.
Rejects INSERT, UPDATE, DELETE, DROP, ALTER, multi-statements, comment tricks, etc.
"""

import re
import sqlparse
from sqlparse import tokens as T
from typing import Tuple, Optional


class SQLGuardError(Exception):
    """Raised when SQL validation fails."""
    pass


def validate_select_only(sql: str) -> Tuple[bool, Optional[str]]:
    """
    Validate that SQL is a single safe SELECT statement.
    
    Returns:
        (is_valid, error_message)
    """
    if not sql or not sql.strip():
        return False, "Empty SQL"
    
    sql = sql.strip()
    
    # Remove trailing semicolon for parsing
    if sql.endswith(';'):
        sql = sql[:-1].strip()
    
    # Parse with sqlparse
    try:
        parsed = sqlparse.parse(sql)
    except Exception as e:
        return False, f"Failed to parse SQL: {e}"
    
    # Must have exactly one statement
    if len(parsed) != 1:
        return False, f"Multiple statements detected ({len(parsed)}). Only one statement allowed."
    
    stmt = parsed[0]
    
    # Check if it's a SELECT statement (or WITH for CTEs)
    first_token = _get_first_meaningful_token(stmt)
    if not first_token:
        return False, "Empty statement"
    
    first_word = first_token.value.upper()
    # Check token type - CTEs have Keyword.CTE, regular SELECT has DML
    is_select = first_token.ttype is T.DML and first_word == 'SELECT'
    is_cte = (first_token.ttype is T.Keyword or 
              (hasattr(T, 'Keyword') and hasattr(T.Keyword, 'CTE') and first_token.ttype is T.Keyword.CTE)) and first_word == 'WITH'
    
    if not (is_select or is_cte):
        return False, "Only SELECT statements (or WITH for CTEs) are allowed"
    
    # Check for forbidden keywords in the statement
    forbidden_keywords = [
        'INSERT', 'UPDATE', 'DELETE', 'DROP', 'ALTER', 'CREATE', 'TRUNCATE',
        'GRANT', 'REVOKE', 'COMMIT', 'ROLLBACK', 'SAVEPOINT', 'SET',
        'COPY', 'EXPLAIN', 'ANALYZE', 'VACUUM', 'REINDEX', 'CLUSTER',
        'LOCK', 'UNLOCK', 'PREPARE', 'EXECUTE', 'DEALLOCATE',
        'DECLARE', 'FETCH', 'MOVE', 'CLOSE', 'LISTEN', 'NOTIFY',
        'LOAD', 'CHECKPOINT', 'RESET', 'SHOW'
    ]
    
    for token in stmt.flatten():
        if token.ttype is T.Keyword:
            upper_val = token.value.upper()
            if upper_val in forbidden_keywords:
                return False, f"Forbidden keyword: {upper_val}"
    
    # Check for comments that might hide statements (e.g., "-- ; DROP TABLE")
    # sqlparse handles comments, but let's also check raw SQL for suspicious patterns
    if _has_suspicious_comments(sql):
        return False, "Suspicious comment pattern detected"
    
    # Check for semicolons inside (which would indicate multiple statements)
    if ';' in sql:
        return False, "Semicolon not allowed inside statement"
    
    # Check for CTEs that might do writes (WITH ... INSERT/UPDATE/DELETE)
    if _has_write_cte(stmt):
        return False, "CTE with write operation detected"
    
    return True, None


def _get_first_meaningful_token(stmt) -> Optional[sqlparse.sql.Token]:
    """Get the first non-whitespace, non-comment token."""
    for token in stmt.flatten():
        if token.ttype not in (T.Whitespace, T.Comment.Single, T.Comment.Multiline):
            return token
    return None


def _has_suspicious_comments(sql: str) -> bool:
    """Check for comments that might hide malicious SQL."""
    # Look for patterns like: /* ... */ ; DROP TABLE
    # or -- comment \n DROP TABLE
    
    # Remove string literals to avoid false positives
    sql_no_strings = re.sub(r"'([^']|'')*'", "''", sql)
    sql_no_strings = re.sub(r'"([^"]|"")*"', '""', sql_no_strings)
    
    # Check for comment followed by semicolon and more SQL
    patterns = [
        r'/\*.*?\*/\s*;\s*\w',   # /* comment */ ; SELECT
        r'--.*?\n\s*;\s*\w',     # -- comment \n ; SELECT
        r'/\*.*?;\s*\w',         # /* comment ; SELECT (unterminated)
    ]
    
    for pattern in patterns:
        if re.search(pattern, sql_no_strings, re.IGNORECASE | re.DOTALL):
            return True
    
    return False


def _has_write_cte(stmt) -> bool:
    """Check if a CTE contains write operations."""
    sql_upper = stmt.value.upper()
    
    # Find WITH clause
    with_match = re.search(r'\bWITH\b', sql_upper)
    if not with_match:
        return False
    
    # Get the part after WITH
    after_with = sql_upper[with_match.end():]
    
    # Check if any CTE does INSERT/UPDATE/DELETE
    # This is a simplified check - in practice, we'd parse the CTE structure
    write_keywords = ['INSERT', 'UPDATE', 'DELETE']
    for kw in write_keywords:
        # Look for keyword that's not inside quotes
        if re.search(rf'\b{kw}\b', after_with):
            # More precise: check it's part of CTE definition (before main SELECT)
            # For simplicity, flag any occurrence in WITH clause
            return True
    
    return False


def validate_and_clean(sql: str) -> str:
    """
    Validate SQL and return cleaned version (single statement, no trailing semicolon).
    Raises SQLGuardError if invalid.
    """
    is_valid, error = validate_select_only(sql)
    if not is_valid:
        raise SQLGuardError(error)
    
    # Clean: remove trailing semicolon, normalize whitespace
    cleaned = sql.strip()
    if cleaned.endswith(';'):
        cleaned = cleaned[:-1].strip()
    
    return cleaned


# For testing
if __name__ == "__main__":
    test_cases = [
        ("SELECT * FROM users", True),
        ("SELECT id, email FROM users WHERE status = 1", True),
        ("SELECT * FROM users;", True),  # trailing semicolon OK
        ("SELECT * FROM users; SELECT * FROM login_audit", False),  # multi-statement
        ("INSERT INTO users (email) VALUES ('test@test.com')", False),
        ("UPDATE users SET status = 2 WHERE id = 1", False),
        ("DELETE FROM users WHERE id = 1", False),
        ("DROP TABLE users", False),
        ("ALTER TABLE users ADD COLUMN foo INT", False),
        ("SELECT * FROM users; -- comment", False),  # semicolon inside
        ("SELECT * FROM users /* comment */", True),
        ("WITH cte AS (SELECT * FROM users) SELECT * FROM cte", True),
        ("WITH cte AS (INSERT INTO users VALUES (1)) SELECT * FROM cte", False),
    ]
    
    print("Testing SQL Guard:")
    for sql, expected in test_cases:
        valid, err = validate_select_only(sql)
        status = "✓" if valid == expected else "✗"
        print(f"  {status} {sql[:60]}... -> valid={valid} (expected={expected})")
        if not valid:
            print(f"      Error: {err}")