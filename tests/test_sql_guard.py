"""
Tests for SQL Guard - validates SELECT-only queries.
Run with: python -m pytest tests/test_sql_guard.py -v
"""

import pytest
from mcp_server.sql_guard import validate_select_only, validate_and_clean, SQLGuardError


class TestValidateSelectOnly:
    """Tests for validate_select_only function."""

    # Valid SELECT statements
    @pytest.mark.parametrize("sql", [
        "SELECT * FROM users",
        "SELECT id, email FROM users WHERE status = 1",
        "SELECT * FROM users;",
        "SELECT u.id, u.email FROM users u JOIN login_audit l ON u.id = l.user_id",
        "SELECT * FROM users WHERE email = 'test@test.com'",
        "SELECT COUNT(*) FROM users",
        "SELECT * FROM users ORDER BY created_at DESC LIMIT 10",
        "WITH cte AS (SELECT * FROM users) SELECT * FROM cte",
        "SELECT * FROM users WHERE id IN (SELECT user_id FROM auth_tokens)",
        "SELECT * FROM users WHERE EXISTS (SELECT 1 FROM login_audit WHERE user_id = users.id)",
    ])
    def test_valid_select(self, sql):
        valid, error = validate_select_only(sql)
        assert valid is True, f"Expected valid, got error: {error}"
        assert error is None

    # Invalid: non-SELECT statements
    @pytest.mark.parametrize("sql", [
        "INSERT INTO users (email) VALUES ('test@test.com')",
        "UPDATE users SET status = 2 WHERE id = 1",
        "DELETE FROM users WHERE id = 1",
        "DROP TABLE users",
        "ALTER TABLE users ADD COLUMN foo INT",
        "CREATE TABLE test (id INT)",
        "TRUNCATE TABLE users",
        "GRANT SELECT ON users TO tester_ro",
        "REVOKE SELECT ON users FROM tester_ro",
        "COMMIT",
        "ROLLBACK",
        "COPY users FROM '/tmp/data.csv'",
        "VACUUM users",
    ])
    def test_rejects_write_operations(self, sql):
        valid, error = validate_select_only(sql)
        assert valid is False, f"Expected invalid for: {sql}"
        assert error is not None

    # Invalid: multiple statements
    @pytest.mark.parametrize("sql", [
        "SELECT * FROM users; SELECT * FROM login_audit",
        "SELECT * FROM users; DROP TABLE users",
        "SELECT 1; SELECT 2; SELECT 3",
    ])
    def test_rejects_multiple_statements(self, sql):
        valid, error = validate_select_only(sql)
        assert valid is False, f"Expected invalid for multi-statement: {sql}"
        assert "multiple statements" in error.lower() or "statement" in error.lower()

    # Invalid: semicolon in middle
    @pytest.mark.parametrize("sql", [
        "SELECT * FROM users; -- comment",
        "SELECT * FROM users ; SELECT * FROM login_audit",
    ])
    def test_rejects_semicolon_inside(self, sql):
        valid, error = validate_select_only(sql)
        assert valid is False, f"Expected invalid for semicolon: {sql}"

    # Invalid: comment tricks
    @pytest.mark.parametrize("sql", [
        "SELECT * FROM users /* comment */ ; DROP TABLE users",
        "SELECT * FROM users -- comment\n; DROP TABLE users",
        "/* comment */ SELECT * FROM users; DROP TABLE users",
    ])
    def test_rejects_comment_tricks(self, sql):
        valid, error = validate_select_only(sql)
        assert valid is False, f"Expected invalid for comment trick: {sql}"

    # Invalid: CTE with write
    @pytest.mark.parametrize("sql", [
        "WITH cte AS (INSERT INTO users VALUES (1)) SELECT * FROM cte",
        "WITH cte AS (UPDATE users SET x=1) SELECT * FROM cte",
        "WITH cte AS (DELETE FROM users) SELECT * FROM cte",
    ])
    def test_rejects_write_cte(self, sql):
        valid, error = validate_select_only(sql)
        assert valid is False, f"Expected invalid for write CTE: {sql}"

    # Invalid: empty
    def test_rejects_empty(self):
        valid, error = validate_select_only("")
        assert valid is False
        valid, error = validate_select_only("   ")
        assert valid is False
        valid, error = validate_select_only(None)
        assert valid is False


class TestValidateAndClean:
    """Tests for validate_and_clean function."""

    def test_cleans_trailing_semicolon(self):
        result = validate_and_clean("SELECT * FROM users;")
        assert result == "SELECT * FROM users"

    def test_cleans_whitespace(self):
        result = validate_and_clean("  SELECT * FROM users  ")
        assert result == "SELECT * FROM users"

    def test_raises_on_invalid(self):
        with pytest.raises(SQLGuardError):
            validate_and_clean("INSERT INTO users VALUES (1)")

    def test_returns_cleaned_sql(self):
        result = validate_and_clean("SELECT id, email FROM users WHERE status = 1;")
        assert result == "SELECT id, email FROM users WHERE status = 1"


class TestComplexQueries:
    """Test more complex but valid queries."""

    def test_join_query(self):
        sql = """
        SELECT u.id, u.email, l.login_time, l.success
        FROM users u
        JOIN login_audit l ON u.id = l.user_id
        WHERE u.status = 1
        ORDER BY l.login_time DESC
        """
        valid, error = validate_select_only(sql)
        assert valid is True, f"Error: {error}"

    def test_subquery(self):
        sql = "SELECT * FROM users WHERE id IN (SELECT user_id FROM auth_tokens WHERE created_at > NOW() - INTERVAL '1 day')"
        valid, error = validate_select_only(sql)
        assert valid is True, f"Error: {error}"

    def test_case_expression(self):
        sql = "SELECT id, CASE WHEN status = 1 THEN 'active' ELSE 'inactive' END FROM users"
        valid, error = validate_select_only(sql)
        assert valid is True, f"Error: {error}"

    def test_aggregate(self):
        sql = "SELECT status, COUNT(*) FROM users GROUP BY status HAVING COUNT(*) > 5"
        valid, error = validate_select_only(sql)
        assert valid is True, f"Error: {error}"

    def test_union(self):
        sql = "SELECT email FROM users WHERE status = 1 UNION SELECT email FROM users WHERE status = 2"
        valid, error = validate_select_only(sql)
        assert valid is True, f"Error: {error}"

    def test_distinct(self):
        sql = "SELECT DISTINCT status FROM users"
        valid, error = validate_select_only(sql)
        assert valid is True, f"Error: {error}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])