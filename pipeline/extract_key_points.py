"""Stage 1: extract_key_points (LLM). Runs once, when an article is added.

article text -> 5-7 key points, each with a short supporting quote.
"""

import time

from pipeline.key_points import check_key_points, normalize_key_points
from pipeline.llm import LLMError, call_llm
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
    started = time.monotonic()
    prompt = fill_prompt(load_prompt(cfg.PROMPT_EXTRACT_KEY_POINTS), ARTICLE=article_text)
    stage = {
        "stage": "extract_key_points",
        "prompt_version": cfg.PROMPT_EXTRACT_KEY_POINTS,
        "inputs": {"article_chars": len(article_text)},
        "prompt": prompt,
        "raw_output": None,
        "parsed_output": None,
        "warnings": [],
        "retries": [],
        "error": None,
        "duration_sec": None,
    }

    key_points = None
    try:
        parsed, call = call_llm(cfg, prompt, SCHEMA)
    except LLMError as err:
        call = err.call
    else:
        try:
            key_points = normalize_key_points(parsed)
            stage["parsed_output"] = key_points
            stage["warnings"] = check_key_points(key_points, article_text)
        except ValueError as err:
            stage["error"] = f"Gemini's key points had an unexpected format: {err}"

    stage["raw_output"] = call["raw_output"]
    stage["retries"] = call["retries"]
    stage["error"] = stage["error"] or call["error"]
    stage["duration_sec"] = round(time.monotonic() - started, 2)
    return key_points, stage
