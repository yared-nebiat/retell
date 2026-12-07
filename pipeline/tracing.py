"""Traces: one JSON document per run, saved to traces/<run_id>.json and the traces table."""

import json
import subprocess
import uuid
from datetime import datetime, timezone

import db
from config import PROJECT_ROOT, project_path

# Config values shown first wherever a trace is summarized (trace viewer, evidence export).
FLAG_KEYS = ("FILLER_CLASSIFIER_ENABLED", "VERIFICATION_ENABLED", "DEEPGRAM_FILLER_WORDS", "WPM_INCLUDES_FILLERS",
             "DEMO_MODE", "SIMULATE_TRANSCRIPTION_FAILURE", "SIMULATE_LLM_FAILURE", "LLM_MAX_RETRIES",
             "LLM_TEMPERATURE", "PAUSE_THRESHOLD_SEC", "MIN_DURATION_SEC", "MIN_WORDS")


def new_run_id():
    """Readable, sortable id like 20261125-142233-a1b2c3 (local time + random suffix)."""
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def git_commit():
    """Current commit hash, with '-dirty' if tracked files have uncommitted changes."""
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=PROJECT_ROOT,
                                capture_output=True, text=True, check=True).stdout.strip()
        changes = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"],
                                 cwd=PROJECT_ROOT, capture_output=True, text=True,
                                 check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return commit + ("-dirty" if changes else "")


def start_trace(cfg, kind, reading_id=None, tag=None):
    """A new, empty trace. Stages append their records to trace["stages"]."""
    return {
        "run_id": new_run_id(),
        "kind": kind,  # e.g. "extract_key_points"
        "created_at": utc_now(),
        "reading_id": reading_id,
        "attempt_number": None,
        "tag": tag,
        "status": None,
        "git_commit": git_commit(),
        "models": {"gemini": cfg.GEMINI_MODEL, "deepgram": cfg.DEEPGRAM_MODEL},
        "prompt_versions": {},
        "config": cfg.to_dict(),
        "stages": [],
        "result": None,
    }


def save_trace(cfg, trace):
    """Write the trace to traces/<run_id>.json and to the traces table."""
    traces_dir = project_path(cfg.TRACES_DIR)
    traces_dir.mkdir(parents=True, exist_ok=True)
    trace_json = json.dumps(trace, indent=2, ensure_ascii=False)
    (traces_dir / f"{trace['run_id']}.json").write_text(trace_json, encoding="utf-8")

    db_file = project_path(cfg.DB_PATH)
    db.init_db(db_file)  # creates the tables if needed (e.g. a CLI run before the app ever started)
    with db.session(db_file) as conn:
        conn.execute(
            "INSERT INTO traces (run_id, created_at, reading_id, attempt_number, tag, status, trace_json)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (trace["run_id"], trace["created_at"], trace["reading_id"],
             trace["attempt_number"], trace["tag"], trace["status"], trace_json),
        )
