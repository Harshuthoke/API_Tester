# AI Testing Platform: Architecture and OpenCode Build Prompts

A phase-by-phase plan for building the agentic API and database testing platform with OpenCode.

## 1. How to use this document

1. Create an empty Git repo and put the **Master Context** (section 5) into a file named `AGENTS.md` at the repo root. OpenCode reads it automatically in every session.
2. Run **one phase per OpenCode session**. Paste the phase prompt, let it build, run the acceptance checks yourself, then commit before moving to the next phase.
3. Do not paste the whole document at once. Large single prompts make coding agents skip requirements and invent structure. Small phases with acceptance checks keep it honest.
4. If a phase fails its checks, paste the error back into the same session and ask it to fix before moving on.

## 2. Architecture overview

### 2.1 The core design idea

The LLM **plans and reasons**; deterministic code **executes and validates**. The LLM never runs HTTP calls or SQL directly. It produces a **structured JSON test plan** that is validated against the indexed API and database metadata. A deterministic engine then runs that plan. This gives you three things the requirements ask for: no invented endpoints or columns, safe SQL, and repeatable, auditable runs.

This also means the “generated test script” is a JSON plan interpreted by a REST Assured based runner, not generated Java source code. No compile step, easy for the UI to display and edit, easy to validate.

### 2.2 Logical architecture

```text
+---------------------------------------------------------------+
|                      Angular Dashboard                        |
| Config | Indexing | AI Generator | Execution | Allure Reports |
+--------------------------------+------------------------------+
                                 | REST + SSE (live progress)
+--------------------------------v------------------------------+
|                   Spring Boot Backend (API layer)             |
+--------------------------------+------------------------------+
|              Orchestrator (state machine, run context)        |
|  Discovery -> Analysis -> Planning -> Generation -> Review    |
|  (human approval gate) -> Execution -> Validation -> Report   |
+------+-----------+------------+-------------+-----------------+
       |           |            |             |
+------v---+ +-----v-----+ +----v------+ +----v--------------+
| Agents   | | Index     | | Execution | | Guardrails        |
| (LLM     | | Store +   | | Engine    | | LocalOnlyGuard    |
| roles)   | | Retrieval | | REST      | | SqlGuard          |
|          | |           | | Assured   | | SecretStore, Audit|
+------+---+ +-----+-----+ +----+------+ +----+--------------+
       |           |            |             |
+------v---+ +-----v-----+ +----v------+ +----v--------------+
| LLM      | | Platform  | | App under | | Target PostgreSQL |
| Gateway  | | store (H2)| | test      | | (read-only user)  |
| (any     | | + JSON    | | localhost | | via JDBC          |
| OpenAI-  | | index     | |           | |                   |
| compat.) | |           | |           | |                   |
+----------+ +-----------+ +-----------+ +-------------------+
                  |
          Allure results -> Allure CLI -> HTML report -> served to UI
```

### 2.3 Key technical decisions

| Area | Decision | Why |
| --- | --- | --- |
| Backend | Java 21, Spring Boot 3.x, Maven, **single module** with package-by-feature | Simpler than multi-module for a first build; can split later |
| Frontend | Angular (latest stable), standalone components, Angular Material, signals | Matches your stack |
| LLM access | Own thin `LlmClient` interface with an **OpenAI-compatible HTTP implementation** (configurable base URL, model, key) | Works with whichever models your office gateway exposes; no vendor lock-in. LangChain4j is an acceptable alternative |
| Platform’s own storage | Embedded **H2 file database** + JSON files under `workspace/` | Never writes platform data into the database under test |
| OpenAPI parsing | `swagger-parser` (io.swagger.parser.v3) | Resolves `$ref`s, handles large specs |
| DB discovery | JDBC `DatabaseMetaData` plus `information_schema` / `pg_catalog` queries | Read-only, no extra dependency |
| Retrieval | Keyword / BM25-style search first (Lucene or simple in-memory), behind a `Retriever` interface; embeddings can be added later | Deterministic and good enough for endpoint and table names; avoids early complexity |
| SQL safety | **JSqlParser** to parse and allow only `SELECT` against indexed tables and columns, plus a read-only DB user | Satisfies “generated SQL must be validated” |
| API execution | REST Assured | As requested |
| Reporting | `allure-java-commons` (`AllureLifecycle`) to write result JSON, Allure CLI to build HTML | Lets a non-JUnit engine produce full Allure reports |
| Live progress | Server-Sent Events (SSE) | Simpler than WebSockets for one-way progress |
| Secrets | Env vars or encrypted local file; secrets never sent to the LLM, never logged | Security requirement |

### 2.4 Agent responsibilities

Implement agents as **separate classes with typed input and output records**, each calling the LLM with its own prompt template where an LLM is needed. Not every agent needs an LLM; the Discovery, Execution and Reporting agents are mostly deterministic code.

