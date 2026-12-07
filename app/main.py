"""Retell web app.

Run from the project root:
    uvicorn app.main:app --reload

Pages:
    /                                  list of readings
    /review                            what's due now, coming up, and complete
    /readings/{id}/progress            two attempts side by side (default: first vs. latest)
    /readings/new                      paste-article form
    /readings/{id}                     student view (article only, key points hidden) + past attempts
    /readings/{id}/record              record (or upload) an explanation; runs the pipeline
    /attempts/{id}                     feedback for one attempt
    /dev/readings/{id}                 developer view (key points, versions, edit form, traces)
    /traces                            list of runs (traces), filterable by tag, status, kind
    /trace/{run_id}                    trace viewer: every stage with its input, prompt, and output
    /trace/{run_id}.json               the raw trace JSON
    /health                            health check
"""

import hashlib
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import db
from config import PROJECT_ROOT, load_config, project_path
from pipeline import tracing
from pipeline.extract_key_points import extract_key_points
from pipeline.key_points import check_key_points, hash_key_points, normalize_key_points
from pipeline.orchestrator import run_pipeline
from pipeline.schedule_next import first_due
from app import labels, progress, trace_view

APP_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=APP_DIR / "templates")
labels.register(templates)


@asynccontextmanager
async def lifespan(app):
    # Create the database and tables on startup.
    db.init_db(project_path(load_config().DB_PATH))
    yield


