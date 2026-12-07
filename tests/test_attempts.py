"""End-to-end tests for Milestone 3: orchestrator and recording/feedback pages (fakes only)."""

import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from config import load_config
from pipeline.orchestrator import run_pipeline
from tests.conftest import deepgram_response, spoken

ARTICLE = ("Students reread because it feels productive. It is a mirage. A 2013 review rated "
           "study techniques. Practice testing came out on top.")
KEY_POINTS = [
    {"id": "kp1", "text": "Rereading feels productive but is a mirage.", "quote": "It is a mirage."},
    {"id": "kp2", "text": "A 2013 review rated study techniques.", "quote": "A 2013 review rated study techniques."},
]
SPEECH = ("um so the article says rereading feels productive but it is a mirage and a big review "
          "in twenty thirteen rated study techniques where practice testing came out on top uh "
          "which means you should test yourself instead of rereading the same pages again and again")
TOPIC_OK = {"same_topic": True, "reason": "Explains the article."}
CONTENT = {"verdicts": [
    {"key_point_id": "kp1", "verdict": "covered", "evidence": "rereading feels productive but it is a mirage",
     "explanation": "Stated."},
    {"key_point_id": "kp2", "verdict": "partial", "evidence": "a big review in twenty thirteen",
     "explanation": "Rated techniques is vague."},
], "wrong_claims": []}


def run(cfg=None, audio=b"audio"):
    return run_pipeline(cfg or load_config(), article_text=ARTICLE, key_points=KEY_POINTS,
                        key_point_version="abc123", audio_bytes=audio, audio_content_type="audio/webm",
                        reading_id=None, attempt_number=1, tag="test/m3")


def read_trace(app_env, run_id):
    return json.loads((app_env / "traces" / f"{run_id}.json").read_text(encoding="utf-8"))


# --- orchestrator ---

def test_full_run_gives_feedback_and_complete_trace(app_env, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini([TOPIC_OK, CONTENT])
    result = run()

    assert result["status"] == "feedback"
    assert result["transcript"] == SPEECH
    assert [v["verdict"] for v in result["key_point_verdicts"]] == ["covered", "partial"]
    assert result["delivery_metrics"]["filler_count"] == 2
    assert result["feedback_text"].startswith("CONTENT\nYou covered 1 of 2 key points")
    assert result["tag"] == "test/m3"
    assert result["key_point_version"] == "abc123"
    assert result["prompt_versions"] == {"guard_topic": "guard_topic_v1", "content_check": "content_check_v1"}
    assert set(result) >= {"run_id", "status", "key_point_verdicts", "wrong_claims", "delivery_metrics",
                           "structure_note", "feedback_text", "config", "prompt_versions", "git_commit"}

    trace = read_trace(app_env, result["run_id"])
    assert trace["status"] == "feedback"
    assert [s["stage"] for s in trace["stages"]] == [
        "transcribe", "guard_checks", "guard_topic", "classify_fillers", "delivery_metrics",
        "content_check", "verify", "structure_feedback", "compose_feedback"]
    classify = trace["stages"][3]["parsed_output"]
    assert classify["method"] == "word_list"
    assert [f["source"] for f in classify["fillers"]] == ["word_list", "word_list"]
    assert trace["stages"][6]["skipped"] is True                       # verify is still a stub
    assert trace["transcription_cache_used"] is False
    assert "DEEPGRAM_API_KEY" not in trace["config"]


def test_transcription_failure_gives_error_and_no_feedback(app_env, fake_deepgram, fake_gemini):
    fake_gemini([])
    result = run(load_config({"SIMULATE_TRANSCRIPTION_FAILURE": "true"}))
    assert result["status"] == "error"
    assert result["feedback_text"] is None and result["transcript"] is None
    assert "couldn't be transcribed" in result["message"]
    assert fake_gemini.prompts == []                       # no LLM call without a transcript
    assert read_trace(app_env, result["run_id"])["status"] == "error"


def test_short_recording_is_cant_assess_without_llm_calls(app_env, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken("too short to judge"), duration=4.0))
    fake_gemini([])
    result = run()
    assert result["status"] == "cant_assess"
    assert "at least 20 seconds" in result["message"]
    assert fake_gemini.prompts == []


def test_different_article_is_mismatch(app_env, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini([{"same_topic": False, "reason": "It is about cooking."}])
    result = run()
    assert result["status"] == "mismatch"
    assert "It is about cooking." in result["message"]
    assert len(fake_gemini.prompts) == 1                   # content check never ran


def test_llm_failure_in_content_check_is_error(app_env, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini([TOPIC_OK, "not json"])
    result = run()
    assert result["status"] == "error"
    assert "content check failed" in result["message"]
    assert result["feedback_text"] is None


def test_unexpected_bug_is_recorded_not_raised(app_env, fake_deepgram, fake_gemini, monkeypatch):
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini([TOPIC_OK])
    monkeypatch.setattr("pipeline.orchestrator.delivery_metrics",
                        lambda *a: (_ for _ in ()).throw(ZeroDivisionError("boom")))
    result = run()
    assert result["status"] == "error" and "boom" in result["message"]
    assert "ZeroDivisionError" in read_trace(app_env, result["run_id"])["error"]


# --- web: record, upload, feedback ---

@pytest.fixture
def client(app_env, fake_gemini):
    with TestClient(app) as test_client:
        fake_gemini([{"key_points": [{"text": kp["text"], "quote": kp["quote"]} for kp in KEY_POINTS]}])
        test_client.post("/readings", data={"title": "Rereading", "article": ARTICLE})
        yield test_client


def test_record_page_hides_article(client):
    page = client.get("/readings/1/record").text
    assert "Explain “Rereading” from memory" in page
    assert "It is a mirage." not in page


def test_upload_runs_pipeline_and_shows_feedback(client, app_env, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini([TOPIC_OK, CONTENT])
    response = client.post("/readings/1/attempts",
                           files={"audio": ("recording.webm", b"fake-audio", "audio/webm;codecs=opus")})
    assert response.status_code == 200
    assert response.json() == {"url": "/attempts/1", "status": "feedback"}
    assert fake_deepgram.calls[0]["content_type"] == "audio/webm"     # codecs part removed

    page = client.get("/attempts/1").text
    assert "You covered 1 of 2 key points" in page
    assert "Pace:" in page
    assert SPEECH in page                                              # transcript shown

    reading_page = client.get("/readings/1").text
    assert 'href="/attempts/1">Attempt 1</a>' in reading_page

    assert len(list((app_env / "recordings").iterdir())) == 1          # audio saved


def test_second_upload_is_attempt_two_and_errors_still_stored(client, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken("short"), duration=3.0))
    fake_gemini([])
    assert client.post("/readings/1/attempts",
                       files={"audio": ("a.webm", b"1", "audio/webm")}).json()["status"] == "cant_assess"
    assert client.post("/readings/1/attempts",
                       files={"audio": ("b.webm", b"2", "audio/webm")}).json()["url"] == "/attempts/2"
    page = client.get("/attempts/2").text
    assert "couldn't be assessed" in page
    assert "You covered" not in page


def test_empty_upload_is_rejected(client):
    response = client.post("/readings/1/attempts", files={"audio": ("a.webm", b"", "audio/webm")})
    assert response.status_code == 400
    assert response.json()["error"] == "The recording is empty."


def test_unknown_reading_or_attempt_is_404(client):
    assert client.get("/readings/9/record").status_code == 404
    assert client.get("/attempts/9").status_code == 404
    assert client.post("/readings/9/attempts",
                       files={"audio": ("a.webm", b"1", "audio/webm")}).status_code == 404
