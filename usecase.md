# API Tester - User Guide

## Overview

API Tester is an AI-driven API + database testing system that lets you write test prompts in plain English. An AI agent (via opencode) uses MCP tools to read API specs and DB schemas, call REST APIs, query PostgreSQL (read-only), and record evidence.

### Key Features

- **Plain English Testing**: Write tests as natural language prompts
- **Automatic Evidence Logging**: Every API call and DB query recorded with request/response
- **Database Verification**: Automatic DB state checks after API calls
- **Multi-Layer Reporting**: Executive dashboard, detailed reports, Allure reports
- **Role-Based Access**: Admin, QA Lead, Viewer roles
- **Compliance Ready**: Hash verification, audit logs, immutable evidence
- **Dark/Light Mode**: Full UI theming support

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        API TESTER SYSTEM                        │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  ┌──────────────┐     ┌──────────────┐     ┌────────────────┐  │
│  │   Demo API   │     │   Backend    │     │     MCP        │  │
│  │  (Port 8000) │     │  (Port 9000) │     │   Server       │  │
│  │              │◄───▶│  + UI        │◄───▶│  (Tools)       │  │
│  └──────────────┘     └──────┬───────┘     └───────┬────────┘  │
│                              │                      │           │
│                    ┌─────────▼─────────┐     ┌─────▼──────┐    │
│                    │   PostgreSQL      │     │  Evidence  │    │
│                    │  (payments_demo)  │     │  (JSON)    │    │
│                    └───────────────────┘     └────────────┘    │
└─────────────────────────────────────────────────────────────────┘
```

---

## Prerequisites

- **Python 3.11+**
- **PostgreSQL** with `payments_demo` database
- **Node.js** (for Allure CLI: `npm install -g allure-commandline`)
- **opencode** CLI installed

---

## Quick Start

### 1. Start the Demo API (Application Under Test)

```bash
cd demo_api_running
python -m venv venv
venv\Scripts\activate  # Windows
# source venv/bin/activate  # Linux/macOS
pip install -r requirements.txt

# Ensure PostgreSQL is running with payments_demo database
# Run schema.sql if needed

uvicorn main:app --reload --port 8000
```

Verify: `http://127.0.0.1:8000/health` → `{"status":"ok","database":"connected"}`

### 2. Set Up API Tester

```bash
cd API_Tester
python -m venv venv
venv\Scripts\activate  # Windows
pip install -r requirements.txt

# Copy and configure environment
copy .env.example .env
# Edit .env with your database credentials and admin token
```

**Required `.env` values:**
```env
TESTER_DB_HOST=localhost
TESTER_DB_PORT=5432
TESTER_DB_NAME=payments_demo
TESTER_DB_USER=tester_ro          # Read-only PostgreSQL user
TESTER_DB_PASSWORD=your_password
ADMIN_TOKEN=your_secure_token     # For admin endpoints
JWT_SECRET=your_jwt_secret        # For authentication
```

### 3. Create Read-Only Database User

```sql
-- Run in pgAdmin or psql connected to payments_demo:
CREATE USER tester_ro WITH PASSWORD 'your_secure_password';
GRANT CONNECT ON DATABASE payments_demo TO tester_ro;
GRANT USAGE ON SCHEMA public TO tester_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO tester_ro;
```

### 4. Generate Documentation (Schema + Endpoints)

```bash
python -m generator.refresh payments
```

This creates Markdown files in `apps/payments/generated/` from OpenAPI spec and database.

### 5. Register MCP Server with opencode

```bash
opencode mcp add api-tester --command python --arg -m --arg mcp_server.server --cwd D:/Python_Projects/API_Tester
```

Verify: `opencode mcp list` → shows `api-tester` connected

### 6. Start Backend + UI

```bash
.\venv\Scripts\python -m uvicorn backend.main:app --host 127.0.0.1 --port 9000
```

Open **http://127.0.0.1:9000/login.html** in browser.

---

## User Roles & Permissions

| Role | Username | Password | Permissions |
|------|----------|----------|-------------|
| **Admin** | `admin` | `admin123` | All routes, `/admin/*`, schema refresh, compliance |
| **QA Lead** | `qa` | `qa123` | Dashboard, Reports, Run tests |
| **Viewer** | `viewer` | `view123` | Dashboard, Reports (read-only) |

> **Note**: Configure custom users via `DEFAULT_USERS_JSON` env var

---

## Using the System

### 1. Login

Navigate to `http://127.0.0.1:9000/login.html` and sign in with your credentials.

### 2. Run a Test (Test Runner Page)

After login, you'll see the **Run Test** page (`/index.html`):

1. **Enter a prompt** or click an example button:
   - `Test the register API and verify the user is saved in the database`
   - `Test login with a valid user and verify login_audit and auth_tokens`
   - `Test login with a wrong password and verify the failed attempt is recorded and no token is created`
   - `Test GET user with and without a token`

2. **Click "Run Test"** - returns a `run_id` immediately

