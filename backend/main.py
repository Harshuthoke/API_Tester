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

from fastapi import BackgroundTasks, FastAPI, Form, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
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

ROOT = Path(__file__).parent.parent
EVIDENCE_DIR = ROOT / "evidence"
UI_DIR = ROOT / "ui"

app = FastAPI(title="API Tester Backend", version="1.0.0")

# Serve UI at root
app.mount("/static", StaticFiles(directory=str(UI_DIR)), name="static")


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
async def run_test(request: RunRequest, background_tasks: BackgroundTasks) -> RunResponse:
    """Start a test run with the given prompt."""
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
async def get_run(run_id: str) -> Dict[str, Any]:
    """Get current evidence for a run."""
    evidence = get_evidence_for_ui(run_id)
    if not evidence:
        raise HTTPException(status_code=404, detail="Run not found")
    return evidence


@app.get("/runs")
async def list_runs() -> List[Dict[str, Any]]:
    """List all past runs."""
    return list_evidence_runs()


@app.post("/admin/refresh/{app}")
async def admin_refresh(app: str, x_admin_token: str = Header(None)) -> Dict[str, Any]:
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


@app.get("/runs/{run_id}/download")
async def download_report(run_id: str) -> HTMLResponse:
    """Download standalone HTML report for a run."""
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


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=9000, reload=True)