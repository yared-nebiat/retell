# Milestone 3: real API smoke test and microphone test

All numbers below are copied from the trace files in `evidence/traces/` (copies of the original traces; `traces/` itself is gitignored).

## 1. Smoke test (builder, real APIs)

**Date:** 2026-12-06 23:33 local (2026-12-07 07:33 UTC)
**Code:** commit `0f141a53c4fb85d27e945ca298c00823587a32ca` (feature/m3-record-pipeline), clean working tree
**Script:** `evidence/m3_smoke_test.py` (posts to the real web routes with FastAPI's TestClient)

**Setup**
- Audio: `data/recordings/m0_test.m4a` (the Milestone 0 recording; 1,189,425 bytes, sent as `audio/mp4`; Deepgram audio duration 46.528 s)
- Article: `data/m0_matching_article.txt` (first line used as the title, the rest as the article)
- Real APIs: Deepgram `nova-3`, Gemini `gemini-3.8-flash`, temperature 0
- `LLM_MAX_RETRIES=0`, so the run could not exceed the agreed call limit
- Scratch database, traces, and recordings folder (the real `data/` and `traces/` were not touched)
- Defaults otherwise: `PROMPT_EXTRACT_KEY_POINTS=extract_key_points_v2`, `FILLER_CLASSIFIER_ENABLED=false`, `PAUSE_THRESHOLD_SEC=2.0`, `WPM_INCLUDES_FILLERS=false`
- Real API calls: 4 (key point extraction, Deepgram, topic check, content check)

**Run and trace ids**

| Run | Trace file | Kind | Status |
|---|---|---|---|
| `20261206-233311-92de87` | `evidence/traces/20261206-233311-92de87.json` | extract_key_points (6 key points, version `1ca621779c02`) | ok |
| `20261206-233316-6c3c9c` | `evidence/traces/20261206-233316-6c3c9c.json` | attempt (reading 1, attempt 1) | feedback |

**Results**

| | Result |
|---|---|
| Status | `feedback`; all 9 stages ran |
| Schema / API errors | none: Gemini accepted both response schemas (including `enum`), Deepgram accepted the `.m4a`; 0 retries; 0 warnings in any stage |
| Speaking time | 43.04 s (94 words, 91 non-filler) |
| WPM | 126.8 (fillers excluded) |
| Pace by thirds | 104.5 / 142.2 / 133.8 WPM |
| Fillers | 3 (um ×2, uh ×1) at 1.76 s, 8.24 s, 23.09 s; 4.2 per minute; all labeled `word_list` |
| Long pauses (> 2.0 s) | 2.93 s after "productive." (11.52 s); 3.28 s after "it." (34.50 s) |
| Content | kp1 partial, kp2 missed, kp3 partial, kp4 covered, kp5 partial, kp6 partial (1 covered / 4 partial / 1 missed); 0 wrong claims; all evidence excerpts found word for word in the transcript |

**Stage latency (seconds, from the trace)**

| transcribe | guard_checks | guard_topic | classify_fillers | delivery_metrics | content_check | verify | structure | compose | **sum** |
|---|---|---|---|---|---|---|---|---|---|
| 0.83 | 0.0 | 22.92 | 0.0 | 0.0 | 29.02 | stub | stub | 0.0 | **52.77** |

Key point extraction, which runs once when the article is added, took 4.81 s.

## 2. Microphone test (user, browser recording)

**Date:** 2026-12-06 23:54 local (2026-12-07 07:54 UTC), same commit `0f141a5`

| | |
|---|---|
| Attempt | attempt id 1, reading 2 ("Why Rereading Doesn't Work, and What to Do Instead"), attempt number 1 |
| Run / trace | `20261206-235442-e2783d`, `evidence/traces/20261206-235442-e2783d.json` |
| Status | `feedback`; 0 errors, 0 retries, 0 warnings |
| Format | `audio/webm` (browser MediaRecorder, `recording.webm`), 1,496,428 bytes, Deepgram audio duration 93.0 s |
| Key point version | `fa8a774f7a16` (7 key points) |
| Delivery | 86.45 s speaking, 130 words, 90.2 WPM (thirds 129.1 / 66.6 / 75.0), 0 fillers, 6 long pauses (2.1–4.32 s) |
| Content | 4 covered / 2 partial / 1 missed, 0 wrong claims |
| Latency | transcribe 1.42 s, guard_topic 3.80 s, content_check 17.66 s; sum 22.88 s |

The user reported that the transcript on the feedback page looked correct.

## 3. Findings

**(a) Deepgram gave different results for the same file than in Milestone 0.** Same file (`m0_test.m4a`), same model (`nova-3`), same settings (`filler_words=true`, `punctuate=true`):

| | Milestone 0 (`evidence/m0_output.txt`) | M3 smoke test | Hand count |
|---|---|---|---|
| um/uh found | 2 | 3 (also caught "that, um, rated" at 23.09 s) | 5 |
| Pause after "productive" | 3.03 s | 2.93 s | ~3 s |
| Pause after "recognize it" | 3.20 s | 3.28 s | ~4 s |

So Deepgram's output is not deterministic run to run, which affects filler counts and pause lengths. The transcription cache (Milestone 8) makes re-runs of the same audio consistent. The filler undercount remains a known baseline weakness (decision 11).

**(b) The content check was strict on a near-complete explanation.** The recording covers nearly the whole article, but the result was 1 covered / 4 partial / 1 missed. Likely cause: the extracted key points bundle two claims each (e.g. kp6: self-testing spread over days *and* why it works), so getting one half earns "partial"; and kp2 and kp5 overlap (both about recognition vs. recall), so "whether you know the material or just recognize it" counted for kp5 while kp2 was marked missed. **Not changed**; left for the evaluator to measure.

**(c) Latency.** The smoke test took about 53 s of stage time (topic check 22.9 s, content check 29.0 s), close to the recording page's "up to a minute" message. The microphone run on the same code took 22.9 s (topic check 3.8 s, content check 17.7 s), so Gemini latency varies a lot between calls. Milestone 4 adds three more LLM stages (classifier, verify, structure). Not optimized yet; listed in README "Known limitations / later".
