"""Stage 10: schedule_next (deterministic code, no LLM).

attempt history + this attempt's content and delivery -> targets met?, next due
date, focus areas.

Targets (config):
    coverage   (covered + PARTIAL_CREDIT * partial) / key points >= TARGET_COVERAGE_PCT
    accuracy   no wrong claims (nothing said that contradicts the article)
    fillers    per minute <= the filler target (see filler_target)
    pace       TARGET_MIN_WPM <= WPM <= TARGET_MAX_WPM

Scheduling rule (brief): gaps of 1, 3, then 7 days (SCHEDULE_GAPS). If the
attempt meets the targets, move to the next gap; if not, repeat the current gap.
After STREAK_TO_COMPLETE (2) attempts in a row that meet the targets, the
reading is complete. Only attempts with status "feedback" count (decision 4):
cant_assess / mismatch / error attempts get no schedule and the reading stays
due. DEMO_MODE turns days into minutes.

The state (current gap, streak) is not stored anywhere: it is recomputed from
the history every time, so it can always be explained from the attempts list.
"""

import time
from datetime import datetime, timedelta, timezone

FILLER_TARGET_MODES = ("absolute", "improvement")


def parse_time(iso):
    return datetime.fromisoformat(iso)


def to_iso(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def gap_delta(gap, cfg):
    return timedelta(minutes=float(gap)) if cfg.DEMO_MODE else timedelta(days=float(gap))


def first_due(created_iso, cfg):
    """When a new reading is first due: the first gap after it was added."""
    return to_iso(parse_time(created_iso) + gap_delta(cfg.SCHEDULE_GAPS[0], cfg))


# --- targets ---

def coverage_pct(counts, partial_credit):
    total = sum(counts.values())
    if total == 0:
        return None
    return round(100 * (counts["covered"] + partial_credit * counts["partial"]) / total, 1)


def filler_target(cfg, previous_attempts):
    """The filler-rate target for this attempt: {"mode", "max_per_min", "basis"}.

    In improvement mode the basis is the first counted (feedback) attempt's rate;
    if there is none yet (this is the first), the absolute target is used.
    """
    if cfg.FILLER_TARGET_MODE not in FILLER_TARGET_MODES:
        raise ValueError(f"FILLER_TARGET_MODE must be one of {FILLER_TARGET_MODES}, "
                         f"got {cfg.FILLER_TARGET_MODE!r}")
    absolute = {"mode": "absolute", "max_per_min": cfg.TARGET_MAX_FILLERS_PER_MIN, "basis": None}
    if cfg.FILLER_TARGET_MODE == "absolute":
        return absolute
    first = next((a for a in previous_attempts
                  if a["status"] == "feedback" and a.get("fillers_per_min") is not None), None)
    if first is None:
        return dict(absolute, basis="first attempt: absolute target (nothing to compare with yet)")
    return {"mode": "improvement",
            "max_per_min": round(first["fillers_per_min"] * cfg.TARGET_FILLER_IMPROVEMENT_PCT / 100, 2),
            "basis": f"{cfg.TARGET_FILLER_IMPROVEMENT_PCT:g}% of attempt {first['attempt_number']}'s "
                     f"{first['fillers_per_min']:g} per minute"}


def check_targets(content, delivery, fillers_target, cfg):
    """Returns {"met": bool, "checks": [{"name", "value", "target", "met"}]}."""
    coverage = coverage_pct(content["counts"], cfg.PARTIAL_CREDIT)
    wrong_claims = len(content["wrong_claims"])
    wpm, fillers = delivery["wpm"], delivery["fillers_per_min"]
    checks = [
        {"name": "coverage", "value": coverage, "target": f">= {cfg.TARGET_COVERAGE_PCT:g}%",
         "met": coverage is not None and coverage >= cfg.TARGET_COVERAGE_PCT},
        {"name": "wrong_claims", "value": wrong_claims, "target": "0", "met": wrong_claims == 0},
        {"name": "fillers", "value": fillers, "target": f"<= {fillers_target['max_per_min']:g} per minute",
         "met": fillers is not None and fillers <= fillers_target["max_per_min"]},
        {"name": "pace", "value": wpm, "target": f"{cfg.TARGET_MIN_WPM:g}-{cfg.TARGET_MAX_WPM:g} WPM",
         "met": wpm is not None and cfg.TARGET_MIN_WPM <= wpm <= cfg.TARGET_MAX_WPM},
    ]
    return {"met": all(c["met"] for c in checks), "checks": checks}


def focus_areas(content, targets):
    """What to work on next: key points not fully covered, things said that contradict the
    article, then delivery targets missed."""
    focus = [{"kind": "key_point", "key_point_id": v["key_point_id"], "text": v["key_point_text"],
              "verdict": v["verdict"]}
             for v in content["verdicts"] if v["verdict"] != "covered"]
    focus += [{"kind": "wrong_claim",
               "text": f'You said "{c["transcript_excerpt"]}", but the article says "{c["article_passage"]}"'}
              for c in content["wrong_claims"]]
    focus += [{"kind": c["name"], "text": f"{c['name']}: {c['value']} (target {c['target']})"}
              for c in targets["checks"] if not c["met"] and c["name"] not in ("coverage", "wrong_claims")]
    return focus


# --- the schedule ---

def replay(meets_in_order, cfg):
    """Walk the counted attempts in order. Returns (gap index, streak)."""
    index, streak = 0, 0
    for met in meets_in_order:
        if met:
            streak += 1
            index = min(index + 1, len(cfg.SCHEDULE_GAPS) - 1)
        else:
            streak = 0
    return index, streak


def schedule_next(previous_attempts, content, delivery, fillers_target, now_iso, cfg):
    """Run stage 10 for a feedback attempt. Returns (schedule, stage_record).

    previous_attempts: earlier attempts of this reading, oldest first:
        [{"attempt_number", "status", "meets_targets", "fillers_per_min"}]
    """
    started = time.monotonic()
    targets = check_targets(content, delivery, fillers_target, cfg)
    meets = [bool(a["meets_targets"]) for a in previous_attempts if a["status"] == "feedback"]
    meets.append(targets["met"])
    index, streak = replay(meets, cfg)
    complete = streak >= cfg.STREAK_TO_COMPLETE
    gap = cfg.SCHEDULE_GAPS[index]
    schedule = {
        "counted": True,
        "meets_targets": targets["met"],
        "targets": targets,
        "filler_target": fillers_target,
        "partial_credit": cfg.PARTIAL_CREDIT,
        "streak": streak,
        "complete": complete,
        "gap": None if complete else float(gap),
        "gap_unit": "minutes" if cfg.DEMO_MODE else "days",
        "next_due_at": None if complete else to_iso(parse_time(now_iso) + gap_delta(gap, cfg)),
        "focus": [] if complete else focus_areas(content, targets),
    }
    stage = {
        "stage": "schedule_next",
        "inputs": {"now": now_iso, "previous_attempts": previous_attempts,
                   "counted_meets_in_order": meets,
                   "SCHEDULE_GAPS": list(cfg.SCHEDULE_GAPS), "STREAK_TO_COMPLETE": cfg.STREAK_TO_COMPLETE,
                   "DEMO_MODE": cfg.DEMO_MODE},
        "parsed_output": schedule,
        "error": None,
        "duration_sec": round(time.monotonic() - started, 3),
    }
    return schedule, stage


def now_iso():
    return to_iso(datetime.now(timezone.utc))
