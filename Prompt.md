I want to build a reusable AI-driven API + database testing tool in the CURRENT
folder (treat it as the project root). Build it in PHASES. After each phase, STOP,
tell me exactly how to run and verify it, and wait for me to say "next". Use
Python 3.11+. Keep the code simple, well commented and beginner friendly. If
anything about opencode config or the MCP Python SDK may have changed, check the
current docs and tell me what you found.

WHAT THE TOOL DOES
A user types plain English, for example: "Test the login API and check the login
attempt is recorded in the database". An AI agent (opencode) uses MCP tools that I
build to read the API spec and DB schema, call the REST API, query the database
(read-only), and record evidence. A web UI lets the user type the prompt, watch the
steps live, and see a final evidence report with PASS/FAIL.

THE TOOL MUST BE UNIVERSAL
Nothing application-specific may be hard-coded. Everything about an application
lives in apps/<app_name>/app.yaml and apps/<app_name>/notes.md. Adding another
application later must need ONLY: copy apps/_template, edit those two files, run
the refresh command. No code changes.

FIRST APPLICATION DETAILS (if a value is TODO or missing, ASK ME before coding;
never invent values)
  APP_NAME: TODO                 (short lowercase name)
  ENVIRONMENT: TODO              (dev | qa | staging; NEVER production)
  API_BASE_URL: TODO
  OPENAPI_SOURCE: TODO           (URL of the Swagger/OpenAPI JSON, or a local file path)
  API_AUTH: TODO                 (none | static bearer token in env var | login
                                  endpoint that returns a token | basic | API key header)
  DATABASE: PostgreSQL
  DB_HOST / DB_PORT / DB_NAME: TODO
  DB_SCHEMAS: TODO               (default: public)
  DB_READONLY_USER_ENV / DB_PASSWORD_ENV: names of environment variables (not values)
  NETWORK_NOTES: TODO            (corporate proxy, custom CA certificate bundle path, if any)

TARGET FOLDER STRUCTURE
<project root>/
├── generator/
│   └── refresh.py              # builds generated .md files (endpoints + DB schema)
├── mcp_server/
│   ├── server.py               # MCP server (official python `mcp` SDK, FastMCP)
│   ├── config.py               # loads apps/<app>/app.yaml and .env
│   ├── tools_discovery.py      # list_apps, list_endpoints, get_endpoint_details,
│   │                           #   get_db_overview, get_table_schema
│   ├── tools_api.py            # call_api
│   ├── tools_db.py             # run_db_query (behind a small DB adapter interface
│   │                           #   so other databases can be added later)
│   ├── sql_guard.py            # validates that SQL is a single safe SELECT
│   ├── evidence.py             # automatic evidence logging + masking
│   └── check.py                # preflight: python -m mcp_server.check <app>
├── apps/
│   ├── _template/              # app.yaml + notes.md with comments, copied per new app
│   └── <APP_NAME>/
│       ├── app.yaml
│       ├── notes.md            # HAND-WRITTEN business rules; never overwritten
│       └── generated/          # AUTO-GENERATED; never edit by hand
│           ├── endpoints_index.md
│           ├── endpoints/      # one .md per endpoint
│           ├── schema_index.md
│           └── tables/         # one .md per table
├── backend/
│   └── main.py                 # FastAPI on port 9000: run tests, evidence, admin refresh
├── ui/
│   └── index.html              # plain HTML + JS, served by the backend at /
├── tests/
│   ├── test_sql_guard.py
│   └── test_generator.py
├── evidence/                   # one JSON file per test run
├── .env.example
├── .gitignore                  # .env, evidence/, __pycache__, venv, generated/
├── opencode.json               # registers the MCP server with opencode
├── AGENTS.md                   # instructions for the AI agent
├── requirements.txt            # mcp[cli], httpx, psycopg2-binary, pyyaml,
│                               #   python-dotenv, fastapi, uvicorn, pytest
└── README.md