| Agent | Uses LLM? | Input | Output |
| --- | --- | --- | --- |
| Discovery Agent | Light (optional enrichment) | Swagger URL, DB connection | API index, DB index |
| API Analysis Agent | Yes | NL requirement + retrieved endpoints | Relevant endpoints, contracts, dependencies |
| Database Analysis Agent | Yes | Relevant endpoints + DB index | API-to-table/column mappings |
| Test Planning Agent | Yes | Requirement + analysis outputs | List of scenarios (positive, negative, boundary, edge) |
| Test Generation Agent | Yes | Scenarios + contracts | Structured `TestPlan` JSON with API steps and DB validations |
| Execution Agent | No | Approved `TestPlan` | Step results with evidence |
| Validation Agent | Mostly no (LLM only for fuzzy business-rule checks) | API response + DB rows | Comparison verdicts |
| Reporting Agent | No | Run results | Allure results and report |

The **Orchestrator** owns a `RunContext` (requirement, retrieved index slices, plan, results) and moves it through states: `INDEXED -> ANALYZED -> PLANNED -> GENERATED -> AWAITING_APPROVAL -> EXECUTING -> VALIDATED -> REPORTED` (or `FAILED`). Agents never call each other directly.

### 2.5 Anti-hallucination rules (enforced in code, not just prompts)

- Every endpoint (method + path), table, and column in an LLM-produced plan is checked against the index by a `PlanValidator`. Unknown references cause the plan to be rejected and sent back to the LLM once with the specific errors, then flagged to the user if still invalid.
- The LLM only receives **retrieved slices** of the index (top-N relevant endpoints and tables), not the whole thing, so large specs and multi-schema databases work.
- All LLM output must be JSON conforming to a schema; invalid JSON triggers a bounded retry.

### 2.5.1 Example `TestPlan` DSL (the contract the whole system revolves around)

```json
{
  "planId": "plan-001",
  "requirement": "Test user registration...",
  "testCases": [
    {
      "id": "TC-001",
      "title": "Register new user successfully",
      "type": "POSITIVE",
      "dependsOn": [],
      "setup": [{ "var": "email", "generator": "randomEmail" }],
      "steps": [
        {
          "id": "S1",
          "api": {
            "method": "POST",
            "path": "/api/users",
            "headers": { "Content-Type": "application/json" },
            "body": { "email": "${email}", "name": "Test User" },
            "expect": { "status": 201, "jsonPath": { "$.id": "notNull", "$.email": "${email}" } },
            "extract": { "userId": "$.id" }
          },
          "dbValidations": [
            {
              "id": "V1",
              "table": "public.users",
              "select": ["id", "email", "name"],
              "where": { "id": "${userId}" },
              "expectRows": 1,
              "compareWithResponse": { "email": "$.email", "name": "$.name" }
            }
          ]
        }
      ],
      "cleanup": [{ "api": { "method": "DELETE", "path": "/api/users/${userId}" } }]
    }
  ]
}
```

Note that DB validations are expressed as **structured specs** (table, columns, where, expectations). The backend builds the SQL from the spec, so SQL injection and invented columns are prevented by construction. Free-form SQL is only allowed if it passes `SqlGuard`.

## 3. Folder structure

```text
ai-test-platform/
├── AGENTS.md                      # master context for OpenCode (section 5)
├── README.md
├── docs/
│   ├── architecture.md
│   ├── testplan-schema.json       # JSON schema for the TestPlan DSL
│   ├── decisions/                 # short ADRs
│   └── phases/                    # one status file per phase
├── backend/
│   ├── pom.xml
│   └── src/
│       ├── main/java/com/aitester/
│       │   ├── AiTesterApplication.java
│       │   ├── config/            # app properties, CORS, beans
│       │   ├── api/               # REST controllers + DTOs
│       │   ├── project/           # project config model, service, repo
│       │   ├── security/          # LocalOnlyGuard, SecretStore, SqlGuard
│       │   ├── discovery/
│       │   │   ├── openapi/       # spec fetch, parse, endpoint model
│       │   │   ├── database/      # JDBC metadata crawler, table model
│       │   │   └── index/         # IndexStore, Retriever, change detection
│       │   ├── llm/               # LlmClient, OpenAI-compatible impl, prompt loader
│       │   ├── agents/
│       │   │   ├── core/          # Agent interface, AgentResult, RunContext
│       │   │   ├── discovery/
│       │   │   ├── apianalysis/
│       │   │   ├── dbanalysis/
│       │   │   ├── planning/
│       │   │   ├── generation/
│       │   │   ├── execution/
│       │   │   ├── validation/
│       │   │   ├── reporting/
│       │   │   └── orchestrator/  # state machine, run service
│       │   ├── plan/              # TestPlan model, PlanValidator
│       │   ├── execution/         # StepRunner, VariableContext, AuthHandler, Cleanup
│       │   ├── dbvalidation/      # QueryBuilder, DbValidator, Comparator
│       │   ├── reporting/         # AllureWriter, AllureGenerator, report catalog
│       │   ├── audit/             # audit log service
│       │   └── common/            # exceptions, retry, utils
│       ├── main/resources/
│       │   ├── application.yml
│       │   └── prompts/           # one .txt/.md template per agent
│       └── test/java/...          # unit + integration tests (Testcontainers Postgres)
├── frontend/
│   ├── angular.json
│   └── src/app/
│       ├── core/                  # api services, interceptors, SSE client
│       ├── shared/                # shared components, pipes
│       └── features/
│           ├── project-config/
│           ├── indexing/
│           ├── test-generator/
│           ├── execution/
│           └── reports/
├── sample-app/                    # optional: small Spring Boot + Postgres app to test against
├── workspace/                     # runtime data, git-ignored
│   ├── index/
│   ├── runs/
│   ├── allure-results/
│   └── allure-reports/
└── scripts/                       # start-all, install-allure, etc.
```

