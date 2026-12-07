"""M4 real smoke test: full pipeline with the filler classifier and verify on. At most 5 real Gemini calls.

To stay within the 5-call limit:
- Deepgram is NOT called: its raw response is replayed from the M3 smoke trace
  (same recording, data/recordings/m0_test.m4a).
- Key points are NOT extracted again: they come from the M3 extraction trace.
- LLM_MAX_RETRIES=0, so each LLM stage makes exactly one call:
  guard_topic, classify_fillers, content_check, verify, structure_feedback.
Traces go to data/m4_smoke/ (gitignored). At the end the script calls
scripts/export_evidence.py, which copies the trace to evidence/traces/ and writes
the evidence Markdown (evidence/m4_smoke_test.md, or a run-id-named file if that exists).

Run from the project root:  PYTHONPATH=. .venv/Scripts/python.exe evidence/m4_smoke_test.py
"""
import json
import os
from pathlib import Path

os.environ["DB_PATH"] = "data/m4_smoke/retell.db"
os.environ["TRACES_DIR"] = "data/m4_smoke/traces"

from config import load_config  # noqa: E402
from pipeline import transcribe  # noqa: E402
from pipeline.orchestrator import run_pipeline  # noqa: E402
from scripts.export_evidence import export, unused_path  # noqa: E402

M3_EXTRACT = Path("evidence/traces/20261206-233311-92de87.json")
M3_ATTEMPT = Path("evidence/traces/20261206-233316-6c3c9c.json")

article = Path("data/m0_matching_article.txt").read_text(encoding="utf-8")
title, body = article.split("\n", 1)
key_points = json.loads(M3_EXTRACT.read_text(encoding="utf-8"))["stages"][0]["parsed_output"]
m3_attempt = json.loads(M3_ATTEMPT.read_text(encoding="utf-8"))
deepgram_raw = m3_attempt["stages"][0]["raw_output"]

transcribe.send_to_deepgram = lambda cfg, audio_bytes, content_type: deepgram_raw  # replay, no call

cfg = load_config({"FILLER_CLASSIFIER_ENABLED": "true", "LLM_MAX_RETRIES": "0"})
result = run_pipeline(cfg, article_text=body.strip(), key_points=key_points,
                      key_point_version=m3_attempt["key_point_version"],
                      audio_bytes=Path("data/recordings/m0_test.m4a").read_bytes(),
                      audio_content_type="audio/mp4", attempt_number=1, tag="smoke/m4")

trace = json.loads((Path(cfg.TRACES_DIR) / f"{result['run_id']}.json").read_text(encoding="utf-8"))
print(f"run {trace['run_id']}  status={trace['status']}  commit={trace['git_commit']}")
print(f"prompt_versions: {trace['prompt_versions']}\n")
print(f"{'stage':<20} {'seconds':>8}  error / warnings")
llm_total = 0.0
for s in trace["stages"]:
    seconds = s.get("duration_sec") or 0.0
    if "prompt_version" in s:
        llm_total += seconds
    note = "skipped" if s.get("skipped") else (s.get("error") or s.get("warnings") or "")
    print(f"{s['stage']:<20} {seconds:>8.2f}  {note}")
print(f"{'LLM stages total':<20} {llm_total:>8.2f}")
print(f"{'run total':<20} {trace['duration_sec']:>8.2f}  (transcribe replayed, so no Deepgram time)")

classify = next(s for s in trace["stages"] if s["stage"] == "classify_fillers")
print("\nCLASSIFIER DECISIONS:")
for d in classify["parsed_output"]["decisions"] if classify["parsed_output"] else []:
    print(f"  {d['id']}. {d['phrase']!r} filler={d['is_filler']}  {d['context']!r}  ({d['reason']})")

m3 = m3_attempt["result"]
print("\nM3 first-pass verdicts (previous run, for reference):",
      [v["verdict"] for v in m3["key_point_verdicts"]])
content = next(s for s in trace["stages"] if s["stage"] == "content_check")
if content["parsed_output"]:
    print("M4 content_check verdicts:", [v["verdict"] for v in content["parsed_output"]["verdicts"]],
          "wrong claims:", len(content["parsed_output"]["wrong_claims"]))
verify = next(s for s in trace["stages"] if s["stage"] == "verify")
print("VERIFY CHANGES:", json.dumps(verify["parsed_output"], indent=2) if verify["parsed_output"] else verify["error"])

d = result["delivery_metrics"]
if d:
    print("\nDELIVERY:", {k: d[k] for k in ("wpm", "filler_count", "fillers_per_min", "filler_counts_by_word")})
print("\nFEEDBACK TEXT:\n" + (result["feedback_text"] or f"(none) {result['message']}"))

out = unused_path("evidence/m4_smoke_test.md", result["run_id"])
export([result["run_id"]], out, "Milestone 4: real API smoke test", traces_dirs=[cfg.TRACES_DIR])
print(f"\nEvidence written to {out} (fill in its Notes section).")
