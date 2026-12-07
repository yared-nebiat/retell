"""SQLite schema and connection helper. Plain sqlite3, no ORM.

Tables:
  readings            one row per article the student added
  key_point_versions  frozen key-point lists; editing makes a new version (hash)
  attempts            one row per recording submitted for a reading
  traces              one JSON trace per pipeline run (web app or CLI)
"""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    title               TEXT NOT NULL,
    article_text        TEXT NOT NULL,
    key_point_version   TEXT,                            -- current version hash
    status              TEXT NOT NULL DEFAULT 'active',  -- active | complete
    next_due_at         TEXT,                            -- ISO timestamp
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS key_point_versions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    reading_id          INTEGER NOT NULL REFERENCES readings(id),
    version_hash        TEXT NOT NULL,     -- hash of key_points_json
    key_points_json     TEXT NOT NULL,     -- [{"id", "text", "quote"}, ...]
    source              TEXT NOT NULL,     -- extracted | edited | loaded
    created_at          TEXT NOT NULL,
    UNIQUE (reading_id, version_hash)
);

CREATE TABLE IF NOT EXISTS attempts (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    reading_id          INTEGER NOT NULL REFERENCES readings(id),
    attempt_number      INTEGER NOT NULL,
    run_id              TEXT NOT NULL UNIQUE,  -- links to traces.run_id
    key_point_version   TEXT NOT NULL,         -- version hash used for this attempt
    audio_path          TEXT,
    audio_sha256        TEXT,                  -- to detect the same recording submitted twice
    status              TEXT NOT NULL,         -- feedback | cant_assess | mismatch | error
    meets_targets       INTEGER,               -- 1 / 0; NULL unless status = feedback
    result_json         TEXT,                  -- same shape as the CLI's result.json
    next_due_at         TEXT,
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS traces (
    run_id              TEXT PRIMARY KEY,
    created_at          TEXT NOT NULL,
    reading_id          INTEGER,           -- NULL for CLI runs
    attempt_number      INTEGER,
    tag                 TEXT,              -- from --tag, e.g. "baseline/c04"
    status              TEXT,
    trace_json          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_traces_tag ON traces(tag);
CREATE INDEX IF NOT EXISTS idx_attempts_reading ON attempts(reading_id);
"""


def connect(db_path):
    """Open a connection that returns rows as dict-like objects, with foreign keys on."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path):
    """Create the database file and tables if they don't exist yet."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    finally:
        conn.close()


@contextmanager
def session(db_path):
    """Open a connection, commit if the block succeeds, and always close it.

    Usage:  with db.session(path) as conn: conn.execute(...)
    If the block raises, nothing is committed.
    """
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --- Readings ---------------------------------------------------------------

def create_reading(conn, title, article_text, created_at=None, next_due_at=None):
    """Insert a reading and return its id. Key points are added separately."""
    cursor = conn.execute(
        "INSERT INTO readings (title, article_text, created_at, next_due_at) VALUES (?, ?, ?, ?)",
        (title, article_text, created_at or now(), next_due_at),
    )
    return cursor.lastrowid


def update_reading_schedule(conn, reading_id, next_due_at, complete):
    """Set when the reading is next due, or mark it complete (no due date)."""
    conn.execute("UPDATE readings SET next_due_at = ?, status = ? WHERE id = ?",
                 (None if complete else next_due_at, "complete" if complete else "active", reading_id))


def get_reading(conn, reading_id):
    return conn.execute("SELECT * FROM readings WHERE id = ?", (reading_id,)).fetchone()


def list_readings(conn):
    return conn.execute("SELECT * FROM readings ORDER BY id DESC").fetchall()


# --- Key point versions -----------------------------------------------------

def save_key_point_version(conn, reading_id, key_points, version_hash, source):
    """Store a key point version (if new) and make it the reading's current version.

    Versions are never changed or deleted, so old attempts keep pointing at the
    exact key points they were judged against. Saving identical key points again
    just makes that existing version current.
    """
    conn.execute(
        "INSERT OR IGNORE INTO key_point_versions"
        " (reading_id, version_hash, key_points_json, source, created_at) VALUES (?, ?, ?, ?, ?)",
        (reading_id, version_hash, json.dumps(key_points, ensure_ascii=False), source, now()),
    )
    conn.execute("UPDATE readings SET key_point_version = ? WHERE id = ?", (version_hash, reading_id))


def get_key_points(conn, reading_id, version_hash):
    """The key point list for one version, or None if it doesn't exist."""
    row = conn.execute(
        "SELECT key_points_json FROM key_point_versions WHERE reading_id = ? AND version_hash = ?",
        (reading_id, version_hash),
    ).fetchone()
    return json.loads(row["key_points_json"]) if row else None


def list_key_point_versions(conn, reading_id):
    return conn.execute(
        "SELECT version_hash, source, created_at FROM key_point_versions"
        " WHERE reading_id = ? ORDER BY id DESC",
        (reading_id,),
    ).fetchall()


# --- Attempts ---------------------------------------------------------------

def next_attempt_number(conn, reading_id):
    """1 for a reading's first attempt, then 2, 3, ... (every submission counts)."""
    row = conn.execute("SELECT COALESCE(MAX(attempt_number), 0) + 1 AS n FROM attempts"
                       " WHERE reading_id = ?", (reading_id,)).fetchone()
    return row["n"]


def create_attempt(conn, reading_id, attempt_number, result, audio_path, audio_sha256, created_at=None):
    """Store one attempt and its result (the same dict the CLI writes to result.json).

    meets_targets and next_due_at come from stage 10 (result["schedule"]); both are
    NULL for attempts that weren't counted (status other than feedback).
    """
    schedule = result.get("schedule")
    cursor = conn.execute(
        "INSERT INTO attempts (reading_id, attempt_number, run_id, key_point_version, audio_path,"
        " audio_sha256, status, meets_targets, result_json, next_due_at, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (reading_id, attempt_number, result["run_id"], result["key_point_version"], audio_path,
         audio_sha256, result["status"], int(schedule["meets_targets"]) if schedule else None,
         json.dumps(result, ensure_ascii=False), schedule["next_due_at"] if schedule else None,
         created_at or now()),
    )
    return cursor.lastrowid


def get_attempt(conn, attempt_id):
    return conn.execute("SELECT * FROM attempts WHERE id = ?", (attempt_id,)).fetchone()


def list_attempts(conn, reading_id):
    """Newest first, with the stored result (as `result`, a dict)."""
    rows = conn.execute(
        "SELECT id, attempt_number, status, meets_targets, next_due_at, created_at, run_id, result_json"
        " FROM attempts WHERE reading_id = ? ORDER BY attempt_number DESC",
        (reading_id,),
    ).fetchall()
    return [dict(row, result=json.loads(row["result_json"]) if row["result_json"] else {}) for row in rows]


def find_duplicate_attempt(conn, reading_id, audio_sha256):
    """The latest attempt of this reading with the same audio, ignoring attempts that ended
    in "error" (resubmitting after an API failure is a retry, not a duplicate). None if none."""
    return conn.execute(
        "SELECT id, attempt_number, created_at FROM attempts"
        " WHERE reading_id = ? AND audio_sha256 = ? AND status != 'error'"
        " ORDER BY attempt_number DESC LIMIT 1",
        (reading_id, audio_sha256),
    ).fetchone()


def attempt_history(conn, reading_id):
    """What stage 10 needs about earlier attempts, oldest first."""
    history = []
    for a in reversed(list_attempts(conn, reading_id)):
        delivery = a["result"].get("delivery_metrics") or {}
        history.append({"attempt_number": a["attempt_number"], "status": a["status"],
                        "meets_targets": a["meets_targets"], "fillers_per_min": delivery.get("fillers_per_min")})
    return history


# --- Traces -----------------------------------------------------------------

TRACE_SUMMARY_COLUMNS = (
    "run_id, created_at, reading_id, attempt_number, tag, status,"
    " json_extract(trace_json, '$.kind') AS kind,"
    " json_extract(trace_json, '$.duration_sec') AS duration_sec"
)


def list_traces_for_reading(conn, reading_id):
    return conn.execute(
        f"SELECT {TRACE_SUMMARY_COLUMNS} FROM traces WHERE reading_id = ? ORDER BY created_at DESC, rowid DESC",
        (reading_id,),
    ).fetchall()


def list_traces(conn, tag=None, status=None, kind=None, limit=500):
    """Newest first. `tag` matches the tag itself and anything under it:
    tag="baseline" matches "baseline" and "baseline/c04", but not "baseline2"."""
    where, params = [], []
    if tag:
        where.append("(tag = ? OR substr(tag, 1, length(?) + 1) = ? || '/')")
        params += [tag, tag, tag]
    if status:
        where.append("status = ?")
        params.append(status)
    if kind:
        where.append("json_extract(trace_json, '$.kind') = ?")
        params.append(kind)
    sql = f"SELECT {TRACE_SUMMARY_COLUMNS} FROM traces"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
    return conn.execute(sql, params + [limit]).fetchall()


def list_trace_filter_values(conn):
    """Distinct tags, statuses, and kinds, for the filter drop-downs."""
    def distinct(expression):
        return [row[0] for row in conn.execute(
            f"SELECT DISTINCT {expression} AS value FROM traces WHERE value IS NOT NULL ORDER BY value")]
    return {"tags": distinct("tag"), "statuses": distinct("status"),
            "kinds": distinct("json_extract(trace_json, '$.kind')")}


def get_trace(conn, run_id):
    """The full trace as a dict, or None."""
    row = conn.execute("SELECT trace_json FROM traces WHERE run_id = ?", (run_id,)).fetchone()
    return json.loads(row["trace_json"]) if row else None