## 4. Phase roadmap

| Phase | Deliverable | Done when |
| --- | --- | --- |
| 0 | Scaffolding, build, folder structure, health endpoint | Backend and frontend both start; tests green |
| 1 | Project config and security guardrails | Local-only and SQL guard unit tests pass |
| 2 | API and DB discovery, index store, retrieval, re-index | Indexing a real Swagger URL and Postgres works via REST |
| 3 | LLM gateway, agent core, orchestrator skeleton | Mock and real LLM calls return validated JSON |
| 4 | Planning and generation to a validated TestPlan | NL requirement returns a TestPlan that passes PlanValidator |
| 5 | Execution engine | Approved plan runs against localhost with chaining and cleanup |
| 6 | Database validation | API vs DB comparison with PASSED/FAILED/BLOCKED verdicts |
| 7 | Allure reporting | HTML report generated and served |
| 8 | Angular dashboard (all 5 sections) | Full end-to-end flow from the UI |
| 9 | Hardening, audit, docs, end-to-end demo | Sample app end-to-end test passes |

## 5. Master Context (save as `AGENTS.md`)

```text
# AI Testing Platform - Master Context

You are building an agentic AI-powered API and database testing platform. Users describe tests in natural language; the system discovers the app's API (Swagger/OpenAPI) and PostgreSQL schema, plans and generates test cases, executes them against a LOCAL Spring Boot app, validates API responses against PostgreSQL records, and produces Allure reports shown in an Angular dashboard.

## Stack
- Backend: Java 21, Spring Boot 3.x, Maven, single module, package-by-feature under com.aitester
- Frontend: Angular (latest stable), standalone components, Angular Material
- API testing: REST Assured. DB: JDBC + PostgreSQL driver. SQL parsing: JSqlParser
- OpenAPI parsing: swagger-parser. Reporting: allure-java-commons + Allure CLI
- Platform storage: embedded H2 (file mode) + JSON files under workspace/. NEVER write platform data into the database under test.
- LLM: own LlmClient interface with an OpenAI-compatible HTTP implementation (base URL, model, API key from config/env)

## Non-negotiable architecture rules
1. The LLM plans; deterministic code executes. The LLM never runs HTTP or SQL directly.
2. Tests are represented as a structured JSON TestPlan (schema in docs/testplan-schema.json) that a deterministic runner interprets. Do not generate Java test source code.
3. Every endpoint, table and column referenced in an LLM-produced plan must be validated against the index (PlanValidator). Never allow invented names.
4. Send the LLM only retrieved slices of the index, never the full spec or schema.
5. All LLM output is JSON validated against a schema, with bounded retries.
6. Agents are separate classes with typed input/output; they communicate only through the Orchestrator and RunContext.
7. Nothing is hardcoded: no endpoints, bodies, table names or SQL. Everything comes from config or the index.

## Security rules
- All test traffic goes only to configured local targets (localhost, 127.0.0.1, ::1, or an explicit allowlist). LocalOnlyGuard must block everything else, including after redirects.
- Discovery uses a read-only DB user. SqlGuard allows only a single SELECT statement on indexed tables/columns; blocks DDL, DML, multiple statements, comments tricks, and pg_sleep or similar functions. Destructive operations require explicit per-run authorization.
- Secrets (DB password, API keys, tokens) come from env vars or an encrypted local store, are never logged, and are never sent to the LLM.
- Every LLM call, API call, SQL query and state transition is written to an audit log.

## Working agreement
- Work only on the phase I give you. Do not build later phases.
- Follow the folder structure in docs/architecture.md exactly; create missing folders as needed.
- Write unit tests for new logic. Keep the build green (mvn test, ng build).
- At the end of each phase: update docs/phases/phase-N.md (what was built, how to run it, known gaps), then list the exact commands I should run to verify acceptance criteria.
- If a requirement is ambiguous, state your assumption in docs/decisions/ and proceed; do not stop to ask unless blocked.
- Prefer simple, readable code over clever abstractions. No placeholder or fake implementations that pretend to work; if something is stubbed, say so clearly in the phase doc.
```

## 6. Phase prompts

### Phase 0: Foundation and scaffolding

