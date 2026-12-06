"""Retell web app.

Run from the project root:
    uvicorn app.main:app --reload

Pages:
    /                                  list of readings
    /readings/new                      paste-article form
    /readings/{id}                     student view (article only, key points hidden)
    /dev/readings/{id}                 developer view (key points, versions, edit form, traces)
    /health                            health check
"""

import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import db
from config import load_config, project_path
from pipeline import tracing
from pipeline.extract_key_points import extract_key_points
from pipeline.key_points import check_key_points, hash_key_points, normalize_key_points

APP_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=APP_DIR / "templates")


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
    with db.session(db_path(cfg)) as conn:
        reading_id = db.create_reading(conn, title, article)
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
    return templates.TemplateResponse(request, "reading.html", {"reading": reading})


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
