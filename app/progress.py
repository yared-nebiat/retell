"""Progress across attempts: two feedback attempts side by side (/readings/{id}/progress).

Only reads stored results; nothing is recomputed by the pipeline. Coverage uses
the value stage 10 stored with the attempt; older attempts (before stage 10
existed) get it computed the same way from their verdict counts.
"""

from pipeline.schedule_next import coverage_pct

VERDICT_LABELS = {"covered": "Covered", "partial": "Partly", "missed": "Missed"}


def coverage_of(result, cfg):
    schedule = result.get("schedule")
    if schedule:
        return next(c["value"] for c in schedule["targets"]["checks"] if c["name"] == "coverage")
    counts = {v: sum(1 for x in result["key_point_verdicts"] if x["verdict"] == v)
              for v in ("covered", "partial", "missed")}
    return coverage_pct(counts, cfg.PARTIAL_CREDIT)


def fmt(value, suffix=""):
    return "–" if value is None else f"{value:g}{suffix}"


def summary_rows(a, b, cfg):
    """[(label, value for a, value for b)]"""
    def row(label, get):
        return (label, get(a["result"]), get(b["result"]))

    def met(result):
        schedule = result.get("schedule")
        return "–" if not schedule else ("Yes" if schedule["meets_targets"] else "No")

    def delivery(key, suffix=""):
        return lambda r: fmt((r.get("delivery_metrics") or {}).get(key), suffix)

    def count(verdict):
        return lambda r: str(sum(1 for v in r["key_point_verdicts"] if v["verdict"] == verdict))

    return [
        row("Key point coverage", lambda r: fmt(coverage_of(r, cfg), "%")),
        row("Covered / partly / missed",
            lambda r: f"{count('covered')(r)} / {count('partial')(r)} / {count('missed')(r)}"),
        row("Things that contradict the article", lambda r: str(len(r["wrong_claims"]))),
        row("Pace (words per minute)", delivery("wpm")),
        row("Filler words per minute", delivery("fillers_per_min")),
        row("Long pauses", lambda r: str(len((r.get("delivery_metrics") or {}).get("long_pauses", [])))),
        row("Met all targets", met),
    ]


def key_point_rows(a, b):
    """[(key point text, verdict label in a, verdict label in b)], in key point order."""
    verdicts_a = {v["key_point_id"]: v for v in a["result"]["key_point_verdicts"]}
    verdicts_b = {v["key_point_id"]: v for v in b["result"]["key_point_verdicts"]}
    ids = list(verdicts_a) + [i for i in verdicts_b if i not in verdicts_a]
    rows = []
    for kp_id in ids:
        text = (verdicts_b.get(kp_id) or verdicts_a[kp_id])["key_point_text"]
        rows.append((text,
                     VERDICT_LABELS.get(verdicts_a[kp_id]["verdict"], "–") if kp_id in verdicts_a else "–",
                     VERDICT_LABELS.get(verdicts_b[kp_id]["verdict"], "–") if kp_id in verdicts_b else "–"))
    return rows


def compare(a, b, cfg):
    """a and b are attempt rows from db.list_attempts (with "result")."""
    return {
        "summary": summary_rows(a, b, cfg),
        "key_points": key_point_rows(a, b),
        "key_points_changed": a["result"]["key_point_version"] != b["result"]["key_point_version"],
    }