app.yaml DESIGN (document every field with comments)
  name: <APP_NAME>
  environment: qa               # the tool REFUSES to start if this is prod/production
  api:
    base_url: ...
    openapi: <url or file path>   # support OpenAPI 3.x and Swagger 2.0
    timeout_seconds: 30
    verify_tls: true              # or a path to a corporate CA bundle
    proxy: null
    auth:                         # types: none, bearer_static, bearer_login, basic, api_key
      type: ...
      (bearer_login: login path, request body template using env vars, JSON path
       of the token in the response)
      (all credentials come from env var NAMES, never values)
  database:
    type: postgres
    host / port / name / sslmode
    schemas: [public]
    include_tables: []            # empty = all
    exclude_tables: []            # e.g. logs, temp, migration tables
    user_env / password_env       # env var names of the READ-ONLY user
  limits:
    max_rows: 20
    max_response_chars: 2000
    query_timeout_seconds: 5
  masking:
    column_patterns: [password, passwd, token, secret, ssn, card, cvv, api_key]
    header_names: [authorization, x-api-key, cookie]
.env.example holds only env var names with placeholder values, plus ADMIN_TOKEN
(protects the refresh endpoint).

PHASE 1: generator + config + preflight
a) generator/refresh.py with function refresh_generated(app) and CLI
   python -m generator.refresh <app>
   - Load the OpenAPI spec (URL or file). Write endpoints_index.md (one line per
     endpoint: METHOD path - summary) and one compact .md per endpoint: method,
     path, whether auth is required, request body fields (name, type, required,
     constraints), path/query params, and ALL documented response codes with
     descriptions. Resolve $ref schemas.
   - Connect to the database with the read-only user. Write schema_index.md (one
     line per table: name, description from the DB comment if present, approximate
     row count) and one compact .md per table: columns (name, type, nullable,
     default), primary key, foreign keys (column -> other_table.column), unique
     constraints, indexes, and any table/column comments. Use information_schema,
     pg_catalog and pg_description. Respect schemas, include_tables, exclude_tables.
     Add a "Relationships" section to schema_index.md listing every foreign key as
     a JOIN hint. Must work well for databases with hundreds of tables (keep the
     index short; details only in per-table files).
   - Use COMPACT plain text (not verbose JSON) to save tokens. Add a
     "last refreshed: <timestamp>" line to every generated file.
   - Wipe and rewrite only generated/. NEVER touch notes.md.
   - Print a summary of what changed vs the previous run (new/removed endpoints,
     tables, columns).
b) apps/_template/app.yaml and notes.md. notes.md template sections: API-to-table
   mapping (which endpoint writes to which tables/columns), what every status code
   means for this app, column value meanings (e.g. status codes), side effects
   (audit rows, tokens), test data rules (unique values with a recognizable prefix
   like autotest_<timestamp>), cleanup limitation (DB access is read-only, so test
   data stays in QA), things the agent must never do.
c) Create apps/<APP_NAME>/app.yaml from my details above. Then, after generating
   the files, analyze the endpoints and schema and write a DRAFT notes.md for me:
   mark every guess with "UNVERIFIED" and add a short list of questions I should
   answer to complete it. Do not present guesses as facts.
d) mcp_server/check.py preflight for an app: environment is not prod; API reachable
   and spec loads; DB reachable; the DB user is READ-ONLY (check it is not a
   superuser and has no INSERT/UPDATE/DELETE/DDL privileges on the included tables,
   and WARN LOUDLY if it does); required env vars are set. Print a clear
   PASS/WARN/FAIL checklist.
e) tests/test_generator.py with simple tests of the formatting helpers.

PHASE 2: MCP server
Tools (each takes `app` where relevant):
1. list_apps()
2. list_endpoints(app)                      -> generated/endpoints_index.md
3. get_endpoint_details(app, method, path)  -> that endpoint's .md
4. get_db_overview(app)                     -> schema_index.md AND notes.md
5. get_table_schema(app, table)             -> that table's .md
6. call_api(app, method, path, query, body, headers, use_auth=true)
     - only ever calls the app's configured base_url (reject other hosts)
     - when use_auth is true the SERVER obtains/caches the token or credentials from
       app.yaml and env vars, so the AI never sees passwords; use_auth=false is for
       testing login/unauthenticated behavior; the AI may also pass its own
       Authorization header to test bad/missing tokens
     - returns status code, response body (truncated to max_response_chars) and ms
7. run_db_query(app, sql)
     - sql_guard: allow exactly ONE statement starting with SELECT (or WITH ...
       SELECT); reject INSERT/UPDATE/DELETE/DDL/COPY/functions that write,
       multiple statements, and comment tricks
     - run inside a READ ONLY transaction with the configured timeout
     - cap rows at max_rows; mask columns matching masking.column_patterns
     - return column names + rows as compact text
