# API Tester - AI-Driven API + Database Testing System

An AI-powered testing system that lets you write test prompts in plain English. An AI agent (via opencode) uses MCP tools to read API specs and DB schemas, call REST APIs, query PostgreSQL (read-only), and record evidence.

## Architecture

```
User Prompt → opencode (AI Agent) → MCP Server → API / Database
                                    ↓
                              Evidence Logger
                                    ↓
                              Web UI (Port 9000)
```

## Prerequisites

- Python 3.11+
- PostgreSQL with `payments_demo` database
- The demo API running on `http://127.0.0.1:8000` (from `demo_api_running/`)

## Quick Start

### 1. Set up the Demo API (Application Under Test)

```bash
cd demo_api_running
python -m venv venv
venv\Scripts\activate  # Windows
# source venv/bin/activate  # Linux/macOS
pip install -r requirements.txt

# Create PostgreSQL database and run schema.sql
# Then start the API:
uvicorn main:app --reload --port 8000
```

### 2. Set up the API Tester

```bash
cd API_Tester  # Project root
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt

# Copy .env.example to .env and fill in values:
cp .env.example .env
# Edit .env with your database credentials and admin token
```

### 3. Create the Read-Only Database User

```sql
-- Run in pgAdmin or psql connected to payments_demo:
CREATE USER tester_ro WITH PASSWORD 'your_secure_password';
GRANT CONNECT ON DATABASE payments_demo TO tester_ro;
GRANT USAGE ON SCHEMA public TO tester_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO tester_ro;
```

### 4. Generate Schema/Endpoint Docs (Phase 1)

```bash
python -m generator.refresh payments
```

This creates Markdown files in `apps/payments/generated/` from the OpenAPI spec and database.

### 5. Start the Backend + UI (Phase 4)

```bash
uvicorn backend.main:app --reload --port 9000
```

Open http://127.0.0.1:9000 in your browser.

### 6. Register MCP Server with opencode (Phase 3)

```bash
# Install opencode if not already installed
# Then the MCP server is registered via opencode.json
opencode  # Starts opencode with the MCP server available
```

## Project Structure

```
API_Tester/
├── demo_api_running/          # The app under test (DO NOT MODIFY)
├── generator/
│   └── refresh.py             # Generates .md files from OpenAPI + DB
├── mcp_server/                # MCP server with tools for AI agent
├── apps/
│   └── payments/
│       ├── app.yaml           # App config (base_url, DB env var names)
│       ├── notes.md           # Hand-written business rules
│       └── generated/         # Auto-generated (never edit by hand)
├── backend/                   # FastAPI backend (port 9000)
├── ui/                        # Web UI (served by backend)
├── tests/                     # Unit tests
├── evidence/                  # Test run evidence (JSON)
├── .env.example               # Template for .env
├── .gitignore
├── opencode.json              # MCP server registration
├── AGENTS.md                  # Instructions for AI agent
└── requirements.txt
```

## Phase 1 Commands

```bash
# Refresh generated docs for payments app
python -m generator.refresh payments

# Run generator tests
python -m pytest tests/test_generator.py -v
```

## Environment Variables (.env)

| Variable | Description |
|----------|-------------|
| `TESTER_DB_HOST` | PostgreSQL host (default: localhost) |
| `TESTER_DB_PORT` | PostgreSQL port (default: 5432) |
| `TESTER_DB_NAME` | Database name (default: payments_demo) |
| `TESTER_DB_USER` | Read-only user (e.g., tester_ro) |
| `TESTER_DB_PASSWORD` | Password for read-only user |
| `ADMIN_TOKEN` | Secret token for /admin/refresh endpoint |

## Example Test Prompts (for opencode)

1. "Test the register API and verify the user is saved in the database"
2. "Test login with a valid user and verify login_audit and auth_tokens"
3. "Test login with a wrong password and verify the failed attempt is recorded and no token is created"
4. "Test GET user with and without a token"

## License

MIT