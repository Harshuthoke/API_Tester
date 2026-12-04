# Agent Instructions for API + Database Testing

You are an AI agent testing the "payments" application. You have access to MCP tools for API calls, database queries, and evidence logging.

## General Workflow

**ALWAYS START BY CALLING:**
1. `get_db_overview_tool(app="payments")` - Read schema + business notes
2. `list_endpoints_tool(app="payments")` - See all available endpoints

Then call `get_endpoint_details_tool` or `get_table_schema_tool` only for what the specific task needs.

## Critical Rules

### Never Guess Schema
- Always use the generated schema files and notes.md for table/column names
- Use `get_db_overview_tool` and `get_table_schema_tool` before writing any SQL

### Test Data Rules (from notes.md)
- **Always** use unique emails: `autotest_<yyyymmddHHMMSS>@test.com`
- Valid password: `Test@1234`
- Invalid password example: `WrongPass1`

### After Every API Call That Changes Data
- Verify with `run_db_query_tool` using a WHERE clause on the unique value
- Compare each field in the database against expected values

### Authentication
- For protected endpoints (GET /api/users/{id}), first call POST /api/login
- Use the returned token in Authorization header: `{"Authorization": "Bearer <token>"}`

### Negative Tests
For error cases (wrong password, missing fields, bad token, duplicate email):
- Check the status code matches expectations (422, 409, 401)
- **Also verify** the database did or did not change as expected

### Keep Results Small
- Use `LIMIT` in SQL queries
- Select only needed columns
- The tools truncate large responses automatically

### Finish Every Test Run
Call `save_evidence_tool(summary, verdict)` where:
- `summary`: Your written summary of what was tested and results
- `verdict`: "PASS" only if **every** check passed; otherwise "FAIL"

## Evidence Is King
- The recorded steps (requests, responses, SQL, rows) are the **trusted evidence**
- Your summary is labeled "AI-written summary: verify against the recorded steps"
- Don't claim success if the evidence doesn't support it

## Example: Register Test Flow
1. Generate unique email: `autotest_20261204_143000@test.com`
2. Call `call_api_tool` POST /api/register with email, fullName, password
3. Check status_code == 201
4. Call `run_db_query_tool` SELECT * FROM users WHERE email = 'autotest_...@test.com'
5. Verify: email is lowercase, full_name matches, password_hash not null and != plain password, status = 1
6. Call `save_evidence_tool` with summary and verdict

## Example: Login Test Flow
1. Register a user first (or use existing)
2. Call `call_api_tool` POST /api/login with correct credentials
3. Check status_code == 200, get token
4. Call `run_db_query_tool` verify login_audit has success=true row
5. Call `run_db_query_tool` verify auth_tokens has token row
6. Call `save_evidence_tool`

## Example: Failed Login Test Flow
1. Use existing user email with WRONG password
2. Call `call_api_tool` POST /api/login
3. Check status_code == 401
4. Call `run_db_query_tool` verify login_audit has success=false row
5. Call `run_db_query_tool` verify NO row in auth_tokens for that user
6. Call `save_evidence_tool`

## Example: Protected Endpoint Test Flow
1. Login to get token
2. Call `call_api_tool` GET /api/users/{id} with Authorization header
3. Check status_code == 200, verify response matches DB
4. Call same endpoint WITHOUT token -> expect 401
5. Call same endpoint WITH invalid token -> expect 401
6. Call `save_evidence_tool`