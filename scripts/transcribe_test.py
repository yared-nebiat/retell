"""Milestone 0: Deepgram transcription feasibility check.

Sends ONE audio file to Deepgram's pre-recorded API twice -- once with
filler_words=false and once with filler_words=true -- and prints, for each run:
  - the transcript
  - the word-level timestamps (word, start, end, confidence)
  - how many "um" / "uh" tokens appear

Usage:
    python scripts/transcribe_test.py path/to/recording.webm [--model nova-3]

Needs DEEPGRAM_API_KEY in the environment or in a .env file at the project root.
Uses only the Python standard library (plain HTTPS call, no Deepgram SDK).
"""

import argparse
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEEPGRAM_URL = "https://api.deepgram.com/v1/listen"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
FILLER_TOKENS = {"um", "uh"}


def read_setting(name, default=None):
    """Read a setting from the environment, falling back to the project's .env file."""
    if os.environ.get(name):
        return os.environ[name]
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return default


def transcribe(audio_bytes, content_type, api_key, model, filler_words):
    """Send audio to Deepgram and return the parsed JSON response."""
    params = {
        "model": model,
        "filler_words": "true" if filler_words else "false",
        "punctuate": "true",
    }
    url = DEEPGRAM_URL + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(
        url,
        data=audio_bytes,
        method="POST",
        headers={
            "Authorization": "Token " + api_key,
            "Content-Type": content_type,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", errors="replace")
        sys.exit(f"Deepgram returned HTTP {err.code}: {body}")
    except urllib.error.URLError as err:
        sys.exit(f"Could not reach Deepgram: {err.reason}")


def print_result(label, result):
    """Print transcript, word timestamps, and um/uh counts for one Deepgram response."""
    alternative = result["results"]["channels"][0]["alternatives"][0]
    words = alternative.get("words", [])
    duration = result.get("metadata", {}).get("duration")

    print("=" * 70)
    print(label)
    print("=" * 70)
    print(f"Audio duration (s): {duration}")
    print(f"Word count:         {len(words)}")
    print()
    print("TRANSCRIPT:")
    print(alternative.get("transcript", ""))
    print()

    if words:
        print("FIRST WORD OBJECT (raw, to see which fields Deepgram returns):")
        print(json.dumps(words[0], indent=2))
        print()

    print("WORD TIMESTAMPS:")
    print(f"{'word':<18}{'start':>8}{'end':>8}{'conf':>7}")
    for w in words:
        print(f"{w['word']:<18}{w['start']:>8.2f}{w['end']:>8.2f}{w['confidence']:>7.2f}")
    print()

    counts = {token: 0 for token in sorted(FILLER_TOKENS)}
    for w in words:
        token = w["word"].lower().strip(".,!?")
        if token in counts:
            counts[token] += 1
    print("FILLER COUNTS:", ", ".join(f"{k}={v}" for k, v in counts.items()),
          f"(total={sum(counts.values())})")
    print()
    return counts


def main():
    parser = argparse.ArgumentParser(description="Deepgram filler-word feasibility test.")
    parser.add_argument("audio", help="Path to one audio file (webm, wav, mp3, m4a, ...)")
    parser.add_argument("--model", default=read_setting("DEEPGRAM_MODEL", "nova-3"),
                        help="Deepgram model name (default: DEEPGRAM_MODEL or nova-3)")
    args = parser.parse_args()

    api_key = read_setting("DEEPGRAM_API_KEY")
    if not api_key:
        sys.exit("DEEPGRAM_API_KEY is not set (put it in .env or the environment).")

    audio_path = Path(args.audio)
    if not audio_path.is_file():
        sys.exit(f"Audio file not found: {audio_path}")
    audio_bytes = audio_path.read_bytes()
    content_type = mimetypes.guess_type(audio_path.name)[0] or "application/octet-stream"

    print(f"File: {audio_path}  ({len(audio_bytes)} bytes, {content_type})")
    print(f"Model: {args.model}\n")

    off = print_result("RUN 1: filler_words=false",
                       transcribe(audio_bytes, content_type, api_key, args.model, False))
    on = print_result("RUN 2: filler_words=true",
                      transcribe(audio_bytes, content_type, api_key, args.model, True))

    print("=" * 70)
    print("SUMMARY (um/uh tokens)")
    print(f"  filler_words=false: {sum(off.values())}")
    print(f"  filler_words=true:  {sum(on.values())}")


if __name__ == "__main__":
    main()