```text
PHASE 0 - Foundation. Read AGENTS.md first.

Goal: create the project skeleton so everything builds and starts.

Tasks:
1. Create the folder structure from AGENTS.md / docs/architecture.md (write docs/architecture.md summarising the architecture and agent roles from AGENTS.md).
2. Backend: Spring Boot 3 / Java 21 Maven project in backend/ with dependencies: web, validation, data-jpa, H2, actuator, lombok (optional), swagger-parser, rest-assured, postgresql driver, JSqlParser, allure-java-commons, jackson. Package com.aitester with all packages from the folder structure (empty package-info.java or placeholder README is fine).
3. application.yml with: server port 8090, H2 file DB at workspace/platform-db, a workspace.root property, and placeholders for LLM config read from environment variables (LLM_BASE_URL, LLM_API_KEY, LLM_MODEL).
4. A GET /api/health endpoint returning status and version. Enable CORS for http://localhost:4200.
5. Frontend: Angular app in frontend/ with Angular Material, routing, a shell layout with a sidebar showing the 5 sections (Project Configuration, Discovery & Indexing, AI Test Generator, Test Execution, Allure Reports) as empty placeholder pages, and a service that calls /api/health and shows backend status in the header.
6. docs/testplan-schema.json: a JSON Schema for the TestPlan DSL (testCases, setup variables, steps with api {method,path,headers,queryParams,body,expect{status,headers,jsonPath,maxResponseTimeMs},extract}, dbValidations {id,table,select,where,expectRows,compareWithResponse,customSql}, cleanup, dependsOn, type POSITIVE|NEGATIVE|BOUNDARY|EDGE). Include an example.
7. .gitignore (workspace/, target/, node_modules/, .env), README.md with run instructions, scripts/start-all script.

Acceptance criteria:
- mvn -f backend/pom.xml test passes; backend starts; GET /api/health returns 200.
- cd frontend && ng build succeeds; ng serve shows the shell and the backend status.

Do not implement any business logic. Finish by writing docs/phases/phase-0.md and listing verification commands.
```

### Phase 1: Project configuration and security guardrails

```text
PHASE 1 - Project config and security guardrails. Read AGENTS.md and docs/phases/phase-0.md.

Goal: users can define a project, and the safety layer exists before anything touches an app or database.

Tasks:
1. package project: ProjectConfig entity/DTO with fields: name, swaggerUrl, appBaseUrl, db {host, port, database, schemas[], username, passwordRef}, llm {baseUrl, model, apiKeyRef}, environment {name, allowedHosts[], authType NONE|BEARER|BASIC|LOGIN_ENDPOINT, auth details, defaultHeaders}. Persist in H2. CRUD REST endpoints under /api/projects, plus POST /api/projects/{id}/test-connections that checks: swagger URL reachable, app base URL reachable, DB connectable (read-only metadata query), LLM reachable. Return a per-check result.
2. package security:
   - SecretStore: passwords/API keys are stored via references (env var name or encrypted local file using AES with a master key from env). Project config only holds refs. Secrets must never appear in logs, API responses, or audit entries (mask them).
   - LocalOnlyGuard: validates any outbound test URL. Allow only localhost, 127.0.0.1, ::1 and hosts in the project's explicit allowedHosts. Resolve DNS and reject private-to-public tricks; do not follow redirects to non-allowed hosts. Throws a clear exception.
   - SqlGuard: using JSqlParser, accept exactly one SELECT statement; reject DDL, DML, multiple statements, SELECT INTO, dangerous functions (pg_sleep, pg_read_file, lo_*, dblink, copy, etc.), and any table/column not present in a supplied allowed set. Also enforce a row LIMIT cap. Return a structured result (allowed/blocked + reasons).
3. package audit: AuditService writing append-only entries (timestamp, runId, actor, type, summary, masked payload) to H2 and a JSONL file in workspace/. Expose GET /api/audit with paging.
4. Frontend: build the Project Configuration page (form with all fields, test-connections button with per-check status chips, save/load).

Acceptance criteria (write unit tests for these):
- LocalOnlyGuard: allows http://localhost:8080/x; blocks https://example.com, blocks a hostname resolving to a non-local address, blocks redirect to external host.
- SqlGuard: allows SELECT id,email FROM users WHERE id=1 when users/id/email are allowed; blocks DROP, DELETE, UPDATE, INSERT, two statements, SELECT pg_sleep(5), unknown table, unknown column.
- Secrets never appear in any API response or log output (add a test).

Finish with docs/phases/phase-1.md and verification commands.
```

### Phase 2: Discovery and indexing

