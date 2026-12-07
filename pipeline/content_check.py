"""Stage 6: content_check (LLM).

transcript + key points + article -> a verdict per key point (covered / partial /
missed) with a transcript excerpt as evidence, plus claims that contradict the
article (each with the transcript excerpt and the article passage).
"""

from pipeline.llm import run_llm_stage
from pipeline.prompts import fill_prompt, load_prompt
from pipeline.text import loosely_contains

VERDICTS = ("covered", "partial", "missed")

SCHEMA = {
    "type": "object",
    "properties": {
        "verdicts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key_point_id": {"type": "string"},
                    "verdict": {"type": "string", "enum": list(VERDICTS)},
                    "evidence": {"type": "string"},
                    "explanation": {"type": "string"},
                },
                "required": ["key_point_id", "verdict", "evidence", "explanation"],
            },
        },
        "wrong_claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "transcript_excerpt": {"type": "string"},
                    "article_passage": {"type": "string"},
                    "explanation": {"type": "string"},
                },
                "required": ["transcript_excerpt", "article_passage", "explanation"],
            },
        },
    },
    "required": ["verdicts", "wrong_claims"],
}


def format_key_points(key_points):
    """Key points as prompt lines:  [kp1] text (supporting quote: "...")"""
    return "\n".join(f'[{kp["id"]}] {kp["text"]} (supporting quote: "{kp["quote"]}")'
                     for kp in key_points)


def validate_content(parsed, key_points, transcript_text, article_text):
    """Check Gemini's answer and return (content, warnings). Raises ValueError if unusable.

    Unusable: a key point has no verdict, or a verdict isn't covered/partial/missed.
    Warnings (kept in the trace, not blocking): unknown or repeated key point ids,
    excerpts that don't appear in the transcript or article.
    """
    warnings = []
    by_id = {}
    for item in parsed.get("verdicts", []):
        kp_id = item.get("key_point_id")
        if kp_id not in {kp["id"] for kp in key_points}:
            warnings.append(f"Ignored a verdict for unknown key point id {kp_id!r}.")
        elif kp_id in by_id:
            warnings.append(f"Ignored a second verdict for {kp_id}.")
        else:
            by_id[kp_id] = item

    verdicts = []
    for kp in key_points:
        item = by_id.get(kp["id"])
        if item is None:
            raise ValueError(f"No verdict for key point {kp['id']}.")
        if item.get("verdict") not in VERDICTS:
            raise ValueError(f"Verdict for {kp['id']} is {item.get('verdict')!r}, not one of {VERDICTS}.")
        evidence = str(item.get("evidence", "")).strip()
        if item["verdict"] != "missed":
            if not evidence:
                warnings.append(f"{kp['id']} is {item['verdict']} but has no evidence.")
            elif not loosely_contains(transcript_text, evidence):
                warnings.append(f"{kp['id']}: evidence not found word for word in the transcript.")
        verdicts.append({
            "key_point_id": kp["id"],
            "key_point_text": kp["text"],
            "verdict": item["verdict"],
            "evidence": evidence,
            "explanation": str(item.get("explanation", "")).strip(),
        })

    wrong_claims = []
    for number, claim in enumerate(parsed.get("wrong_claims", []), start=1):
        claim = {key: str(claim.get(key, "")).strip()
                 for key in ("transcript_excerpt", "article_passage", "explanation")}
        if not loosely_contains(transcript_text, claim["transcript_excerpt"]):
            warnings.append(f"Wrong claim {number}: excerpt not found word for word in the transcript.")
        if not loosely_contains(article_text, claim["article_passage"]):
            warnings.append(f"Wrong claim {number}: passage not found word for word in the article.")
        wrong_claims.append(claim)

    counts = {verdict: sum(1 for v in verdicts if v["verdict"] == verdict) for verdict in VERDICTS}
    return {"verdicts": verdicts, "wrong_claims": wrong_claims, "counts": counts}, warnings


def content_check(transcript_text, key_points, article_text, cfg):
    """Run stage 6. Returns (content, stage_record); content is None on failure."""
    version = cfg.PROMPT_CONTENT_CHECK
    prompt = fill_prompt(load_prompt(version), ARTICLE=article_text,
                         KEY_POINTS=format_key_points(key_points), TRANSCRIPT=transcript_text)
    parsed, stage = run_llm_stage("content_check", version, prompt, SCHEMA, cfg,
                                  inputs={"transcript_chars": len(transcript_text),
                                          "key_point_ids": [kp["id"] for kp in key_points],
                                          "article_chars": len(article_text)})
    if parsed is None:
        return None, stage

    try:
        content, warnings = validate_content(parsed, key_points, transcript_text, article_text)
    except ValueError as err:
        stage["error"] = f"Gemini's content check had an unexpected format: {err}"
        return None, stage

    stage["parsed_output"] = content
    stage["warnings"] = warnings
    return content, stage
