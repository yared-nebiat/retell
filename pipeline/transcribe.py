"""Stage 2: transcribe (Deepgram pre-recorded API).

audio bytes -> transcript text plus a list of words, each with start, end,
confidence, and an is_filler flag.

Deepgram has no filler field (Milestone 0), so is_filler is set here by matching
each word against config FILLER_WORDS (filler_source = "word_list"). Stage 5,
classify_fillers, may relabel words later. filler_words=true is still sent to
Deepgram, because without it "um"/"uh" are dropped from the transcript.

send_to_deepgram() is the only function that talks to Deepgram. Tests replace it.

Transcription cache: Deepgram's raw response is saved in TRANSCRIPT_CACHE_DIR,
keyed by a hash of the audio bytes plus the Deepgram request parameters. Running
the same audio again with the same settings reuses that response, so it costs no
Deepgram credit and later stages see exactly the same transcript (Deepgram's
output varies between calls; see evidence/m3_smoke_test.md). retranscribe=True
(CLI --retranscribe) skips the lookup and calls Deepgram, then refreshes the
cached copy. Only transcription is cached, never LLM results (decision 6).
"""

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request

DEEPGRAM_URL = "https://api.deepgram.com/v1/listen"
REQUEST_TIMEOUT_SEC = 120


from config import project_path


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


# --- transcription cache ---

def cache_key(audio_bytes, cfg):
    """sha256 of the audio bytes plus the Deepgram parameters (changing a setting = new entry)."""
    digest = hashlib.sha256(audio_bytes)
    digest.update(json.dumps(deepgram_params(cfg), sort_keys=True).encode())
    return digest.hexdigest()


def cache_path(key, cfg):
    return project_path(cfg.TRANSCRIPT_CACHE_DIR) / f"{key[:32]}.json"


def read_cache(key, cfg):
    """The cached Deepgram response, or None (missing or unreadable file)."""
    path = cache_path(key, cfg)
    if not path.exists():
        return None
    try:
        entry = json.loads(path.read_text(encoding="utf-8"))
        return entry["response"] if entry.get("cache_key") == key else None
    except (ValueError, KeyError):
        return None


def write_cache(key, response, audio_bytes, cfg):
    path = cache_path(key, cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"cache_key": key, "audio_sha256": hashlib.sha256(audio_bytes).hexdigest(),
             "request_params": deepgram_params(cfg), "response": response}
    path.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")


# --- the stage ---

def model_from_response(response):
    """The model Deepgram reports in its response metadata (trace only), or None.

    Deepgram lists the models used as ids in metadata.models, described in
    metadata.model_info: {id: {"name", "version", "arch"}}.
    """
    metadata = response.get("metadata") if isinstance(response, dict) else None
    info = (metadata or {}).get("model_info")
    if not isinstance(info, dict) or not info:
        return None
    ids = [i for i in (metadata.get("models") or []) if i in info] or list(info)
    models = [{"id": i, "name": info[i].get("name"), "version": info[i].get("version"),
               "arch": info[i].get("arch")} for i in ids if isinstance(info[i], dict)]
    return models[0] if len(models) == 1 else (models or None)


def transcribe(audio_bytes, content_type, cfg, retranscribe=False):
    """Run stage 2. Returns (transcript, stage_record); transcript is None on failure.

    retranscribe=True ignores any cached response and calls Deepgram.
    """
    started = time.monotonic()
    key = cache_key(audio_bytes, cfg)
    stage = {
        "stage": "transcribe",
        "inputs": {"audio_bytes": len(audio_bytes), "content_type": content_type,
                   "retranscribe": retranscribe},
        "request_params": deepgram_params(cfg),
        "cache_key": key,
        "cache_used": False,
        "deepgram_model": None,
        "raw_output": None,
        "parsed_output": None,
        "error": None,
        "duration_sec": None,
    }

    cached = None if retranscribe else read_cache(key, cfg)
    if cfg.SIMULATE_TRANSCRIPTION_FAILURE:
        stage["error"] = "Simulated transcription failure (SIMULATE_TRANSCRIPTION_FAILURE=true)."
    elif cached is not None:
        stage["cache_used"] = True
        stage["raw_output"] = cached
    elif not cfg.DEEPGRAM_API_KEY:
        stage["error"] = "DEEPGRAM_API_KEY must be set in .env."
    else:
        try:
            stage["raw_output"] = send_to_deepgram(cfg, audio_bytes, content_type)
        except Exception as err:
            stage["error"] = describe_error(err)

    transcript = None
    if stage["raw_output"] is not None:
        # From the response itself, so a cached transcript reports the model that made it.
        stage["deepgram_model"] = model_from_response(stage["raw_output"])
        try:
            transcript = parse_deepgram_response(stage["raw_output"], cfg.FILLER_WORDS)
            stage["parsed_output"] = transcript
        except (KeyError, IndexError, TypeError) as err:
            stage["error"] = f"Deepgram's response had an unexpected format: {err!r}"
        if transcript is not None and not stage["cache_used"]:
            write_cache(key, stage["raw_output"], audio_bytes, cfg)   # only good responses are cached

    stage["duration_sec"] = round(time.monotonic() - started, 2)
    return transcript, stage