```text
PHASE 2 - Discovery and Indexing (Module 1). Read AGENTS.md and previous phase docs.

Goal: index the API spec and the PostgreSQL structure, persist it, and make it searchable.

Tasks:
1. discovery/openapi: fetch the spec from the project's swaggerUrl (support OpenAPI 3.x and Swagger 2; accept either the /v3/api-docs JSON URL or the Swagger UI URL and resolve it). Parse with swagger-parser resolving all $refs. For each operation extract: operationId, method, path, tags, summary, description, path/query/header params (type, required, constraints, enum), request body schema (content types, required fields, constraints, examples), response codes and schemas, and security requirements. Also compute simple dependency hints (for example, a path with {id} depends on a POST that creates that resource; schemas referencing each other). Define clean model classes: ApiEndpoint, ApiParam, SchemaNode, etc.
2. discovery/database: using JDBC DatabaseMetaData and information_schema/pg_catalog, discover for the configured schemas (support multiple schemas): tables, views, columns (type, nullable, default, length, precision), primary keys, foreign keys (with referenced table/column), unique constraints, check constraints, indexes. Use read-only metadata queries only. Build a table relationship graph.
3. Mapping hints: a deterministic MappingService suggesting endpoint-to-table links (name similarity between path segments/schema names and table names, singular/plural handling, FK-based relationships). Store as scored hints, not facts. (An LLM enrichment step can come later.)
4. discovery/index: IndexStore persisting the index per project (H2 tables for endpoints, tables, columns, relationships + JSON snapshot under workspace/index/{projectId}/). Store content hashes per endpoint and per table, plus lastIndexedAt.
5. Incremental re-index: on re-index, compare hashes and report added/changed/removed endpoints and tables; update only what changed; keep a change log.
6. Retriever interface with a keyword/BM25 implementation (Lucene or simple in-memory scoring) over endpoint and table documents (names, paths, tags, descriptions, column names). Methods: searchEndpoints(projectId, query, topN), searchTables(projectId, query, topN), getEndpoint(method,path), getTable(schema,name), exists checks used later by PlanValidator.
7. REST endpoints: POST /api/projects/{id}/index (async job with status), GET /api/projects/{id}/index/status (counts: APIs, schemas, tables, last indexed, status), GET /api/projects/{id}/index/changes, GET /api/projects/{id}/index/endpoints and /tables (paged), POST /api/projects/{id}/index/search?q=.
8. Frontend: Discovery & Indexing page with API status, total APIs, schemas/tables counts, last indexed timestamp, Re-index button with progress, and browsable lists of endpoints and tables with their mapping hints.

Acceptance criteria:
- Integration test using Testcontainers PostgreSQL with a few related tables and a small OpenAPI file served locally: indexing finds all endpoints, tables, PKs, FKs.
- Changing one endpoint or adding a column and re-indexing reports exactly that change.
- Search for 'register user' returns the relevant endpoint and the users table in top results of the test fixture.
- Handles a large spec (generate a test spec with 500+ operations) without timing out.

Finish with docs/phases/phase-2.md and verification commands.
```

### Phase 3: LLM gateway, agent core and orchestrator

```text
PHASE 3 - LLM gateway, agent framework, orchestrator skeleton. Read AGENTS.md and previous phase docs.

Goal: the plumbing every agent uses.

Tasks:
1. package llm: LlmClient interface (chat(messages, options) and chatJson(messages, jsonSchema, options)). Implement OpenAiCompatibleLlmClient (configurable baseUrl, model, apiKey from SecretStore, timeouts, temperature, max tokens). Add a MockLlmClient for tests that returns canned JSON. Implement chatJson with: JSON extraction from the response, validation against the given JSON Schema, and up to 2 retries where the validation error is fed back to the model. Never log secrets; log prompt/response metadata to the audit log (store full prompts only when a debug flag is on, with secrets masked).
2. PromptTemplateLoader reading templates from src/main/resources/prompts/ with simple {{placeholder}} substitution. Create template files (system prompt + user prompt) for: api-analysis, db-analysis, test-planning, test-generation. Each system prompt must state: use ONLY the provided endpoints/tables/columns, output JSON only matching the given schema, and never invent names.
3. agents/core: Agent<I,O> interface, AgentResult (success, output, errors, durationMs), RunContext (runId, projectId, requirement, retrieved index slices, analysis outputs, plan, results, state, timestamps), RunState enum (INDEXED, ANALYZED, PLANNED, GENERATED, AWAITING_APPROVAL, EXECUTING, VALIDATED, REPORTED, FAILED).
4. agents/orchestrator: OrchestratorService that creates runs, persists RunContext (H2 + workspace/runs/{runId}.json), runs agents in order with state transitions, records every transition in the audit log, handles failure with a clear reason, and supports an approval gate (state AWAITING_APPROVAL until approved via API). Register agents with Spring so new agents can be added without changing the orchestrator logic much.
5. REST: POST /api/projects/{id}/runs (create run from requirement text), GET /api/runs/{runId}, GET /api/runs/{runId}/events (SSE stream of state changes and log lines).
6. Implement the agents as stubs wired into the orchestrator only where the later phases will fill them; mark stubs clearly.

Acceptance criteria:
- Unit tests with MockLlmClient: invalid JSON triggers a retry and then succeeds; schema-invalid output after retries fails cleanly.
- Creating a run moves through states and the SSE stream emits each transition.
- A manual endpoint or test that calls the real configured LLM with a trivial JSON task and shows success (document how to run it).

Finish with docs/phases/phase-3.md and verification commands.
```

