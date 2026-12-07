"""Loading traces and preparing them for the trace viewer page (/trace/{run_id}).

Traces are read from the database first. If a run isn't there (e.g. a trace copied
into evidence/traces/ from a scratch run), the JSON file is read from TRACES_DIR or
evidence/traces/ instead, so every evidence trace can be shown in the viewer too.
"""

import json
import re
from pathlib import Path

import db
from config import PROJECT_ROOT, project_path
from pipeline.tracing import FLAG_KEYS

EVIDENCE_TRACES_DIR = "evidence/traces"
RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")  # also stops paths like ../x

# Stage fields shown in their own sections, in this order. Any other field is listed under "Other fields".
SHOWN_FIELDS = ("inputs", "request_params", "prompt", "raw_output", "parsed_output")
SUMMARY_FIELDS = ("stage", "prompt_version", "duration_sec", "error", "warnings", "retries", "skipped", "reason")


def trace_dirs(cfg):
    return [project_path(cfg.TRACES_DIR), project_path(EVIDENCE_TRACES_DIR)]


def load_trace(cfg, run_id):
    """Return (trace, source) or (None, None). source is "database" or the file path."""
    if not RUN_ID_PATTERN.match(run_id):
        return None, None
    with db.session(project_path(cfg.DB_PATH)) as conn:
        trace = db.get_trace(conn, run_id)
    if trace is not None:
        return trace, "database"
    for directory in trace_dirs(cfg):
        path = Path(directory) / f"{run_id}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8")), display_path(path)
    return None, None


def display_path(path):
    """Project-relative path when possible (shorter, and no user folder on screen)."""
    try:
        return Path(path).resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(path)


def evidence_trace_ids(cfg):
    """Run ids of the trace files in evidence/traces/, newest first."""
    folder = project_path(EVIDENCE_TRACES_DIR)
    return sorted((p.stem for p in folder.glob("*.json")), reverse=True) if folder.exists() else []


def pretty(value):
    """Readable text for any trace value. JSON text (e.g. Gemini's raw output) is re-indented."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return value
        if isinstance(value, str):
            return value
    return json.dumps(value, indent=2, ensure_ascii=False)


def stage_result(stage):
    """(label, css class) for the one-line stage summary."""
    if stage.get("skipped"):
        return f"skipped: {stage.get('reason')}", "skipped"
    if stage.get("error"):
        return "error", "bad"
    if stage.get("warnings"):
        return f"ok, {len(stage['warnings'])} warning(s)", "warn"
    return "ok", "ok"


def stage_view(number, stage):
    label, css = stage_result(stage)
    parsed = stage.get("parsed_output") if isinstance(stage.get("parsed_output"), dict) else {}
    return {
        "number": number,
        "name": stage["stage"],
        "is_llm": "prompt_version" in stage,
        "prompt_version": stage.get("prompt_version"),
        "seconds": stage.get("duration_sec"),
        "result": label,
        "css": css,
        "error": stage.get("error"),
        "reason": stage.get("reason"),
        "warnings": stage.get("warnings") or [],
        "retries": stage.get("retries") or [],
        # Shown as tables, because they are what you explain about these stages:
        "classifier_decisions": parsed.get("decisions") if stage["stage"] == "classify_fillers" else None,
        "verify_changes": parsed.get("changes") if stage["stage"] == "verify" else None,
        "fields": [(name, pretty(stage[name])) for name in SHOWN_FIELDS if stage.get(name) is not None],
        "other_fields": [(name, pretty(value)) for name, value in stage.items()
                         if name not in SHOWN_FIELDS and name not in SUMMARY_FIELDS],
    }


def trace_view(trace):
    """Everything the template needs, prepared here so the template stays simple."""
    config = trace.get("config", {})
    stages = [stage_view(n, s) for n, s in enumerate(trace.get("stages", []), start=1)]
    llm_seconds = sum(s["seconds"] or 0 for s in stages if s["is_llm"])
    return {
        "trace": trace,
        "result": trace.get("result") or {},
        "result_text": pretty(trace.get("result")),
        "flags": [(k, config[k]) for k in FLAG_KEYS if k in config],
        "config": sorted(config.items()),
        "stages": stages,
        "stage_seconds": round(sum(s["seconds"] or 0 for s in stages), 2),
        "llm_seconds": round(llm_seconds, 2),
    }
