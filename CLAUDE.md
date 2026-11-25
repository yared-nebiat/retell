# Retell

Read `BUILD_BRIEF.md` before any work and follow it. Decisions below refine or override the brief; newer entries win.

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