### Phase 4: Test planning and generation

```text
PHASE 4 - Natural language to validated TestPlan (Module 2). Read AGENTS.md and previous phase docs.

Goal: turn a natural language requirement into a reviewed, validated TestPlan.

Tasks:
1. Implement ApiAnalysisAgent: retrieve top-N endpoints with the Retriever for the requirement (also expand with related endpoints: the create-resource endpoint for any {id} endpoint, login endpoints if auth is needed). Ask the LLM to pick the relevant ones and describe contracts and dependencies. Output typed JSON; verify every chosen endpoint exists in the index.
2. Implement DbAnalysisAgent: given chosen endpoints, retrieve candidate tables (mapping hints plus search), include columns, PK/FK, constraints. Ask the LLM to map each endpoint's request/response fields to table columns. Verify every table and column exists in the index.
3. Implement TestPlanningAgent: produce scenarios covering POSITIVE, NEGATIVE (invalid input, missing required fields, duplicates, auth failures), BOUNDARY (length/range limits taken from schema constraints and DB column limits), and EDGE cases. Each scenario states objective, expected status, expected DB effect, and dependencies. Respect any constraints the user states in the requirement.
4. Implement TestGenerationAgent: convert scenarios into the TestPlan JSON defined in docs/testplan-schema.json. Test data must use variable generators (randomEmail, randomString(n), uuid, etc.) rather than fixed values so tests are isolated and repeatable. Include cleanup steps where a delete API or safe cleanup exists. Include dependsOn between test cases and variable extraction (for example login token, created id).
5. PlanValidator (deterministic, no LLM): validates schema conformance; every method+path exists in the index; every path/query/body field exists in the contract; required fields present unless the test is deliberately NEGATIVE; every table and column in dbValidations exists in the index; any customSql passes SqlGuard against allowed tables/columns; no dependency cycles; variables used are defined earlier. On failure, send the specific errors back to the generating agent for one repair attempt, otherwise mark the test case INVALID with reasons instead of silently dropping it.
6. Traceability: every test case carries requirementId, requirement text excerpt, endpoint refs and table refs.
7. REST: POST /api/runs/{runId}/generate (runs analysis to generation), GET /api/runs/{runId}/plan, PUT /api/runs/{runId}/plan/test-cases/{id} (user edit, re-validated), POST /api/runs/{runId}/plan/approve (optionally with a list of approved test case ids), POST /api/runs/{runId}/plan/reject.
8. Frontend: AI Test Generator page: requirement textarea, Generate button, loading state with agent progress, preview of generated test cases showing API request, expected response, DB validation and the API-to-table mapping, per-test validity badge, inline JSON editing with validation, select/deselect cases, and Approve button.

Acceptance criteria:
- With the sample requirement 'Test the user registration API. Verify a new user can register, validate the response, confirm the user is stored in PostgreSQL. Also test duplicate email and invalid input' against the test fixture, the plan contains positive, duplicate-email and invalid-input cases that pass PlanValidator.
- A unit test where the mock LLM returns a nonexistent endpoint or column proves it is rejected and repaired or flagged INVALID.
- Editing a test case in the UI re-validates it.

Finish with docs/phases/phase-4.md and verification commands.
```

### Phase 5: Execution engine

```text
PHASE 5 - Agentic execution engine (Module 3). Read AGENTS.md and previous phase docs.

Goal: run an approved TestPlan against the local app, deterministically.

Tasks:
1. execution/VariableContext: stores variables, resolves ${var} in paths, headers, query params and bodies, supports generators (randomEmail, randomString, randomInt, uuid, timestamp) and extraction via JSONPath from responses and headers.
2. execution/AuthHandler: supports NONE, BEARER (static token from SecretStore), BASIC, and LOGIN_ENDPOINT (call the configured login endpoint using credentials from SecretStore, extract the token via JSONPath, cache it, refresh on 401 once). Tokens are secrets: mask them in logs, reports and UI.
3. execution/StepRunner: using REST Assured, execute an API step. Every request goes through LocalOnlyGuard first. Capture request (method, URL, headers masked, body), response (status, headers, body), and duration. Evaluate expectations: status, headers, JSONPath assertions (equals, notNull, contains, matches, type), and optional max response time. Produce a StepResult with expected-versus-actual for every assertion.
4. execution/TestCaseRunner: runs test cases honoring dependsOn (topological order). If a dependency fails, mark dependents BLOCKED with the reason. Setup, steps, then cleanup (cleanup always runs, even after failure; cleanup failures are recorded but do not change the verdict). Retry only on transient network errors (bounded, with backoff), never on assertion failures.
5. ExecutionAgent: coordinates the run, honors an overall timeout and cancellation, emits progress events over SSE (test started, step finished, test result) and writes results to workspace/runs/{runId}/results.json.
6. Data isolation: all generated data carries a recognisable test prefix where possible; keep a ledger of created resources (ids and the endpoint that created them) to support cleanup.
7. REST: POST /api/runs/{runId}/execute (only allowed when the plan is approved), POST /api/runs/{runId}/cancel, GET /api/runs/{runId}/results.
8. Frontend: Test Execution page: Start Execution button, real-time progress bar and per-test status, expandable API execution logs per test (request, response, timing), failure details.

Acceptance criteria:
- Against sample-app (create a minimal Spring Boot + PostgreSQL users API in sample-app/ if it does not exist), an approved plan executes and produces correct PASSED/FAILED results.
- A request to a non-local host is blocked and the test is marked BLOCKED or FAILED with a guard reason.
- A failing dependency blocks its dependents.
- Cleanup runs after a failed test.
- Executing an unapproved plan is rejected.

Finish with docs/phases/phase-5.md and verification commands.
```

