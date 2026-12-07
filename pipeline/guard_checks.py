"""Stage 3: guard_checks. Stop early with "can't assess" or "mismatch" when the
recording can't be judged fairly.

Two parts, each with its own trace record:
- guard_checks (code): recording too short (MIN_DURATION_SEC), or too few
  non-filler words (MIN_WORDS; this also catches silent or near-empty recordings).
- guard_topic (small LLM call): is the explanation clearly about a different
  article? Runs only if the code checks pass.
"""

from pipeline.llm import run_llm_stage
from pipeline.prompts import fill_prompt, load_prompt

TOPIC_SCHEMA = {
    "type": "object",
    "properties": {
        "same_topic": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["same_topic", "reason"],
}


def check_length(transcript, cfg):
    """Code checks. Returns (status, reason, stage_record); status is "ok" or "cant_assess"."""
    duration = transcript["duration_sec"] or 0.0
    content_words = sum(1 for w in transcript["words"] if not w["is_filler"])

    status, reason = "ok", None
    if duration < cfg.MIN_DURATION_SEC:
        status = "cant_assess"
        reason = (f"The recording is {duration:.0f} seconds long. Please record at least "
                  f"{cfg.MIN_DURATION_SEC:.0f} seconds so there's enough to give feedback on.")
    elif content_words < cfg.MIN_WORDS:
        status = "cant_assess"
        reason = (f"Only {content_words} words were recognized. Please explain the article in at "
                  f"least {cfg.MIN_WORDS} words, and check that your microphone is working.")

    stage = {
        "stage": "guard_checks",
        "inputs": {"audio_duration_sec": duration, "non_filler_words": content_words,
                   "MIN_DURATION_SEC": cfg.MIN_DURATION_SEC, "MIN_WORDS": cfg.MIN_WORDS},
        "parsed_output": {"status": status, "reason": reason},
        "error": None,
        "duration_sec": 0.0,
    }
    return status, reason, stage


def check_topic(transcript_text, article_text, cfg):
    """LLM check. Returns (same_topic, reason, stage_record); same_topic is None if the call failed."""
    version = cfg.PROMPT_GUARD_TOPIC
    prompt = fill_prompt(load_prompt(version), ARTICLE=article_text, TRANSCRIPT=transcript_text)
    parsed, stage = run_llm_stage("guard_topic", version, prompt, TOPIC_SCHEMA, cfg,
                                  inputs={"transcript_chars": len(transcript_text),
                                          "article_chars": len(article_text)})
    if parsed is None:
        return None, None, stage
    if not isinstance(parsed.get("same_topic"), bool):
        stage["error"] = "Gemini's topic check had no true/false same_topic field."
        return None, None, stage

    stage["parsed_output"] = parsed
    return parsed["same_topic"], str(parsed.get("reason", "")), stage
