# Milestone 4: real API smoke test

All numbers below are copied from the script output and the trace `evidence/traces/20261207-001059-e546d2.json` (a copy of the original in the gitignored scratch folder `data/m4_smoke/traces/`).

**Date:** 2026-12-07 00:10 local
**Code:** commit `59b8e4b3bb5f49b03c12f258a085c978a56e1c89` (feature/m4-full-pipeline), clean tracked files
**Script:** `evidence/m4_smoke_test.py` (calls `run_pipeline` directly)

## Setup

- **Deepgram was replayed, not called.** The script returns the raw Deepgram response stored in the M3 smoke trace (`20261206-233316-6c3c9c`, same recording `data/recordings/m0_test.m4a`). So the transcript is identical to M3's, and transcribe takes 0 s here. In M3 the real Deepgram call took 0.83 s.
- **Key points were not extracted again.** They are the 6 key points (version `1ca621779c02`) from the M3 extraction trace `20261206-233311-92de87`.
- Article: `data/m0_matching_article.txt` (the throwaway M0 article).
- Gemini `gemini-3.8-flash`, temperature 0.
- `FILLER_CLASSIFIER_ENABLED=true` (default is false), so all three new LLM stages run. `VERIFICATION_ENABLED=true` (default).
- `LLM_MAX_RETRIES=0`, so each LLM stage makes exactly one call.
- **Real API calls: 5** (guard_topic, classify_fillers, content_check, verify, structure_feedback). No retries happened.
- Scratch database and traces in `data/m4_smoke/`.

## Result

Status `feedback`. No stage errors, no warnings, no retries.

`prompt_versions`: guard_topic_v1, classify_fillers_v1, content_check_v1, verify_v1, structure_feedback_v1.

### Latency (seconds, from each stage's `duration_sec` and the trace's total `duration_sec`)

| Stage | M4 run | M3 run (same input) |
|---|---:|---:|
| transcribe | 0.00 (replayed) | 0.83 |
| guard_checks | 0.00 | 0.00 |
| guard_topic (LLM) | 3.19 | 22.92 |
| classify_fillers (LLM) | 9.42 | (word list, 0.00) |
| delivery_metrics | 0.00 | 0.00 |
| content_check (LLM) | 16.09 | 29.02 |
| verify (LLM) | 9.59 | (stub) |
| structure_feedback (LLM) | 7.51 | (stub) |
| compose_feedback | 0.00 | 0.00 |
| **Total** | **45.81** | 52.8 |

- Almost all of the time is the five LLM calls, run one after another (45.80 s of 45.81 s).
- The three new stages added 26.5 s in this run (classifier 9.4, verify 9.6, structure 7.5). With the default config (classifier off) the new cost is verify + structure, about 17 s.
- The M4 total is lower than M3's only because Gemini's response time varies a lot: the same topic check took 22.9 s in M3 and 3.2 s here. One run each; not a benchmark. Not optimized (as instructed).

### Filler classifier (10 candidates, 6 judged fillers)

| # | Phrase | Context | Filler? |
|---|---|---|---|
| 1 | so | "Um, [so] this article was about..." | yes |
| 2 | basically | "...doesn't really work. [Basically,] the author argues..." | yes |
| 3 | like | "It's [like] a mirage." | no (comparison) |
| 4 | like | "Looks [like] learning" | no |
| 5 | like | "And, [like,] the main evidence..." | yes |
| 6 | you know | "[You know,] practice testing and spacing..." | yes |
| 7 | you know | "whether [you know] the material" | no (literal) |
| 8 | so | "[So] the solution is to test yourself" | no (connects cause and result) |
| 9 | like | "that's, [like,] the main idea" | yes |
| 10 | you know | "the main idea. [You know?]" | yes |

Fillers counted by delivery_metrics: 9 (um 2, uh 1, so 1, basically 1, like 2, you know 2), 12.5 per minute. Each "you know" counted once. With the word list alone (M3), the count was 3.

### Content check and verify

- content_check: 2 covered, 3 partial, 1 missed, 0 wrong claims.
- verify: confirmed every verdict; **0 changes**.
- Same transcript and key points as M3, but M3's content check gave kp1 `partial` and this run gave kp1 `covered` (other verdicts the same). That's run-to-run LLM variance at temperature 0 (decision 6), not a code change: the content_check prompt is unchanged.

### Structure note (as shown to the student)

> You did a great job opening with the article's core idea that rereading does not work, and you followed a clear, logical progression from the problem to the 2013 review and effective solutions like spaced self-testing. Next time, instead of trailing off with 'I think that's, like, the main idea,' finish with a purposeful concluding sentence that reinforces the main takeaway for the listener.

## Findings

1. **The classifier's decisions look right on this recording**: it separated filler "like"/"you know"/"so" from the literal uses ("looks like learning", "whether you know the material", "So the solution is"). One recording; not an evaluation.
2. **The filler target doesn't fit the classifier.** `TARGET_MAX_FILLERS_PER_MIN=4` was set for the word list. With the classifier on, the same recording goes from 3 to 9 fillers (12.5/min), far over target. If the classifier is kept, the target or its wording needs a decision. Not changed now.
3. **verify made no changes** in this run, so this run gives no evidence that it helps. Measuring that needs the evaluator (later milestone).
4. **Latency**: about 46 s of LLM time with all stages on; see the table. Not optimized.
5. **Variance**: kp1 changed between M3 and M4 runs on identical inputs.
