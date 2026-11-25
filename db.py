"""SQLite schema and connection helper. Plain sqlite3, no ORM.

Tables:
  readings            one row per article the student added
  key_point_versions  frozen key-point lists; editing makes a new version (hash)
  attempts            one row per recording submitted for a reading
  traces              one JSON trace per pipeline run (web app or CLI)
"""

import sqlite3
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