### Phase 6: Intelligent database validation

```text
PHASE 6 - Intelligent DB validation (Module 4). Read AGENTS.md and previous phase docs.

Goal: verify that API behavior matches database state, not just HTTP codes.

Tasks:
1. dbvalidation/QueryBuilder: build parameterised SELECT statements from the structured dbValidation spec (table, columns, where, order, limit) using only indexed tables and columns. Always use PreparedStatement parameters; never string-concatenate values. If a customSql is present, it must pass SqlGuard first.
2. dbvalidation/DbValidator: executes queries through a dedicated read-only connection pool (separate from discovery), with query timeout and row limit. Records SQL text, parameters (masked if sensitive), row count, rows (truncated), and duration.
3. Comparator: compare DB rows to API response fields using compareWithResponse mappings. Handle type differences (numbers, booleans, timestamps with timezone tolerance, UUID case, BigDecimal scale), nulls, and expected transformations (for example password stored hashed: assert it is not equal to the plain value and matches a hash pattern; email lowercased). Output per-field verdicts: MATCH, MISMATCH, MISSING_IN_DB, MISSING_IN_RESPONSE.
4. Checks supported: record exists / does not exist (for example after delete or rejected duplicate), exact row count (detects duplicate records), column value equals/regex/notNull, FK relationship integrity (referenced row exists), unique constraint behavior (duplicate attempt leaves count unchanged), and unexpected modification detection: snapshot affected rows before and after an operation and flag changes outside the expected fields.
5. ValidationAgent: for each step with dbValidations, run them after the API call (after extracting ids), attach DbValidationResult to the step, and set the test verdict: PASSED only if API and DB validations all pass; FAILED if any fails; BLOCKED if a prerequisite failed. An optional LLM-assisted business-rule check may be added behind a config flag, off by default; its verdicts must be labelled as advisory.
6. Extend results.json and the SSE events with DB validation logs. Extend the Test Execution page with DB validation logs per test (SQL, parameters, rows, comparison table).

Acceptance criteria:
- With sample-app: 201 on register and matching row in users, PASSED.
- Deliberately break the sample-app (for example store email in a different case or skip saving a field) and the test FAILS with a precise field-level mismatch.
- Duplicate email scenario verifies the row count stays at 1.
- Any attempt to run a non-SELECT statement is blocked and recorded.

Finish with docs/phases/phase-6.md and verification commands.
```

### Phase 7: Allure reporting

```text
PHASE 7 - Allure report generation (Module 5). Read AGENTS.md and previous phase docs.

Goal: every execution produces a full Allure report with traceability, served by the backend.

Tasks:
1. reporting/AllureWriter: using allure-java-commons AllureLifecycle (or writing Allure result JSON files directly), convert results.json into Allure results under workspace/allure-results/{runId}/. For each test case create a TestResult with: name, description (the original natural-language requirement excerpt), labels (feature = API endpoint, story = scenario type, severity, tag POSITIVE/NEGATIVE/etc.), status mapping PASSED->passed, FAILED->failed (assertion) or broken (error), BLOCKED->skipped with reason, start/stop times, and steps: one Allure step per API call and per DB validation. Attach: request (JSON), response (JSON), SQL executed (text), DB rows (JSON), comparison table, expected vs actual, error message and stack trace, and a supporting evidence file where useful. Mask secrets in every attachment.
2. Traceability: include in each test result a parameter/link block showing requirement id, generated test case id, API step ids and DB validation ids. Also write environment.properties (app base URL, DB host/name without credentials, model name, run id) and executor.json, categories.json (product defects vs test defects vs blocked), and carry history from previous runs of the same project so Allure trend charts work (copy the history folder from the previous report into new results).
3. reporting/AllureGenerator: run the Allure CLI (allure generate) as a managed subprocess to build workspace/allure-reports/{runId}/. Add scripts/install-allure for local setup and detect a missing CLI with a clear error message. Also generate a single-file or zipped version for download.
4. ReportingAgent: triggers the above automatically at the end of execution, then registers the report in a catalog (H2): runId, project, timestamp, totals (total, passed, failed, blocked), duration, report path.
5. REST: GET /api/projects/{id}/reports (history with summaries), GET /api/reports/{runId}/summary, GET /api/reports/{runId}/download (zip), static serving of the generated report at /reports/{runId}/ (set headers so it can be embedded in an iframe from the Angular app), GET /api/projects/{id}/reports/compare?a=...&b=... returning per-test status differences, pass-rate delta and duration delta.
6. Frontend: Allure Reports page: execution history table, summary cards (total, passed, failed, blocked), embedded Allure report viewer (iframe) with open-in-new-tab, download button, and historical comparison view (select two runs, show regressions, fixes, and new/removed tests).

Acceptance criteria:
- After a run against sample-app the report opens in the UI showing totals, per-test steps, request/response attachments, SQL and DB rows, expected vs actual, timeline, and failure reasons.
- Running twice produces trend/history data.
- Comparison view correctly flags a test that went from passed to failed.
- No secrets appear in any report file (add a test that scans the output).

Finish with docs/phases/phase-7.md and verification commands.
```

