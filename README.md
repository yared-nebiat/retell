# Retell

A study tool: paste an article, explain it out loud from memory a day later, and get feedback on content (key points covered, missed, or contradicted) and delivery (fillers, pace, pauses, structure). See `BUILD_BRIEF.md` for the full design and `CLAUDE.md` for the decisions log.

Status: Milestone 3 (record and run the pipeline). The CLI interface will be documented here in Milestone 8.

## Setup

Requires Python 3.11+. Run these from the project root (Windows PowerShell):

```
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Activate the virtual environment (`.venv\Scripts\Activate.ps1`) in every new terminal before running the app, tests, or scripts. If PowerShell refuses to run the activation script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once. The `.venv` folder is gitignored.

Then edit `.env` and fill in `DEEPGRAM_API_KEY`, `GEMINI_API_KEY`, and `GEMINI_MODEL`.

## Configuration

All settings and their defaults are in `config.py`. Each value is resolved in this order (later wins):

1. the default in `config.py`
2. `.env` or an environment variable with the same name
3. a per-run override, e.g. `--set PAUSE_THRESHOLD_SEC=1.5` on the CLI (from Milestone 8)

Booleans accept `true/false`, `1/0`, `yes/no`, `on/off`. Lists such as `FILLER_WORDS` are comma-separated. API keys are never written to traces or results.

## Run the web app

```
uvicorn app.main:app --reload
```

Then open http://127.0.0.1:8000/. On first start the app creates `data/retell.db`.

| Page | What it's for |
|---|---|
| `/` | List of readings, with when each is next due |
| `/review` | Review list: due now, coming up (soonest first), complete |
| `/readings/new` | Paste an article. Gemini extracts 5–7 key points (stage 1), then the reading is saved |
| `/readings/{id}` | Student view: next review, what to focus on, past attempts, and the article. Key points are hidden |
| `/readings/{id}/progress` | Two attempts with feedback side by side (default: first vs. latest): coverage, verdict per key point, pace, fillers, pauses, targets |
| `/readings/{id}/record` | Record an explanation in the browser (or upload an audio file). The article is not shown |
| `/attempts/{id}` | Feedback for one attempt: Content / Delivery / Structure, plus the transcript |
| `/dev/readings/{id}` | Developer view: key points, warnings, the JSON edit form, key point versions, and runs (traces) |
| `/traces` | Developer list of all runs (traces), newest first. Filter by tag (`?tag=baseline` also shows `baseline/c04`), status, and kind. Also lists the trace files kept in `evidence/traces/` |
| `/trace/{run_id}` | Trace viewer: setup (commit, flags, models, prompt versions), then every stage in order, collapsible, with its inputs, exact prompt, raw output, parsed output, warnings, retries, and errors. Verify changes and classifier decisions are shown as tables. Opens traces from the database, `traces/`, or `evidence/traces/` |
| `/trace/{run_id}.json` | The raw trace JSON |
| `/health` | Health check (JSON) |

**Key points** are frozen once extracted. Editing them on the developer view saves a new version, identified by a 12-character hash of the key points. Earlier versions are never changed. The developer view warns (without blocking) if there aren't 5–7 points or a quote doesn't appear word for word in the article.

**Pipeline** (`pipeline/orchestrator.py`), run for each recording, in this order:

1. `transcribe`: Deepgram (`filler_words=true`, word timestamps). Fillers are marked with the `FILLER_WORDS` list.
2. `guard_checks` (code): too short (`MIN_DURATION_SEC`) or too few non-filler words (`MIN_WORDS`) → `cant_assess`.
3. `guard_topic` (LLM): clearly about a different article → `mismatch`.
4. `classify_fillers`: labels filler words (it doesn't count them). With `FILLER_CLASSIFIER_ENABLED=false` (default) the labels come from `FILLER_WORDS` and no LLM call is made. With it on, each `CLASSIFIER_CANDIDATES` phrase ("like", "you know", "basically", "so") is judged in context by the LLM (`classify_fillers_v1`). Each filler records its label source (`word_list` or `classifier`) in the trace; "you know" counts as one filler.
5. `delivery_metrics` (code): the single place fillers are counted. WPM, fillers per minute, long pauses (> `PAUSE_THRESHOLD_SEC`), pace by thirds.
6. `content_check` (LLM): covered / partial / missed per key point with transcript evidence, plus wrong claims.
7. `verify` (LLM, `VERIFICATION_ENABLED`, default on): a second pass that confirms or changes each verdict and confirms or removes each wrong claim. Every change is logged in the trace with before, after, and reason.
8. `structure_feedback` (LLM): a two-to-three-sentence note on how the explanation is organized.
9. `compose_feedback` (code template): the feedback text. It only restates the stages above.
10. `schedule_next` (code, feedback runs only): checks the targets and sets the next review. See **Scheduling** below.

Each run ends as `feedback`, `cant_assess`, `mismatch`, or `error`. A failed call in any LLM stage gives `error`. Feedback is only shown after a successful transcript. Every submission is stored as an attempt, whatever its status. Recordings are saved in `data/recordings/`, named by their content hash.

**Failure paths** (each ends with a clear message, and the attempt and trace are still saved):

| Situation | What happens |
|---|---|
| Too short (< `MIN_DURATION_SEC`) or nearly silent (< `MIN_WORDS` non-filler words) | `cant_assess`, no LLM calls |
| About a different article | `mismatch` (topic check), no further LLM calls |
| Deepgram down, rate-limited, or key rejected | `error` with Deepgram's reason; no retries (decision 41) |
| Gemini rate-limited or down | retried with backoff (`LLM_MAX_RETRIES`, every retry in the trace), then `error` naming the stage |
| `SIMULATE_TRANSCRIPTION_FAILURE` / `SIMULATE_LLM_FAILURE` | the same error paths, without calling the API |
| Instructions inside the article or transcript | every prompt wraps data in `<<<X_START>>>`/`<<<X_END>>>` and says not to follow instructions in it; `<<<`/`>>>` are removed from data, so it can't close its own delimiter |
| The same recording submitted twice for a reading | HTTP 409 with a link to the earlier attempt; nothing runs and no attempt is stored. Allowed again if the earlier attempt ended in `error` (that's a retry) |
| The server crashes or can't be reached | the recording page shows a plain message instead of a parse error |

Non-feedback statuses don't change the schedule.

**Scheduling** (`pipeline/schedule_next.py`):
- **Targets:** key point coverage ≥ `TARGET_COVERAGE_PCT` (80), no wrong claims (nothing that contradicts the article), fillers per minute ≤ the filler target, and pace between `TARGET_MIN_WPM` and `TARGET_MAX_WPM` (110–170).
- **Coverage %** = (covered + `PARTIAL_CREDIT` × partial) / key points. `PARTIAL_CREDIT` defaults to 0.5.
- **Filler target** (`FILLER_TARGET_MODE`):
  - `absolute` (default): at most `TARGET_MAX_FILLERS_PER_MIN` (4).
  - `improvement`: at most `TARGET_FILLER_IMPROVEMENT_PCT`% (75) of the first feedback attempt's rate. The first attempt itself uses the absolute target.
- **Gaps:** a new reading is due after the first gap. The gaps are `SCHEDULE_GAPS` (1, 3, 7 days). Meeting all targets moves to the next gap; missing one repeats the current gap. After `STREAK_TO_COMPLETE` (2) attempts in a row that meet the targets, the reading is complete.
- **What counts:** only `feedback` attempts count. Other statuses leave the due date alone.
- The gap and streak are recomputed from the attempt history each time, not stored.
- `DEMO_MODE=true` makes the gaps minutes.
- Student pages show titles and dates ("Attempt 2 · Dec 7, 3:14 pm", in the computer's local time). Ids and hashes appear only on developer and trace pages.

**Traces:** every pipeline run and every key point extraction writes a trace to `traces/<run_id>.json` and the `traces` table, including failed ones. A trace records the config, the git commit, the prompt version, the exact prompt, Gemini's raw output, retries, and errors.

## Tests

```
python -m pytest
```

Tests use synthetic data and a temporary database, and never call Deepgram or Gemini. The real Gemini call is blocked in every test; tests that need LLM output use a scripted fake (see `tests/conftest.py`).

## Scripts

- `python scripts/transcribe_test.py <audio>`: Milestone 0 feasibility check. Sends one file to Deepgram with filler words off and on and prints both results (uses Deepgram credit).
- `evidence/m3_smoke_test.py`: the Milestone 3 real-API smoke test (scratch database; 4 real calls). Run with `PYTHONPATH=.` from the project root.
- `evidence/m4_smoke_test.py`: the Milestone 4 real-API smoke test (all LLM stages on; Deepgram replayed from the M3 trace; 5 real Gemini calls).
- `python scripts/export_evidence.py --run <run_id> [--run ...] --out evidence/<name>.md [--title "..."]`: writes an evidence file generated only from traces (no API calls) and copies the traces into `evidence/traces/`. The only hand-written part is the final "## Notes (human)" section, which is kept when the file is regenerated. The smoke scripts call it automatically.
- `python scripts/compare_extract.py --reading-id <id>` or `--article <file.txt>`: runs key point extraction with several prompt versions (default v1 and v2) on the same article and prints them side by side. One real Gemini call per version; each writes a trace tagged `compare/extract`.

## Known limitations / later

- **Deepgram undercounts um/uh.** In the Milestone 0 test it caught 2 of 5 clearly spoken fillers, so filler counts are probably too low. Known baseline weakness; possible post-baseline experiment.
- **Key point extraction doesn't see the article title** (later: prompt v3). Stage 1 is given only the article body, but the title often states the headline fact. In the M2 test article, v1 and v2 both missed the headline counts. A v3 prompt with a `{{TITLE}}` placeholder would need the title passed to stage 1, and a way for the CLI's `--article` file to supply one (e.g. its first line). Not built.
- **Gemini free tier:** rate limits can slow or fail runs (calls are retried with backoff and every retry is in the trace; `LLM_CALL_DELAY_SEC` adds a pause between calls). Google's free-tier terms allow it to use submitted content, which here means articles and transcripts of students' explanations.
- **Latency:** feedback takes about 20 s to 1 minute (about 45 s in the M4 smoke test with all LLM stages on), because the LLM stages run one after another and Gemini's response time varies a lot (M3: topic check 3.8–22.9 s, content check 17.7–29.0 s; see `evidence/m3_smoke_test.md`). The upload waits for the whole pipeline. Milestone 4 added verify and structure_feedback (and the optional filler classifier), all run one after another; see `evidence/m4_smoke_test.md` for per-stage times. Not optimized yet.
- **Filler targets were set without evidence** (`TARGET_MAX_FILLERS_PER_MIN=4`); revisit after the labeling rules are settled. With the filler classifier on, the M4 smoke recording went from 3 to 9 fillers (12.5 per minute), far over the target.
- **LLM output varies between runs** even at temperature 0. LLM results are not cached on purpose (decision 6).

(The full list is completed in Milestone 8.)
