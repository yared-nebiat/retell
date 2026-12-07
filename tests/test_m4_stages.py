"""Tests for stages 5 (filler classifier), 7 (verify), and 8 (structure_feedback) with a fake Gemini."""

from config import load_config
from pipeline.classify_fillers import classify_fillers, find_candidates
from pipeline.delivery_metrics import compute_delivery_metrics
from pipeline.structure_feedback import structure_feedback
from pipeline.transcribe import parse_deepgram_response
from pipeline.verify import verify
from tests.conftest import deepgram_response, spoken

CLASSIFIER_ON = {"FILLER_CLASSIFIER_ENABLED": "true"}
KEY_POINTS = [
    {"id": "kp1", "text": "Rereading doesn't work.", "quote": "It is a mirage."},
    {"id": "kp2", "text": "Practice testing worked best.", "quote": "Testing came out on top."},
]
ARTICLE = "Rereading feels productive. It is a mirage. Testing came out on top in 2013."
TRANSCRIPT = "rereading does not work and testing was the best one in twenty fifteen"


def make_transcript(text):
    response = deepgram_response(spoken(text))
    return parse_deepgram_response(response, load_config().FILLER_WORDS)


# --- stage 5: classify_fillers ---

def test_find_candidates_matches_you_know_across_words_and_skips_word_list_fillers():
    words = make_transcript("um like you know it looks like you know the answer")["words"]
    candidates = find_candidates(words, ("like", "you know", "so"))
    assert [(c["phrase"], c["indexes"]) for c in candidates] == [
        ("like", [1]), ("you know", [2, 3]), ("like", [6]), ("you know", [7, 8])]
    assert candidates[1]["context"] == "um like [you know] it looks like you know the"


def test_classifier_relabels_and_you_know_counts_once(app_env, fake_gemini):
    transcript = make_transcript("it was like a big deal and you know testing won so we test")
    fake_gemini([{"decisions": [
        {"id": 1, "is_filler": True, "reason": "Hedge."},
        {"id": 2, "is_filler": True, "reason": "Discourse marker."},
        {"id": 3, "is_filler": False, "reason": "Means 'therefore'."},
    ]}])
    labeled, stage = classify_fillers(transcript, load_config(CLASSIFIER_ON))

    assert stage["error"] is None and stage["warnings"] == []
    assert stage["prompt_version"] == "classify_fillers_v1"
    assert '2. "you know": was like a big deal and [you know] testing won so we test' in fake_gemini.prompts[0]
    you, know = labeled["words"][7], labeled["words"][8]
    assert (you["is_filler"], you["filler_phrase"], you["filler_continues"]) == (True, "you know", False)
    assert (know["is_filler"], know["filler_phrase"], know["filler_continues"]) == (True, None, True)
    assert labeled["words"][11]["filler_source"] == "classifier" and not labeled["words"][11]["is_filler"]
    assert transcript["words"][7]["is_filler"] is False            # input not changed

    metrics = compute_delivery_metrics(labeled["words"], 2.0, False)
    assert metrics["filler_count"] == 2
    assert metrics["filler_counts_by_word"] == {"like": 1, "you know": 1}
    assert metrics["non_filler_word_count"] == len(labeled["words"]) - 3   # all three filler words excluded
    assert [d["is_filler"] for d in stage["parsed_output"]["decisions"]] == [True, True, False]


def test_classifier_with_no_candidates_makes_no_call(app_env, fake_gemini):
    fake_gemini([])
    transcript = make_transcript("um testing beats rereading")
    labeled, stage = classify_fillers(transcript, load_config(CLASSIFIER_ON))
    assert labeled is transcript and fake_gemini.prompts == []
    assert stage["parsed_output"]["fillers"] == [{"word": "um", "start": 1.0, "source": "word_list"}]


def test_classifier_missing_and_unknown_decisions_are_warnings(app_env, fake_gemini):
    fake_gemini([{"decisions": [{"id": 9, "is_filler": True, "reason": "?"}]}])
    labeled, stage = classify_fillers(make_transcript("it was like that"), load_config(CLASSIFIER_ON))
    assert not labeled["words"][2]["is_filler"]
    assert len(stage["warnings"]) == 2


def test_classifier_llm_failure_returns_none(app_env, fake_gemini):
    fake_gemini(["not json"])
    labeled, stage = classify_fillers(make_transcript("it was like that"), load_config(CLASSIFIER_ON))
    assert labeled is None and stage["error"]


# --- stage 7: verify ---

