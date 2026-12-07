"""Readable labels for student-facing pages (Jinja filters).

Times are stored as UTC ISO strings and shown in the server's local time zone
(the app runs on the student's own machine). Ids and hashes are never shown on
student pages; developer and trace pages show them.
"""

from datetime import datetime, timezone

STATUS_LABELS = {
    "feedback": "Feedback ready",
    "cant_assess": "Couldn't assess (too short or too quiet)",
    "mismatch": "Seemed to be about a different article",
    "error": "Something went wrong",
}


def local(iso):
    return datetime.fromisoformat(iso).astimezone()


def when(iso, now=None):
    """'Dec 7, 3:14 pm' (the year is added when it isn't the current year)."""
    if not iso:
        return ""
    moment = local(iso)
    date_text = f"{moment:%b} {moment.day}"
    if moment.year != (now or datetime.now(timezone.utc)).astimezone().year:
        date_text += f", {moment.year}"
    time_text = f"{moment.hour % 12 or 12}:{moment:%M} {'am' if moment.hour < 12 else 'pm'}"
    return f"{date_text}, {time_text}"


def day(iso):
    """'Dec 7'"""
    return f"{local(iso):%b} {local(iso).day}" if iso else ""


def status_label(status):
    return STATUS_LABELS.get(status, status)


def attempt_label(attempt):
    """'Attempt 2 · Dec 7, 3:14 pm' for an attempt row (needs attempt_number and created_at)."""
    return f"Attempt {attempt['attempt_number']} · {when(attempt['created_at'])}"


def relative(seconds):
    """3 days / 5 hours / 12 minutes / less than a minute (rounded, so 23 h 59 min is '1 day')."""
    minutes = round(seconds / 60)
    if minutes >= 23.5 * 60:
        n, unit = round(minutes / 1440), "day"
    elif minutes >= 60:
        n, unit = round(minutes / 60), "hour"
    elif minutes >= 1:
        n, unit = minutes, "minute"
    else:
        return "less than a minute"
    return f"{n} {unit}{'' if n == 1 else 's'}"


def due_label(reading, now=None):
    """'Complete', 'Due now', or 'Due in 3 days (Dec 10, 3:14 pm)' for a reading row."""
    if reading["status"] == "complete":
        return "Complete"
    if not reading["next_due_at"]:
        return "Due now"
    now = now or datetime.now(timezone.utc)
    seconds = (datetime.fromisoformat(reading["next_due_at"]) - now).total_seconds()
    if seconds <= 0:
        return "Due now"
    return f"Due in {relative(seconds)} ({when(reading['next_due_at'], now)})"


def is_due(reading, now=None):
    if reading["status"] == "complete":
        return False
    if not reading["next_due_at"]:
        return True
    return datetime.fromisoformat(reading["next_due_at"]) <= (now or datetime.now(timezone.utc))


def register(templates):
    templates.env.filters.update(when=when, day=day, status_label=status_label,
                                 attempt_label=attempt_label, due_label=due_label)
