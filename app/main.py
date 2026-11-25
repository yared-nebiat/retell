"""Retell web app.

Run from the project root:
    uvicorn app.main:app --reload
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

import db
from config import load_config, project_path


@asynccontextmanager
async def lifespan(app):
    # Create the database and tables on startup.
    db.init_db(project_path(load_config().DB_PATH))
    yield


app = FastAPI(title="Retell", lifespan=lifespan)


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
        conn = db.connect(project_path(cfg.DB_PATH))
        try:
            tables = [row["name"] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
        finally:
            conn.close()
    except Exception as err:
        return JSONResponse(status_code=503,
                            content={"status": "error", "database": str(err), **body})
    return {"status": "ok", "database": "ok", "tables": tables, **body}
