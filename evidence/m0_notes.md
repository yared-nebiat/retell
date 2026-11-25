# Milestone 0: Transcription feasibility test

**Date:** 2026-11-25
**Recording:** `data/recordings/m0_test.m4a`, 46.5s, laptop mic (Windows Sound Recorder), scripted
**Setup:** Deepgram `nova-3`, `punctuate=true`, run once with `filler_words=false` and once with `filler_words=true`
**Raw output:** `evidence/m0_output.txt`

## Hand count (from the script) vs. Deepgram

| Item | Hand count | filler_words=false | filler_words=true |
|---|---|---|---|
| um | 3 | 0 | 1 (opening "Um, so") |
| uh | 2 | 0 | 1 ("that, uh, students") |
| **um + uh total** | **5** | **0** | **2 (40%)** |
| "like" (2 filler, 2 real) | 4 | 4 | 4, not marked as filler or real |
| "you know" (2 filler, 1 real) | 3 | 3 | 3, not marked as filler or real |
| Long pause after "productive" | ~3s | 3.03s | 3.03s |
| Long pause after "recognize it" | ~4s (counted in my head) | 3.20s | 3.20s |

**Before relying on these numbers, confirm by listening:** I clearly said the three missed fillers ("that, um, rated", "yourself, um, a few", "Uh, I think"). ☑ Confirmed: all three are clearly audible in the recording.

## Findings

1. **Filler detection is necessary.** With it off, every um/uh disappears (0 of 5).
2. **Filler detection undercounts.** With it on, Deepgram caught 2 of 5. At each missed filler there's a sign of it in the timestamps: a stretched word before it ("that" 0.73s, "yourself" 0.80s), a gap of 0.4–0.8s, and/or a low-confidence word after it ("rated" 0.50, "a" 0.74). The fillers seem to be heard but dropped or merged into a neighboring word. **My biggest technical risk (accurate filler counts) is partly confirmed.**
3. **Deepgram has no filler field.** "um" comes back as an ordinary word, so fillers have to be counted in our code with a word list.
4. **Timestamps are good enough for detecting pauses.** Both long pauses showed up within about 0.8s of my estimate, and no other gap was over 1s.
5. **Timestamps can overlap** ("on"/"top", "so"/"the"). Pause code must treat a negative gap as 0.
6. **Silence at the start and end** (1.76s before the first word, about 1.7s after the last) must not count as pauses.
7. **Spoken numbers come back as words:** "2013" → "twenty thirteen". The content check needs to match spoken numbers against digits (relevant to test case c03).
8. **"like" and "you know" can't be classified from the transcript alone.** This supports the context-aware filler classifier as a candidate experiment.
9. ~~One word dropped ("It looks like" → "Looks like").~~ **Corrected:** I left out "It" when reading the script, so Deepgram transcribed this correctly. Note on recording: one slip (an omitted word); no extra fillers added.
10. Pace: about 127–130 WPM depending on whether fillers count as words. I still need to decide this in LABELING_RULES.md.

## Implications

- Keep `filler_words=true`. Count um/uh with a word list in code.
- Filler counts will probably be **too low**. This is a known weakness going into the baseline, and the test-case target (within ±2) may fail on filler-heavy cases like c05.
- Possible later experiments: (a) a different transcription setup (AssemblyAI or local Whisper) compared against the same hand count, or (b) inferring likely hidden fillers from stretched words, gaps, and low confidence. These are ideas for after the baseline; nothing changes yet.
- Open question: was this a single bad run, or how Deepgram behaves every time? Re-running the same file, or recording a second clip with more clearly spoken ums, would show whether it's consistent.