app = FastAPI(title="Retell", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")


def db_path(cfg):
    return project_path(cfg.DB_PATH)


def get_reading_or_404(conn, reading_id):
    reading = db.get_reading(conn, reading_id)
    if reading is None:
        raise HTTPException(status_code=404, detail=f"Reading {reading_id} not found")
    return reading


# --- Health -----------------------------------------------------------------

@app.get("/health")
def health():
    """Report whether the database is reachable and which API settings are present."""
    cfg = load_config()
    body = {
        "deepgram_key_set": bool(cfg.DEEPGRAM_API_KEY),
        "gemini_key_set": bool(cfg.GEMINI_API_KEY),
        "gemini_model": cfg.GEMINI_MODEL or None,
    }
    try:
        conn = db.connect(db_path(cfg))
        try:
            tables = [row["name"] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        finally:
            conn.close()
    except Exception as err:
        return JSONResponse(status_code=503,
                            content={"status": "error", "database": str(err), **body})
    return {"status": "ok", "database": "ok", "tables": tables, **body}


# --- Student pages ----------------------------------------------------------

@app.get("/")
def index(request: Request):
    cfg = load_config()
    with db.session(db_path(cfg)) as conn:
        readings = db.list_readings(conn)
    return templates.TemplateResponse(request, "index.html", {"readings": readings})


@app.get("/review")
def review_page(request: Request):
    """The review list: readings due now, coming up (soonest first), and complete."""
    cfg = load_config()
    with db.session(db_path(cfg)) as conn:
        readings = db.list_readings(conn)
        last = {r["id"]: (db.list_attempts(conn, r["id"]) or [None])[0] for r in readings}
    due = [r for r in readings if labels.is_due(r)]
    upcoming = sorted((r for r in readings if r["status"] != "complete" and not labels.is_due(r)),
                      key=lambda r: r["next_due_at"])
    complete = [r for r in readings if r["status"] == "complete"]
    return templates.TemplateResponse(request, "review.html", {
        "due": due, "upcoming": upcoming, "complete": complete, "last": last, "demo_mode": cfg.DEMO_MODE})


@app.get("/readings/new")
def new_reading_form(request: Request):
    return templates.TemplateResponse(request, "new_reading.html", {})


@app.post("/readings")
def add_reading(request: Request, title: str = Form(""), article: str = Form("")):
    """Stage 1 runs here: extract key points, then save the reading and its first version."""
    cfg = load_config()
    title, article = title.strip(), article.strip()

    def show_form_again(error, status_code, run_id=None):
        context = {"error": error, "title": title, "article": article, "run_id": run_id}
        return templates.TemplateResponse(request, "new_reading.html", context, status_code=status_code)

    if not title or not article:
        return show_form_again("Please give the reading a title and paste the article text.", 400)

    trace = tracing.start_trace(cfg, kind="extract_key_points")
    trace["prompt_versions"] = {"extract_key_points": cfg.PROMPT_EXTRACT_KEY_POINTS}
    key_points, stage = extract_key_points(article, cfg)
    trace["stages"].append(stage)

    if key_points is None:
        # Nothing is saved except the trace, so the failure can be inspected.
        trace["status"] = "error"
        tracing.save_trace(cfg, trace)
        return show_form_again(f"Couldn't extract key points: {stage['error']}", 502, trace["run_id"])

    version = hash_key_points(key_points)
    created_at = db.now()
    with db.session(db_path(cfg)) as conn:
        reading_id = db.create_reading(conn, title, article, created_at, first_due(created_at, cfg))
        db.save_key_point_version(conn, reading_id, key_points, version, source="extracted")

    trace["reading_id"] = reading_id
    trace["status"] = "ok"
    trace["result"] = {"key_point_version": version, "key_points": key_points}
    tracing.save_trace(cfg, trace)
    return RedirectResponse(f"/readings/{reading_id}", status_code=303)


@app.get("/readings/{reading_id}")
def student_reading(request: Request, reading_id: int):
    """What the student sees: the article, but not the key points."""
    cfg = load_config()
    with db.session(db_path(cfg)) as conn:
        reading = get_reading_or_404(conn, reading_id)
        attempts = db.list_attempts(conn, reading_id)
    feedback_attempts = [a for a in attempts if a["status"] == "feedback"]
    latest_schedule = feedback_attempts[0]["result"].get("schedule") if feedback_attempts else None
    return templates.TemplateResponse(request, "reading.html", {
        "reading": reading, "attempts": attempts, "schedule": latest_schedule,
        "can_compare": len(feedback_attempts) >= 2})


@app.get("/readings/{reading_id}/progress")
def progress_page(request: Request, reading_id: int, a: int | None = None, b: int | None = None):
    """Two feedback attempts side by side; a and b are attempt numbers (default: first vs. latest)."""
    cfg = load_config()
    with db.session(db_path(cfg)) as conn:
        reading = get_reading_or_404(conn, reading_id)
        attempts = [x for x in reversed(db.list_attempts(conn, reading_id)) if x["status"] == "feedback"]
    by_number = {x["attempt_number"]: x for x in attempts}
    context = {"reading": reading, "attempts": attempts, "comparison": None}
    if len(attempts) >= 2:
        first = by_number.get(a, attempts[0])
        second = by_number.get(b, attempts[-1])
        context.update(first=first, second=second, comparison=progress.compare(first, second, cfg))
    return templates.TemplateResponse(request, "progress.html", context)


@app.get("/readings/{reading_id}/record")
def record_page(request: Request, reading_id: int):
    """The recording page. The article is not shown: the student explains from memory."""
    cfg = load_config()
    with db.session(db_path(cfg)) as conn:
        reading = get_reading_or_404(conn, reading_id)
    return templates.TemplateResponse(request, "record.html", {"reading": reading})


def save_recording(cfg, audio_bytes, filename):
    """Save the audio under data/recordings, named by its content hash. Returns (path, sha256)."""
    sha256 = hashlib.sha256(audio_bytes).hexdigest()
    suffix = Path(filename or "").suffix.lower() or ".audio"
    folder = project_path(cfg.RECORDINGS_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{sha256[:16]}{suffix}"
    if not path.exists():
        path.write_bytes(audio_bytes)
    try:
        return str(path.relative_to(PROJECT_ROOT)), sha256
    except ValueError:  # recordings folder outside the project (e.g. in tests)
        return str(path), sha256


@app.post("/readings/{reading_id}/attempts")
def submit_attempt(reading_id: int, audio: UploadFile = File(...)):
    """Receive a recording, run the pipeline (stages 2-9), and store the attempt.

    Returns JSON {"url": ..., "status": ...}; the page then opens the feedback.
    Every submission is stored as an attempt, whatever its status, except a
    recording already submitted for this reading: that gets HTTP 409 and runs
    nothing (unless the earlier attempt ended in "error", so it can be retried).
    """
    cfg = load_config()
    audio_bytes = audio.file.read()
    if not audio_bytes:
        return JSONResponse(status_code=400, content={"error": "The recording is empty."})
    # Browsers send e.g. "audio/webm;codecs=opus"; Deepgram only needs "audio/webm".
    content_type = (audio.content_type or "application/octet-stream").split(";")[0].strip()

    audio_sha256 = hashlib.sha256(audio_bytes).hexdigest()
    with db.session(db_path(cfg)) as conn:
        reading = get_reading_or_404(conn, reading_id)
        duplicate = db.find_duplicate_attempt(conn, reading_id, audio_sha256)
        if duplicate:
            return JSONResponse(status_code=409, content={
                "error": f"You already submitted this exact recording ({labels.attempt_label(duplicate)}). "
                         "Record a new explanation to try again.",
                "url": f"/attempts/{duplicate['id']}"})
        key_points = db.get_key_points(conn, reading_id, reading["key_point_version"])
        attempt_number = db.next_attempt_number(conn, reading_id)
        history = db.attempt_history(conn, reading_id)

    audio_path, audio_sha256 = save_recording(cfg, audio_bytes, audio.filename)
    submitted_at = db.now()
    result = run_pipeline(
        cfg,
        article_text=reading["article_text"],
        key_points=key_points,
        key_point_version=reading["key_point_version"],
        audio_bytes=audio_bytes,
        audio_content_type=content_type,
        reading_id=reading_id,
        attempt_number=attempt_number,
        audio={"path": audio_path, "sha256": audio_sha256, "bytes": len(audio_bytes),
               "content_type": content_type, "filename": audio.filename},
        previous_attempts=history,
        now=submitted_at,
    )

    schedule = result["schedule"]
    with db.session(db_path(cfg)) as conn:
        attempt_id = db.create_attempt(conn, reading_id, attempt_number, result,
                                       audio_path, audio_sha256, submitted_at)
        if schedule:  # only feedback attempts move the schedule (decision 4)
            db.update_reading_schedule(conn, reading_id, schedule["next_due_at"], schedule["complete"])
    return {"url": f"/attempts/{attempt_id}", "status": result["status"]}


@app.get("/attempts/{attempt_id}")
def attempt_page(request: Request, attempt_id: int):
    """Feedback for one attempt (or the reason there is none)."""
    cfg = load_config()
    with db.session(db_path(cfg)) as conn:
        attempt = db.get_attempt(conn, attempt_id)
        if attempt is None:
            raise HTTPException(status_code=404, detail=f"Attempt {attempt_id} not found")
        reading = get_reading_or_404(conn, attempt["reading_id"])
    result = json.loads(attempt["result_json"])
    return templates.TemplateResponse(request, "attempt.html",
                                      {"attempt": attempt, "reading": reading, "result": result})


# --- Developer pages --------------------------------------------------------

def render_dev_page(request, reading_id, edit_text=None, error=None, status_code=200):
    cfg = load_config()
    with db.session(db_path(cfg)) as conn:
        reading = get_reading_or_404(conn, reading_id)
        key_points = db.get_key_points(conn, reading_id, reading["key_point_version"]) or []
        versions = db.list_key_point_versions(conn, reading_id)
        traces = db.list_traces_for_reading(conn, reading_id)

    if edit_text is None:
        edit_text = json.dumps(key_points, indent=2, ensure_ascii=False)
    context = {
        "reading": reading,
        "key_points": key_points,
        "warnings": check_key_points(key_points, reading["article_text"]) if key_points else [],
        "versions": versions,
        "traces": traces,
        "edit_text": edit_text,
        "error": error,
    }
    return templates.TemplateResponse(request, "dev_reading.html", context, status_code=status_code)


@app.get("/dev/readings/{reading_id}")
def dev_reading(request: Request, reading_id: int):
    return render_dev_page(request, reading_id)


@app.post("/dev/readings/{reading_id}/key-points")
def edit_key_points(request: Request, reading_id: int, key_points_json: str = Form("")):
    """Save edited key points as a new version. Older versions are kept unchanged."""
    cfg = load_config()
    try:
        key_points = normalize_key_points(json.loads(key_points_json))
    except ValueError as err:  # includes invalid JSON (json.JSONDecodeError is a ValueError)
        return render_dev_page(request, reading_id, edit_text=key_points_json,
                               error=f"Not saved: {err}", status_code=400)

    with db.session(db_path(cfg)) as conn:
        get_reading_or_404(conn, reading_id)
        db.save_key_point_version(conn, reading_id, key_points, hash_key_points(key_points),
                                  source="edited")
    return RedirectResponse(f"/dev/readings/{reading_id}", status_code=303)


# --- Traces -----------------------------------------------------------------

@app.get("/traces")
def traces_page(request: Request, tag: str = "", status: str = "", kind: str = ""):
    """All runs, newest first. tag="baseline" also shows "baseline/c04" etc."""
    cfg = load_config()
    with db.session(db_path(cfg)) as conn:
        traces = db.list_traces(conn, tag=tag or None, status=status or None, kind=kind or None)
        choices = db.list_trace_filter_values(conn)
    context = {"traces": traces, "choices": choices, "tag": tag, "status": status, "kind": kind,
               "evidence_ids": trace_view.evidence_trace_ids(cfg)}
    return templates.TemplateResponse(request, "traces.html", context)


@app.get("/trace/{run_id}.json")
def trace_json(run_id: str):
    trace, _ = trace_view.load_trace(load_config(), run_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"Trace {run_id} not found")
    return JSONResponse(trace)


@app.get("/trace/{run_id}")
def trace_page(request: Request, run_id: str):
    trace, source = trace_view.load_trace(load_config(), run_id)
    if trace is None:
        raise HTTPException(status_code=404, detail=f"Trace {run_id} not found")
    return templates.TemplateResponse(request, "trace.html", {**trace_view.trace_view(trace), "source": source})
