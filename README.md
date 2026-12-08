# Retell

A study tool: paste an article, explain it out loud from memory a day later, and get feedback on:
- **content**: key points covered, partly covered, or missed, and anything that contradicts the article;
- **delivery**: filler words, pace, long pauses, and structure.

Retell then schedules the next review until the explanation meets the targets.

The same pipeline runs from a **command-line interface** (used for evaluation) and a small **web app**. Every run writes a **trace** that records exactly what each stage received and returned.

- `BUILD_BRIEF.md`: the design.
- `CLAUDE.md`: the decisions log. Where the two disagree, the log wins.

Status: Milestones 0–8 done (CLI, transcription cache, failure paths, scheduling, trace viewer). Next: the saved baseline.

---

## 1. Setup

You need:
- **Python 3.11 or newer** (developed on 3.12) and git.
- A **Deepgram** API key (speech to text, https://deepgram.com; new accounts get free credit).
- A **Google Gemini** API key (https://aistudio.google.com; free tier).

Run all commands **from the project root** (the folder with `config.py`).

**Windows (PowerShell):**
```
git clone https://github.com/yared-nebiat/retell.git
cd retell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```
If PowerShell refuses to run the activation script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

**macOS / Linux:**
```
git clone https://github.com/yared-nebiat/retell.git
cd retell
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Activate the virtual environment in every new terminal before running anything.

Then open `.env` and fill in three values:
```
DEEPGRAM_API_KEY=...
GEMINI_API_KEY=...
GEMINI_MODEL=...      # a current Gemini model name from Google's docs, e.g. a "flash" model
```

`.env`, `data/` (database, recordings, transcription cache) and `traces/` are gitignored. API keys are never written to traces or results.

**Check the install** (no API calls, no keys needed):
```
python -m pytest
```
All tests should pass.

---

## 2. Command-line interface

There are two commands, both run from the project root with the virtual environment active.

### 2.1 Run the pipeline: `python -m retell.run`

```
python -m retell.run --article <path.txt> --audio <path> \
    [--key-points <path.json>] [--set FLAG=value ...] \
    [--tag <text>] [--retranscribe] \
    --out <result.json>
```

| Argument | Meaning |
|---|---|
| `--article` | The article as a UTF-8 text file. |
| `--audio` | The recording. Supported: `.m4a`, `.mp4`, `.mp3`, `.wav`, `.webm`, `.ogg`, `.flac`, `.aac` (the content type is taken from the extension). |
| `--key-points` | Optional. A key points JSON file (format below). If given, these frozen key points are used. If not, they're extracted from the article first, which costs one extra LLM call and writes its own trace. |
| `--set FLAG=value` | Optional, repeatable. Overrides one config value for this run only, e.g. `--set VERIFICATION_ENABLED=false`. Unknown names are an error. See section 5 for the list. |
| `--tag` | Optional free text stored in the trace and result, e.g. `baseline/c04`. Used to filter runs on the `/traces` page. |
| `--retranscribe` | Ignore the transcription cache and call Deepgram again (the cache entry is then refreshed). |
| `--out` | Where to write `result.json`. Parent folders are created. |

Example, with frozen key points:
```
python -m retell.extract --article cases/c04/article.txt --out cases/c04/key_points.json
python -m retell.run --article cases/c04/article.txt --audio cases/c04/talk.m4a \
    --key-points cases/c04/key_points.json --tag baseline/c04 --out results/c04_run1.json
```
On Windows PowerShell, put the command on one line, or end each line with a backtick (`` ` ``) instead of `\`.

The command prints one line, e.g. `20261207-101500-a1b2c3  feedback  (cached transcript)  -> results/c04_run1.json`.

**Exit codes**
- `0`: `result.json` was written, whatever its status. Read `status` to see how the run went.
- `2`: bad arguments or an unreadable/empty input file. Nothing ran and no result was written; the reason is printed on stderr.

**Running the same audio many times** (to measure consistency) is supported and expected:
- The CLI has no duplicate-recording check. That check exists only for uploads in the web app.
- Each run gets its own `run_id` and trace.
- The CLI stores no attempts and does no scheduling history. Every CLI run is treated as a first attempt.

**Transcription cache.** Deepgram's raw response is cached in `data/transcript_cache/`:
- The cache key is a hash of the audio bytes plus the Deepgram settings (`DEEPGRAM_MODEL`, `DEEPGRAM_FILLER_WORDS`).
- Re-running the same file reuses the cached transcript, so it costs no Deepgram credit, and every later stage sees exactly the same transcript.
- `result.json` and the trace say whether the cache was used (`transcription_cache_used`; the transcribe stage has `cache_used` and `cache_key`). The transcribe stage also records `deepgram_model`: the model name and version Deepgram reports (e.g. `general-nova-3`, `2026-11-13.34821`). For a cached transcript it is the model that originally made it.
- Changing a Deepgram setting or passing `--retranscribe` calls Deepgram again.
- Failed transcriptions are never cached.
- LLM results are never cached (decision 6), so repeat runs measure the LLM's run-to-run variance.

### 2.2 Extract key points only: `python -m retell.extract`

```
python -m retell.extract --article <path.txt> --out <key_points.json> [--set FLAG=value ...] [--tag <text>]
```
- Exit `0`: the file was written. Exit `1`: extraction failed; the reason is on stderr and in the trace. Exit `2`: bad arguments or input.
- Warnings are printed without failing, for example when the key point count isn't 5–7 or a quote isn't found in the article.

### 2.3 Key points file format

```json
{
  "key_points": [
    {"id": "kp1", "text": "The main claim, in one sentence.", "quote": "Supporting words copied from the article."},
    {"id": "kp2", "text": "...", "quote": "..."}
  ]
}
```
- A bare list `[{...}, ...]` also works.
- `id` is optional; missing ids become `kp1`, `kp2`, … by position.
- `retell.extract` also writes `run_id`, `key_point_version` and `warnings`. They're ignored when the file is read back.
- The **key point version** is the first 12 hex characters of a SHA-256 hash of the key points. It's recomputed on load, so a hand-edited file gets a new version automatically.

### 2.4 `result.json`

| Field | Meaning |
|---|---|
| `run_id` | e.g. `20261207-101500-a1b2c3`. The trace is `traces/<run_id>.json` and `/trace/<run_id>` in the web app. |
| `status` | `feedback` (all stages ran), `cant_assess` (too short or nearly silent), `mismatch` (about a different article), or `error` (an API failed or something unexpected happened). |
| `message` | One sentence explaining the status. |
| `tag` | The `--tag` value, or `null`. |
| `key_point_version` | The version of the key points used. |
| `transcript` | Deepgram's transcript, or `null` if transcription failed. |
| `key_point_verdicts` | `[{key_point_id, key_point_text, verdict: covered/partial/missed, evidence, explanation}]` after verification. `evidence` is a transcript excerpt. |
| `wrong_claims` | `[{transcript_excerpt, article_passage, explanation}]`: things said that contradict the article. |
| `delivery_metrics` | Speaking time, word counts, `wpm`, `filler_count`, `fillers_per_min`, `filler_counts_by_word`, `fillers` (each with its time and labeling source), `long_pauses` (each with its time and the word before it), and `pace_by_segment` (thirds). |
| `structure_note` | A short note on organization. |
| `feedback` / `feedback_text` | The feedback the student sees: Content / Delivery / Structure. It only restates the fields above. |
| `schedule` | Targets checked (coverage, no wrong claims, fillers, pace), whether they were met, the next due date, and focus areas. `null` unless `status` is `feedback`. |
| `config` | Every config value used (no keys). |
| `models`, `prompt_versions` | Which models and prompt files the run used. |
| `git_commit` | The code version. It ends in `-dirty` if tracked files had uncommitted changes. |
| `transcription_cache_used` | `true` if the transcript came from the cache. |
| `reading_id`, `attempt_number` | `null` for CLI runs. |

If key point extraction fails (no `--key-points`), `result.json` is still written with `status: error`, the same fields, and the extraction trace's `run_id`.

---

## 3. Web app

```
uvicorn app.main:app --reload
```
Open http://127.0.0.1:8000/. The database `data/retell.db` is created on first start.

| Page | What it's for |
|---|---|
| `/review` | What's due now, coming up, and complete |
| `/` | All readings, with when each is next due |
| `/readings/new` | Paste an article. Key points are extracted (stage 1) and frozen |
| `/readings/{id}` | Student view: the next review, what to focus on, past attempts, and the article (key points hidden) |
| `/readings/{id}/record` | Record in the browser, or upload an audio file. The article isn't shown |
| `/attempts/{id}` | Feedback: Content / Delivery / Structure, the targets, the next review, and the transcript |
| `/readings/{id}/progress` | Two attempts side by side (default: first vs. latest) |
| `/dev/readings/{id}` | Developer view: key points, warnings, a JSON edit form (saving makes a new version), versions, and runs |
| `/traces` | Developer: all runs, newest first; filter by tag (`baseline` also matches `baseline/c04`), status, and kind |
| `/trace/{run_id}` | Trace viewer: setup, then every stage in order (collapsible) with its inputs, exact prompt, raw and parsed output, warnings, retries, and errors |
| `/trace/{run_id}.json` | The raw trace |
| `/health` | Health check (JSON) |

Web uploads differ from the CLI in two ways:
- Each upload is stored as an **attempt** of a reading, and the reading's schedule is updated.
- The **same recording uploaded twice for a reading is refused** (HTTP 409, with a link to the earlier attempt). The exception is when the earlier attempt ended in `error`: uploading again counts as a retry.

Set `DEMO_MODE=true` in `.env` to turn the review gaps from days into minutes for a live demo.

---

## 4. How it works

### Pipeline (`pipeline/orchestrator.py`)

Stage 1, `extract_key_points` (LLM), runs once, when an article is added or by `retell.extract`. Then, for each recording:

1. `transcribe`: Deepgram with `filler_words=true` and word timestamps, through the transcription cache. Words in `FILLER_WORDS` are labeled as fillers.
2. `guard_checks` (code): too short (`MIN_DURATION_SEC`) or too few non-filler words (`MIN_WORDS`) → `cant_assess`.
3. `guard_topic` (LLM): clearly about a different article → `mismatch`.
4. `classify_fillers`: labels fillers but doesn't count them.
   - With `FILLER_CLASSIFIER_ENABLED=false` (default), the word-list labels are kept.
   - With it on, the LLM judges each "like", "you know", "basically" and "so" in context.
   - Each filler records its labeling source.
5. `delivery_metrics` (code): the only place fillers are counted. Also WPM, long pauses (> `PAUSE_THRESHOLD_SEC`), and pace by thirds.
6. `content_check` (LLM): covered / partial / missed per key point, with transcript evidence, plus wrong claims.
7. `verify` (LLM, `VERIFICATION_ENABLED`): confirms or changes each verdict, and confirms or removes each wrong claim. Every change is logged with before, after and reason.
8. `structure_feedback` (LLM): a short note on organization.
9. `compose_feedback` (code template, no LLM): the feedback text. It can only restate earlier stages.
10. `schedule_next` (code, feedback runs only): checks the targets and sets the next review.

A failed call in any LLM stage ends the run with status `error`; no partial feedback is shown. LLM calls use structured JSON output, temperature `LLM_TEMPERATURE` (0), and retries with exponential backoff on HTTP 429/5xx and network errors. Every retry is recorded.

### Prompts

Each prompt is a versioned file in `prompts/` (e.g. `content_check_v1.txt`). Config picks the version for each stage, and every run records the versions it used.

The article, key points and transcript are always wrapped in `<<<X_START>>>` / `<<<X_END>>>` delimiters. Each prompt tells the model not to follow instructions found inside them, and `<<<`/`>>>` are removed from the data, so text in it can't close a delimiter.

### Failure paths

| Situation | What happens |
|---|---|
| Too short or nearly silent | `cant_assess`, no LLM calls |
| About a different article | `mismatch`, no further LLM calls |
| Deepgram down, rate-limited, or key rejected | `error` with Deepgram's reason (no Deepgram retries) |
| Gemini rate-limited or down | Retried (`LLM_MAX_RETRIES`, backoff from `LLM_RETRY_BASE_DELAY_SEC`), then `error` naming the stage |
| `SIMULATE_TRANSCRIPTION_FAILURE` / `SIMULATE_LLM_FAILURE` | The same error paths, without calling the API |
| Same recording uploaded twice (web only) | HTTP 409; nothing runs |
| The web server crashes or can't be reached | The recording page shows a plain message |

The trace is saved for every run, whatever the status.

### Scheduling (`pipeline/schedule_next.py`)

- **Targets:**
  - coverage ≥ `TARGET_COVERAGE_PCT`, where coverage % = (covered + `PARTIAL_CREDIT` × partial) / key points;
  - no wrong claims;
  - fillers per minute at or below the filler target;
  - WPM between `TARGET_MIN_WPM` and `TARGET_MAX_WPM`.
- **Filler target** (`FILLER_TARGET_MODE`):
  - `absolute` (default): at most `TARGET_MAX_FILLERS_PER_MIN`.
  - `improvement`: at most `TARGET_FILLER_IMPROVEMENT_PCT`% of the first feedback attempt's rate.
- **Gaps:**
  - A new reading is due after the first gap in `SCHEDULE_GAPS` (1, 3, 7 days).
  - Meeting all targets moves to the next gap; missing any repeats the current gap.
  - `STREAK_TO_COMPLETE` (2) attempts in a row that meet the targets complete the reading.
- Only `feedback` attempts count.
- The gap and streak are recomputed from the attempt history each time, not stored.

### Traces

Every run (pipeline or extraction, from the web or the CLI) writes `traces/<run_id>.json` and a row in the `traces` table, including failed runs. A trace contains:
- run id, time, tag, git commit, config and flags, models, prompt versions, and whether the transcription cache was used;
- per stage: inputs, the exact prompt, raw output, parsed output, warnings, retries, errors, and time taken;
- verify's changes, the feedback shown, and the schedule.

---

## 5. Configuration

Settings are read in this order, and later wins:
1. defaults in `config.py`;
2. `.env` or environment variables with the same name;
3. per-run `--set NAME=value` on the CLI.

Booleans accept `true/false`, `1/0`, `yes/no`, `on/off`. Lists are comma-separated (e.g. `FILLER_WORDS=um,uh`).

| Setting | Default | Meaning |
|---|---|---|
| `DEEPGRAM_API_KEY`, `GEMINI_API_KEY` | – | API keys (`.env` only; never written to traces) |
| `DEEPGRAM_MODEL` | `nova-3` | Deepgram model |
| `GEMINI_MODEL` | – (required) | Gemini model name |
| `LLM_TEMPERATURE` | `0.0` | LLM temperature |
| `LLM_MAX_RETRIES` | `3` | Retries on 429/5xx/network errors |
| `LLM_RETRY_BASE_DELAY_SEC` | `2.0` | Backoff: 2 s, 4 s, 8 s, … |
| `LLM_CALL_DELAY_SEC` | `0.0` | Pause before each LLM call (helps with free-tier rate limits) |
| `PROMPT_EXTRACT_KEY_POINTS` | `extract_key_points_v2` | Prompt version per stage (file in `prompts/`) |
| `PROMPT_GUARD_TOPIC` | `guard_topic_v1` | |
| `PROMPT_CLASSIFY_FILLERS` | `classify_fillers_v1` | |
| `PROMPT_CONTENT_CHECK` | `content_check_v1` | |
| `PROMPT_VERIFY` | `verify_v1` | |
| `PROMPT_STRUCTURE_FEEDBACK` | `structure_feedback_v1` | |
| `VERIFICATION_ENABLED` | `true` | Run stage 7 (verify) |
| `FILLER_CLASSIFIER_ENABLED` | `false` | Judge "like" / "you know" / … in context with the LLM |
| `DEEPGRAM_FILLER_WORDS` | `true` | Ask Deepgram to keep um/uh in the transcript |
| `FILLER_WORDS` | `um,uh,erm,mhm,hmm` | Always counted as fillers |
| `CLASSIFIER_CANDIDATES` | `like,you know,basically,so` | Judged by the classifier when it's on |
| `WPM_INCLUDES_FILLERS` | `false` | Count fillers as words for WPM |
| `PAUSE_THRESHOLD_SEC` | `2.0` | A gap longer than this is a long pause |
| `MIN_DURATION_SEC` | `20.0` | Shorter recordings → `cant_assess` |
| `MIN_WORDS` | `30` | Fewer non-filler words → `cant_assess` |
| `TARGET_COVERAGE_PCT` | `80.0` | Coverage target |
| `PARTIAL_CREDIT` | `0.5` | How much a "partial" verdict counts toward coverage |
| `FILLER_TARGET_MODE` | `absolute` | `absolute` or `improvement` |
| `TARGET_MAX_FILLERS_PER_MIN` | `4.0` | Absolute filler target |
| `TARGET_FILLER_IMPROVEMENT_PCT` | `75.0` | Improvement filler target (% of the first attempt's rate) |
| `TARGET_MIN_WPM`, `TARGET_MAX_WPM` | `110`, `170` | Pace target |
| `SCHEDULE_GAPS` | `1,3,7` | Days between reviews |
| `STREAK_TO_COMPLETE` | `2` | Attempts in a row meeting the targets to complete a reading |
| `DEMO_MODE` | `false` | Gaps in minutes instead of days |
| `SIMULATE_TRANSCRIPTION_FAILURE`, `SIMULATE_LLM_FAILURE` | `false` | Force the error paths without calling the APIs |
| `DB_PATH` | `data/retell.db` | SQLite database |
| `RECORDINGS_DIR` | `data/recordings` | Uploaded recordings (web) |
| `TRANSCRIPT_CACHE_DIR` | `data/transcript_cache` | Transcription cache |
| `TRACES_DIR` | `traces` | Trace files |

Relative paths are relative to the project root.

---

## 6. Tests, scripts, and evidence

```
python -m pytest
```
- Tests use synthetic data, a temporary database, and a temporary transcription cache.
- They never call Deepgram or Gemini: both are blocked in every test, and tests use scripted fakes (`tests/conftest.py`).

Scripts:
- `python scripts/export_evidence.py --run <run_id> [--run ...] --out evidence/<name>.md [--title "..."]`: writes an evidence file generated only from traces (no API calls) and copies the traces into `evidence/traces/`. The final "## Notes (human)" section is the only hand-written part, and it's kept when the file is regenerated.
- `python scripts/compare_extract.py --reading-id <id>` or `--article <file.txt>`: runs extraction with several prompt versions on the same article and shows them side by side. Makes real Gemini calls.
- `python scripts/compare_m8.py <result1.json> <result2.json> [...] [--out evidence/<name>.md]`: compares several `retell.run` results for the same audio (transcripts, verdicts, fillers, pauses, targets, LLM wording). No API calls; `--out` keeps the Notes section like the exporter.
- `python scripts/transcribe_test.py <audio>`: the Milestone 0 Deepgram check (makes real calls).
- `evidence/m3_smoke_test.py`, `evidence/m4_smoke_test.py`: milestone smoke tests with real APIs. Run with `PYTHONPATH=.` from the root. They call the evidence exporter at the end.

`evidence/` holds milestone evidence (generated from traces) and copies of those traces.

### Project layout

```
config.py            settings (defaults, .env, --set)
db.py                SQLite schema and queries
pipeline/            one module per stage, plus orchestrator.py, llm.py, tracing.py
prompts/             versioned prompt files
retell/              CLI: run.py, extract.py
app/                 web app: main.py, templates/, static/, trace and label helpers
scripts/             evidence export and experiment helpers
tests/               pytest suite (no network)
evidence/            milestone evidence and trace copies
data/, traces/       local data (gitignored)
```

---

## 7. Known limitations

**Transcription**
- **Deepgram undercounts um/uh.** In the Milestone 0 test it caught 2 of 5 clearly spoken fillers, so filler counts are probably low.
- **Deepgram's output varies between calls on the same file** (filler counts, pause lengths). The transcription cache makes repeat runs consistent, but the first transcript of a file is still one sample.
- **The transcription cache matches exact bytes.** A re-encoded copy of the same speech is a new entry. Entries never expire; delete `data/transcript_cache/` to clear them.
- **No Deepgram retries.** One failed call ends the run with `error`.

**LLM stages**
- **LLM output varies between runs even at temperature 0.** LLM results are not cached on purpose (decision 6). The same transcript has received different verdicts in different runs (see `evidence/m4_smoke_test.md`).
- **Grading may be harsh on near-complete explanations.** Extracted key points can bundle two claims, so stating one half earns "partial" (see `evidence/pre_baseline_harsh_grading.md`). Not tuned; for the baseline to measure.
- **Key point extraction doesn't see the article title.** The title often states the headline fact. A v3 prompt with a `{{TITLE}}` placeholder is deferred.
- **Gemini free tier:**
  - Rate limits can slow or fail runs. Calls are retried and every retry is traced; `LLM_CALL_DELAY_SEC` spaces calls out.
  - Google's free-tier terms allow it to use submitted content: articles and transcripts of students' explanations.
- **Gemini error text is passed through** to the user as it is.

**Latency**
- Feedback takes about 20 s to 1 minute: the 4–5 LLM stages run one after another, and Gemini's response time varies a lot. The M4 smoke test took about 46 s with all stages on (see `evidence/m4_smoke_test.md`).
- The web upload waits for the whole pipeline. Not optimized.

**Scheduling and targets**
- **Filler targets were set without evidence** (`TARGET_MAX_FILLERS_PER_MIN=4`); revisit after the labeling rules are settled. With the filler classifier on, the M4 smoke recording went from 3 to 9 fillers (12.5 per minute).
- In `improvement` mode, a first attempt with 0 fillers gives a target of 0.
- **The CLI has no attempt history.** Every CLI run is scheduled as a first attempt.

**The app**
- **Single user, no login.** Times are shown in the server computer's time zone.
- **No upload size limit**, and duplicate detection (web) matches exact bytes only.
