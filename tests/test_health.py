"""Tests for the FastAPI app's /health endpoint, using a throwaway database."""

from fastapi.testclient import TestClient

from app.main import app


def test_health_creates_db_and_returns_ok(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("DB_PATH", str(db_file))

    with TestClient(app) as client:  # "with" runs startup, which creates the db
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert {"readings", "key_point_versions", "attempts", "traces"} <= set(body["tables"])
    assert db_file.exists()


def test_health_reports_missing_api_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))

    with TestClient(app) as client:
        body = client.get("/health").json()

    assert body["deepgram_key_set"] is False
    assert body["gemini_key_set"] is False
    assert body["gemini_model"] is None
