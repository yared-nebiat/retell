# Retell

A study tool: paste an article, explain it out loud from memory a day later, and get feedback on content (key points covered, missed, or contradicted) and delivery (fillers, pace, pauses, structure). See `BUILD_BRIEF.md` for the full design and `CLAUDE.md` for the decisions log.

Status: Milestone 2 (add a reading). The CLI interface and known limitations will be documented here in Milestone 8.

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
| `/` | List of readings |
| `/readings/new` | Paste an article. Gemini extracts 5–7 key points (stage 1), then the reading is saved |
| `/readings/{id}` | Student view: the article. Key points are hidden |
| `/dev/readings/{id}` | Developer view: key points, warnings, the JSON edit form, key point versions, and runs (traces) |
| `/health` | Health check (JSON) |

**Key points** are frozen once extracted. Editing them on the developer view saves a new version, identified by a 12-character hash of the key points. Earlier versions are never changed. The developer view warns (without blocking) if there aren't 5–7 points or a quote doesn't appear word for word in the article.

**Traces:** every key point extraction writes a trace to `traces/<run_id>.json` and the `traces` table, including failed ones. A trace records the config, the git commit, the prompt version, the exact prompt, Gemini's raw output, retries, and errors.

## Tests

```
python -m pytest
```

Tests use synthetic data and a temporary database, and never call Deepgram or Gemini. The real Gemini call is blocked in every test; tests that need LLM output use a scripted fake (see `tests/conftest.py`).

## Scripts

- `python scripts/transcribe_test.py <audio>`: Milestone 0 feasibility check. Sends one file to Deepgram with filler words off and on and prints both results (uses Deepgram credit).
