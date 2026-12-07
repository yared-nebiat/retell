"""Runs the pipeline stages for one attempt, in a fixed order, and writes the trace.

    2 transcribe -> 3 guard_checks (+ guard_topic) -> 5 classify_fillers
    -> 4 delivery_metrics -> 6 content_check -> 7 verify -> 8 structure_feedback
    -> 9 compose_feedback -> 10 schedule_next

classify_fillers runs before delivery_metrics (decision 42): it only labels
filler words, and delivery_metrics is the single place they are counted.

(Stage 1, extract_key_points, runs earlier, when the article is added.)
Stage 10 runs only for feedback runs; other statuses get no schedule, so the
reading stays due (decision 4).

Each run ends with one of these statuses:
    feedback     all stages ran; feedback is ready
    cant_assess  recording too short or nearly empty (guard_checks)
    mismatch     the explanation is about a different article (guard_topic)
    error        an API call failed or something unexpected went wrong

Feedback is only produced after a successful transcript. The trace is saved
for every run, whatever the status. A failed call in any LLM stage (topic,
classifier, content, verify, structure) ends the run with status error: no
feedback is shown with a stage silently missing.

Optional stages: classify_fillers uses the LLM only when FILLER_CLASSIFIER_ENABLED
is true; verify is skipped when VERIFICATION_ENABLED is false.
"""

import time
import traceback

from pipeline import tracing
from pipeline.classify_fillers import classify_fillers
from pipeline.compose_feedback import compose_feedback
from pipeline.content_check import content_check
from pipeline.delivery_metrics import delivery_metrics
from pipeline.guard_checks import check_length, check_topic
from pipeline.schedule_next import filler_target, now_iso, schedule_next
from pipeline.structure_feedback import structure_feedback
from pipeline.transcribe import transcribe
from pipeline.verify import verify


def run_pipeline(cfg, *, article_text, key_points, key_point_version, audio_bytes,
                 audio_content_type, reading_id=None, attempt_number=None, tag=None, audio=None,
                 previous_attempts=None, now=None, retranscribe=False):
    """Run stages 2-10 for one recording. Returns the result dict (the CLI's result.json).

    previous_attempts: this reading's earlier attempts, oldest first, for scheduling
    (see pipeline/schedule_next.py). None or [] means this is the first attempt.
    now: ISO time of the attempt (default: the current time).
    retranscribe: skip the transcription cache and call Deepgram (CLI --retranscribe).
    """
    trace = tracing.start_trace(cfg, kind="attempt", reading_id=reading_id, tag=tag)
    trace["attempt_number"] = attempt_number
    trace["key_point_version"] = key_point_version
    trace["audio"] = audio or {"bytes": len(audio_bytes)}
    trace["prompt_versions"] = prompt_versions(cfg)
    trace["transcription_cache_used"] = False
    trace["started"] = time.monotonic()
    try:
        return _run_stages(cfg, trace, article_text, key_points, audio_bytes, audio_content_type,
                           previous_attempts or [], now or now_iso(), retranscribe)
    except Exception as err:  # a bug, not an API failure: still record it and tell the user
        trace["error"] = traceback.format_exc()
        return finish(cfg, trace, "error", f"Something went wrong while processing the recording ({err}).")


def prompt_versions(cfg):
    """The prompt version of every LLM stage this configuration runs."""
    versions = {"guard_topic": cfg.PROMPT_GUARD_TOPIC}
    if cfg.FILLER_CLASSIFIER_ENABLED:
        versions["classify_fillers"] = cfg.PROMPT_CLASSIFY_FILLERS
    versions["content_check"] = cfg.PROMPT_CONTENT_CHECK
    if cfg.VERIFICATION_ENABLED:
        versions["verify"] = cfg.PROMPT_VERIFY
    versions["structure_feedback"] = cfg.PROMPT_STRUCTURE_FEEDBACK
    return versions


