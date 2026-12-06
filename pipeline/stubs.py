"""Stages 5, 7, and 8 are stubs until Milestone 4.

Each stub passes its input through unchanged and writes a trace record that
says it was skipped, so every run's trace still lists all stages in order.
"""


def skipped_stage(name, reason="stub until Milestone 4"):
    return {"stage": name, "skipped": True, "reason": reason, "error": None, "duration_sec": 0.0}


def classify_fillers(transcript, cfg):
    """Stage 5 (stub): fillers stay as marked by FILLER_WORDS in transcribe."""
    return transcript, skipped_stage("classify_fillers")


def verify(content, transcript_text, article_text, cfg):
    """Stage 7 (stub): content_check verdicts are kept as they are."""
    return content, skipped_stage("verify")


def structure_feedback(transcript_text, key_points, cfg):
    """Stage 8 (stub): no structure note yet."""
    return None, skipped_stage("structure_feedback")
