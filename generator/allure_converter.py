#!/usr/bin/env python3
"""
Allure Converter - Convert evidence JSON files to Allure 2.x result format.

Usage:
    python -m generator.allure_converter payments
    python -m generator.allure_converter payments --output allure-results
    python -m generator.allure_converter payments --run-id run_20261204_...
"""

import argparse
import json
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

# Add project root to path
ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

EVIDENCE_DIR = ROOT / "evidence"
DEFAULT_OUTPUT_DIR = ROOT / "allure-results"


def load_evidence_files(run_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Load evidence files from evidence directory."""
    evidence_files = []
    
    if run_id:
        path = EVIDENCE_DIR / f"{run_id}.json"
        if path.exists():
            with path.open() as f:
                evidence_files.append(json.load(f))
        else:
            print(f"Warning: Run {run_id} not found")
    else:
        for path in sorted(EVIDENCE_DIR.glob("*.json")):
            if path.name.startswith("."):
                continue
            try:
                with path.open() as f:
                    evidence_files.append(json.load(f))
            except Exception as e:
                print(f"Warning: Failed to load {path}: {e}")
    
    return evidence_files


def parse_iso_timestamp(ts: str) -> int:
    """Parse ISO timestamp to milliseconds since epoch."""
    try:
        dt = datetime.fromisoformat(ts.replace('Z', '+00:00'))
        return int(dt.timestamp() * 1000)
    except Exception:
        return int(datetime.now().timestamp() * 1000)


def map_verdict_to_status(verdict: Optional[str]) -> str:
    """Map evidence verdict to Allure status."""
    if verdict is None:
        return "broken"
    verdict_lower = verdict.lower()
    if verdict_lower == "pass":
        return "passed"
    elif verdict_lower == "fail":
        return "failed"
    elif verdict_lower == "error":
        return "broken"
    return "broken"


def create_step_result(step: Dict[str, Any], step_index: int) -> Dict[str, Any]:
    """Convert evidence step to Allure step format."""
    start_time = parse_iso_timestamp(step.get('timestamp', ''))
    duration = int(step.get('duration_ms', 0))
    
    step_result = {
        "name": f"Step {step.get('step', step_index)}: {step.get('tool', 'unknown')}",
        "start": start_time,
        "stop": start_time + duration,
        "status": "passed",
        "steps": [],
        "attachments": [],
        "parameters": []
    }
    
    # Add request as attachment
    request = step.get('request', {})
    if request:
        step_result["attachments"].append({
            "name": "Request",
            "type": "application/json",
            "content": json.dumps(request, indent=2, default=str)
        })
    
    # Add response as attachment
    response = step.get('response', {})
    if response:
        step_result["attachments"].append({
            "name": "Response",
            "type": "application/json",
            "content": json.dumps(response, indent=2, default=str)
        })
    
    # Check for error in response
    if isinstance(response, dict) and response.get('error'):
        step_result["status"] = "failed"
        step_result["statusDetails"] = {
            "message": response.get('error', 'Unknown error'),
            "trace": response.get('error', '')
        }
    
    return step_result


def create_test_result(evidence: Dict[str, Any]) -> Dict[str, Any]:
    """Convert evidence to Allure test result format."""
    run_id = evidence.get('run_id', str(uuid.uuid4()))
    prompt = evidence.get('prompt', 'Unknown test')
    verdict = evidence.get('verdict')
    started_at = evidence.get('started_at')
    finished_at = evidence.get('finished_at')
    steps = evidence.get('steps', [])
    ai_summary = evidence.get('ai_summary', '')
    
    # Parse timestamps
    start_time = parse_iso_timestamp(started_at) if started_at else int(datetime.now().timestamp() * 1000)
    stop_time = parse_iso_timestamp(finished_at) if finished_at else int(datetime.now().timestamp() * 1000)
    
    # Create labels
    labels = [
        {"name": "framework", "value": "api-tester"},
        {"name": "language", "value": "python"},
        {"name": "thread", "value": "main"},
    ]
    
    # Add feature labels based on prompt content
    prompt_lower = prompt.lower()
    if "register" in prompt_lower:
        labels.append({"name": "feature", "value": "register"})
    if "login" in prompt_lower:
        labels.append({"name": "feature", "value": "login"})
    if "user" in prompt_lower and "get" in prompt_lower:
        labels.append({"name": "feature", "value": "get-user"})
    if "wrong password" in prompt_lower or "invalid" in prompt_lower:
        labels.append({"name": "test-type", "value": "negative"})
    else:
        labels.append({"name": "test-type", "value": "positive"})
    
    # Create test result
    test_result = {
        "uuid": run_id,
        "historyId": run_id,
        "name": prompt[:200],
        "fullName": f"API Test: {prompt}",
        "labels": labels,
        "links": [],
        "parameters": [],
        "steps": [],
        "start": start_time,
        "stop": stop_time,
        "status": map_verdict_to_status(verdict),
        "statusDetails": None,
        "description": ai_summary or prompt,
        "descriptionHtml": None
    }
    
    # Add steps
    for i, step in enumerate(steps):
        step_result = create_step_result(step, i + 1)
        test_result["steps"].append(step_result)
    
    return test_result


def write_allure_result(test_result: Dict[str, Any], output_dir: Path) -> None:
    """Write a single test result to Allure results directory."""
    output_dir.mkdir(parents=True, exist_ok=True)
    file_path = output_dir / f"{test_result['uuid']}-result.json"
    with file_path.open('w') as f:
        json.dump(test_result, f, indent=2)


def write_allure_container(test_results: List[Dict[str, Any]], output_dir: Path) -> None:
    """Write Allure container file (for grouping)."""
    # Create a container for the test run
    container = {
        "uuid": str(uuid.uuid4()),
        "name": "API Test Suite",
        "children": [tr["uuid"] for tr in test_results],
        "befores": [],
        "afters": [],
        "start": min(tr["start"] for tr in test_results) if test_results else int(datetime.now().timestamp() * 1000),
        "stop": max(tr["stop"] for tr in test_results) if test_results else int(datetime.now().timestamp() * 1000)
    }
    file_path = output_dir / f"{container['uuid']}-container.json"
    with file_path.open('w') as f:
        json.dump(container, f, indent=2)


def convert_evidence_to_allure(
    app: str,
    output_dir: Path,
    run_id: Optional[str] = None,
    clean: bool = True
) -> int:
    """Main conversion function."""
    output_dir = Path(output_dir)
    
    if clean and output_dir.exists():
        import shutil
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # Load evidence files
    evidence_files = load_evidence_files(run_id)
    
    if not evidence_files:
        print("No evidence files found")
        return 0
    
    print(f"Converting {len(evidence_files)} evidence file(s) to Allure format...")
    
    test_results = []
    converted = 0
    for evidence in evidence_files:
        try:
            test_result = create_test_result(evidence)
            write_allure_result(test_result, output_dir)
            test_results.append(test_result)
            converted += 1
            print(f"  [OK] {evidence.get('run_id', 'unknown')}")
        except Exception as e:
            print(f"  [FAIL] Failed to convert {evidence.get('run_id', 'unknown')}: {e}")
    
    # Write container file
    if test_results:
        write_allure_container(test_results, output_dir)
    
    print(f"\nConverted {converted} test result(s) to {output_dir}")
    return converted


def main():
    parser = argparse.ArgumentParser(description="Convert evidence to Allure format")
    parser.add_argument("app", help="App name (e.g., payments)")
    parser.add_argument("-o", "--output", default=str(DEFAULT_OUTPUT_DIR),
                        help=f"Output directory (default: {DEFAULT_OUTPUT_DIR})")
    parser.add_argument("-r", "--run-id", help="Specific run ID to convert")
    parser.add_argument("--no-clean", action="store_true", help="Don't clean output directory")
    
    args = parser.parse_args()
    
    output_dir = Path(args.output)
    if not output_dir.is_absolute():
        output_dir = ROOT / output_dir
    
    convert_evidence_to_allure(
        app=args.app,
        output_dir=output_dir,
        run_id=args.run_id,
        clean=not args.no_clean
    )


if __name__ == "__main__":
    main()