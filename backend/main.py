"""
Backend - FastAPI server (port 9000) for running tests, viewing evidence, and admin refresh.
Also serves the UI at "/".
"""

import asyncio
import json
import os
import subprocess
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import BackgroundTasks, FastAPI, Form, Header, HTTPException, Request, Depends
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel

from generator.refresh import refresh_generated
from mcp_server.config import load_app_config
from mcp_server.evidence import (
    clear_run_id,
    error_evidence,
    finish_evidence,
    generate_html_report,
    get_evidence_for_ui,
    list_evidence_runs,
    set_run_id,
    update_evidence_prompt,
)
from backend.auth import (
    authenticate_user, create_token, get_current_user,
    require_admin, require_qa_or_admin, require_viewer_or_above
)

ROOT = Path(__file__).parent.parent
EVIDENCE_DIR = ROOT / "evidence"
UI_DIR = ROOT / "ui"
ALLURE_REPORT_DIR = ROOT / "allure-report"
ALLURE_RESULTS_DIR = ROOT / "allure-results"

app = FastAPI(title="API Tester Backend", version="1.0.0")

# Serve UI at root
app.mount("/static", StaticFiles(directory=str(UI_DIR)), name="static")

# Serve Allure report at /allure (if exists)
if ALLURE_REPORT_DIR.exists():
    app.mount("/allure", StaticFiles(directory=str(ALLURE_REPORT_DIR), html=True), name="allure")

# Serve HTML pages
@app.get("/login.html")
async def serve_login() -> FileResponse:
    return FileResponse(str(UI_DIR / "login.html"))

@app.get("/index.html")
async def serve_index() -> FileResponse:
    return FileResponse(str(UI_DIR / "index.html"))

@app.get("/dashboard.html")
async def serve_dashboard() -> FileResponse:
    return FileResponse(str(UI_DIR / "dashboard.html"))

@app.get("/report.html")
async def serve_report() -> FileResponse:
    return FileResponse(str(UI_DIR / "report.html"))


class RunRequest(BaseModel):
    prompt: str


class RunResponse(BaseModel):
    run_id: str
    status: str


class RefreshRequest(BaseModel):
    app: str


# Store running processes
running_processes: Dict[str, subprocess.Popen] = {}


