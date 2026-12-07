"""Stage 1: extract_key_points (LLM). Runs once, when an article is added.

article text -> 5-7 key points, each with a short supporting quote.
"""

from pipeline import tracing
from pipeline.key_points import check_key_points, hash_key_points, normalize_key_points
from pipeline.llm import run_llm_stage
from pipeline.prompts import fill_prompt, load_prompt

SCHEMA = {
    "type": "object",
    "properties": {
        "key_points": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "quote": {"type": "string"},
                },
                "required": ["text", "quote"],
            },
        },
    },
    "required": ["key_points"],
}


def extract_key_points(article_text, cfg):
    """Run stage 1. Returns (key_points, stage_record).

    key_points is None if the stage failed; stage_record["error"] then says why.
    stage_record is what goes into the trace.
    """
    version = cfg.PROMPT_EXTRACT_KEY_POINTS
    prompt = fill_prompt(load_prompt(version), ARTICLE=article_text)
    parsed, stage = run_llm_stage("extract_key_points", version, prompt, SCHEMA, cfg,
                                  inputs={"article_chars": len(article_text)})
    if parsed is None:
        return None, stage

    try:
        key_points = normalize_key_points(parsed)
    except ValueError as err:
        stage["error"] = f"Gemini's key points had an unexpected format: {err}"
        return None, stage

    stage["parsed_output"] = key_points
    stage["warnings"] = check_key_points(key_points, article_text)
    return key_points, stage


def extract_with_trace(article_text, cfg, tag=None):
    """Run stage 1 and build its trace (used by the web app and `python -m retell.extract`).

    Returns (key_points or None, trace). The caller saves the trace, so it can add
    the reading id first.
    """
    trace = tracing.start_trace(cfg, kind="extract_key_points", tag=tag)
    trace["prompt_versions"] = {"extract_key_points": cfg.PROMPT_EXTRACT_KEY_POINTS}
    key_points, stage = extract_key_points(article_text, cfg)
    trace["stages"].append(stage)
    if key_points is None:
        trace["status"] = "error"
        return None, trace
    trace["status"] = "ok"
    trace["result"] = {"key_point_version": hash_key_points(key_points), "key_points": key_points,
                       "warnings": check_key_points(key_points, article_text)}
    return key_points, trace
