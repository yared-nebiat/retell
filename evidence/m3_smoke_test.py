"""M3 real smoke test: m0 recording vs. matching article, scratch DB. 4 real API calls.

At the end it calls scripts/export_evidence.py, which copies the traces to
evidence/traces/ and writes evidence/m3_smoke_test.md (or a run-id-named file if that exists).
"""
import json, sys
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import app
import db
from config import load_config, project_path
from scripts.export_evidence import export, unused_path

article = Path("data/m0_matching_article.txt").read_text(encoding="utf-8")
title, body = article.split("\n", 1)
audio = Path("data/recordings/m0_test.m4a")

with TestClient(app) as client:
    r = client.post("/readings", data={"title": title, "article": body.strip()}, follow_redirects=False)
    print("add reading:", r.status_code, r.headers.get("location"))
    if r.status_code != 303:
        print(r.text[:2000]); sys.exit(1)
    r = client.post("/readings/1/attempts", files={"audio": (audio.name, audio.read_bytes(), "audio/mp4")})
    print("upload:", r.status_code, r.json())

with db.session(project_path(load_config().DB_PATH)) as conn:
    traces = [json.loads(row[0]) for row in conn.execute("SELECT trace_json FROM traces ORDER BY created_at")]
for t in traces:
    print(f"\n=== trace {t['run_id']} kind={t['kind']} status={t['status']} commit={t['git_commit'][:12]}")
    for s in t["stages"]:
        print(f"  {s['stage']:<20} error={s.get('error')!r} retries={len(s.get('retries', []))} "
              f"warnings={s.get('warnings')} {s.get('duration_sec')}s")
kp_stage = traces[0]["stages"][0]
print("\nKEY POINTS:")
for kp in kp_stage["parsed_output"] or []:
    print(f"  [{kp['id']}] {kp['text']}")
res = traces[-1]["result"]
print("\nSTATUS:", res["status"], "|", res["message"])
d = res["delivery_metrics"]
if d:
    print("DELIVERY:", {k: d[k] for k in ("speaking_time_sec", "word_count", "non_filler_word_count", "wpm",
                                          "filler_count", "fillers_per_min", "filler_counts_by_word")})
    print("PAUSES:", d["long_pauses"])
    print("THIRDS:", [(s["word_count"], s["wpm"]) for s in d["pace_by_segment"]])
    print("FILLERS:", d["fillers"])
print("\nVERDICTS:")
for v in res["key_point_verdicts"]:
    print(f"  {v['key_point_id']} {v['verdict']:<8} evidence={v['evidence']!r}  ({v['explanation']})")
print("WRONG CLAIMS:", res["wrong_claims"])
print("\nFEEDBACK TEXT:\n" + (res["feedback_text"] or "(none)"))

run_ids = [t["run_id"] for t in traces]
out = unused_path("evidence/m3_smoke_test.md", run_ids[-1])
export(run_ids, out, "Milestone 3: real API smoke test", traces_dirs=[project_path(load_config().TRACES_DIR)])
print(f"\nEvidence written to {out} (fill in its Notes section).")
