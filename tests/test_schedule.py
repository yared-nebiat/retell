"""Stage 10 (schedule_next), targets, and the filler target modes. Pure code, no API calls."""

import pytest

from config import load_config
from pipeline.compose_feedback import filler_target_text
from pipeline.schedule_next import (check_targets, coverage_pct, filler_target, first_due, replay,
                                    schedule_next)

NOW = "2026-12-07T15:00:00+00:00"


def content(covered=3, partial=0, missed=0):
    verdicts = ([{"key_point_id": f"c{i}", "key_point_text": f"Covered {i}", "verdict": "covered"} for i in range(covered)]
                + [{"key_point_id": f"p{i}", "key_point_text": f"Partial {i}", "verdict": "partial"} for i in range(partial)]
                + [{"key_point_id": f"m{i}", "key_point_text": f"Missed {i}", "verdict": "missed"} for i in range(missed)])
    return {"verdicts": verdicts, "wrong_claims": [],
            "counts": {"covered": covered, "partial": partial, "missed": missed}}


def delivery(wpm=140.0, fillers_per_min=2.0):
    return {"wpm": wpm, "fillers_per_min": fillers_per_min}


def history(*meets):
    return [{"attempt_number": n, "status": "feedback", "meets_targets": int(m), "fillers_per_min": 2.0}
            for n, m in enumerate(meets, start=1)]


# --- coverage and targets ---

@pytest.mark.parametrize("counts, credit, expected", [
    ({"covered": 4, "partial": 2, "missed": 1}, 0.5, 71.4),   # (4 + 1) / 7
    ({"covered": 4, "partial": 2, "missed": 1}, 0.0, 57.1),   # strict: partial counts nothing
    ({"covered": 4, "partial": 2, "missed": 1}, 1.0, 85.7),   # lenient: partial counts fully
    ({"covered": 0, "partial": 0, "missed": 0}, 0.5, None),
])
def test_coverage_pct(counts, credit, expected):
    assert coverage_pct(counts, credit) == expected


def test_check_targets_reports_each_check():
    cfg = load_config()
    target = filler_target(cfg, [])
    result = check_targets(content(covered=4, partial=1), delivery(wpm=180, fillers_per_min=3), target, cfg)
    assert {c["name"]: c["met"] for c in result["checks"]} == {"coverage": True, "wrong_claims": True,
                                                                "fillers": True, "pace": False}
    assert result["met"] is False
    assert result["checks"][0]["value"] == 90.0


def test_a_wrong_claim_blocks_meeting_the_targets():
    cfg = load_config()
    with_claim = dict(content(), wrong_claims=[{"transcript_excerpt": "it was 2015", "article_passage": "in 2013",
                                                "explanation": "Wrong year."}])
    schedule, _ = schedule_next([], with_claim, delivery(), filler_target(cfg, []), NOW, cfg)
    assert schedule["meets_targets"] is False
    check = next(c for c in schedule["targets"]["checks"] if c["name"] == "wrong_claims")
    assert (check["value"], check["met"]) == (1, False)
    assert schedule["focus"] == [{"kind": "wrong_claim",
                                  "text": 'You said "it was 2015", but the article says "in 2013"'}]
    assert schedule["gap"] == 1.0                                 # not met: repeat the first gap


# --- filler target modes ---

def test_filler_target_absolute_is_default():
    assert filler_target(load_config(), history(True)) == {"mode": "absolute", "max_per_min": 4.0, "basis": None}


def test_filler_target_improvement_uses_first_feedback_attempt():
    cfg = load_config({"FILLER_TARGET_MODE": "improvement", "TARGET_FILLER_IMPROVEMENT_PCT": "75"})
    previous = [{"attempt_number": 1, "status": "error", "meets_targets": None, "fillers_per_min": None},
                {"attempt_number": 2, "status": "feedback", "meets_targets": 0, "fillers_per_min": 8.0},
                {"attempt_number": 3, "status": "feedback", "meets_targets": 0, "fillers_per_min": 2.0}]
    target = filler_target(cfg, previous)
    assert target["mode"] == "improvement" and target["max_per_min"] == 6.0
    assert target["basis"] == "75% of attempt 2's 8 per minute"
    assert "75% of attempt 2's 8 per minute" in filler_target_text(target, cfg)


