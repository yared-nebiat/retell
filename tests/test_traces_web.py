"""Milestone 5: /traces list and /trace/{run_id} viewer (fakes only, no network)."""

import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from config import load_config
from pipeline import tracing
from pipeline.orchestrator import run_pipeline
from tests.conftest import deepgram_response, spoken
from tests.test_attempts import ARTICLE, CONTENT, KEY_POINTS, SPEECH, STRUCTURE, TOPIC_OK

FIXTURE = Path(__file__).parent / "fixtures" / "attempt_trace.json"


@pytest.fixture
def client(app_env):
    with TestClient(app) as test_client:
        yield test_client


def save(kind="attempt", tag=None, status="feedback"):
    cfg = load_config()
    trace = tracing.start_trace(cfg, kind=kind, tag=tag)
    trace["status"] = status
    tracing.save_trace(cfg, trace)
    return trace["run_id"]


def run_ids_on(page):
    """Run ids linked in the main table (not the evidence-trace list below it)."""
    table = page.split("<h2>Evidence traces")[0]
    return {line.split("/trace/")[1].split('"')[0] for line in table.splitlines() if 'href="/trace/' in line}


# --- list page ---

def test_list_shows_all_runs_newest_first(client):
    first, second = save(tag="smoke/m4"), save(kind="extract_key_points", status="ok")
    page = client.get("/traces").text
    assert page.index(second) < page.index(first)
    assert "2 run(s)" in page


def test_tag_filter_includes_tags_under_it_only(client):
    parent, child, other, untagged = save(tag="baseline"), save(tag="baseline/c04"), save(tag="baseline2"), save()
    shown = run_ids_on(client.get("/traces?tag=baseline").text)
    assert {parent, child} <= shown and other not in shown and untagged not in shown


def test_status_and_kind_filters(client):
    ok, error, extract = save(), save(status="error"), save(kind="extract_key_points", status="ok")
    assert run_ids_on(client.get("/traces?status=error").text) == {error}
    assert run_ids_on(client.get("/traces?kind=extract_key_points").text) == {extract}
    assert ok in run_ids_on(client.get("/traces?kind=attempt&status=feedback").text)


def test_filter_choices_come_from_the_data(client):
    save(tag="smoke/m4")
    page = client.get("/traces").text
    assert '<option value="smoke/m4" >smoke/m4</option>' in page


# --- viewer ---

def test_viewer_shows_every_stage_with_prompt_and_output(client, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini([TOPIC_OK, {"decisions": [{"id": 1, "is_filler": True, "reason": "Verbal tic."}]}, CONTENT,
                 {"key_point_checks": [{"key_point_id": "kp1", "action": "confirm", "reason": "ok"},
                                       {"key_point_id": "kp2", "action": "change", "new_verdict": "missed",
                                        "reason": "Only the year."}], "wrong_claim_checks": []},
                 STRUCTURE])
    result = run_pipeline(load_config({"FILLER_CLASSIFIER_ENABLED": "true"}), article_text=ARTICLE,
                          key_points=KEY_POINTS, key_point_version="abc123", audio_bytes=b"a",
                          audio_content_type="audio/webm", attempt_number=1, tag="test/m5")
    page = client.get(f"/trace/{result['run_id']}").text

    order = ["transcribe", "guard_checks", "guard_topic", "classify_fillers", "delivery_metrics",
             "content_check", "verify", "structure_feedback", "compose_feedback"]
    positions = [page.index(f"<strong>{n}. {name}</strong>") for n, name in enumerate(order, start=1)]
    assert positions == sorted(positions)
    assert "loaded from database" in page
    assert "<code>FILLER_CLASSIFIER_ENABLED=True</code>" in page
    assert "&lt;&lt;&lt;TRANSCRIPT_START&gt;&gt;&gt;" in page              # exact prompt, HTML-escaped
    assert "Verify: what changed" in page and "Only the year." in page   # verify change table
    assert "Classifier decisions" in page and "Verbal tic." in page
    assert STRUCTURE["note"] in page                                       # feedback shown


def test_viewer_shows_errors_and_retries(client):
    trace = json.loads(FIXTURE.read_text(encoding="utf-8"))   # content_check had one 503 retry
    cfg = load_config()
    trace["stages"][6]["error"] = "Gemini timed out."
    tracing.save_trace(cfg, trace)
    page = client.get(f"/trace/{trace['run_id']}").text
    assert "1 retry" in page and "503" in page
    assert '<p class="error">Gemini timed out.</p>' in page
    assert 'class="stage bad"' in page


def test_raw_json_route(client):
    run_id = save(tag="x")
    data = client.get(f"/trace/{run_id}.json").json()
    assert data["run_id"] == run_id and data["tag"] == "x"


def test_trace_file_without_database_row_still_opens(client, app_env):
    # e.g. a trace copied into evidence/traces from a scratch run
    (app_env / "traces").mkdir(exist_ok=True)
    shutil.copyfile(FIXTURE, app_env / "traces" / "20260101-000000-fixtur.json")
    response = client.get("/trace/20260101-000000-fixtur")
    assert response.status_code == 200
    assert "loaded from" in response.text and "20260101-000000-fixtur.json" in response.text


@pytest.mark.parametrize("run_id", ["no-such-run", "..%2F..%2Fconfig", "a.b"])
def test_unknown_or_unsafe_run_id_is_404(client, run_id):
    assert client.get(f"/trace/{run_id}").status_code == 404


def test_pages_link_to_the_viewer(client, fake_gemini, fake_deepgram):
    fake_gemini([{"key_points": [{"text": kp["text"], "quote": kp["quote"]} for kp in KEY_POINTS]}])
    client.post("/readings", data={"title": "Rereading", "article": ARTICLE})
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini([TOPIC_OK, CONTENT, {"key_point_checks": [], "wrong_claim_checks": []}, STRUCTURE])
    client.post("/readings/1/attempts", files={"audio": ("a.webm", b"x", "audio/webm")})
    assert 'href="/trace/' in client.get("/dev/readings/1").text
    assert 'href="/trace/' in client.get("/attempts/1").text
    assert 'href="/traces"' in client.get("/").text