8. save_evidence(summary, verdict)           -> verdict is PASS or FAIL
EVIDENCE (very important)
- call_api and run_db_query AUTOMATICALLY log every call to evidence/<run_id>.json:
  step number, timestamp, tool, full request (method, url, headers, body), the
  response/rows, duration. Evidence comes from these logs, NOT from the AI's text.
- Mask secrets in evidence (masked headers, token fields: first 6 chars + "...";
  masked DB columns).
- The MCP server learns the run_id from the file evidence/.current_run, which the
  backend writes before starting opencode; it reads this file on every tool call.
  If missing (manual use in opencode chat), create run id manual_<timestamp>.
  One concurrent run is fine for now.
- Evidence JSON fields: run_id, app, prompt, started_at, finished_at, status
  (running/done/error), steps[], ai_summary, verdict. In reports, recorded steps are
  the trusted part; the AI summary is labeled "AI-written summary: verify against
  the recorded steps".
- Add tests/test_sql_guard.py with many cases (valid selects, joins, CTEs, rejected
  writes, multi-statement, comment tricks).

PHASE 3: wire into opencode + AGENTS.md
- Create opencode.json registering the MCP server as a LOCAL MCP running
  python mcp_server/server.py (use the correct, current opencode config format and
  the venv's python).
- Create AGENTS.md telling the agent:
  * Start by calling list_apps, get_db_overview and list_endpoints; call
    get_endpoint_details / get_table_schema only for what the task needs.
  * Never guess table, column or endpoint names; use the generated files and notes.
  * Use unique test data with the prefix defined in notes.md.
  * After every API call that should change data, verify with run_db_query using a
    WHERE on the unique value and compare each field sent vs stored.
  * For protected endpoints rely on use_auth; test login separately with use_auth=false.
  * For negative tests (bad credentials, missing/invalid fields, bad token,
    duplicates) check the status code AND whether the DB did or did not change.
  * Keep tool results small (LIMIT, only needed columns).
  * If notes.md is marked UNVERIFIED for something the task depends on, say so in
    the summary.
  * Finish with save_evidence(summary, verdict); PASS only if every check passed.
- Give me 4 starter prompts to try in opencode's normal chat for my application,
  based on its real endpoints (one create/insert test, one login/auth test, one
  negative test, one read/authorization test).

PHASE 4: backend + UI
backend/main.py (FastAPI, port 9000, also serves ui/ at "/"):
  GET  /apps                    -> configured apps
  POST /run {app, prompt}       -> make run_id, write evidence/.current_run, start
                                   `opencode run` in the background with a wrapped
                                   prompt (user's prompt + "Application: <app>.
                                   Follow AGENTS.md"), 5 minute timeout, capture raw
                                   output into the evidence file; return run_id
  GET  /runs/{run_id}           -> current evidence JSON (status + steps so far)
  GET  /runs                    -> past runs (id, app, prompt, verdict, time)
  POST /admin/refresh/{app}     -> runs refresh_generated; header X-Admin-Token must
                                   equal ADMIN_TOKEN; returns the change summary
ui/index.html (plain HTML/CSS/JS, clean modern look):
  - App dropdown, prompt textarea, a few clickable example prompts, Run button.
  - While running, poll GET /runs/{run_id} every 2 seconds and show steps live.
  - Evidence view: each step as a card (request, response, SQL, rows, timing), a big
    PASS/FAIL badge, the AI summary with the "verify" label.
  - "Download report" button creating a standalone HTML evidence file.
  - Run history list.
  - Admin section: "Refresh schema" button (asks for the admin token, shows the
    change summary).
If opencode exposes token usage in its output, show it on each run (optional).

GENERAL RULES
- Secrets only in .env / environment variables; never print or log them.
- Database access is read-only everywhere. Refuse to run against environment prod.
- Write a README: setup (venv, pip install, create .env), how to onboard a new app
  (copy _template), preflight check, refresh command, start backend, open
  http://127.0.0.1:9000, and known limitations (single concurrent run, test data
  stays in QA).

Start with PHASE 1 only. First ask me for any TODO values above.