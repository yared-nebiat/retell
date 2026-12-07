"""Stage 2: transcribe (Deepgram pre-recorded API).

audio bytes -> transcript text plus a list of words, each with start, end,
confidence, and an is_filler flag.

Deepgram has no filler field (Milestone 0), so is_filler is set here by matching
each word against config FILLER_WORDS (filler_source = "word_list"). Stage 5,
classify_fillers, may relabel words later. filler_words=true is still sent to
Deepgram, because without it "um"/"uh" are dropped from the transcript.

send_to_deepgram() is the only function that talks to Deepgram. Tests replace it.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request

DEEPGRAM_URL = "https://api.deepgram.com/v1/listen"
REQUEST_TIMEOUT_SEC = 120


def deepgram_params(cfg):
    """Query parameters sent to Deepgram (recorded in the trace)."""
    return {
        "model": cfg.DEEPGRAM_MODEL,
        "filler_words": "true" if cfg.DEEPGRAM_FILLER_WORDS else "false",
        "punctuate": "true",
    }


def send_to_deepgram(cfg, audio_bytes, content_type):
    """POST the audio to Deepgram and return the parsed JSON response."""
    url = DEEPGRAM_URL + "?" + urllib.parse.urlencode(deepgram_params(cfg))
    request = urllib.request.Request(
        url, data=audio_bytes, method="POST",
        headers={"Authorization": "Token " + cfg.DEEPGRAM_API_KEY, "Content-Type": content_type},
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SEC) as response:
        return json.loads(response.read().decode("utf-8"))


def describe_error(err):
    """A short, human-readable message for a failed Deepgram call."""
    if isinstance(err, urllib.error.HTTPError):
        body = err.read().decode("utf-8", errors="replace")[:300]
        if err.code in (401, 403):
            return f"Deepgram rejected the API key (HTTP {err.code}). Check DEEPGRAM_API_KEY."
        if err.code == 429:
            return "Deepgram rate limit reached (HTTP 429). Wait a minute and try again."
        return f"Deepgram error (HTTP {err.code}): {body}"
    if isinstance(err, urllib.error.URLError):
        return f"Could not reach Deepgram: {err.reason}"
    if isinstance(err, TimeoutError):
        return "Deepgram did not answer in time."
    return f"{type(err).__name__}: {err}"


def normalize_word(word):
    """Lowercase and strip surrounding punctuation, for matching against FILLER_WORDS."""
    return word.lower().strip(".,!?;:\"'")


def parse_deepgram_response(response, filler_words):
    """Pull the transcript, audio duration, and words out of a Deepgram response."""
    alternative = response["results"]["channels"][0]["alternatives"][0]
    fillers = {normalize_word(f) for f in filler_words}
    words = []
    for w in alternative.get("words", []):
        is_filler = normalize_word(w["word"]) in fillers
        words.append({
            "word": w["word"],
            "punctuated_word": w.get("punctuated_word", w["word"]),
            "start": w["start"],
            "end": w["end"],
            "confidence": w["confidence"],
            # Filler labels (stage 5 may change them):
            "is_filler": is_filler,
            "filler_source": "word_list" if is_filler else None,      # or "classifier"
            "filler_phrase": normalize_word(w["word"]) if is_filler else None,
            "filler_continues": False,  # True on the 2nd word of a two-word filler ("you know")
        })
    return {
        "transcript": alternative.get("transcript", ""),
        "duration_sec": response.get("metadata", {}).get("duration"),
        "words": words,
    }


def transcribe(audio_bytes, content_type, cfg):
    """Run stage 2. Returns (transcript, stage_record); transcript is None on failure."""
    started = time.monotonic()
    stage = {
        "stage": "transcribe",
        "inputs": {"audio_bytes": len(audio_bytes), "content_type": content_type},
        "request_params": deepgram_params(cfg),
        "cache_used": False,  # the transcription cache comes in Milestone 8
        "raw_output": None,
        "parsed_output": None,
        "error": None,
        "duration_sec": None,
    }

    transcript = None
    if not cfg.DEEPGRAM_API_KEY:
        stage["error"] = "DEEPGRAM_API_KEY must be set in .env."
    elif cfg.SIMULATE_TRANSCRIPTION_FAILURE:
        stage["error"] = "Simulated transcription failure (SIMULATE_TRANSCRIPTION_FAILURE=true)."
    else:
        try:
            stage["raw_output"] = send_to_deepgram(cfg, audio_bytes, content_type)
            transcript = parse_deepgram_response(stage["raw_output"], cfg.FILLER_WORDS)
            stage["parsed_output"] = transcript
        except (KeyError, IndexError, TypeError) as err:
            stage["error"] = f"Deepgram's response had an unexpected format: {err!r}"
        except Exception as err:
            stage["error"] = describe_error(err)

    stage["duration_sec"] = round(time.monotonic() - started, 2)
    return transcript, stage
