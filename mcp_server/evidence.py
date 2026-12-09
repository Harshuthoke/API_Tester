"""
Evidence Logging - Automatic logging of all tool calls with masking of secrets.
"""

import hashlib
import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from copy import deepcopy

ROOT = Path(__file__).parent.parent
EVIDENCE_DIR = ROOT / "evidence"
CURRENT_RUN_FILE = EVIDENCE_DIR / ".current_run"
HASH_INDEX_FILE = EVIDENCE_DIR / ".hash_index.json"
AUDIT_LOG_FILE = EVIDENCE_DIR / "audit.log.jsonl"

# Thread-local storage for run_id
_thread_local = threading.local()


def get_run_id() -> str:
    """Get the current run_id from .current_run file or thread local."""
    # First check thread local (set by backend when starting a run)
    if hasattr(_thread_local, 'run_id'):
        return _thread_local.run_id
    
    # Fall back to reading .current_run file
    if CURRENT_RUN_FILE.exists():
        try:
            run_id = CURRENT_RUN_FILE.read_text().strip()
            if run_id:
                return run_id
        except Exception:
            pass
    
    # Manual mode: create a run_id
    return f"manual_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def set_run_id(run_id: str) -> None:
    """Set the run_id for the current thread and write to .current_run."""
    _thread_local.run_id = run_id
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    CURRENT_RUN_FILE.write_text(run_id)


def clear_run_id() -> None:
    """Clear the run_id."""
    if hasattr(_thread_local, 'run_id'):
        del _thread_local.run_id
    if CURRENT_RUN_FILE.exists():
        CURRENT_RUN_FILE.unlink()


def get_evidence_path(run_id: str) -> Path:
    """Get the evidence file path for a run_id."""
    return EVIDENCE_DIR / f"{run_id}.json"


def load_evidence(run_id: str) -> Dict[str, Any]:
    """Load evidence from file, or create new structure."""
    path = get_evidence_path(run_id)
    if path.exists():
        try:
            with path.open() as f:
                return json.load(f)
        except Exception:
            pass
    
    return {
        "run_id": run_id,
        "prompt": "",
        "started_at": datetime.now().isoformat(timespec='seconds'),
        "finished_at": None,
        "status": "running",
        "steps": [],
        "ai_summary": "",
        "verdict": None
    }


def _compute_hash(data: Dict[str, Any]) -> str:
    """Compute SHA-256 hash of evidence data."""
    json_bytes = json.dumps(data, sort_keys=True, default=str).encode()
    return hashlib.sha256(json_bytes).hexdigest()


def _load_hash_index() -> Dict[str, Any]:
    """Load hash index from file."""
    if HASH_INDEX_FILE.exists():
        try:
            with HASH_INDEX_FILE.open() as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _save_hash_index(index: Dict[str, Any]) -> None:
    """Save hash index to file."""
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    with HASH_INDEX_FILE.open('w') as f:
        json.dump(index, f, indent=2)


def _write_audit_log(event: str, run_id: str, user: str = "system", details: Optional[Dict] = None) -> None:
    """Write audit log entry (append-only JSONL)."""
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "event": event,
        "run_id": run_id,
        "user": user,
        "timestamp": datetime.now().isoformat(timespec='seconds'),
        "details": details or {}
    }
    with AUDIT_LOG_FILE.open('a') as f:
        f.write(json.dumps(entry) + '\n')


def save_evidence_data(evidence: Dict[str, Any]) -> None:
    """Save evidence to file and update hash index."""
    path = get_evidence_path(evidence["run_id"])
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    with path.open('w') as f:
        json.dump(evidence, f, indent=2, default=str)
    
    # Update hash index
    evidence_hash = _compute_hash(evidence)
    index = _load_hash_index()
    index[evidence["run_id"]] = {
        "hash": evidence_hash,
        "timestamp": datetime.now().isoformat(timespec='seconds'),
        "size": path.stat().st_size
    }
    _save_hash_index(index)


