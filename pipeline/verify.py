"""Stage 7: verify (LLM). A second pass over content_check's answer.

For each key point verdict the LLM either confirms it or changes it (new verdict,
new evidence, reason). For each wrong claim it either confirms it or removes it
(reason). It cannot add new key points or new wrong claims.

Every change is logged in the trace as {before, after, reason}, so the effect of
this stage can be measured. VERIFICATION_ENABLED=false skips the stage and keeps
content_check's answer as it is.
"""

from pipeline.content_check import VERDICTS, format_key_points
from pipeline.llm import run_llm_stage
from pipeline.prompts import fill_prompt, load_prompt
from pipeline.text import loosely_contains

SCHEMA = {
    "type": "object",
    "properties": {
        "key_point_checks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "key_point_id": {"type": "string"},
                    "action": {"type": "string", "enum": ["confirm", "change"]},
                    "new_verdict": {"type": "string", "enum": list(VERDICTS)},
                    "new_evidence": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["key_point_id", "action", "reason"],
            },
        },
        "wrong_claim_checks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim_number": {"type": "integer"},
                    "action": {"type": "string", "enum": ["confirm", "remove"]},
                    "reason": {"type": "string"},
                },
                "required": ["claim_number", "action", "reason"],
            },
        },
    },
    "required": ["key_point_checks", "wrong_claim_checks"],
}


def format_verdicts(verdicts):
    return "\n".join(f'[{v["key_point_id"]}] {v["verdict"]}; evidence: "{v["evidence"]}"; '
                     f'explanation: {v["explanation"]}' for v in verdicts)


def format_wrong_claims(wrong_claims):
    if not wrong_claims:
        return "(none)"
    return "\n".join(f'{n}. student said: "{c["transcript_excerpt"]}"; article says: '
                     f'"{c["article_passage"]}"; explanation: {c["explanation"]}'
                     for n, c in enumerate(wrong_claims, start=1))


def apply_checks(content, parsed, transcript_text):
    """Return (new content, changes, warnings). Anything unclear keeps the first-pass answer."""
    warnings, changes = [], []

    kp_checks = {}
    for item in parsed.get("key_point_checks", []):
        kp_id = item.get("key_point_id")
        if kp_id not in {v["key_point_id"] for v in content["verdicts"]}:
            warnings.append(f"Ignored a check for unknown key point id {kp_id!r}.")
        elif kp_id in kp_checks:
            warnings.append(f"Ignored a second check for {kp_id}.")
        else:
            kp_checks[kp_id] = item

    verdicts = []
    for v in content["verdicts"]:
        check = kp_checks.get(v["key_point_id"])
        if check is None:
            warnings.append(f"No check for {v['key_point_id']}; first-pass verdict kept.")
        elif check.get("action") == "change":
            new_verdict = check.get("new_verdict")
            if new_verdict not in VERDICTS:
                warnings.append(f"{v['key_point_id']}: change without a valid new verdict; kept.")
            else:
                new_evidence = "" if new_verdict == "missed" else str(check.get("new_evidence") or v["evidence"]).strip()
                if new_evidence and not loosely_contains(transcript_text, new_evidence):
                    warnings.append(f"{v['key_point_id']}: new evidence not found word for word in the transcript.")
                after = dict(v, verdict=new_verdict, evidence=new_evidence,
                             explanation=str(check.get("reason", "")).strip())
                changes.append({"item": v["key_point_id"],
                                "before": {"verdict": v["verdict"], "evidence": v["evidence"]},
                                "after": {"verdict": new_verdict, "evidence": new_evidence},
                                "reason": check.get("reason", "")})
                v = after
        verdicts.append(v)

    claim_checks = {}
    for item in parsed.get("wrong_claim_checks", []):
        number = item.get("claim_number")
        if not isinstance(number, int) or not 1 <= number <= len(content["wrong_claims"]):
            warnings.append(f"Ignored a check for unknown wrong claim {number!r}.")
        elif number not in claim_checks:
            claim_checks[number] = item

    wrong_claims = []
    for number, claim in enumerate(content["wrong_claims"], start=1):
        check = claim_checks.get(number)
        if check is None:
            warnings.append(f"No check for wrong claim {number}; kept.")
        elif check.get("action") == "remove":
            changes.append({"item": f"wrong_claim_{number}", "before": claim, "after": None,
                            "reason": check.get("reason", "")})
            continue
        wrong_claims.append(claim)

    counts = {verdict: sum(1 for v in verdicts if v["verdict"] == verdict) for verdict in VERDICTS}
    return {"verdicts": verdicts, "wrong_claims": wrong_claims, "counts": counts}, changes, warnings


def verify(content, transcript_text, key_points, article_text, cfg):
    """Run stage 7. Returns (content, stage_record); content is None if the LLM call failed."""
    if not cfg.VERIFICATION_ENABLED:
        return content, {"stage": "verify", "skipped": True, "reason": "VERIFICATION_ENABLED is false",
                         "error": None, "duration_sec": 0.0}

    version = cfg.PROMPT_VERIFY
    prompt = fill_prompt(load_prompt(version), ARTICLE=article_text,
                         KEY_POINTS=format_key_points(key_points), TRANSCRIPT=transcript_text,
                         VERDICTS=format_verdicts(content["verdicts"]),
                         WRONG_CLAIMS=format_wrong_claims(content["wrong_claims"]))
    parsed, stage = run_llm_stage("verify", version, prompt, SCHEMA, cfg,
                                  inputs={"first_pass_counts": content["counts"],
                                          "first_pass_wrong_claims": len(content["wrong_claims"])})
    if parsed is None:
        return None, stage

    new_content, changes, warnings = apply_checks(content, parsed, transcript_text)
    stage["parsed_output"] = {"changes": changes, "counts": new_content["counts"],
                              "wrong_claims": len(new_content["wrong_claims"])}
    stage["warnings"] = warnings
    return new_content, stage
