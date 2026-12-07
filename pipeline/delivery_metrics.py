"""Stage 4: delivery_metrics (deterministic code, no API calls).

word timestamps -> pace (WPM), filler count and rate, long pauses, pace by thirds.

Rules (CLAUDE.md decisions 12-14):
- Speaking time runs from the first word's start to the last word's end, so
  silence before the first word and after the last is ignored.
- The gap between two words is next.start - previous.end; a negative gap
  (overlapping timestamps) counts as 0.
- A long pause is a gap strictly greater than PAUSE_THRESHOLD_SEC.
- Fillers count toward WPM only if WPM_INCLUDES_FILLERS is true.
- This stage is the single place fillers are counted. It uses the is_filler
  labels set by transcribe (word list) and classify_fillers, which runs first.
- A filler is counted once per phrase: "you know" is one filler. Both of its
  words are left out of WPM (when fillers are excluded), but only the first
  word starts a filler (the second has filler_continues = True).
"""

import time
from collections import Counter

from pipeline.transcribe import normalize_word

SEGMENTS = 3  # pace is reported per third of the speaking time


def per_minute(count, seconds):
    """count per minute over `seconds`, or None when no time has passed."""
    return round(count / (seconds / 60), 1) if seconds > 0 else None


def filler_phrase(word):
    """The filler as counted: "um", or "you know" for a two-word filler."""
    return word.get("filler_phrase") or normalize_word(word["word"])


def find_pauses(words, threshold_sec):
    """Gaps between consecutive words that are longer than threshold_sec."""
    pauses = []
    for previous, following in zip(words, words[1:]):
        gap = max(0.0, following["start"] - previous["end"])
        if gap > threshold_sec:
            pauses.append({
                "start": round(previous["end"], 2),
                "end": round(following["start"], 2),
                "duration_sec": round(gap, 2),
                "after_word": previous["punctuated_word"],
                "before_word": following["punctuated_word"],
            })
    return pauses


def pace_by_segment(counted_words, start, speaking_time, segments=SEGMENTS):
    """WPM in equal time slices of the speaking time. A word belongs to the slice its start falls in."""
    length = speaking_time / segments
    counts = [0] * segments
    for word in counted_words:
        index = int((word["start"] - start) / length) if length > 0 else 0
        counts[min(max(index, 0), segments - 1)] += 1
    return [
        {
            "segment": number + 1,
            "start": round(start + number * length, 2),
            "end": round(start + (number + 1) * length, 2),
            "word_count": count,
            "wpm": per_minute(count, length),
        }
        for number, count in enumerate(counts)
    ]


def compute_delivery_metrics(words, pause_threshold_sec, wpm_includes_fillers):
    """All delivery metrics for one transcript's word list."""
    filler_words = [w for w in words if w["is_filler"]]
    fillers = [w for w in filler_words if not w.get("filler_continues")]  # one per phrase
    counted = words if wpm_includes_fillers else [w for w in words if not w["is_filler"]]

    if words:
        start = words[0]["start"]
        speaking_time = max(w["end"] for w in words) - start
    else:
        start, speaking_time = 0.0, 0.0

    return {
        "speaking_time_sec": round(speaking_time, 2),
        "word_count": len(words),
        "non_filler_word_count": len(words) - len(filler_words),
        "wpm": per_minute(len(counted), speaking_time),
        "wpm_includes_fillers": wpm_includes_fillers,
        "filler_count": len(fillers),
        "fillers_per_min": per_minute(len(fillers), speaking_time),
        "filler_counts_by_word": dict(Counter(filler_phrase(w) for w in fillers)),
        "fillers": [{"word": filler_phrase(w), "start": round(w["start"], 2),
                     "source": w.get("filler_source")} for w in fillers],
        "pause_threshold_sec": pause_threshold_sec,
        "long_pauses": find_pauses(words, pause_threshold_sec),
        "pace_by_segment": pace_by_segment(counted, start, speaking_time) if words else [],
    }


def delivery_metrics(words, cfg):
    """Run stage 4. Returns (metrics, stage_record)."""
    started = time.monotonic()
    metrics = compute_delivery_metrics(words, cfg.PAUSE_THRESHOLD_SEC, cfg.WPM_INCLUDES_FILLERS)
    stage = {
        "stage": "delivery_metrics",
        "inputs": {
            "word_count": len(words),
            "settings": {
                "PAUSE_THRESHOLD_SEC": cfg.PAUSE_THRESHOLD_SEC,
                "WPM_INCLUDES_FILLERS": cfg.WPM_INCLUDES_FILLERS,
                "FILLER_WORDS": list(cfg.FILLER_WORDS),
            },
        },
        "parsed_output": metrics,
        "error": None,
        "duration_sec": round(time.monotonic() - started, 3),
    }
    return metrics, stage
