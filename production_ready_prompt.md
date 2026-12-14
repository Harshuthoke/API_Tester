This project is an AI-driven API + database testing tool (a generator, an MCP server
for opencode, a backend and a UI). It was built and proven on a DEMO application and
I have just cloned it onto my office laptop. I now want to adapt and harden it so it
works reliably on a REAL, large company application and can be shared with my team.
This is NOT model fine-tuning; it is configuration, hardening and context tuning of
this codebase.

BOUNDARIES (never weaken these)
- The target is the QA/staging (or dev) environment of the real application. NEVER
  production. Keep and strengthen the guard that refuses environment prod.
- Database access stays READ-ONLY everywhere.
- Never commit or print secrets. Secrets live only in .env / environment variables.
- Do not delete the demo app: move it to an examples/ folder and make sure it is not
  loaded by default.
- Work in PHASES. After each phase STOP, list the files you changed and how I verify
  it, and wait for me to say "next". Before changing code in a phase, tell me the plan.
- If anything about opencode config or the MCP Python SDK may have changed, check the
  current docs and tell me.

PHASE 0: AUDIT ONLY (change nothing)
Read the whole repository and report:
1. How it works today (components, data flow, how a test run goes end to end).
2. Whether the tests pass (run them) and what is untested.
3. A secrets check: scan the working tree AND git history for committed credentials,
   tokens, connection strings or .env files. Report file names only, never the values.
4. A gap analysis against the checklist in PHASE 2: for each item say DONE, PARTIAL
   or MISSING, with the file where it lives.
5. Anything in the code that is hard-coded to the demo app.
Then give me a short prioritized plan and wait.

PHASE 1: ONBOARD THE REAL APPLICATION
Ask me for these values (never invent them): app name, environment (dev/qa/staging),
API base URL, OpenAPI/Swagger source (URL or file; it may be behind login, so a
downloaded file is fine), how API auth works, database host/port/name, schemas to
include, tables to exclude, names of the env vars holding the read-only DB user and
password, and any proxy or corporate CA bundle needed.
Then:
a) Create apps/<name>/app.yaml and notes.md from the template; update .env.example.
b) Run the preflight check and show me the PASS/WARN/FAIL checklist. Fix problems
   with me.
c) Run the refresh to generate endpoint and schema files. Report counts (endpoints,
   tables), anything it could not parse, and how big the generated files are in
   tokens (approximate).
d) Write a DRAFT notes.md for the real app: API-to-table mapping, value meanings,
   side effects, test data rules. Mark every guess "UNVERIFIED" and give me a list of
   questions to answer with a developer or tester.
e) Move the demo app and its config to examples/ and make list_apps ignore it unless
   I enable it.

PHASE 2: HARDENING FOR A REAL APPLICATION
For each item, check what exists and fix only what is missing:

API side
- Auth: support static bearer, login-flow token, OAuth2 client credentials, basic and
  API-key/custom headers; refresh and retry once automatically on 401; the AI never
  sees passwords or client secrets (the server handles auth).
- TLS/proxy/corporate CA settings from app.yaml; clear error messages when they fail.
- Large specs (hundreds of endpoints): group the endpoint index by tag/module, keep
  it short, add a search_endpoints(app, keyword) tool, handle $ref/allOf/oneOf/enums,
  flag deprecated endpoints, and note file-upload or streaming endpoints as
  unsupported rather than failing.
- Safety controls in app.yaml: allowed_methods (DELETE disabled by default),
  blocked_endpoints (path patterns such as anything that sends emails, charges
  money, deletes data or is admin-only), a max number of API calls per run (default
  40), a small delay between calls, and retries only for GET.
- Never call the real app outside the configured base_url.

Database side
- Multiple schemas; views and materialized views; partitioned tables (show the
  parent only); enums, JSONB and array columns described clearly.
- Row counts from planner estimates (pg_class.reltuples), never COUNT(*) on big
  tables during refresh.
- Query guard: single SELECT/CTE only (keep existing rules), plus an EXPLAIN-based
  cost check that rejects queries whose estimated cost or rows exceed configurable
  limits, a mandatory row cap, statement timeout, and read-only transaction.
  Give the agent a clear error message that tells it to add a WHERE on an indexed
  column.
- denied_tables in app.yaml (tables the AI may never read, e.g. salaries,
  credentials, personal data) enforced in the guard AND hidden from the generated
  schema files.
- Connection reuse/pooling with sensible limits and clean shutdown.

Data protection
- Extendable per-app PII masking patterns, applied to what the AI receives AND to
  evidence files. Prefer returning only needed columns. Evidence never stores
  secrets.

Reliability and isolation
- Replace the single-run "current run" mechanism with proper per-run isolation so
  two people can run tests at the same time without mixing evidence.
- Backend run queue with a max concurrent runs setting, per-run timeout, a cancel
  endpoint, and clean error evidence when a run fails or times out.
- Evidence retention (auto-delete after N days), file size caps, structured logs
  with run_id, and clear user-facing error messages.

Backend and UI security
- Bind to 127.0.0.1 by default. If it is to be shared, require authentication (at
  least per-user token or basic login now; leave a clear hook for company SSO),
  constant-time admin token comparison, no open CORS, request size limits.
- Audit log: who ran which prompt on which app and when.
- Show the "AI-written summary: verify against recorded steps" label and the number
  of API calls/queries/tokens used on each run.

PHASE 3: TEAM READINESS
- Config validation with clear error messages for app.yaml and .env.
- Tests that need no real API or database (mocked), for the guard, generator,
  evidence masking, auth handling and run isolation.
- .gitlab-ci.yml running lint, tests and a secret scan on every merge request.
- Pinned dependency versions, a CHANGELOG, and a Dockerfile (plus a compose file) for
  running it on a shared server (optional use).
- README and ONBOARDING.md: "add a new application in 15 minutes", how to write a good
  notes.md, how to read an evidence report, known limitations (read-only DB means
  test data stays in QA).
- Make sure .gitignore covers .env, evidence/, generated files and caches.

PHASE 4: VALIDATE ON THE REAL APPLICATION
a) Propose 8 test prompts based on the app's real endpoints (create, auth,
   negative, read/authorization, a multi-step flow). Show them to me and WAIT for my
   approval before running anything that writes data.
b) Run the approved ones in opencode and review the evidence: wrong table guesses,
   skipped DB checks, retries, tokens used per run.
c) Tune AGENTS.md and notes.md based on what went wrong, then rerun the failures.
d) Produce a short report for my manager: what it can do today, tokens/time per
   test, security controls in place, limitations, and recommended next steps.

Start with PHASE 0 only.