def mask_secrets(obj: Any) -> Any:
    """
    Recursively mask secrets in dicts/lists.
    Masks: Authorization headers, token fields, password_hash fields.
    """
    if isinstance(obj, dict):
        result = {}
        for key, value in obj.items():
            key_lower = key.lower()
            if key_lower == 'authorization' and isinstance(value, str):
                # Mask Authorization header: "Bearer abc123..." -> "Bearer abc123..."
                if value.startswith('Bearer '):
                    token = value[7:]
                    if len(token) > 6:
                        result[key] = f"Bearer {token[:6]}..."
                    else:
                        result[key] = "Bearer ***"
                else:
                    result[key] = "***"
            elif 'token' in key_lower and isinstance(value, str) and len(value) > 6:
                # Mask token fields
                result[key] = value[:6] + "..."
            elif 'password' in key_lower and isinstance(value, str):
                # Mask password/hash fields
                result[key] = "***MASKED***"
            else:
                result[key] = mask_secrets(value)
        return result
    elif isinstance(obj, list):
        return [mask_secrets(item) for item in obj]
    else:
        return obj


def log_step(
    tool_name: str,
    request: Dict[str, Any],
    response: Any,
    duration_ms: float,
    step_number: Optional[int] = None
) -> None:
    """
    Automatically log a tool call as an evidence step.
    Call this from each tool after execution.
    """
    run_id = get_run_id()
    evidence = load_evidence(run_id)
    
    # Determine step number
    if step_number is None:
        step_number = len(evidence["steps"]) + 1
    
    # Mask secrets in request/response for evidence
    masked_request = mask_secrets(deepcopy(request))
    masked_response = mask_secrets(deepcopy(response))
    
    step = {
        "step": step_number,
        "timestamp": datetime.now().isoformat(timespec='seconds'),
        "tool": tool_name,
        "request": masked_request,
        "response": masked_response,
        "duration_ms": round(duration_ms, 2)
    }
    
    evidence["steps"].append(step)
    save_evidence_data(evidence)


def update_evidence_prompt(prompt: str) -> None:
    """Update the prompt in the evidence file."""
    run_id = get_run_id()
    evidence = load_evidence(run_id)
    evidence["prompt"] = prompt
    save_evidence_data(evidence)
    _write_audit_log("run_created", run_id, details={"prompt": prompt})


def verify_evidence_integrity(run_id: str) -> Dict[str, Any]:
    """Verify evidence file integrity against hash index."""
    path = get_evidence_path(run_id)
    if not path.exists():
        return {"valid": False, "error": "Evidence file not found", "run_id": run_id}
    
    try:
        with path.open() as f:
            evidence = json.load(f)
    except Exception as e:
        return {"valid": False, "error": f"Failed to load evidence: {e}", "run_id": run_id}
    
    current_hash = _compute_hash(evidence)
    index = _load_hash_index()
    stored = index.get(run_id)
    
    if not stored:
        return {"valid": False, "error": "No hash record found", "run_id": run_id, "current_hash": current_hash}
    
    valid = current_hash == stored["hash"]
    return {
        "valid": valid,
        "run_id": run_id,
        "current_hash": current_hash,
        "stored_hash": stored["hash"],
        "stored_timestamp": stored.get("timestamp"),
        "stored_size": stored.get("size"),
        "current_size": path.stat().st_size
    }


def get_audit_log(limit: int = 100) -> List[Dict[str, Any]]:
    """Get recent audit log entries."""
    if not AUDIT_LOG_FILE.exists():
        return []
    
    entries = []
    with AUDIT_LOG_FILE.open() as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    entries.append(json.loads(line))
                except Exception:
                    pass
    
    return entries[-limit:]


def finish_evidence(summary: str, verdict: str) -> None:
    """
    Called by save_evidence tool to store AI summary and verdict.
    verdict must be "PASS" or "FAIL".
    """
    run_id = get_run_id()
    evidence = load_evidence(run_id)
    evidence["finished_at"] = datetime.now().isoformat(timespec='seconds')
    evidence["status"] = "done"
    evidence["ai_summary"] = summary
    evidence["verdict"] = verdict.upper()
    save_evidence_data(evidence)
    _write_audit_log("run_completed", run_id, details={"verdict": verdict.upper()})
    clear_run_id()


def error_evidence(error: str) -> None:
    """Mark evidence as error."""
    run_id = get_run_id()
    evidence = load_evidence(run_id)
    evidence["finished_at"] = datetime.now().isoformat(timespec='seconds')
    evidence["status"] = "error"
    evidence["ai_summary"] = f"Error: {error}"
    evidence["verdict"] = "FAIL"
    save_evidence_data(evidence)
    _write_audit_log("run_error", run_id, details={"error": error})
    clear_run_id()


