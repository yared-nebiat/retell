"""Stage 5: classify_fillers. Labels which words are fillers; it never counts them.

Runs before delivery_metrics (decision 42), which is the single place fillers
are counted. Every word carries:
    is_filler      True / False
    filler_source  how the label was set: "word_list" (config FILLER_WORDS,
                   set in transcribe) or "classifier" (this stage, Milestone 4)

FILLER_CLASSIFIER_ENABLED=false (default): the word-list labels are kept as they are.
FILLER_CLASSIFIER_ENABLED=true: the LLM classifier for "like" / "you know" /
"basically" / "so" comes in Milestone 4; until then the word-list labels are kept
and the trace says so.
"""


def classify_fillers(transcript, cfg):
    """Run stage 5. Returns (transcript, stage_record); the word labels may be updated."""
    method = "word_list"  # until the classifier exists, labels always come from FILLER_WORDS
    warnings = []
    if cfg.FILLER_CLASSIFIER_ENABLED:
        warnings.append("FILLER_CLASSIFIER_ENABLED is true, but the classifier is built in "
                        "Milestone 4; word-list labels were kept.")

    fillers = [{"word": w["punctuated_word"], "start": w["start"], "source": w["filler_source"]}
               for w in transcript["words"] if w["is_filler"]]
    stage = {
        "stage": "classify_fillers",
        "inputs": {"word_count": len(transcript["words"]),
                   "FILLER_CLASSIFIER_ENABLED": cfg.FILLER_CLASSIFIER_ENABLED,
                   "FILLER_WORDS": list(cfg.FILLER_WORDS)},
        "parsed_output": {"method": method, "fillers": fillers},
        "warnings": warnings,
        "error": None,
        "duration_sec": 0.0,
    }
    return transcript, stage
