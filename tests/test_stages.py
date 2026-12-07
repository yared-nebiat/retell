"""Tests for stages 2, 3, 6, and 9 with fake Deepgram / Gemini (no network)."""

import io
import urllib.error

import pytest

from config import load_config
from pipeline.compose_feedback import compose_feedback
from pipeline.content_check import content_check
from pipeline.delivery_metrics import compute_delivery_metrics
from pipeline.guard_checks import check_length, check_topic
from pipeline.transcribe import transcribe
from tests.conftest import deepgram_response, spoken

KEY_POINTS = [
    {"id": "kp1", "text": "Rereading feels productive but doesn't work.", "quote": "It is a mirage."},
    {"id": "kp2", "text": "A 2013 review rated study techniques.", "quote": "A 2013 review rated them."},
    {"id": "kp3", "text": "Practice testing worked best.", "quote": "Testing came out on top."},
]
ARTICLE = "Rereading feels productive. It is a mirage. A 2013 review rated them. Testing came out on top."
TRANSCRIPT = "So rereading doesn't really work. A big review in twenty thirteen rated techniques."


# --- stage 2: transcribe ---

def test_transcribe_parses_words_and_marks_fillers(app_env, fake_deepgram):
    fake_deepgram(deepgram_response([("Um,", 1.76, 2.08), ("so", 2.08, 2.4), ("uh", 8.24, 8.72)],
                                    duration=46.5))
    transcript, stage = transcribe(b"audio", "audio/webm", load_config())
    assert transcript["duration_sec"] == 46.5
    assert [w["is_filler"] for w in transcript["words"]] == [True, False, True]
    assert [w["filler_source"] for w in transcript["words"]] == ["word_list", None, "word_list"]
    assert transcript["words"][0]["punctuated_word"] == "Um,"
    assert stage["request_params"] == {"model": "nova-3", "filler_words": "true", "punctuate": "true"}
    assert stage["cache_used"] is False
    assert fake_deepgram.calls == [{"bytes": 5, "content_type": "audio/webm"}]


def test_transcribe_respects_filler_words_config(app_env, fake_deepgram):
    fake_deepgram(deepgram_response([("um", 0, 1), ("like", 1, 2)]))
    transcript, _ = transcribe(b"x", "audio/webm", load_config({"FILLER_WORDS": "like"}))
    assert [w["is_filler"] for w in transcript["words"]] == [False, True]


def test_transcribe_reports_bad_key_clearly(app_env, fake_deepgram):
    fake_deepgram(urllib.error.HTTPError("url", 401, "Unauthorized", {}, io.BytesIO(b"{}")))
    transcript, stage = transcribe(b"x", "audio/webm", load_config())
    assert transcript is None
    assert "rejected the API key" in stage["error"]


def test_transcribe_simulated_failure_makes_no_call(app_env, fake_deepgram):
    fake_deepgram(deepgram_response([]))
    transcript, stage = transcribe(b"x", "audio/webm", load_config({"SIMULATE_TRANSCRIPTION_FAILURE": "1"}))
    assert transcript is None and "Simulated" in stage["error"]
    assert fake_deepgram.calls == []


def test_transcribe_unexpected_response(app_env, fake_deepgram):
    fake_deepgram({"results": {}})
    transcript, stage = transcribe(b"x", "audio/webm", load_config())
    assert transcript is None and "unexpected format" in stage["error"]


# --- stage 3: guard checks ---

def make_transcript(n_words, duration, n_fillers=0):
    words = [{"word": "um", "is_filler": True}] * n_fillers + [{"word": "w", "is_filler": False}] * n_words
    return {"transcript": "...", "duration_sec": duration, "words": words}


@pytest.mark.parametrize("n_words, duration, n_fillers, expected", [
    (100, 60.0, 0, "ok"),
    (100, 10.0, 0, "cant_assess"),      # too short
    (5, 60.0, 0, "cant_assess"),        # nearly empty / silent
    (20, 60.0, 40, "cant_assess"),      # fillers don't count as words
    (30, 20.0, 0, "ok"),                # exactly at both thresholds
])
def test_check_length(n_words, duration, n_fillers, expected):
    status, reason, stage = check_length(make_transcript(n_words, duration, n_fillers), load_config())
    assert status == expected
    assert (reason is None) == (expected == "ok")
    assert stage["parsed_output"]["status"] == expected


def test_check_topic(app_env, fake_gemini):
    fake_gemini([{"same_topic": False, "reason": "It is about cooking."}])
    same_topic, reason, stage = check_topic("I made pasta.", ARTICLE, load_config())
    assert same_topic is False and reason == "It is about cooking."
    assert "<<<TRANSCRIPT_START>>>\nI made pasta.\n<<<TRANSCRIPT_END>>>" in stage["prompt"]
    assert stage["prompt_version"] == "guard_topic_v1"


def test_check_topic_bad_output(app_env, fake_gemini):
    fake_gemini([{"reason": "no boolean"}])
    same_topic, _, stage = check_topic("text", ARTICLE, load_config())
    assert same_topic is None and "same_topic" in stage["error"]


# --- stage 6: content check ---

def gemini_content(verdicts, wrong_claims=()):
    return {"verdicts": [{"key_point_id": k, "verdict": v, "evidence": e, "explanation": x}
                         for k, v, e, x in verdicts],
            "wrong_claims": list(wrong_claims)}