3. **Watch live evidence** - UI polls every 2 seconds showing:
   - API calls (method, URL, request/response)
   - DB queries (SQL, results)
   - Duration per step

4. **View verdict** - PASS/FAIL with AI summary

### 3. View Dashboard (`/dashboard.html`)

Executive overview with:
- **KPIs**: Total runs, pass rate, avg duration, critical failures
- **Charts**: Pass rate trend (30 days), failure categories
- **Recent runs table** - click to view report
- **Dark mode toggle** - persists preference

### 4. View Reports (`/report.html`)

Two modes:
- **With `run_id`**: Detailed evidence for that run
  - Step-by-step cards with request/response/SQL
  - Filters (status, tool, search)
  - AI summary with "verify" label
  - Export: HTML, PDF, JUnit, Allure
  - **Verify Integrity** button (admin)
  
- **Without `run_id`**: List of all runs
  - Table with verdict, duration, started time
  - Click "View" to see details

### 5. Allure Report (`/allure/`)

Standard Allure HTML report with:
- Test suites & cases
- Steps with attachments
- Timeline & duration charts
- Categories & behaviors

Generate via: `POST /admin/allure/generate` (admin only)

---

## Admin Functions

### Refresh Schema (`POST /admin/refresh/{app}`)

Regenerates OpenAPI/DB documentation:
```bash
curl -X POST http://127.0.0.1:9000/admin/refresh/payments \
  -H "X-Admin-Token: your_admin_token"
```

### Generate Allure Report (`POST /admin/allure/generate`)

```bash
curl -X POST http://127.0.0.1:9000/admin/allure/generate \
  -H "Authorization: Bearer <admin_token>"
```

Then view at `/allure/`

### Compliance Verification

**Verify evidence integrity:**
```bash
curl http://127.0.0.1:9000/admin/compliance/verify/{run_id} \
  -H "Authorization: Bearer <admin_token>"
```

Returns:
```json
{
  "valid": true,
  "run_id": "run_...",
  "current_hash": "sha256...",
  "stored_hash": "sha256...",
  "stored_timestamp": "2026-12-04T...",
  "stored_size": 1643,
  "current_size": 1643
}
```

**View audit log:**
```bash
curl http://127.0.0.1:9000/admin/compliance/audit-log \
  -H "Authorization: Bearer <admin_token>"
```

Returns JSONL entries:
```json
{"event": "run_created", "run_id": "...", "user": "system", "timestamp": "..."}
{"event": "run_completed", "run_id": "...", "verdict": "PASS", "timestamp": "..."}
{"event": "integrity_verified", "run_id": "...", "user": "admin", "details": {"valid": true}}
```

---

## Writing Test Prompts

### Best Practices

1. **Be specific**: "Test login with valid credentials and verify login_audit has success=true and auth_tokens has a token row"

2. **Include verification**: "and verify the user is saved in the database with email in lowercase and status=1"

3. **Test negatives**: "Test login with wrong password and verify failed attempt is recorded and no token is created"

### Example Prompts

| Category | Prompt |
|----------|--------|
| **Happy Path** | `Test the register API and verify the user is saved in the database` |
| **Happy Path** | `Test login with a valid user and verify login_audit and auth_tokens` |
| **Negative** | `Test login with a wrong password and verify the failed attempt is recorded and no token is created` |
| **Auth** | `Test GET user with and without a token` |
| **Validation** | `Test register with invalid email format and verify 422` |
| **Conflict** | `Test register with duplicate email and verify 409` |

### Prompt Structure

```
[Action] + [Endpoint] + [Verification Requirements]
```

The AI agent follows AGENTS.md instructions:
1. Calls `get_db_overview_tool` and `list_endpoints_tool`
2. Uses unique test data (`autotest_<timestamp>@test.com`, password `Test@1234`)
3. Verifies DB state after each API call
4. Checks both status codes AND database changes
5. Records evidence automatically

---

## Evidence Format

Each test run creates `evidence/{run_id}.json`:

```json
{
  "run_id": "run_20261204_143000_abc123",
  "prompt": "Test the register API...",
  "started_at": "2026-12-04T14:30:00",
  "finished_at": "2026-12-04T14:30:25",
  "status": "done",
  "steps": [
    {
      "step": 1,
      "timestamp": "2026-12-04T14:30:05",
      "tool": "call_api",
      "request": {
        "method": "POST",
        "url": "http://127.0.0.1:8000/api/register",
        "headers": {"Content-Type": "application/json"},
        "body": {"email": "autotest_20261204_143000@test.com", "fullName": "Test User", "password": "***MASKED***"}
      },
      "response": {
        "status_code": 201,
        "response_body": {"userId": 42, "message": "User registered successfully"},
        "duration_ms": 679
      },
      "duration_ms": 679
    },
    {
      "step": 2,
      "timestamp": "2026-12-04T14:30:08",
      "tool": "run_db_query",
      "request": {"sql": "SELECT id, email, full_name, password_hash, status FROM users WHERE email = 'autotest_20261204_143000@test.com' LIMIT 20", "limit": 20},
      "response": {
        "columns": ["id", "email", "full_name", "password_hash", "status"],
        "rows": [{"id": 42, "email": "autotest_20261204_143000@test.com", "full_name": "Test User", "password_hash": "***MASKED***", "status": 1}],
        "row_count": 1,
        "duration_ms": 62
      },
      "duration_ms": 62
    }
  ],
  "ai_summary": "Tested POST /api/register... All checks passed.",
  "verdict": "PASS"
}
```

