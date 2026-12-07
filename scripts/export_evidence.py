"""Generate an evidence Markdown file from trace JSONs. No API calls.

    python scripts/export_evidence.py --run <run_id> [--run <run_id> ...] --out evidence/<name>.md
        [--title "..."] [--traces-dir DIR ...]

For each run id:
- finds traces/<run_id>.json (searching --traces-dir, then TRACES_DIR from config,
  then evidence/traces/) and copies it into evidence/traces/;
- writes a section generated only from the trace: setup and flags, commit,
  status, per-stage latency, retries, errors and warnings, delivery metrics,
  filler tokens with their labeling source, key point verdicts with evidence,
  verify changes, and the structure note.

The file ends with "## Notes (human)", the only part written by a person. If the
output file already exists, its Notes section is kept, so evidence can be
regenerated without losing the interpretation.
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import load_config, project_path  # noqa: E402

EVIDENCE_TRACES = project_path("evidence/traces")
NOTES_HEADING = "## Notes (human)"
NOTES_PLACEHOLDER = "<!-- Written by a person, not generated. Everything above this section comes from the traces. -->"
FLAGS = ("FILLER_CLASSIFIER_ENABLED", "VERIFICATION_ENABLED", "DEEPGRAM_FILLER_WORDS", "WPM_INCLUDES_FILLERS",
         "DEMO_MODE", "SIMULATE_TRANSCRIPTION_FAILURE", "SIMULATE_LLM_FAILURE", "LLM_MAX_RETRIES",
         "LLM_TEMPERATURE", "PAUSE_THRESHOLD_SEC", "MIN_DURATION_SEC", "MIN_WORDS")


# --- finding and copying traces ---

def find_trace(run_id, traces_dirs):
    for directory in traces_dirs:
        path = Path(directory) / f"{run_id}.json"
        if path.exists():
            return path
    raise FileNotFoundError(f"No trace {run_id}.json in: {', '.join(str(d) for d in traces_dirs)}")


def copy_trace(path, dest_dir=None):
    dest_dir = Path(dest_dir or EVIDENCE_TRACES)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / path.name
    if path.resolve() != dest.resolve():
        shutil.copyfile(path, dest)
    return dest


# --- small formatting helpers ---

def fmt(value):
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return str(value)


def table(headers, rows):
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(fmt(cell).replace("|", "\\|").replace("\n", " ") for cell in row) + " |"
              for row in rows]
    return lines


def stage(trace, name):
    return next((s for s in trace["stages"] if s["stage"] == name), None)


def stage_note(s):
    if s.get("skipped"):
        return f"skipped ({s.get('reason')})"
    if s.get("error"):
        return f"error: {s['error']}"
    return "ok"


# --- sections ---

def setup_lines(trace):
    commit = trace["git_commit"]
    dirty = commit.endswith("-dirty")
    lines = [
        f"- **Kind:** {trace['kind']}",
        f"- **Created (UTC):** {trace['created_at']}",
        f"- **Status:** `{trace['status']}`",
        f"- **Commit:** `{commit}`" + (" (uncommitted changes to tracked files)" if dirty else " (clean tracked files)"),
        f"- **Tag:** {fmt(trace.get('tag'))}",
        f"- **Reading / attempt:** {fmt(trace.get('reading_id'))} / {fmt(trace.get('attempt_number'))}",
    ]
    if "key_point_version" in trace:
        lines.append(f"- **Key point version:** `{trace['key_point_version']}`")
    audio = trace.get("audio")
    if audio:
        parts = [f"{audio['bytes']:,} bytes"]
        if audio.get("filename"):
            parts.insert(0, f"`{audio['filename']}`")
        if audio.get("content_type"):
            parts.append(audio["content_type"])
        if audio.get("sha256"):
            parts.append(f"sha256 `{audio['sha256'][:16]}…`")
        lines.append(f"- **Audio:** {', '.join(parts)}")
    if "transcription_cache_used" in trace:
        lines.append(f"- **Transcription cache used:** {trace['transcription_cache_used']}")
    lines.append(f"- **Models:** " + ", ".join(f"{k} `{v}`" for k, v in trace["models"].items()))
    lines.append(f"- **Prompt versions:** " + ", ".join(f"{k} `{v}`" for k, v in trace["prompt_versions"].items()))
    config = trace["config"]
    lines.append("- **Flags and settings:** " + ", ".join(f"`{k}={fmt(config[k])}`" for k in FLAGS if k in config))
    lines += ["", "<details><summary>Full config</summary>", ""]
    lines += table(["Setting", "Value"], sorted(config.items()))
    lines += ["", "</details>"]
    return lines


def latency_lines(trace):
    rows, llm_total = [], 0.0
    for s in trace["stages"]:
        seconds = s.get("duration_sec") or 0.0
        is_llm = "prompt_version" in s
        if is_llm:
            llm_total += seconds
        rows.append((s["stage"], "LLM" if is_llm else "", f"{seconds:.2f}", len(s.get("retries", [])),
                     len(s.get("warnings", [])), stage_note(s)))
    lines = table(["Stage", "", "Seconds", "Retries", "Warnings", "Result"], rows)
    lines.append("")
    stage_sum = sum(s.get("duration_sec") or 0.0 for s in trace["stages"])
    lines.append(f"- **LLM stages:** {llm_total:.2f} s")
    lines.append(f"- **Sum of stages:** {stage_sum:.2f} s")
    if "duration_sec" in trace:
        lines.append(f"- **Run total (trace `duration_sec`):** {trace['duration_sec']:.2f} s")
    else:
        lines.append("- **Run total:** not recorded in this trace (added in Milestone 4)")
    return lines


def problem_lines(trace):
    lines = []
    for s in trace["stages"]:
        for r in s.get("retries", []):
            lines.append(f"- retry in `{s['stage']}`: {json.dumps(r)}")
        for w in s.get("warnings", []):
            lines.append(f"- warning in `{s['stage']}`: {w}")
        if s.get("error"):
            lines.append(f"- error in `{s['stage']}`: {s['error']}")
    if trace.get("error"):
        lines += ["- run error (traceback):", "", "```", trace["error"].rstrip(), "```"]
    return lines or ["None: no retries, warnings, or errors."]


def key_point_lines(trace):
    s = stage(trace, "extract_key_points")
    lines = table(["Id", "Key point", "Quote"],
                  [(kp["id"], kp["text"], kp["quote"]) for kp in s["parsed_output"] or []])
    if trace["result"]:
        lines += ["", f"Key point version: `{fmt(trace['result'].get('key_point_version'))}`"]
    return lines


def delivery_lines(result):
    d = result["delivery_metrics"]
    if not d:
        return ["Not computed in this run."]
    pauses = "; ".join(f"{p['duration_sec']:g} s after \"{p['after_word']}\" at {p['start']:g} s"
                       for p in d["long_pauses"]) or "none"
    thirds = " / ".join(fmt(seg["wpm"]) for seg in d["pace_by_segment"])
    rows = [
        ("Speaking time", f"{d['speaking_time_sec']:g} s"),
        ("Words (non-filler)", f"{d['word_count']} ({d['non_filler_word_count']})"),
        ("WPM", f"{fmt(d['wpm'])} (fillers {'included' if d['wpm_includes_fillers'] else 'excluded'})"),
        ("Pace by thirds (WPM)", thirds),
        ("Fillers", f"{d['filler_count']} ({fmt(d['fillers_per_min'])} per minute)"),
        ("Fillers by phrase", ", ".join(f"{k} ×{v}" for k, v in d["filler_counts_by_word"].items()) or "none"),
        (f"Long pauses (> {d['pause_threshold_sec']:g} s)", pauses),
    ]
    return table(["Metric", "Value"], rows)


def filler_lines(trace):
    s = stage(trace, "classify_fillers")
    out = s["parsed_output"] if s else None
    if not out:
        return [f"Not available ({stage_note(s) if s else 'stage missing'})."]
    lines = [f"Labeling method: `{out['method']}`", ""]
    lines += table(["Filler", "Start (s)", "Source"], [(f["word"], f["start"], f["source"]) for f in out["fillers"]]) \
        if out["fillers"] else ["No fillers labeled."]
    if out.get("decisions"):
        lines += ["", "Classifier decisions (every candidate):", ""]
        lines += table(["#", "Phrase", "Filler?", "Context", "Reason"],
                       [(d["id"], d["phrase"], "yes" if d["is_filler"] else "no", d["context"], d["reason"])
                        for d in out["decisions"]])
    return lines


def verdict_lines(result):
    verdicts = result["key_point_verdicts"]
    if not verdicts:
        return ["No content check in this run."]
    counts = {v: sum(1 for x in verdicts if x["verdict"] == v) for v in ("covered", "partial", "missed")}
    lines = [f"{counts['covered']} covered / {counts['partial']} partial / {counts['missed']} missed", ""]
    lines += table(["Id", "Verdict", "Evidence (transcript)", "Explanation"],
                   [(v["key_point_id"], v["verdict"], v["evidence"] or "–", v["explanation"]) for v in verdicts])
    lines += ["", f"Wrong claims: {len(result['wrong_claims'])}"]
    if result["wrong_claims"]:
        lines += [""] + table(["Student said", "Article says", "Explanation"],
                              [(c["transcript_excerpt"], c["article_passage"], c["explanation"])
                               for c in result["wrong_claims"]])
    return lines


def verify_lines(trace):
    s = stage(trace, "verify")
    if s is None:
        return ["Stage not in this trace."]
    if s.get("skipped") or s.get("error") or not s.get("parsed_output"):
        return [stage_note(s)]
    changes = s["parsed_output"]["changes"]
    if not changes:
        return ["Ran; confirmed everything (0 changes)."]
    return table(["Item", "Before", "After", "Reason"],
                 [(c["item"], json.dumps(c["before"]), json.dumps(c["after"]), c["reason"]) for c in changes])


def run_section(trace):
    lines = [f"## Run `{trace['run_id']}`", "", f"Trace: `evidence/traces/{trace['run_id']}.json`", "",
             "### Setup", ""] + setup_lines(trace)
    lines += ["", "### Stages and latency", ""] + latency_lines(trace)
    lines += ["", "### Retries, warnings, errors", ""] + problem_lines(trace)
    result = trace["result"] or {}
    if trace["kind"] == "extract_key_points":
        lines += ["", "### Key points", ""] + key_point_lines(trace)
        return lines
    if result.get("message"):
        lines += ["", f"Message: {result['message']}"]
    lines += ["", "### Delivery metrics", ""] + delivery_lines(result)
    lines += ["", "### Filler tokens", ""] + filler_lines(trace)
    lines += ["", "### Key point verdicts", ""] + verdict_lines(result)
    lines += ["", "### Verify changes", ""] + verify_lines(trace)
    lines += ["", "### Structure note", "", (f"> {result['structure_note']}" if result.get("structure_note")
                                              else "None in this run.")]
    if result.get("transcript"):
        lines += ["", "<details><summary>Transcript</summary>", "", result["transcript"], "", "</details>"]
    return lines


# --- the whole file ---

def existing_notes(out_path):
    if not out_path.exists():
        return None
    text = out_path.read_text(encoding="utf-8")
    if NOTES_HEADING not in text:
        return None
    return text.split(NOTES_HEADING, 1)[1].strip("\n")


def render(traces, title, notes=None, command=None):
    lines = [f"# {title}", "",
             "Generated by `scripts/export_evidence.py` from the traces below (no API calls). "
             "Do not edit above the Notes section; regenerate instead.", ""]
    if command:
        lines += [f"Regenerate: `{command}`", ""]
    lines += table(["Run", "Kind", "Status", "Created (UTC)"],
                   [(t["run_id"], t["kind"], t["status"], t["created_at"]) for t in traces])
    for trace in traces:
        lines += ["", *run_section(trace)]
    lines += ["", NOTES_HEADING, "", notes if notes else NOTES_PLACEHOLDER, ""]
    return "\n".join(lines)


def export(run_ids, out_path, title=None, traces_dirs=None, command=None):
    """Copy the traces into evidence/traces/ and write the Markdown file. Returns the output path."""
    out_path = Path(out_path)
    traces_dirs = list(traces_dirs or []) + [project_path(load_config().TRACES_DIR), EVIDENCE_TRACES]
    traces = []
    for run_id in run_ids:
        copied = copy_trace(find_trace(run_id, traces_dirs))
        traces.append(json.loads(copied.read_text(encoding="utf-8")))
    title = title or f"Evidence: {', '.join(run_ids)}"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render(traces, title, existing_notes(out_path), command), encoding="utf-8")
    return out_path


def unused_path(path, run_id):
    """For scripts: `path` if it doesn't exist yet, else `<stem>_<run_id>.md`, so a new run
    never overwrites evidence (and human notes) written for an earlier run."""
    path = Path(path)
    return path if not path.exists() else path.with_name(f"{path.stem}_{run_id}{path.suffix}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--run", action="append", required=True, help="run id (repeat for several)")
    parser.add_argument("--out", required=True, help="output Markdown file, e.g. evidence/m4_smoke_test.md")
    parser.add_argument("--title", help="heading for the file")
    parser.add_argument("--traces-dir", action="append", default=[], help="extra folder to look for traces in")
    args = parser.parse_args(argv)
    command = "python scripts/export_evidence.py " + " ".join(f"--run {r}" for r in args.run) + f" --out {args.out}"
    if args.title:
        command += f' --title "{args.title}"'
    path = export(args.run, args.out, args.title, args.traces_dir, command)
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