def _run_stages(cfg, trace, article_text, key_points, audio_bytes, audio_content_type,
                previous_attempts, now, retranscribe):
    stages = trace["stages"]

    transcript, stage = transcribe(audio_bytes, audio_content_type, cfg, retranscribe)
    stages.append(stage)
    trace["transcription_cache_used"] = stage["cache_used"]
    if transcript is None:
        return finish(cfg, trace, "error", f"The recording couldn't be transcribed: {stage['error']}")

    status, reason, stage = check_length(transcript, cfg)
    stages.append(stage)
    if status != "ok":
        return finish(cfg, trace, status, reason, transcript=transcript)

    same_topic, reason, stage = check_topic(transcript["transcript"], article_text, cfg)
    stages.append(stage)
    if same_topic is None:
        return finish(cfg, trace, "error", f"The topic check failed: {stage['error']}", transcript=transcript)
    if not same_topic:
        return finish(cfg, trace, "mismatch",
                      f"This explanation doesn't seem to be about this article. {reason}",
                      transcript=transcript)

    labeled, stage = classify_fillers(transcript, cfg)
    stages.append(stage)
    if labeled is None:
        return finish(cfg, trace, "error", f"The filler classifier failed: {stage['error']}",
                      transcript=transcript)
    transcript = labeled

    delivery, stage = delivery_metrics(transcript["words"], cfg)
    stages.append(stage)

    content, stage = content_check(transcript["transcript"], key_points, article_text, cfg)
    stages.append(stage)
    if content is None:
        return finish(cfg, trace, "error", f"The content check failed: {stage['error']}",
                      transcript=transcript, delivery=delivery)

    verified, stage = verify(content, transcript["transcript"], key_points, article_text, cfg)
    stages.append(stage)
    if verified is None:
        return finish(cfg, trace, "error", f"The verification step failed: {stage['error']}",
                      transcript=transcript, delivery=delivery)
    content = verified

    structure_note, stage = structure_feedback(transcript["transcript"], key_points, cfg)
    stages.append(stage)
    if structure_note is None:
        return finish(cfg, trace, "error", f"The structure feedback failed: {stage['error']}",
                      transcript=transcript, delivery=delivery)

    fillers_target = filler_target(cfg, previous_attempts)
    feedback, stage = compose_feedback(content, delivery, structure_note, cfg, fillers_target)
    stages.append(stage)

    schedule, stage = schedule_next(previous_attempts, content, delivery, fillers_target, now, cfg)
    stages.append(stage)

    return finish(cfg, trace, "feedback", "Your feedback is ready.", transcript=transcript,
                  content=content, delivery=delivery, structure_note=structure_note, feedback=feedback,
                  schedule=schedule)


def finish(cfg, trace, status, message, transcript=None, content=None, delivery=None,
           structure_note=None, feedback=None, schedule=None):
    """Build the result, store it in the trace, save the trace, and return the result."""
    result = {
        "run_id": trace["run_id"],
        "status": status,
        "message": message,
        "reading_id": trace["reading_id"],
        "attempt_number": trace["attempt_number"],
        "tag": trace["tag"],
        "key_point_version": trace["key_point_version"],
        "transcript": transcript["transcript"] if transcript else None,
        "key_point_verdicts": content["verdicts"] if content else [],
        "wrong_claims": content["wrong_claims"] if content else [],
        "delivery_metrics": delivery,
        "structure_note": structure_note,
        "feedback": feedback,
        "feedback_text": feedback["text"] if feedback else None,
        "schedule": schedule,  # None unless status is feedback
        "config": trace["config"],
        "models": trace["models"],
        "prompt_versions": trace["prompt_versions"],
        "git_commit": trace["git_commit"],
        "transcription_cache_used": trace["transcription_cache_used"],
    }
    trace["status"] = status
    trace["result"] = result
    trace["duration_sec"] = round(time.monotonic() - trace.pop("started"), 2)
    tracing.save_trace(cfg, trace)
    return result
