# Retell

Project spec: @BUILD_BRIEF.md. Read it first. If it conflicts with the decisions log below, the log wins.

Within the decisions log, newer entries win over older ones.

## Git workflow

**Branches**
- `main`: stable, demo-ready checkpoints only. Every merge into main gets a tag (`m1`, `m2`, …, `baseline-v1`). Never commit directly to main.
- `develop`: integration branch. All work merges here first.
- `feature/m<N>-<short-name>`, branched from develop, one per milestone or smaller task.
- `fix/<short-name>` for bug fixes, branched from develop.
- `exp/exp<N>-<short-name>` for post-baseline experiments, branched from develop.

**Commits**
- Small, focused commits with conventional prefixes: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`, `chore:`, `exp:`.
- Claude may commit on feature/fix/exp branches. Show the commit list at the end of each milestone.
- Never commit `.env`, `data/`, `traces/`, recordings, or keys. Check `git status` before every commit.

**Definition of done (before asking to merge)**
1. `pytest` passes. Tests make no network calls (mock or use synthetic data; never call Deepgram or Gemini).
2. The app starts and `/health` returns 200.
3. Manual test steps are given for anything that needs a real API call or the browser.
4. CLAUDE.md and the README are updated if anything changed.

**Merging (only after the user says "approved")**
- feature → develop: `git merge --no-ff`, then delete the branch.
- develop → main: at approved milestone checkpoints, `--no-ff`, then tag.
- Never force-push or rewrite history on develop or main.
- Experiment branches merge into develop with the new flag defaulting to off, whether kept or not, so `baseline-v1` stays reproducible. Changing a default is its own approved commit.

**Remote:** if a GitHub remote exists, push feature branches freely; push develop, main, and tags only after approved merges.

## Decisions log

### 2026-11-25
1. **Fillers:** If Milestone 0 confirms Deepgram does not mark fillers, count them in our own code using a filler word list in config (um, uh, mhm, ...).
2. **compose_feedback:** Template only, no LLM pass, for the baseline. It may only state what earlier stages produced. (Architecture table in `BUILD_BRIEF.md` updated.)
3. **Key point versions:** Every attempt and trace stores a key-point version hash. Editing key points creates a new version; old attempts keep their original reference.
4. **Scheduling:** `cant_assess` / `mismatch` / `error` runs do not count toward or against the pass streak; the reading stays due.
5. **Gemini limits:** LLM calls retry with exponential backoff; optional `LLM_CALL_DELAY_SEC` config adds a delay between calls. Every retry is recorded in the trace. README known limitations must cover free-tier rate limits and Google's free-tier data-use terms.
6. **No LLM result caching.** Run-to-run variance is a real property of the system; the evaluator measures it with repeats.
7. **Git:** Repository initialized; Milestone 0 committed.
8. **"you know":** Matched as a two-word sequence across Deepgram word tokens.
9. **Dependencies approved:** `python-dotenv`, `uvicorn`.

### 2026-11-25 (after Milestone 0 results; see `evidence/m0_notes.md`)
10. **Decision 1 confirmed.** Deepgram has no filler field; `filler_words=true` is required (with it off, 0 of 5 um/uh appear). Fillers are counted in our code with the `FILLER_WORDS` list in config.
11. **Known baseline weakness, not fixed now:** Deepgram undercounts um/uh (caught 2 of 5 clearly spoken fillers in the M0 test). Possible post-baseline experiments only.
12. **delivery_metrics, overlapping timestamps:** a negative gap between consecutive words counts as 0.
13. **delivery_metrics, edge silence:** silence before the first word and after the last word is not a pause and is not included in speaking time (speaking time = last word end - first word start).
14. **delivery_metrics, WPM:** whether fillers count toward WPM is config `WPM_INCLUDES_FILLERS`, default false.
15. **content_check:** spoken numbers (e.g., "twenty thirteen") must match digits in the article (e.g., "2013"). Handled in the content_check prompt.
16. **Git workflow adopted** (section above). Existing history kept as is: M0 script commit, then an M0 evidence/workflow commit on `main` tagged `m0`.
17. **Dependencies approved:** `jinja2` (HTML templates) and `python-multipart` (form posts and audio uploads). Added to `requirements.txt` when first used.
18. **Config defaults accepted** (in `config.py`): `MIN_DURATION_SEC=20`, `MIN_WORDS=30`, `FILLER_WORDS=um,uh,erm,mhm,hmm`, `TARGET_COVERAGE_PCT=80`, `TARGET_MAX_FILLERS_PER_MIN=4`, `TARGET_MIN_WPM=110`, `TARGET_MAX_WPM=170`, `LLM_MAX_RETRIES=3`, backoff 2s/4s/8s (`LLM_RETRY_BASE_DELAY_SEC=2`). How a "partial" verdict counts toward coverage: to be proposed in Milestone 6.
19. **Resolved: template-only stands; brief corrected.** (`BUILD_BRIEF.md` row 9 had said "Code template + small LLM pass", conflicting with decision 2. The corrected brief says template only and that the decisions log wins on conflicts.)
20. **Virtual environment:** the project uses `.venv` (gitignored). README has the setup steps.

### 2026-11-25 (Milestone 2: builder choices, open to review)
21. **Key point format** (used by Gemini output after cleanup, the edit form, and key point JSON files): `[{"id": "kp1", "text": "...", "quote": "..."}]`, optionally wrapped as `{"key_points": [...]}`. Missing ids are filled by position.
22. **Key point version id** = first 12 hex characters of the SHA-256 of the canonical JSON. Saving identical key points again reuses the existing version.
23. **Key point warnings** (shown in the developer view and recorded in the trace; they don't block saving): the count isn't 5–7, or a quote isn't found word for word in the article (ignoring case, whitespace, and curly quotes).
24. **Key point extraction writes a trace** (`kind: "extract_key_points"`), including when it fails. A failed extraction saves no reading; the form is shown again with the error and the pasted text.
25. **One retry loop:** the Gemini SDK's own retries are turned off (`HttpRetryOptions(attempts=1)`), so every retry happens in `pipeline/llm.py` and is recorded. Retried: HTTP 429/500/502/503/504 and network errors. Not retried: other 4xx errors and invalid JSON.
26. **`google-genai` pinned to 3.x**: `pipeline/llm.py` uses 3.x details (`httpx2` network errors, `HttpRetryOptions`).
27. **Delimiters:** `<<<` and `>>>` are removed from any data inserted into a prompt, and placeholders are filled in one pass, so data can't close its own delimiter or pull in other data.
28. **Run ids** look like `20261125-142233-a1b2c3`. The trace's `git_commit` gets a `-dirty` suffix when tracked files have uncommitted changes.
29. **Extraction prompt v2 is the default** (`PROMPT_EXTRACT_KEY_POINTS=extract_key_points_v2`; v1 kept). Reason: in the user's M2 test, v1 favored vivid details over the article's central claims and one key point said more than its quote supported. v2 adds general rules: prioritize central claim, main argument, key evidence, and conclusion; each point fully supported by its quote; a final "would a reader expect this in a good summary / is anything missing" check. Not tuned to any specific article. Pending the user's test on a second article (`scripts/compare_extract.py`).
30. **v1 vs. v2 result on the M2 test article** (one run each, `evidence/m2_extract_v1_vs_v2.md`): v2 fixed quote support (v1's kp3, kp5, kp6 said more than their quotes; v2's points are covered by their quotes). v2 did **not** fix prioritization: both versions still miss the headline counts ("I don't know" 122 times / "I do not recall" 138 times, stated in the body) and the chip-smuggling question. Finding: the extractor is never given the article title, which here states the headline fact. Proposed (not built): a v3 prompt with a `{{TITLE}}` placeholder, with the title passed to stage 1.

### 2026-12-06 (Milestone 3: builder choices, open to review)
31. **Stage 3 is two trace records:** `guard_checks` (code: duration and non-filler word count) and `guard_topic` (LLM, prompt `guard_topic_v1`), which runs only if the code checks pass. `guard_topic` answers false only when the transcript is clearly about something else; a poor or partly wrong explanation is still on topic.
32. ~~Stage order as in the brief: delivery_metrics (4) before classify_fillers (5).~~ Superseded by decision 42.
33. **Stubs:** classify_fillers, verify, and structure_feedback live in `pipeline/stubs.py` until Milestone 4; they pass data through and write a `skipped` trace record, so every trace lists all stages in order.
34. **Content check validation:** a missing verdict or a verdict outside covered/partial/missed is an error (status `error`). Unknown/duplicate key point ids, missing evidence, and excerpts not found in the transcript or article are warnings in the trace. The key points sent to the prompt include their supporting quotes.
35. **Loose text matching** (`pipeline/text.py`) ignores case, punctuation, quote style, and whitespace. It's used for key point quotes (slightly more lenient than in M2: punctuation no longer matters) and content check excerpts.
36. **Recording page:** the article is not shown while recording; a file upload is offered as an alternative to the microphone. The upload is processed synchronously (the page waits up to a minute).
37. **Every submission is an attempt** with the next attempt number, whatever its status. Recordings are saved as `data/recordings/<first 16 hex of sha256><ext>`; the hash is stored for duplicate handling in Milestone 7.
38. **Result shape** (stored in `attempts.result_json`, the trace's `result`, and later the CLI's result.json): `run_id, status, message, reading_id, attempt_number, tag, key_point_version, transcript, key_point_verdicts, wrong_claims, delivery_metrics, structure_note, feedback, feedback_text, config, models, prompt_versions, git_commit, transcription_cache_used`.
39. **Unexpected exceptions** inside the pipeline are caught, recorded with a traceback in the trace (`error`), and shown as status `error`; they are never silent.
40. **`save_trace` creates the tables if needed**, so the pipeline can run (e.g. from the CLI) before the web app has ever started.
41. **No Deepgram retries** for now; a failed call ends the run with status `error`. Revisit in Milestone 7 if needed.

### 2026-12-06 (user decisions after Milestone 3 review)
42. **classify_fillers runs before delivery_metrics.** The classifier only labels tokens; delivery_metrics is the single counter. With `FILLER_CLASSIFIER_ENABLED=false`, labels come from `FILLER_WORDS` (set in transcribe). Every word has a `filler_source` (`word_list` now, `classifier` from Milestone 4), and the trace shows each filler's source. The guard checks, which run earlier, count non-filler words using the word-list labels.
43. **Extraction prompt v2 approved** and merged into develop. **v3 (article title placeholder) deferred:** listed in README "Known limitations / later"; not built now.
44. **Real API smoke tests:** up to 5 real API calls per milestone, using only `data/recordings/m0_test.m4a` and throwaway articles (e.g. `data/m0_matching_article.txt`). The user tests the microphone.
45. **GitHub remote:** `origin` = https://github.com/yared-nebiat/retell.git.


### 2026-12-07 (Milestone 4: builder choices, open to review)
46. **Stubs removed** (supersedes decision 33). classify_fillers, verify, and structure_feedback are real stages; `pipeline/stubs.py` is gone. verify still writes a `skipped` record when `VERIFICATION_ENABLED=false`, so every trace lists all stages.
47. **Any LLM stage failure ends the run with status `error`** (topic, classifier, content, verify, structure). No feedback is shown with a stage silently missing or unverified.
48. **Filler classifier** (`FILLER_CLASSIFIER_ENABLED`, default off): only the `CLASSIFIER_CANDIDATES` phrases (`like, you know, basically, so`) are sent to the LLM, each with 6 words of context on each side; word-list fillers (um, uh, ...) are never re-judged. No candidates → no LLM call. A candidate without a decision stays a real word (warning in the trace). When unsure, the prompt says "not a filler".
49. **Fillers are counted per phrase.** Each filler word has `filler_phrase`; the second word of "you know" has `filler_continues=true`, so "you know" counts as one filler but both words are excluded from non-filler word counts and WPM.
50. **verify actions:** per key point `confirm` or `change` (new verdict, new evidence, reason); per wrong claim `confirm` or `remove`. It cannot add key points or wrong claims. Missing or invalid checks keep the first-pass answer (warning). Every change is logged as `{item, before, after, reason}`; counts are recomputed.
51. **structure_feedback** sees the transcript and key points (not the article) and comments only on organization: opening, order, ending. An empty note is an error.
52. **`prompt_versions`** lists only the LLM stages the configuration runs. The trace has a total `duration_sec`; each stage keeps its own `duration_sec`.
53. **DEMO_MODE** stays unused until Milestone 6 (scheduling).

### 2026-12-07 (user decisions after Milestone 4 review)
54. **Evidence is generated by code.** `scripts/export_evidence.py` builds evidence Markdown from traces only (no LLM calls) and copies the traces to `evidence/traces/`. The only hand-written part is the final "## Notes (human)" section, which survives regeneration. Smoke scripts call the exporter automatically; if the target file already exists they write `<name>_<run_id>.md` so earlier notes aren't attached to new numbers.
55. **Filler target stays at 4/min.** Listed in known limitations: set without evidence; revisit after labeling rules.

### 2026-12-07 (Milestone 5: builder choices, open to review)
56. **Trace pages are developer pages** (dev banner, like `/dev/readings`). `/traces` filters by tag, status, and kind; a tag filter also matches tags under it (`baseline` → `baseline/c04`, not `baseline2`). Newest 500 shown.
57. **`/trace/{run_id}` reads the database first, then trace files** in `TRACES_DIR` and `evidence/traces/`, so evidence traces from scratch runs open in the same viewer. Run ids must be letters, digits, `-`, `_` (no paths).
58. **The viewer adds nothing to the trace**: it shows the stored fields as they are (JSON re-indented), with tables only for verify changes and classifier decisions. Fields it doesn't know are still shown under their own names. The next scheduled date is added in Milestone 6.
59. **Shared flag list:** `pipeline.tracing.FLAG_KEYS` is used by both the viewer and `export_evidence.py`.

### 2026-12-07 (user decisions after Milestone 5)
60. **`.claude/launch.json` is gitignored** (local preview config).
61. **Pre-baseline evidence:** run `20261206-235442-e2783d` exported to `evidence/pre_baseline_harsh_grading.md` as is; grading not changed.

### 2026-12-07 (Milestone 6: builder choices, open to review)
62. **Proposal: "partial" counts as half a key point** for coverage: coverage % = (covered + `PARTIAL_CREDIT` × partial) / key points, `PARTIAL_CREDIT=0.5`. Reason: a partial verdict means part of the point was stated, so 0 would treat it like "missed" and 1 like "covered". With 0.5, 4 covered / 2 partial / 1 missed is 71% (0 → 57%, 1 → 86%). Pending your approval; the value is config, so it can be changed later.
63. **Filler target modes:** `FILLER_TARGET_MODE=absolute` (default, ≤ `TARGET_MAX_FILLERS_PER_MIN`) or `improvement` (≤ `TARGET_FILLER_IMPROVEMENT_PCT`% of the first *feedback* attempt's rate). The first attempt in improvement mode uses the absolute target. In absolute mode the feedback text is unchanged from M5. Note: a first attempt with 0 fillers per minute gives a target of 0.
64. **Stage 10 `schedule_next`** runs only for feedback runs and is recorded in the trace. The gap index and streak are recomputed from the attempt history every time, not stored. A new reading is due one gap (1 day) after it's added. Meeting all targets moves to the next gap (1 → 3 → 7, stays at 7); missing one repeats the current gap. `STREAK_TO_COMPLETE` (2) in a row → complete. If a complete reading is attempted again and misses a target, it becomes active again.
65. **Result shape adds `schedule`** (decision 38): `{counted, meets_targets, targets{met, checks}, filler_target, partial_credit, streak, complete, gap, gap_unit, next_due_at, focus}`, or `null` for non-feedback runs. `run_pipeline` takes `previous_attempts` and `now`; with none, a run is treated as a first attempt (CLI).
66. ~~Targets are only coverage, fillers, and pace.~~ Superseded by decision 71.
67. **Focus areas** = the key points not fully covered, plus any delivery target missed. They're shown on the student's reading page (next to the article, which the student can already reread), not on the recording page.
68. **Student-facing labels:** titles and "Attempt 2 · Dec 7, 3:14 pm" in the server's local time; status words instead of codes; no run ids or hashes (they remain on developer and trace pages, and as link targets). One button style for all `<button>`s and `a.button`s. Pre-M6 attempts show "–" for targets (they have feedback but were never checked).
69. **Trace lists break ties by insertion order** (`rowid`), not by random run-id suffix.

### 2026-12-07 (user decisions after Milestone 6 review)
70. **`PARTIAL_CREDIT=0.5` accepted** (decision 62).
71. **Wrong claims block meeting the targets.** New target "no wrong claims" (value = number of wrong claims after verify, target 0), shown in the targets table. Reason: the proposal defines complete as "covers the key points accurately". Each wrong claim is listed in the focus areas.

### 2026-12-07 (Milestone 7: builder choices, open to review; kept minimal on purpose)
72. **Duplicate recordings** (same audio SHA-256, same reading): HTTP 409, nothing runs, no attempt stored, with a link to the earlier attempt. Exception: if the earlier attempt with that audio ended in `error`, resubmitting is a retry and runs normally. The same audio for a different reading is allowed (it would usually be `mismatch`). Duplicate detection is exact bytes only: a re-encoded copy of the same speech is a new recording.
73. **Recording page errors:** a non-JSON server response (crash) or an unreachable server shows a plain sentence instead of a JS parse error. Error messages from the pipeline are shown as they are.
74. **Unchanged in M7:** no Deepgram retries (decision 41 stands); no upload size limit; Gemini error text is passed through in the message. The baseline failure probes are meant to find what's still weak.
75. **Tests make the existing failure paths explicit** (`tests/test_failure_paths.py`), including a check that every placeholder in every prompt file sits inside its own delimiters.

### 2026-12-07 (Milestone 8: builder choices, open to review)
76. **The duplicate-recording check is web-only** (it lives in the upload route). `retell.run` runs identical audio as often as asked; each run gets its own run id and trace, and no attempt is stored. Tested in `tests/test_cli.py`.
77. **Transcription cache:** key = SHA-256 of the audio bytes + the Deepgram request parameters; the file in `TRANSCRIPT_CACHE_DIR` holds Deepgram's raw response. It's used by the web app and the CLI. `--retranscribe` skips the lookup and refreshes the entry. Only successfully parsed responses are cached; unreadable entries are ignored. `SIMULATE_TRANSCRIPTION_FAILURE` still fails even when a cached copy exists. The trace records `cache_used`, `cache_key`, and `retranscribe`.
78. **CLI exit codes:** `retell.run`: 0 when result.json is written (any status), 2 for bad arguments or input (nothing run). `retell.extract`: 0 written, 1 extraction failed, 2 bad input. If extraction fails inside `retell.run`, result.json is still written with status `error`.
79. **CLI runs have no history:** scheduling treats each as a first attempt; `reading_id` and `attempt_number` are null.
80. **`extract_with_trace`** (pipeline/extract_key_points.py) is shared by the web app and `retell.extract`, so both write the same extraction trace (now also with the key point warnings).
81. **Audio content type** for the CLI comes from the file extension (`.m4a` → `audio/mp4`, etc.); unknown extensions are sent as `application/octet-stream`.

### 2026-12-07 (after Milestone 8: baseline)
82. **Baseline frozen:** M8 merged; `m8` and `baseline-v1` tag the same commit on `main`. The build is complete.
83. **Post-baseline rules:** no behavior change except behind a new flag (default off) or a new prompt version. Any bug fix that would change outputs is raised with the user before it's made. UI-only changes are allowed but must not touch the pipeline.
84. **M8 repeat-run check** (runs `20261207-034132-5b1faf`, `-034302-13c5ab` cached, `-034411-d5a650` with `--retranscribe`, compared by script): all three transcripts identical (a fresh Deepgram call returned the same text as the cache); key point verdicts, wrong claims, filler counts and times, pauses, word counts and WPM identical across the three runs. LLM wording varied: the structure note (and so the feedback text) was worded differently in each run, and in run 2 two evidence excerpts (kp3, kp4) were the same quote without its leading words ("And, like," / "You know,").
85. **The M8 repeat-run check is backed by code:** `scripts/compare_m8.py` generates `evidence/m8_repeat_runs.md` from the three result files; the three traces are in `evidence/traces/`.
86. **M0 vs. M3/M8 filler count (2 vs. 3) is not caused by the request.** `scripts/transcribe_test.py` and `pipeline/transcribe.py` send identical parameters (`model=nova-3`, `filler_words=true`, `punctuate=true`), content type (`audio/mp4`), and bytes. Two fresh Deepgram calls in M8 matched word for word with identical timestamps (only 6 confidence values differed, by at most 0.013), so "Deepgram varies on the same file" in `evidence/m3_smoke_test.md` was corrected: the difference is between Nov 25 and Dec 6, cause unknown (M0 didn't record Deepgram's model version; December responses report `2026-11-13.34821`).
87. **Deepgram model version in the trace (metadata only).** The transcribe stage record has `deepgram_model` = `{id, name, version, arch}` read from Deepgram's `metadata.model_info` (null if absent or on failure; a list if Deepgram reports several). For a cached transcript it comes from the cached response, so it's the model that produced it. The version was already inside `raw_output`; this makes it a field of its own. Not added to result.json; transcripts and outputs unchanged (tests: `tests/test_transcribe_metadata.py`).

### 2026-12-08 (baseline redefined)
88. **No baseline evals had run yet, so the baseline is redefined as baseline-v1.1 (baseline-v1 + metadata-only deepgram_model trace field; outputs identical, verified by tests).** `baseline-v1` stays on `0e3276a`; `baseline-v1.1` tags the merge of `fix/trace-deepgram-version` on `main`. Experiments and evals compare against `baseline-v1.1`.
