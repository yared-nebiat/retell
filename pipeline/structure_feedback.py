"""Stage 8: structure_feedback (LLM).

transcript + key points -> one short note on how the explanation is organized
(does it open with the main idea, is the order easy to follow, does it end with
a conclusion). It does not judge content correctness or delivery; earlier
stages do that.
"""

from pipeline.content_check import format_key_points
from pipeline.llm import run_llm_stage
from pipeline.prompts import fill_prompt, load_prompt

SCHEMA = {
    "type": "object",
    "properties": {"note": {"type": "string"}},
    "required": ["note"],
}


def structure_feedback(transcript_text, key_points, cfg):
    """Run stage 8. Returns (note, stage_record); note is None if the call failed or was empty."""
    version = cfg.PROMPT_STRUCTURE_FEEDBACK
    prompt = fill_prompt(load_prompt(version), KEY_POINTS=format_key_points(key_points),
                         TRANSCRIPT=transcript_text)
    parsed, stage = run_llm_stage("structure_feedback", version, prompt, SCHEMA, cfg,
                                  inputs={"transcript_chars": len(transcript_text),
                                          "key_point_ids": [kp["id"] for kp in key_points]})
    if parsed is None:
        return None, stage

    note = str(parsed.get("note", "")).strip()
    if not note:
        stage["error"] = "Gemini returned an empty structure note."
        return None, stage
    stage["parsed_output"] = {"note": note}
    return note, stage