def test_filler_target_improvement_first_attempt_falls_back_to_absolute():
    cfg = load_config({"FILLER_TARGET_MODE": "improvement"})
    target = filler_target(cfg, [])
    assert target["mode"] == "absolute" and target["max_per_min"] == 4.0
    assert "first attempt" in target["basis"]


def test_absolute_mode_keeps_the_baseline_feedback_wording():
    cfg = load_config()
    assert filler_target_text(filler_target(cfg, []), cfg) == "target at most 4 per minute"
    assert filler_target_text(None, cfg) == "target at most 4 per minute"


def test_unknown_filler_target_mode_is_an_error():
    with pytest.raises(ValueError, match="FILLER_TARGET_MODE"):
        filler_target(load_config({"FILLER_TARGET_MODE": "relative"}), [])


# --- the 1 / 3 / 7 rule ---

@pytest.mark.parametrize("meets, gap_index, streak", [
    ([False], 0, 0),                     # not met: repeat the 1-day gap
    ([True], 1, 1),                      # met: move to 3 days
    ([True, False], 1, 0),               # not met: repeat 3 days
    ([True, False, True], 2, 1),         # met again: 7 days
    ([True, False, True, False], 2, 0),  # stays at 7
    ([True, True], 2, 2),                # two in a row: complete
])
def test_replay(meets, gap_index, streak):
    assert replay(meets, load_config()) == (gap_index, streak)


def test_schedule_meets_targets_moves_to_next_gap():
    cfg = load_config()
    schedule, stage = schedule_next([], content(), delivery(), filler_target(cfg, []), NOW, cfg)
    assert schedule["meets_targets"] and not schedule["complete"]
    assert (schedule["gap"], schedule["gap_unit"]) == (3.0, "days")
    assert schedule["next_due_at"] == "2026-12-10T15:00:00+00:00"
    assert schedule["focus"] == []
    assert stage["stage"] == "schedule_next" and stage["inputs"]["counted_meets_in_order"] == [True]


def test_schedule_not_met_repeats_gap_and_lists_focus():
    cfg = load_config()
    schedule, _ = schedule_next(history(True), content(covered=1, partial=1, missed=1), delivery(fillers_per_min=9),
                                filler_target(cfg, []), NOW, cfg)
    assert schedule["gap"] == 3.0 and schedule["streak"] == 0
    assert [f["text"] for f in schedule["focus"]] == ["Partial 0", "Missed 0",
                                                     "fillers: 9 (target <= 4 per minute)"]


def test_two_in_a_row_completes_the_reading():
    cfg = load_config()
    schedule, _ = schedule_next(history(True), content(), delivery(), filler_target(cfg, []), NOW, cfg)
    assert schedule["complete"] and schedule["next_due_at"] is None and schedule["gap"] is None


def test_uncounted_attempts_are_ignored():
    cfg = load_config()
    previous = [{"attempt_number": 1, "status": "feedback", "meets_targets": 1, "fillers_per_min": 1.0},
                {"attempt_number": 2, "status": "cant_assess", "meets_targets": None, "fillers_per_min": None}]
    schedule, _ = schedule_next(previous, content(), delivery(), filler_target(cfg, []), NOW, cfg)
    assert schedule["complete"]                          # attempts 1 and 3 are two in a row


def test_demo_mode_uses_minutes():
    cfg = load_config({"DEMO_MODE": "true"})
    schedule, _ = schedule_next([], content(), delivery(), filler_target(cfg, []), NOW, cfg)
    assert schedule["gap_unit"] == "minutes"
    assert schedule["next_due_at"] == "2026-12-07T15:03:00+00:00"
    assert first_due(NOW, cfg) == "2026-12-07T15:01:00+00:00"


def test_first_due_is_one_gap_after_adding():
    assert first_due(NOW, load_config()) == "2026-12-08T15:00:00+00:00"


def test_gaps_from_env_strings(monkeypatch):
    monkeypatch.setenv("SCHEDULE_GAPS", "2,4")
    cfg = load_config()
    assert first_due(NOW, cfg) == "2026-12-09T15:00:00+00:00"
