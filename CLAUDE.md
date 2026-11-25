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
