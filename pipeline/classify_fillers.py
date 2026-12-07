"""Stage 5: classify_fillers. Labels which words are fillers; it never counts them.

Runs before delivery_metrics (decision 42), which is the single place fillers
are counted. Every word carries:
    is_filler         True / False
    filler_source     how the label was set: "word_list" (config FILLER_WORDS,
                      set in transcribe) or "classifier" (this stage)
    filler_phrase     the filler as counted, e.g. "um" or "you know"
    filler_continues  True on the second word of a two-word filler

FILLER_CLASSIFIER_ENABLED=false (default): the word-list labels are kept; no LLM call.
FILLER_CLASSIFIER_ENABLED=true: each occurrence of a CLASSIFIER_CANDIDATES phrase
("like", "you know", "basically", "so") is judged in context by the LLM: filler
or real word. Multi-word candidates are matched across consecutive words
(decision 8). Word-list fillers (um, uh, ...) are left as they are.
"""

from pipeline.llm import run_llm_stage
from pipeline.prompts import fill_prompt, load_prompt
from pipeline.transcribe import normalize_word

CONTEXT_WORDS = 6  # words shown on each side of a candidate

SCHEMA = {
    "type": "object",
    "properties": {
        "decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "is_filler": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["id", "is_filler", "reason"],
            },
        },
    },
    "required": ["decisions"],
}


def find_candidates(words, candidate_phrases):
    """Every occurrence of a candidate phrase, longest phrases matched first.

    Returns [{"id": 1, "phrase": "you know", "indexes": [12, 13], "context": "... [you know] ..."}].
    Words already labeled as fillers by the word list are skipped.
    """
    phrases = sorted({tuple(p.lower().split()) for p in candidate_phrases}, key=len, reverse=True)
    normalized = [normalize_word(w["word"]) for w in words]
    found, i = [], 0
    while i < len(words):
        for phrase in phrases:
            end = i + len(phrase)
            if tuple(normalized[i:end]) == phrase and not any(w["is_filler"] for w in words[i:end]):
                before = " ".join(w["punctuated_word"] for w in words[max(0, i - CONTEXT_WORDS):i])
                match = " ".join(w["punctuated_word"] for w in words[i:end])
                after = " ".join(w["punctuated_word"] for w in words[end:end + CONTEXT_WORDS])
                found.append({"id": len(found) + 1, "phrase": " ".join(phrase),
                              "indexes": list(range(i, end)),
                              "context": f"{before} [{match}] {after}".strip()})
                i = end
                break
        else:
            i += 1
    return found


def format_candidates(candidates):
    return "\n".join(f'{c["id"]}. "{c["phrase"]}": {c["context"]}' for c in candidates)


def apply_decisions(words, candidates, parsed):
    """Return (new word list, decisions, warnings). Candidates without a decision stay non-fillers."""
    by_id = {c["id"]: c for c in candidates}
    decided, warnings = {}, []
    for item in parsed.get("decisions", []):
        if item.get("id") not in by_id:
            warnings.append(f"Ignored a decision for unknown candidate id {item.get('id')!r}.")
        elif item["id"] in decided:
            warnings.append(f"Ignored a second decision for candidate {item['id']}.")
        else:
            decided[item["id"]] = item

    words = [dict(w) for w in words]  # copy: the input transcript is not changed
    decisions = []
    for c in candidates:
        item = decided.get(c["id"])
        if item is None:
            warnings.append(f"No decision for candidate {c['id']} ({c['phrase']!r}); kept as a real word.")
            continue
        is_filler = bool(item["is_filler"])
        decisions.append({"id": c["id"], "phrase": c["phrase"], "start": words[c["indexes"][0]]["start"],
                          "context": c["context"], "is_filler": is_filler,
                          "reason": str(item.get("reason", ""))})
        for position, index in enumerate(c["indexes"]):
            words[index].update(is_filler=is_filler,
                                filler_source="classifier",
                                filler_phrase=c["phrase"] if is_filler and position == 0 else None,
                                filler_continues=is_filler and position > 0)
    return words, decisions, warnings


def list_fillers(words):
    return [{"word": w["filler_phrase"], "start": w["start"], "source": w["filler_source"]}
            for w in words if w["is_filler"] and not w.get("filler_continues")]


def classify_fillers(transcript, cfg):
    """Run stage 5. Returns (transcript, stage_record); transcript is None if the LLM call failed."""
    if not cfg.FILLER_CLASSIFIER_ENABLED:
        stage = {
            "stage": "classify_fillers",
            "inputs": {"FILLER_CLASSIFIER_ENABLED": False, "FILLER_WORDS": list(cfg.FILLER_WORDS)},
            "parsed_output": {"method": "word_list", "fillers": list_fillers(transcript["words"])},
            "warnings": [],
            "error": None,
            "duration_sec": 0.0,
        }
        return transcript, stage

    candidates = find_candidates(transcript["words"], cfg.CLASSIFIER_CANDIDATES)
    inputs = {"FILLER_CLASSIFIER_ENABLED": True,
              "CLASSIFIER_CANDIDATES": list(cfg.CLASSIFIER_CANDIDATES),
              "candidates": [{k: c[k] for k in ("id", "phrase", "context")} for c in candidates]}
    if not candidates:
        stage = {"stage": "classify_fillers", "inputs": inputs, "prompt": None,
                 "parsed_output": {"method": "classifier", "decisions": [],
                                   "fillers": list_fillers(transcript["words"])},
                 "warnings": ["No candidate words found; no LLM call made."],
                 "error": None, "duration_sec": 0.0}
        return transcript, stage

    version = cfg.PROMPT_CLASSIFY_FILLERS
    prompt = fill_prompt(load_prompt(version), TRANSCRIPT=transcript["transcript"],
                         CANDIDATES=format_candidates(candidates))
    parsed, stage = run_llm_stage("classify_fillers", version, prompt, SCHEMA, cfg, inputs=inputs)
    if parsed is None:
        return None, stage

    words, decisions, warnings = apply_decisions(transcript["words"], candidates, parsed)
    stage["parsed_output"] = {"method": "classifier", "decisions": decisions, "fillers": list_fillers(words)}
    stage["warnings"] = warnings
    return dict(transcript, words=words), stage