def list_evidence_runs() -> List[Dict[str, Any]]:
    """List all evidence runs for the UI history."""
    runs = []
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    for path in sorted(EVIDENCE_DIR.glob("*.json"), reverse=True):
        if path.name == ".current_run":
            continue
        try:
            with path.open() as f:
                data = json.load(f)
            runs.append({
                "run_id": data.get("run_id"),
                "prompt": data.get("prompt", "")[:100],
                "verdict": data.get("verdict"),
                "started_at": data.get("started_at"),
                "finished_at": data.get("finished_at"),
                "status": data.get("status"),
                "step_count": len(data.get("steps", []))
            })
        except Exception:
            pass
    return runs


def get_evidence_for_ui(run_id: str) -> Optional[Dict[str, Any]]:
    """Get evidence formatted for UI display."""
    path = get_evidence_path(run_id)
    if not path.exists():
        return None
    try:
        with path.open() as f:
            return json.load(f)
    except Exception:
        return None


def generate_html_report(run_id: str) -> str:
    """Generate a standalone HTML report for download."""
    evidence = get_evidence_for_ui(run_id)
    if not evidence:
        return "<html><body>Run not found</body></html>"
    
    html = f"""<!DOCTYPE html>
<html>
<head>
    <title>Evidence Report - {run_id}</title>
    <style>
        body {{ font-family: system-ui, sans-serif; max-width: 1000px; margin: 2rem auto; padding: 0 1rem; }}
        .badge {{ padding: 0.25rem 0.75rem; border-radius: 9999px; font-weight: bold; display: inline-block; }}
        .badge-pass {{ background: #dcfce7; color: #166534; }}
        .badge-fail {{ background: #fee2e2; color: #991b1b; }}
        .badge-running {{ background: #fef3c7; color: #92400e; }}
        .step {{ border: 1px solid #e5e7eb; border-radius: 8px; padding: 1rem; margin: 1rem 0; }}
        .step-header {{ display: flex; justify-content: space-between; margin-bottom: 0.5rem; }}
        .tool-name {{ font-weight: bold; color: #1f2937; }}
        .duration {{ color: #6b7280; font-size: 0.875rem; }}
        pre {{ background: #f9fafb; padding: 0.75rem; border-radius: 4px; overflow: auto; font-size: 0.875rem; }}
        .request, .response {{ margin-top: 0.5rem; }}
        .label {{ font-weight: bold; color: #374151; margin-bottom: 0.25rem; display: block; }}
        .verify-label {{ color: #6b7280; font-style: italic; margin-top: 1rem; }}
    </style>
</head>
<body>
    <h1>Evidence Report</h1>
    <div>
        <strong>Run ID:</strong> {evidence['run_id']}<br>
        <strong>Prompt:</strong> {evidence['prompt']}<br>
        <strong>Started:</strong> {evidence['started_at']}<br>
        <strong>Status:</strong> <span class="badge badge-{evidence['status'].lower()}">{evidence['status'].upper()}</span>
        {f"<br><strong>Verdict:</strong> <span class='badge badge-{evidence['verdict'].lower()}'>{evidence['verdict']}</span>" if evidence.get('verdict') else ""}
    </div>
    
    <h2>Recorded Steps (Trusted Evidence)</h2>
"""
    
    for step in evidence.get("steps", []):
        req = step.get("request", {})
        resp = step.get("response", {})
        
        html += f"""
    <div class="step">
        <div class="step-header">
            <span class="tool-name">Step {step['step']}: {step['tool']}</span>
            <span class="duration">{step['duration_ms']} ms</span>
        </div>
        <div class="request">
            <span class="label">Request:</span>
            <pre>{json.dumps(req, indent=2, default=str)}</pre>
        </div>
        <div class="response">
            <span class="label">Response:</span>
            <pre>{json.dumps(resp, indent=2, default=str)}</pre>
        </div>
    </div>
"""
    
    if evidence.get("ai_summary"):
        html += f"""
    <h2>AI Summary</h2>
    <div class="verify-label">⚠️ AI-written summary: verify against the recorded steps above</div>
    <pre>{evidence['ai_summary']}</pre>
"""
    
    html += """
</body>
</html>"""
    return html