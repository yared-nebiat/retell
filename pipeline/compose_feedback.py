"""Stage 9: compose_feedback (code template only, no LLM; decision 2).

All earlier outputs -> the feedback the student sees, in three sections:
Content / Delivery / Structure. It only restates what earlier stages produced
(plus targets from config), so it can't change or undo any verdict.
"""

import time


def clock(seconds):
    """83.4 -> '1:23'"""
    seconds = int(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def content_lines(content):
    counts = content["counts"]
    total = sum(counts.values())
    lines = [f"You covered {counts['covered']} of {total} key points "
             f"({counts['partial']} partly, {counts['missed']} missed)."]

    for verdict, heading in (("covered", "Covered"), ("partial", "Partly covered"), ("missed", "Missed")):
        items = [v for v in content["verdicts"] if v["verdict"] == verdict]
        if not items:
            continue
        lines.append(f"{heading}:")
        for v in items:
            line = f"  - {v['key_point_text']}"
            if v["evidence"]:
                line += f' You said: "{v["evidence"]}"'
            if verdict == "partial" and v["explanation"]:
                line += f" ({v['explanation']})"
            lines.append(line)

    if content["wrong_claims"]:
        lines.append("Things you said that contradict the article:")
        for claim in content["wrong_claims"]:
            lines.append(f'  - You said: "{claim["transcript_excerpt"]}" '
                         f'The article says: "{claim["article_passage"]}"')
    return lines


def filler_target_text(fillers_target, cfg):
    """Absolute mode keeps the baseline wording; improvement mode says what it's based on."""
    if fillers_target is None or fillers_target["mode"] == "absolute":
        limit = fillers_target["max_per_min"] if fillers_target else cfg.TARGET_MAX_FILLERS_PER_MIN
        return f"target at most {limit:g} per minute"
    return f"target at most {fillers_target['max_per_min']:g} per minute, {fillers_target['basis']}"


def filler_label(cfg):
    """Which words were counted as fillers, so the number can be read correctly."""
    label = ", ".join(cfg.FILLER_WORDS)
    if cfg.FILLER_CLASSIFIER_ENABLED:
        label += "; and " + ", ".join(f'"{p}"' for p in cfg.CLASSIFIER_CANDIDATES) + " when used as fillers"
    return label


def delivery_lines(delivery, cfg, fillers_target=None):
    lines = []
    if delivery["wpm"] is not None:
        lines.append(f"Pace: {delivery['wpm']:.0f} words per minute "
                     f"(target {cfg.TARGET_MIN_WPM:.0f}-{cfg.TARGET_MAX_WPM:.0f}).")
    thirds = [s["wpm"] for s in delivery["pace_by_segment"]]
    if thirds and None not in thirds:
        lines.append("Pace by thirds of your explanation: "
                     + " / ".join(f"{wpm:.0f}" for wpm in thirds) + " words per minute.")

    filler_line = f"Filler words ({filler_label(cfg)}): {delivery['filler_count']}"
    if delivery["fillers_per_min"] is not None:
        filler_line += f" ({delivery['fillers_per_min']:.1f} per minute; {filler_target_text(fillers_target, cfg)})"
    lines.append(filler_line + ".")

    pauses = delivery["long_pauses"]
    if pauses:
        where = ", ".join(f'{p["duration_sec"]:.1f} s after "{p["after_word"]}" ({clock(p["start"])})'
                          for p in pauses)
        lines.append(f"Long pauses (over {delivery['pause_threshold_sec']:g} s): {len(pauses)}: {where}.")
    else:
        lines.append(f"Long pauses (over {delivery['pause_threshold_sec']:g} s): none.")
    return lines


def structure_lines(structure_note):
    return [structure_note] if structure_note else ["Not assessed yet."]


def compose_feedback(content, delivery, structure_note, cfg, fillers_target=None):
    """Run stage 9. Returns (feedback, stage_record).

    feedback = {"content": [lines], "delivery": [lines], "structure": [lines], "text": str}
    """
    started = time.monotonic()
    feedback = {
        "content": content_lines(content),
        "delivery": delivery_lines(delivery, cfg, fillers_target),
        "structure": structure_lines(structure_note),
    }
    feedback["text"] = "\n\n".join(
        title + "\n" + "\n".join(feedback[key])
        for title, key in (("CONTENT", "content"), ("DELIVERY", "delivery"), ("STRUCTURE", "structure"))
    )
    stage = {
        "stage": "compose_feedback",
        "inputs": {"from": "outputs of content_check, verify, delivery_metrics, structure_feedback",
                   "filler_target": fillers_target},
        "parsed_output": feedback,
        "error": None,
        "duration_sec": round(time.monotonic() - started, 3),
    }
    return feedback, stage