def run_opencode_in_background(run_id: str, prompt: str) -> None:
    """Run opencode in background with the wrapped prompt."""
    try:
        # Set up run_id for evidence logging
        set_run_id(run_id)
        update_evidence_prompt(prompt)

        # Wrap prompt with AGENTS.md instruction
        wrapped_prompt = f"{prompt}\n\nFollow AGENTS.md instructions exactly."

        # Run opencode (use .cmd on Windows)
        env = os.environ.copy()
        env["PATH"] = str(ROOT / "venv" / "Scripts") + os.pathsep + env.get("PATH", "")

        opencode_cmd = "opencode.cmd" if os.name == "nt" else "opencode"

        process = subprocess.Popen(
            [opencode_cmd, "run", wrapped_prompt],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        running_processes[run_id] = process

        # Read output line by line (for debugging)
        output_lines = []
        if process.stdout:
            for line in process.stdout:
                output_lines.append(line)
                # Could stream to evidence here if needed

        process.wait()

        # Check result
        if process.returncode == 0:
            # opencode succeeded - evidence should already have verdict from save_evidence_tool
            pass
        else:
            # opencode failed
            error_evidence(f"opencode exited with code {process.returncode}")

    except Exception as e:
        error_evidence(f"Background execution error: {str(e)}")
    finally:
        running_processes.pop(run_id, None)
        clear_run_id()


@app.post("/run", response_model=RunResponse)
async def run_test(
    request: RunRequest, 
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(require_qa_or_admin)
) -> RunResponse:
    """Start a test run with the given prompt. Requires qa_lead or admin role."""
    run_id = f"run_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"

    # Create initial evidence
    from mcp_server.evidence import save_evidence_data
    evidence = {
        "run_id": run_id,
        "prompt": request.prompt,
        "started_at": datetime.now().isoformat(timespec='seconds'),
        "finished_at": None,
        "status": "running",
        "steps": [],
        "ai_summary": "",
        "verdict": None
    }
    save_evidence_data(evidence)

    # Start background task
    background_tasks.add_task(run_opencode_in_background, run_id, request.prompt)

    return RunResponse(run_id=run_id, status="running")


@app.get("/runs/{run_id}")
async def get_run(
    run_id: str,
    current_user: Dict[str, Any] = Depends(require_viewer_or_above)
) -> Dict[str, Any]:
    """Get current evidence for a run. Requires viewer, qa_lead, or admin role."""
    evidence = get_evidence_for_ui(run_id)
    if not evidence:
        raise HTTPException(status_code=404, detail="Run not found")
    return evidence


@app.get("/runs")
async def list_runs(
    current_user: Dict[str, Any] = Depends(require_viewer_or_above)
) -> List[Dict[str, Any]]:
    """List all past runs. Requires viewer, qa_lead, or admin role."""
    return list_evidence_runs()


@app.post("/admin/refresh/{app}")
async def admin_refresh(
    app: str, 
    current_user: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    """Refresh generated files for an app. Requires ADMIN_TOKEN."""
    expected_token = os.getenv("ADMIN_TOKEN")
    if not expected_token:
        raise HTTPException(status_code=500, detail="ADMIN_TOKEN not configured on server")
    if x_admin_token != expected_token:
        raise HTTPException(status_code=401, detail="Invalid admin token")

    try:
        # Capture stdout from refresh_generated
        import io
        import sys
        old_stdout = sys.stdout
        sys.stdout = captured = io.StringIO()
        try:
            refresh_generated(app)
        finally:
            sys.stdout = old_stdout
        output = captured.getvalue()

        return {"status": "success", "app": app, "changes": output.strip()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/admin/allure/generate")
async def admin_allure_generate(current_user: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    """Generate Allure report from evidence. Requires admin role."""
    try:
        # Run allure converter
        import subprocess
        import sys
        
        # Run converter
        converter_result = subprocess.run([
            sys.executable, "-m", "generator.allure_converter", "payments",
            "-o", str(ALLURE_RESULTS_DIR)
        ], cwd=str(ROOT), capture_output=True, text=True, timeout=60)
        
        if converter_result.returncode != 0:
            raise HTTPException(status_code=500, detail=f"Converter failed: {converter_result.stderr}")
        
        # Find allure command (npm global)
        allure_cmd = "allure.cmd"
        if os.name == "nt":
            npm_global = os.path.expanduser("~/AppData/Roaming/npm")
            allure_cmd = os.path.join(npm_global, "allure.cmd")
        
        # Run allure generate
        generate_result = subprocess.run([
            allure_cmd, "generate", str(ALLURE_RESULTS_DIR), "-o", str(ALLURE_REPORT_DIR), "--clean"
        ], cwd=str(ROOT), capture_output=True, text=True, timeout=60)
        
        if generate_result.returncode != 0:
            raise HTTPException(status_code=500, detail=f"Allure generate failed: {generate_result.stderr}")
        
        # Remount the static files if not already mounted
        if not any(route.path.startswith("/allure") for route in app.routes):
            app.mount("/allure", StaticFiles(directory=str(ALLURE_REPORT_DIR), html=True), name="allure")
        
        return {
            "status": "success",
            "message": "Allure report generated successfully",
            "report_url": "/allure/",
            "results_dir": str(ALLURE_RESULTS_DIR),
            "report_dir": str(ALLURE_REPORT_DIR)
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================
# Auth Endpoints
# ============================================================

class LoginRequest(BaseModel):
    username: str
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: str


@app.post("/auth/login", response_model=LoginResponse)
async def login(request: LoginRequest) -> LoginResponse:
    """Authenticate user and return JWT token."""
    user = authenticate_user(request.username, request.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    
    token = create_token(user["username"], user["role"])
    return LoginResponse(
        access_token=token,
        username=user["username"],
        role=user["role"]
    )


@app.get("/auth/me")
async def get_me(current_user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
    """Get current user info."""
    return current_user


@app.post("/auth/logout")
async def logout() -> Dict[str, str]:
    """Logout (client should discard token)."""
    return {"message": "Logged out successfully"}


@app.get("/runs/{run_id}/download")
async def download_report(
    run_id: str,
    current_user: Dict[str, Any] = Depends(require_viewer_or_above)
) -> HTMLResponse:
    """Download standalone HTML report for a run. Requires viewer, qa_lead, or admin role."""
    html = generate_html_report(run_id)
    if "<html><body>Run not found</body></html>" in html:
        raise HTTPException(status_code=404, detail="Run not found")
    return HTMLResponse(content=html)


@app.get("/")
async def serve_ui() -> FileResponse:
    """Serve the UI index.html."""
    return FileResponse(str(UI_DIR / "index.html"))


@app.get("/health")
async def health() -> Dict[str, str]:
    return {"status": "ok"}


# ============================================================
# Dashboard API Endpoints
# ============================================================

@app.get("/api/dashboard/stats")
async def dashboard_stats(days: int = 30, current_user: Dict[str, Any] = Depends(require_viewer_or_above)) -> Dict[str, Any]:
    """Get dashboard statistics for the given time period."""
    from mcp_server.evidence import list_evidence_runs
    from datetime import datetime, timedelta
    
    runs = list_evidence_runs()
    cutoff = datetime.now() - timedelta(days=days)
    
    # Filter runs within time period
    recent_runs = []
    for run in runs:
        try:
            started = datetime.fromisoformat(run['started_at'].replace('Z', '+00:00'))
            if started >= cutoff:
                recent_runs.append(run)
        except Exception:
            continue
    
    if not recent_runs:
        return {
            "total_runs": len(runs),
            "pass_rate": 0,
            "avg_duration": 0,
            "critical_failures": 0,
            "trend": {"labels": [], "pass_rates": []},
            "failure_categories": {"labels": [], "values": []}
        }
    
    # Total runs (all time)
    total_runs = len(runs)
    
    # Pass rate
    completed = [r for r in recent_runs if r['status'] == 'done']
    passed = [r for r in completed if r['verdict'] == 'PASS']
    pass_rate = round(len(passed) / len(completed) * 100) if completed else 0
    
    # Average duration
    durations = []
    for r in completed:
        try:
            if r['finished_at'] and r['started_at']:
                start = datetime.fromisoformat(r['started_at'].replace('Z', '+00:00'))
                end = datetime.fromisoformat(r['finished_at'].replace('Z', '+00:00'))
                durations.append((end - start).total_seconds())
        except Exception:
            continue
    avg_duration = round(sum(durations) / len(durations), 1) if durations else 0
    
    # Critical failures (FAIL verdicts)
    critical_failures = len([r for r in completed if r['verdict'] == 'FAIL'])
    
    # Trend data (daily pass rate for last 30 days)
    trend_labels = []
    trend_pass_rates = []
    for i in range(days - 1, -1, -1):
        day_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=i)
        day_end = day_start + timedelta(days=1)
        day_label = day_start.strftime('%b %d')
        
        day_runs = [r for r in recent_runs 
                    if datetime.fromisoformat(r['started_at'].replace('Z', '+00:00')) >= day_start
                    and datetime.fromisoformat(r['started_at'].replace('Z', '+00:00')) < day_end
                    and r['status'] == 'done']
        
        if day_runs:
            day_passed = len([r for r in day_runs if r['verdict'] == 'PASS'])
            day_rate = round(day_passed / len(day_runs) * 100)
        else:
            day_rate = None  # No data for this day
        
        trend_labels.append(day_label)
        trend_pass_rates.append(day_rate)
    
    # Failure categories
    fail_runs = [r for r in completed if r['verdict'] == 'FAIL']
    categories = {}
    for r in fail_runs:
        # Simple categorization based on prompt
        prompt = r.get('prompt', '').lower()
        if 'register' in prompt:
            cat = 'Register API'
        elif 'login' in prompt and 'wrong' in prompt:
            cat = 'Invalid Login'
        elif 'login' in prompt:
            cat = 'Login API'
        elif 'user' in prompt and 'get' in prompt:
            cat = 'Protected Endpoint'
        else:
            cat = 'Other'
        categories[cat] = categories.get(cat, 0) + 1
    
    return {
        "total_runs": total_runs,
        "pass_rate": pass_rate,
        "avg_duration": avg_duration,
        "critical_failures": critical_failures,
        "trend": {"labels": trend_labels, "pass_rates": trend_pass_rates},
        "failure_categories": {"labels": list(categories.keys()), "values": list(categories.values())}
    }


@app.get("/api/dashboard/recent")
async def dashboard_recent(limit: int = 10, current_user: Dict[str, Any] = Depends(require_viewer_or_above)) -> List[Dict[str, Any]]:
    """Get recent runs for the dashboard table."""
    from mcp_server.evidence import list_evidence_runs
    runs = list_evidence_runs()
    return runs[:limit]


# ============================================================
# Test Suite Endpoints
# ============================================================

@app.get("/admin/test-suite/{app}")
async def get_test_suite(app: str, current_user: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    """Get generated test suite for an app. Requires admin role."""
    gen_dir = ROOT / "apps" / app / "generated"
    suite_file = gen_dir / "test_suite.json"
    
    if not suite_file.exists():
        raise HTTPException(status_code=404, detail="Test suite not found. Generate it first.")
    
    with suite_file.open() as f:
        return json.load(f)


@app.post("/admin/test-suite/{app}/generate")
async def generate_test_suite(app: str, current_user: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    """Generate test suite from OpenAPI spec. Requires admin role."""
    try:
        import subprocess
        import sys
        
        result = subprocess.run([
            sys.executable, "-m", "generator.test_generator", app
        ], cwd=str(ROOT), capture_output=True, text=True, timeout=60)
        
        if result.returncode != 0:
            raise HTTPException(status_code=500, detail=f"Generator failed: {result.stderr}")
        
        # Load and return the generated suite
        gen_dir = ROOT / "apps" / app / "generated"
        suite_file = gen_dir / "test_suite.json"
        with suite_file.open() as f:
            suite = json.load(f)
        
        return {"status": "generated", "test_cases_count": len(suite.get("test_cases", [])), "suite": suite}
    
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/admin/test-suite/{app}/run")
async def run_test_suite(
    app: str, 
    background_tasks: BackgroundTasks,
    current_user: Dict[str, Any] = Depends(require_admin)
) -> Dict[str, Any]:
    """Run all test cases in the suite sequentially. Requires admin role."""
    # Load test suite
    gen_dir = ROOT / "apps" / app / "generated"
    suite_file = gen_dir / "test_suite.json"
    
    if not suite_file.exists():
        raise HTTPException(status_code=404, detail="Test suite not found. Generate it first.")
    
    with suite_file.open() as f:
        suite = json.load(f)
    
    test_cases = suite.get("test_cases", [])
    if not test_cases:
        raise HTTPException(status_code=400, detail="No test cases in suite")
    
    run_ids = []
    
    for tc in test_cases:
        run_id = f"suite_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
        
        # Create initial evidence
        from mcp_server.evidence import save_evidence_data
        evidence = {
            "run_id": run_id,
            "prompt": f"[Test Suite] {tc['name']}",
            "started_at": datetime.now().isoformat(timespec='seconds'),
            "finished_at": None,
            "status": "running",
            "steps": [],
            "ai_summary": "",
            "verdict": None,
            "test_suite": True,
            "test_case_id": tc["id"]
        }
        save_evidence_data(evidence)
        
        # Build prompt for this test case
        prompt = build_test_case_prompt(tc, app)
        
        # Run in background via opencode (like single test /run)
        background_tasks.add_task(run_opencode_in_background, run_id, prompt)
        run_ids.append(run_id)
    
    return {"status": "started", "run_ids": run_ids, "total": len(run_ids)}


def build_test_case_prompt(test_case: Dict[str, Any], app: str) -> str:
    """Build a prompt for opencode to execute a test case."""
    steps = test_case.get("steps", [])
    
    # Build a detailed prompt for the AI agent
    prompt = f"""Execute the test case: {test_case['name']}

Description: {test_case['description']}
Endpoint: {test_case['endpoint']}
Type: {test_case['type']}

Follow these steps exactly:
"""
    
    for i, step in enumerate(steps, 1):
        action = step.get("action")
        if action == "call_api":
            method = step.get("method", "")
            path = step.get("path", "")
            body = step.get("body_template")
            headers = step.get("headers", {})
            prompt += f"\n{i}. Call {method} {path}"
            if body:
                prompt += f" with body: {json.dumps(body)}"
            if headers:
                prompt += f" with headers: {json.dumps(headers)}"
        elif action == "verify_status":
            expected = step.get("expected")
            prompt += f"\n{i}. Verify response status is {expected}"
        elif action == "run_db_query":
            sql = step.get("sql_template")
            verify = step.get("verify", {})
            prompt += f"\n{i}. Run DB query: {sql}"
            if verify:
                prompt += f" and verify: {json.dumps(verify)}"
        elif action == "extract":
            field = step.get("field")
            save_as = step.get("save_as")
            from_ = step.get("from", "response")
            prompt += f"\n{i}. Extract {field} from {from_} and save as {save_as}"
    
    prompt += """

Follow AGENTS.md instructions exactly:
- Use unique emails like autotest_<timestamp>@test.com
- Use password Test@1234
- After API calls that change data, verify with run_db_query
- For auth endpoints, login first and use the token
- Call save_evidence_tool with summary and verdict at the end
- Verdict is PASS only if every check passed
"""
    return prompt


# ============================================================
# Compliance Endpoints
# ============================================================

@app.get("/admin/compliance/verify/{run_id}")
async def compliance_verify(run_id: str, current_user: Dict[str, Any] = Depends(require_admin)) -> Dict[str, Any]:
    """Verify evidence integrity against hash index. Requires admin role."""
    from mcp_server.evidence import verify_evidence_integrity
    result = verify_evidence_integrity(run_id)
    _write_audit_log("integrity_verified", run_id, current_user.get("username"), {"valid": result.get("valid")})
    return result


@app.get("/admin/compliance/audit-log")
async def compliance_audit_log(limit: int = 100, current_user: Dict[str, Any] = Depends(require_admin)) -> List[Dict[str, Any]]:
    """Get audit log entries. Requires admin role."""
    from mcp_server.evidence import get_audit_log
    return get_audit_log(limit)


# Need to import _write_audit_log
from mcp_server.evidence import _write_audit_log


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=9000, reload=True)