"""End-to-end tests for Milestone 2 pages, with a fake Gemini (no network)."""

import json

import pytest
from fastapi.testclient import TestClient
from google.genai import errors

from app.main import app
from config import Config

ARTICLE = ("Students reread because it feels productive. It is a mirage. "
           "A 2013 review rated study techniques. Practice testing came out on top. "
           "Spacing came out on top as well. Test yourself a few days apart.")

GEMINI_KEY_POINTS = {"key_points": [
    {"text": "Rereading feels productive but is not.", "quote": "It is a mirage."},
    {"text": "A 2013 review rated study techniques.", "quote": "A 2013 review rated study techniques."},
    {"text": "Practice testing worked best.", "quote": "Practice testing came out on top."},
    {"text": "Spacing worked best too.", "quote": "Spacing came out on top as well."},
    {"text": "Test yourself days apart.", "quote": "Test yourself a few days apart."},
]}


@pytest.fixture
def client(app_env):
    with TestClient(app) as test_client:
        yield test_client


def add_reading(client, title="Rereading", article=ARTICLE):
    return client.post("/readings", data={"title": title, "article": article}, follow_redirects=False)


def read_traces(app_env):
    return [json.loads(p.read_text(encoding="utf-8")) for p in (app_env / "traces").glob("*.json")]


def test_add_reading_extracts_and_hides_key_points_from_student(client, fake_gemini, app_env):
    fake_gemini([GEMINI_KEY_POINTS])
    response = add_reading(client)
    assert response.status_code == 303
    student_url = response.headers["location"]
    assert student_url == "/readings/1"

    student_page = client.get(student_url).text
    assert "Practice testing came out on top." in student_page          # article is shown
    assert "Practice testing worked best." not in student_page          # key point is hidden

    dev_page = client.get("/dev/readings/1").text
    assert "Practice testing worked best." in dev_page
    assert "kp5" in dev_page
    assert "extracted" in dev_page

    # The article went into the prompt between delimiters.
    assert f"<<<ARTICLE_START>>>\n{ARTICLE}\n<<<ARTICLE_END>>>" in fake_gemini.prompts[0]


def test_add_reading_writes_trace(client, fake_gemini, app_env):
    fake_gemini([GEMINI_KEY_POINTS])
    add_reading(client)
    [trace] = read_traces(app_env)
    assert trace["kind"] == "extract_key_points"
    assert trace["status"] == "ok"
    assert trace["reading_id"] == 1
    assert trace["prompt_versions"] == {"extract_key_points": Config().PROMPT_EXTRACT_KEY_POINTS}
    assert "GEMINI_API_KEY" not in trace["config"]
    [stage] = trace["stages"]
    assert stage["prompt"].startswith("You extract the key points")
    assert json.loads(stage["raw_output"]) == GEMINI_KEY_POINTS
    assert [kp["id"] for kp in stage["parsed_output"]] == ["kp1", "kp2", "kp3", "kp4", "kp5"]
    assert stage["warnings"] == []
    assert trace["result"]["key_point_version"]

    # The same trace is in the database and listed on the developer page.
    assert trace["run_id"] in client.get("/dev/readings/1").text


def test_extraction_failure_keeps_text_and_saves_error_trace(client, fake_gemini, app_env):
    quota = errors.APIError(429, {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED"}})
    fake_gemini([quota] * 4)
    response = add_reading(client)
    assert response.status_code == 502
    assert "rate limit" in response.text
    assert "Practice testing came out on top." in response.text     # pasted text is kept

    [trace] = read_traces(app_env)
    assert trace["status"] == "error"
    assert trace["reading_id"] is None
    assert len(trace["stages"][0]["retries"]) == 3
    assert "No readings yet" in client.get("/").text                 # nothing half-saved


def test_missing_title_or_article_is_rejected(client, fake_gemini):
    fake_gemini([])
    response = add_reading(client, title="  ")
    assert response.status_code == 400
    assert "Please give the reading a title" in response.text
    assert fake_gemini.prompts == []


def test_editing_creates_new_version_and_keeps_old(client, fake_gemini):
    fake_gemini([GEMINI_KEY_POINTS])
    add_reading(client)
    first_version = client.get("/dev/readings/1").text.split("version <code>")[1].split("<")[0]

    edited = [{"id": "kp1", "text": "Rereading is an illusion of learning.", "quote": "It is a mirage."}]
    response = client.post("/dev/readings/1/key-points",
                           data={"key_points_json": json.dumps(edited)}, follow_redirects=False)
    assert response.status_code == 303

    dev_page = client.get("/dev/readings/1").text
    assert "Rereading is an illusion of learning." in dev_page
    assert "Expected 5-7 key points, got 1." in dev_page           # warning, but saved
    assert first_version in dev_page                               # old version still listed
    assert dev_page.count("<td>edited</td>") == 1
    assert dev_page.count("<td>extracted</td>") == 1


def test_invalid_edit_is_rejected_and_nothing_changes(client, fake_gemini):
    fake_gemini([GEMINI_KEY_POINTS])
    add_reading(client)
    response = client.post("/dev/readings/1/key-points", data={"key_points_json": "[{oops"})
    assert response.status_code == 400
    assert "Not saved" in response.text
    assert "[{oops" in response.text                               # their text is kept
    assert "<td>edited</td>" not in client.get("/dev/readings/1").text


def test_unknown_reading_is_404(client):
    assert client.get("/readings/99").status_code == 404
    assert client.get("/dev/readings/99").status_code == 404