def first_pass():
    return {
        "verdicts": [
            {"key_point_id": "kp1", "key_point_text": "Rereading doesn't work.", "verdict": "partial",
             "evidence": "rereading does not work", "explanation": "Vague."},
            {"key_point_id": "kp2", "key_point_text": "Practice testing worked best.", "verdict": "covered",
             "evidence": "testing was the best one", "explanation": "Stated."},
        ],
        "wrong_claims": [
            {"transcript_excerpt": "in twenty fifteen", "article_passage": "in 2013", "explanation": "Year."},
            {"transcript_excerpt": "testing was the best one", "article_passage": "Testing came out on top",
             "explanation": "Agrees, not wrong."},
        ],
        "counts": {"covered": 1, "partial": 1, "missed": 0},
    }


def test_verify_changes_verdict_and_removes_claim_with_log(app_env, fake_gemini):
    fake_gemini([{
        "key_point_checks": [
            {"key_point_id": "kp1", "action": "change", "new_verdict": "covered",
             "new_evidence": "rereading does not work", "reason": "That is the whole point."},
            {"key_point_id": "kp2", "action": "confirm", "reason": "Right."},
        ],
        "wrong_claim_checks": [
            {"claim_number": 1, "action": "confirm", "reason": "Wrong year."},
            {"claim_number": 2, "action": "remove", "reason": "Paraphrase that agrees."},
        ],
    }])
    content, stage = verify(first_pass(), TRANSCRIPT, KEY_POINTS, ARTICLE, load_config())

    assert content["counts"] == {"covered": 2, "partial": 0, "missed": 0}
    assert content["verdicts"][0]["verdict"] == "covered"
    assert [c["transcript_excerpt"] for c in content["wrong_claims"]] == ["in twenty fifteen"]
    changes = stage["parsed_output"]["changes"]
    assert changes[0] == {"item": "kp1", "before": {"verdict": "partial", "evidence": "rereading does not work"},
                          "after": {"verdict": "covered", "evidence": "rereading does not work"},
                          "reason": "That is the whole point."}
    assert changes[1]["item"] == "wrong_claim_2" and changes[1]["after"] is None
    assert stage["warnings"] == []
    assert "<<<VERDICTS_START>>>\n[kp1] partial;" in fake_gemini.prompts[0]


def test_verify_keeps_first_pass_when_checks_are_missing_or_invalid(app_env, fake_gemini):
    fake_gemini([{"key_point_checks": [{"key_point_id": "kp1", "action": "change", "reason": "no verdict"},
                                       {"key_point_id": "kp2", "action": "change", "new_verdict": "partial",
                                        "new_evidence": "never said this", "reason": "Too vague."}],
                  "wrong_claim_checks": []}])
    content, stage = verify(first_pass(), TRANSCRIPT, KEY_POINTS, ARTICLE, load_config())
    assert [v["verdict"] for v in content["verdicts"]] == ["partial", "partial"]
    assert len(content["wrong_claims"]) == 2
    warnings = " ".join(stage["warnings"])
    assert "without a valid new verdict" in warnings
    assert "new evidence not found" in warnings
    assert "No check for wrong claim 1" in warnings


def test_verify_disabled_makes_no_call(app_env, fake_gemini):
    fake_gemini([])
    original = first_pass()
    content, stage = verify(original, TRANSCRIPT, KEY_POINTS, ARTICLE, load_config({"VERIFICATION_ENABLED": "false"}))
    assert content is original and stage["skipped"] is True and fake_gemini.prompts == []


def test_verify_llm_failure_returns_none(app_env, fake_gemini):
    fake_gemini(["not json"])
    content, stage = verify(first_pass(), TRANSCRIPT, KEY_POINTS, ARTICLE, load_config())
    assert content is None and stage["error"]


# --- stage 8: structure_feedback ---

def test_structure_feedback_returns_note(app_env, fake_gemini):
    fake_gemini([{"note": "  You started with a detail; open with the main claim.  "}])
    note, stage = structure_feedback(TRANSCRIPT, KEY_POINTS, load_config())
    assert note == "You started with a detail; open with the main claim."
    assert stage["prompt_version"] == "structure_feedback_v1"
    assert "[kp2] Practice testing worked best." in fake_gemini.prompts[0]


def test_structure_feedback_empty_note_is_error(app_env, fake_gemini):
    fake_gemini([{"note": " "}])
    note, stage = structure_feedback(TRANSCRIPT, KEY_POINTS, load_config())
    assert note is None and "empty" in stage["error"]