**Secrets are masked**: Authorization headers, tokens, passwords in evidence.

---

## Project Structure

```
API_Tester/
├── demo_api_running/          # App under test (DO NOT MODIFY)
├── generator/
│   └── refresh.py             # Generates schema/endpoint docs
├── mcp_server/                # MCP server with tools
│   ├── server.py              # Main MCP server
│   ├── tools_api.py           # call_api tool
│   ├── tools_db.py            # run_db_query tool
│   ├── tools_discovery.py     # Discovery tools
│   ├── sql_guard.py           # SQL safety validator
│   └── evidence.py            # Evidence logging + compliance
├── apps/
│   └── payments/
│       ├── app.yaml           # App config
│       ├── notes.md           # Business rules (hand-written)
│       └── generated/         # Auto-generated docs
├── backend/
│   └── main.py                # FastAPI backend (port 9000)
├── ui/
│   ├── index.html             # Test runner
│   ├── login.html             # Login page
│   ├── dashboard.html         # Executive dashboard
│   ├── report.html            # Evidence report
│   └── allure-report/         # Allure HTML output
├── evidence/                  # Evidence JSON files
├── allure-results/            # Allure intermediate format
├── allure-report/             # Allure HTML report
├── .env                       # Secrets (not committed)
├── opencode.json              # MCP server config
├── AGENTS.md                  # AI agent instructions
└── requirements.txt
```

---

## Configuration

### `.env` Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `TESTER_DB_HOST` | PostgreSQL host | Yes |
| `TESTER_DB_PORT` | PostgreSQL port | Yes (default 5432) |
| `TESTER_DB_NAME` | Database name | Yes |
| `TESTER_DB_USER` | Read-only DB user | Yes |
| `TESTER_DB_PASSWORD` | DB password | Yes |
| `ADMIN_TOKEN` | Admin endpoint token | Yes |
| `JWT_SECRET` | JWT signing secret | Yes |
| `JWT_EXPIRY_HOURS` | Token expiry | No (default 24) |
| `DEFAULT_USERS_JSON` | Custom users JSON | No |

### `apps/payments/app.yaml`

```yaml
base_url: "http://127.0.0.1:8000"
openapi_url: "http://127.0.0.1:8000/openapi.json"
db:
  host_env: "TESTER_DB_HOST"
  port_env: "TESTER_DB_PORT"
  database_env: "TESTER_DB_NAME"
  user_env: "TESTER_DB_USER"
  password_env: "TESTER_DB_PASSWORD"
db_defaults:
  host: "localhost"
  port: 5432
  database: "payments_demo"
```

---

## Troubleshooting

### Common Issues

| Issue | Solution |
|-------|----------|
| `opencode mcp list` shows failed | Check `opencode.json` path, ensure venv Python used |
| `allure` command not found | `npm install -g allure-commandline` |
| DB connection failed | Verify `tester_ro` user exists with SELECT grants |
| Port 9000 in use | `taskkill /PID <pid> /F` or change port |
| JWT secret too short | Use 32+ character secret: `openssl rand -hex 32` |
| Evidence not loading | Check `evidence/` directory permissions |

### Logs

- Backend logs: stdout where uvicorn runs
- MCP server logs: stdout where opencode runs
- Evidence files: `evidence/*.json`
- Audit log: `evidence/audit.log.jsonl`

---

## Extending the System

### Add New App

1. Create `apps/<app_name>/app.yaml`
2. Create `apps/<app_name>/notes.md` (business rules)
3. Run `python -m generator.refresh <app_name>`
4. Add to opencode if needed

### Custom Test Prompts

Edit example buttons in `ui/index.html`:
```html
<button class="example-btn" data-prompt="Your custom prompt">Label</button>
```

### Add MCP Tools

1. Create tool in `mcp_server/tools_*.py`
2. Register in `mcp_server/server.py` with `@mcp.tool()`
3. Restart opencode

---

## Security Notes

- **Read-only DB access**: `tester_ro` user only has SELECT
- **Secrets in `.env`**: Never commit `.env` file
- **JWT tokens**: 24hr expiry, HS256, role-based claims
- **Evidence masking**: Tokens, passwords masked in stored evidence
- **Admin token**: Separate from JWT, for sensitive endpoints
- **Hash verification**: SHA-256 of evidence for tamper detection

---

## License

MIT License - See LICENSE file for details.