def test_content_check_builds_verdicts_and_prompt(app_env, fake_gemini):
    fake_gemini([gemini_content([
        ("kp1", "covered", "rereading doesn't really work", "Stated."),
        ("kp2", "partial", "a big review in twenty thirteen", "Doesn't say it rated techniques."),
        ("kp3", "missed", "", "Not mentioned."),
    ])])
    content, stage = content_check(TRANSCRIPT, KEY_POINTS, ARTICLE, load_config())
    assert content["counts"] == {"covered": 1, "partial": 1, "missed": 1}
    assert content["verdicts"][1]["key_point_text"] == KEY_POINTS[1]["text"]
    assert stage["warnings"] == []
    prompt = stage["prompt"]
    assert f"<<<TRANSCRIPT_START>>>\n{TRANSCRIPT}\n<<<TRANSCRIPT_END>>>" in prompt
    assert "[kp2] A 2013 review rated study techniques." in prompt
    assert '"twenty thirteen" means 2013' in prompt


def test_content_check_warns_about_unsupported_excerpts(app_env, fake_gemini):
    fake_gemini([gemini_content(
        [("kp1", "covered", "words the student never said", "x"),
         ("kp2", "partial", "", "x"),
         ("kp3", "missed", "", "x"),
         ("kp9", "covered", "x", "x")],
        wrong_claims=[{"transcript_excerpt": "A big review in twenty thirteen",
                       "article_passage": "not in the article", "explanation": "x"}])])
    content, stage = content_check(TRANSCRIPT, KEY_POINTS, ARTICLE, load_config())
    assert content is not None
    assert stage["warnings"] == [
        "Ignored a verdict for unknown key point id 'kp9'.",
        "kp1: evidence not found word for word in the transcript.",
        "kp2 is partial but has no evidence.",
        "Wrong claim 1: passage not found word for word in the article.",
    ]


def test_content_check_missing_verdict_is_an_error(app_env, fake_gemini):
    fake_gemini([gemini_content([("kp1", "covered", "rereading", "x")])])
    content, stage = content_check(TRANSCRIPT, KEY_POINTS, ARTICLE, load_config())
    assert content is None and "No verdict for key point kp2" in stage["error"]


# --- stage 9: compose feedback ---

def test_compose_feedback_only_restates_earlier_stages():
    content = {
        "verdicts": [
            {"key_point_id": "kp1", "key_point_text": "Point one.", "verdict": "covered",
             "evidence": "said one", "explanation": ""},
            {"key_point_id": "kp2", "key_point_text": "Point two.", "verdict": "partial",
             "evidence": "said half", "explanation": "Missing the year."},
            {"key_point_id": "kp3", "key_point_text": "Point three.", "verdict": "missed",
             "evidence": "", "explanation": "Not mentioned."},
        ],
        "wrong_claims": [{"transcript_excerpt": "it was 2015", "article_passage": "in 2013",
                          "explanation": "Wrong year."}],
        "counts": {"covered": 1, "partial": 1, "missed": 1},
    }
    words = [{"word": "a", "punctuated_word": "a.", "start": t, "end": t + 0.5, "is_filler": False}
             for t in (0.0, 0.5, 4.0, 60.0)]
    delivery = compute_delivery_metrics(words, 2.0, False)
    feedback, stage = compose_feedback(content, delivery, None, load_config())

    text = feedback["text"]
    assert text.startswith("CONTENT\nYou covered 1 of 3 key points (1 partly, 1 missed).")
    assert '  - Point two. You said: "said half" (Missing the year.)' in text
    assert "Missed:\n  - Point three." in text
    assert 'You said: "it was 2015" The article says: "in 2013"' in text
    assert "Pace: 4 words per minute (target 110-170)." in text
    # gaps: 0.5->0.5 (0 s), 1.0->4.0 (3 s), 4.5->60.0 (55.5 s)
    assert 'Long pauses (over 2 s): 2: 3.0 s after "a." (0:01), 55.5 s after "a." (0:04).' in text
    assert "STRUCTURE\nNot assessed yet." in text
    assert stage["error"] is None


# --- stage 5: classify fillers ---

def test_classify_fillers_keeps_word_list_labels_when_flag_off(app_env, fake_deepgram):
    from pipeline.classify_fillers import classify_fillers
    fake_deepgram(deepgram_response([("um", 0, 1), ("like", 1, 2), ("uh", 2, 3)]))
    transcript, _ = transcribe(b"x", "audio/webm", load_config())
    same, stage = classify_fillers(transcript, load_config())
    assert same is transcript
    assert stage["parsed_output"] == {"method": "word_list", "fillers": [
        {"word": "um", "start": 0, "source": "word_list"}, {"word": "uh", "start": 2, "source": "word_list"}]}
    assert stage["warnings"] == []


def test_classify_fillers_flag_on_warns_until_milestone_4(app_env, fake_deepgram):
    from pipeline.classify_fillers import classify_fillers
    fake_deepgram(deepgram_response([("um", 0, 1)]))
    cfg = load_config({"FILLER_CLASSIFIER_ENABLED": "true"})
    transcript, _ = transcribe(b"x", "audio/webm", cfg)
    _, stage = classify_fillers(transcript, cfg)
    assert "Milestone 4" in stage["warnings"][0]
    assert stage["parsed_output"]["method"] == "word_list"
