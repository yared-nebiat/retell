"""Unit tests for stage 4 (delivery_metrics) on hand-made word timestamps."""

from pipeline.delivery_metrics import compute_delivery_metrics, find_pauses, pace_by_segment


def w(word, start, end, filler=False):
    return {"word": word.lower(), "punctuated_word": word, "start": start, "end": end,
            "confidence": 1.0, "is_filler": filler, "filler_source": "word_list" if filler else None}


def metrics(words, threshold=2.0, include_fillers=False):
    return compute_delivery_metrics(words, threshold, include_fillers)


# --- speaking time and WPM ---

def test_wpm_uses_first_start_to_last_end_ignoring_edge_silence():
    # Speech from 2.0 s to 32.0 s = 30 s; silence before and after is not in the word list's span.
    words = [w(f"w{i}", 2.0 + i * 0.5, 2.4 + i * 0.5) for i in range(59)] + [w("last", 31.5, 32.0)]
    m = metrics(words)
    assert m["speaking_time_sec"] == 30.0
    assert m["word_count"] == 60
    assert m["wpm"] == 120.0


def test_fillers_excluded_from_wpm_by_default():
    words = [w("um", 0.0, 0.5, filler=True)] + [w(f"w{i}", 1.0 + i, 1.5 + i) for i in range(29)]
    # speaking time 0.0 -> 29.5 s; 29 non-filler words
    m = metrics(words)
    assert m["speaking_time_sec"] == 29.5
    assert m["wpm"] == round(29 / (29.5 / 60), 1)
    assert m["non_filler_word_count"] == 29


def test_fillers_included_in_wpm_when_configured():
    words = [w("um", 0.0, 0.5, filler=True)] + [w(f"w{i}", 1.0 + i, 1.5 + i) for i in range(29)]
    m = metrics(words, include_fillers=True)
    assert m["wpm"] == round(30 / (29.5 / 60), 1)
    assert m["wpm_includes_fillers"] is True


def test_filler_count_rate_and_locations():
    words = [w("Um,", 0.0, 0.3, filler=True), w("so", 0.3, 0.6), w("uh", 30.0, 30.4, filler=True),
             w("um", 45.0, 45.3, filler=True), w("done", 59.5, 60.0)]
    m = metrics(words)
    assert m["filler_count"] == 3
    assert m["fillers_per_min"] == 3.0          # 3 fillers in 60 s
    assert m["filler_counts_by_word"] == {"um": 2, "uh": 1}
    assert m["fillers"][0] == {"word": "Um,", "start": 0.0, "source": "word_list"}


def test_empty_and_single_word_transcripts_do_not_divide_by_zero():
    empty = metrics([])
    assert empty["wpm"] is None and empty["fillers_per_min"] is None
    assert empty["long_pauses"] == [] and empty["pace_by_segment"] == []

    single = metrics([w("hello", 1.0, 1.0)])
    assert single["speaking_time_sec"] == 0.0
    assert single["wpm"] is None


# --- pauses ---

def test_pause_detection_reports_location_and_duration():
    words = [w("productive.", 10.96, 11.52), w("It's", 14.55, 14.88), w("like", 14.88, 15.12)]
    [pause] = find_pauses(words, 2.0)
    assert pause == {"start": 11.52, "end": 14.55, "duration_sec": 3.03,
                     "after_word": "productive.", "before_word": "It's"}


def test_pause_threshold_is_strictly_greater_than():
    words = [w("a", 0.0, 1.0), w("b", 3.0, 3.5), w("c", 5.6, 6.0)]  # gaps: exactly 2.0, then 2.1
    pauses = find_pauses(words, 2.0)
    assert [p["after_word"] for p in pauses] == ["b"]


def test_overlapping_timestamps_count_as_zero_gap():
    # From Milestone 0: "on" ends at 29.75 but "top" starts at 29.25.
    words = [w("on", 29.20, 29.75), w("top", 29.25, 29.97), w("the", 30.53, 30.85)]
    assert find_pauses(words, 0.0) == [{"start": 29.97, "end": 30.53, "duration_sec": 0.56,
                                        "after_word": "top", "before_word": "the"}]


def test_silence_before_first_and_after_last_word_is_not_a_pause():
    words = [w("hello", 5.0, 5.5), w("there", 5.6, 6.0)]  # audio might run 0-20 s
    assert metrics(words, threshold=1.0)["long_pauses"] == []


# --- pace by thirds ---

def test_pace_by_thirds():
    # 30 s of speech: 10 words in the first third, 5 in the second, 15 in the third.
    words = ([w("a", i * 1.0, i * 1.0 + 0.5) for i in range(10)]
             + [w("b", 10.0 + i * 2.0, 10.0 + i * 2.0 + 0.5) for i in range(5)]
             + [w("c", 20.0 + i * (10 / 15), 20.0 + i * (10 / 15) + 0.3) for i in range(14)]
             + [w("end", 29.5, 30.0)])
    segments = pace_by_segment(words, start=0.0, speaking_time=30.0)
    assert [s["word_count"] for s in segments] == [10, 5, 15]
    assert [s["wpm"] for s in segments] == [60.0, 30.0, 90.0]
    assert segments[0]["start"] == 0.0 and segments[2]["end"] == 30.0