### Phase 8: Angular dashboard completion and end-to-end wiring

```text
PHASE 8 - Complete the Angular dashboard. Read AGENTS.md and previous phase docs.

Goal: a polished, coherent UI covering the whole workflow in the 10-step flow from the requirements.

Tasks:
1. Review every page built so far (Project Configuration, Discovery & Indexing, AI Test Generator, Test Execution, Allure Reports) against these requirements and fill gaps: project selector in the header; guided workflow stepper (Configure, Index, Describe, Review, Execute, Report) that shows the current step and blocks steps whose prerequisites are not met (for example you cannot generate before indexing, you cannot execute before approval).
2. Real-time updates via the SSE client (auto-reconnect), consistent loading, empty and error states, toast notifications, and a confirmation dialog before execution that displays the target base URL and the list of approved tests.
3. Test case editor: structured form view plus raw JSON view, validation messages from the backend PlanValidator shown inline, and a diff showing edits.
4. Execution page: live timeline, filter by status, search, copy request as cURL, collapsible API and DB logs.
5. Run history page linking each run to requirement, plan, results and report.
6. Accessibility basics, responsive layout, and dark mode if cheap.
7. Add Angular unit tests for the main services and a Playwright (or Cypress) end-to-end test that drives the whole flow against sample-app with the MockLlmClient enabled via a profile.

Acceptance criteria:
- The full flow from configuration to viewing the Allure report can be completed from the UI only.
- Playwright/Cypress end-to-end test passes in CI-style headless mode.

Finish with docs/phases/phase-8.md and verification commands.
```

### Phase 9: Hardening, documentation and demo

```text
PHASE 9 - Hardening and handover. Read AGENTS.md and all phase docs.

Tasks:
1. Security review pass: confirm LocalOnlyGuard is used by every outbound call path; SqlGuard by every SQL path; secrets are masked everywhere; add tests that fail the build if a new code path bypasses these. Add a requirement that destructive SQL (if ever enabled) needs an explicit per-run authorization flag, and test it.
2. Reliability: bounded retries and timeouts everywhere, graceful handling of LLM outages (clear error, run marked FAILED with reason, resumable from the last good state), cancellation, and cleanup of orphaned test data from a failed run via a cleanup ledger endpoint.
3. Performance: verify indexing and retrieval on a 500+ operation spec and a database with 200+ tables across multiple schemas; document timings.
4. Observability: structured logs with runId correlation, audit log viewer endpoint and a simple UI page.
5. Documentation: README quick start, docs/architecture.md final, a user guide with the 6-step user journey, an admin guide (LLM, DB read-only user creation SQL, Allure install), a troubleshooting section, and an extension guide (how to add a new agent or a new target such as a different database or non-REST protocol).
6. Provide docker-compose for the sample-app + PostgreSQL and a one-command local start script.
7. Final end-to-end demo script: index sample-app, run the example requirement from the original brief, approve, execute, open the report.

Acceptance criteria:
- Fresh clone to working demo in under 15 minutes following the README.
- All tests pass; the security tests listed above exist and pass.

Finish with docs/phases/phase-9.md and a list of known limitations and recommended next steps.
```

## 7. Practical tips for running this with OpenCode

- **Model choice:** use your strongest available model for Phases 2, 4, 5 and 6 (the hard logic). A cheaper model is fine for Phase 0 and most of Phase 8.
- **Verify, do not trust:** after each phase, run the commands it lists yourself. Agents sometimes report success on code that does not compile or has stubbed logic.
- **Commit per phase** with a tag (for example `phase-2-done`) so you can roll back cleanly.
- **If a session gets long and confused,** start a new session, tell it “Read AGENTS.md and docs/phases/\*.md, then continue Phase N”. The phase docs act as its memory.
- **Create a read-only DB user** for discovery and validation before Phase 2. In PostgreSQL: create a role, grant CONNECT on the database, USAGE on the schemas and SELECT on the tables. The platform should never use your admin credentials.
- **Install the Allure CLI** before Phase 7 and confirm `allure --version` works.
- **Start with the sample-app,** then point the platform at your real Spring Boot app once the full flow works.
