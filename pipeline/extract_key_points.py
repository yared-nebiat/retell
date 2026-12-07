"""Stage 1: extract_key_points (LLM). Runs once, when an article is added.

article text -> 5-7 key points, each with a short supporting quote.
"""

from pipeline.key_points import check_key_points, normalize_key_points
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
