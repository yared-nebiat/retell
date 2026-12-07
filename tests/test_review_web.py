"""Milestone 6 pages: review list, schedule after attempts, progress comparison, readable labels."""

import itertools
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import db
from app import labels
from app.main import app
from config import load_config, project_path
from tests.conftest import deepgram_response, spoken
from tests.test_attempts import ARTICLE, CONTENT, KEY_POINTS, STRUCTURE, TOPIC_OK

# 60 words, no fillers, 0.4 s per word -> 150 WPM: meets the pace and filler targets.
CLEAN = " ".join(["rereading feels productive but it is a mirage and a big review in twenty thirteen rated "
                  "study techniques where practice testing came out on top"] * 3)
ALL_COVERED = {"verdicts": [
    {"key_point_id": "kp1", "verdict": "covered", "evidence": "rereading feels productive", "explanation": "ok"},
    {"key_point_id": "kp2", "verdict": "covered", "evidence": "a big review in twenty thirteen", "explanation": "ok"},
], "wrong_claims": []}
CONFIRM = {"key_point_checks": [], "wrong_claim_checks": []}
RECORDING = itertools.count(1)  # each test submission is a different recording (duplicates get 409)


@pytest.fixture
def client(app_env, fake_gemini):
    with TestClient(app) as test_client:
        fake_gemini([{"key_points": [{"text": kp["text"], "quote": kp["quote"]} for kp in KEY_POINTS]}])
        test_client.post("/readings", data={"title": "Rereading", "article": ARTICLE})
        yield test_client


def reading_row():
    with db.session(project_path(load_config().DB_PATH)) as conn:
        return dict(db.get_reading(conn, 1))


def submit(client, fake_deepgram, fake_gemini, speech=CLEAN, content=ALL_COVERED, duration=None):
    fake_deepgram(deepgram_response(spoken(speech), duration=duration))
    fake_gemini([TOPIC_OK, content, CONFIRM, STRUCTURE])
    audio = f"recording {next(RECORDING)}".encode()
    return client.post("/readings/1/attempts", files={"audio": ("a.webm", audio, "audio/webm")}).json()


def due_in_days(row):
    due = datetime.fromisoformat(row["next_due_at"])
    return round((due - datetime.now(timezone.utc)) / timedelta(days=1), 1)


def test_new_reading_is_due_after_one_day(client):
    row = reading_row()
    assert row["status"] == "active" and due_in_days(row) == 1.0
    page = client.get("/review").text
    assert "Coming up" in page and "Due in 1 day (" in page


def test_meeting_targets_twice_completes_the_reading(client, fake_deepgram, fake_gemini):
    assert submit(client, fake_deepgram, fake_gemini)["status"] == "feedback"
    assert due_in_days(reading_row()) == 3.0                              # met: 1 day -> 3 days
    page = client.get("/attempts/1").text
    assert "Targets" in page and "Next review" in page and "the gap gets longer" in page

    submit(client, fake_deepgram, fake_gemini)
    row = reading_row()
    assert row["status"] == "complete" and row["next_due_at"] is None
    assert "This reading is complete." in client.get("/attempts/2").text
    review = client.get("/review").text
    assert review.index("Rereading") > review.index("<h2>Complete</h2>")


def test_not_meeting_targets_repeats_the_gap_and_shows_focus(client, fake_deepgram, fake_gemini):
    submit(client, fake_deepgram, fake_gemini, content=CONTENT)           # kp2 only partial: 75% < 80%
    assert due_in_days(reading_row()) == 1.0
    page = client.get("/readings/1").text
    assert "Next time, focus on:" in page and "(partly covered last time)" in page


def test_uncounted_attempt_leaves_the_schedule_alone(client, fake_deepgram, fake_gemini):
    before = reading_row()["next_due_at"]
    fake_deepgram(deepgram_response(spoken("too short"), duration=3.0))
    fake_gemini([])
    assert client.post("/readings/1/attempts", files={"audio": ("a.webm", b"x", "audio/webm")}).json()["status"] \
        == "cant_assess"
    assert reading_row()["next_due_at"] == before
    assert "not counted" in client.get("/readings/1").text


def test_progress_page_compares_first_and_latest(client, fake_deepgram, fake_gemini):
    assert "at least two attempts" in client.get("/readings/1/progress").text
    submit(client, fake_deepgram, fake_gemini, content=CONTENT)
    submit(client, fake_deepgram, fake_gemini)
    assert 'href="/readings/1/progress">Compare attempts' in client.get("/readings/1").text
    page = client.get("/readings/1/progress").text
    assert "<th>Key point coverage</th><td>75%</td><td>100%</td>" in page
    assert '<td class="verdict partly">Partly</td><td class="verdict covered">Covered</td>' in page
    assert "Attempt 1 · " in page and "Attempt 2 · " in page


def test_student_pages_show_no_ids_or_hashes(client, fake_deepgram, fake_gemini):
    result = submit(client, fake_deepgram, fake_gemini)
    with db.session(project_path(load_config().DB_PATH)) as conn:
        attempt = db.get_attempt(conn, 1)
    hidden = [attempt["run_id"], attempt["key_point_version"]]
    for url in ("/", "/review", "/readings/1", "/readings/1/record", result["url"]):
        page = client.get(url).text
        visible = page.replace(f'href="/trace/{attempt["run_id"]}"', "")   # a link target, not shown
        assert not any(h in visible for h in hidden), url
        assert "(UTC)" not in page, url


# --- label helpers ---

def test_when_and_due_labels():
    now = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
    local_time = datetime(2026, 12, 7, 15, 14).astimezone()       # 3:14 pm local
    assert labels.when(local_time.isoformat(), now).endswith(", 3:14 pm")
    assert labels.when(local_time.isoformat(), now).startswith("Dec 7")
    row = {"status": "active", "next_due_at": (now + timedelta(days=3)).isoformat()}
    assert labels.due_label(row, now).startswith("Due in 3 days (")
    assert labels.due_label({"status": "active", "next_due_at": (now + timedelta(minutes=2)).isoformat()},
                            now).startswith("Due in 2 minutes")
    assert labels.due_label({"status": "active", "next_due_at": now.isoformat()}, now) == "Due now"
    assert labels.due_label({"status": "complete", "next_due_at": None}, now) == "Complete"
    assert labels.attempt_label({"attempt_number": 2, "created_at": local_time.isoformat()}).startswith(
        "Attempt 2 · Dec 7, 3:14 pm")
