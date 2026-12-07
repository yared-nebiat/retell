"""Command-line entry point: run the full pipeline on one article + one recording.

    python -m retell.run --article <path.txt> --audio <path> \
        [--key-points <path.json>] [--set FLAG=value ...] \
        [--tag <text, e.g. "baseline/c04">] [--retranscribe] \
        --out <result.json>

Uses the same pipeline code as the web app (pipeline/orchestrator.py), with no
reading, no attempt history, and no duplicate-recording check: the same audio
can be run as many times as needed (the evaluator does this to measure
consistency). Every run writes a trace (traces/<run_id>.json and the traces table).

Without --key-points, key points are extracted from the article first (one LLM
call, with its own trace). With --key-points, those frozen key points are used.

Exit codes: 0 = result.json written (whatever its status: feedback, cant_assess,
mismatch, or error); 2 = bad arguments or unreadable input files (nothing run).
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from config import load_config, parse_set_args
from pipeline import tracing
from pipeline.extract_key_points import extract_with_trace
from pipeline.key_points import hash_key_points, normalize_key_points
from pipeline.orchestrator import run_pipeline

# Deepgram needs a content type; it's taken from the file extension.
CONTENT_TYPES = {".m4a": "audio/mp4", ".mp4": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav",
                 ".webm": "audio/webm", ".ogg": "audio/ogg", ".flac": "audio/flac", ".aac": "audio/aac"}


class InputError(Exception):
    """A problem with the command-line arguments or input files (exit code 2)."""


def parse_args(argv):
    parser = argparse.ArgumentParser(prog="python -m retell.run",
                                     description="Run the Retell pipeline on one article and one recording.")
    parser.add_argument("--article", required=True, help="article text file (UTF-8)")
    parser.add_argument("--audio", required=True, help="recording (.m4a, .mp3, .wav, .webm, .ogg, .flac, ...)")
    parser.add_argument("--key-points", help="frozen key points JSON (skips extraction)")
    parser.add_argument("--set", action="append", default=[], metavar="FLAG=value",
                        help="override a config value for this run (repeatable)")
    parser.add_argument("--tag", help='free text recorded in the trace, e.g. "baseline/c04"')
    parser.add_argument("--retranscribe", action="store_true",
                        help="ignore the transcription cache and call Deepgram again")
    parser.add_argument("--out", required=True, help="where to write result.json")
    return parser.parse_args(argv)


def read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError as err:
        raise InputError(f"Can't read {path}: {err.strerror}") from None


def read_bytes(path):
    try:
        return Path(path).read_bytes()
    except OSError as err:
        raise InputError(f"Can't read {path}: {err.strerror}") from None


def load_key_points(path):
    """Returns (key_points, version). Accepts [...] or {"key_points": [...]} (retell.extract's output)."""
    try:
        key_points = normalize_key_points(json.loads(read_text(path)))
    except ValueError as err:  # includes invalid JSON
        raise InputError(f"Bad key points file {path}: {err}") from None
    return key_points, hash_key_points(key_points)


def content_type_for(path):
    return CONTENT_TYPES.get(Path(path).suffix.lower(), "application/octet-stream")


def extraction_failed_result(trace, message):
    """result.json when key point extraction fails: same keys as a pipeline result, status error."""
    return {"run_id": trace["run_id"], "status": "error", "message": message, "reading_id": None,
            "attempt_number": None, "tag": trace["tag"], "key_point_version": None, "transcript": None,
            "key_point_verdicts": [], "wrong_claims": [], "delivery_metrics": None, "structure_note": None,
            "feedback": None, "feedback_text": None, "schedule": None, "config": trace["config"],
            "models": trace["models"], "prompt_versions": trace["prompt_versions"],
            "git_commit": trace["git_commit"], "transcription_cache_used": False}


def run(args):
    """Run the pipeline for parsed arguments. Returns the result dict. Raises InputError."""
    try:
        cfg = load_config(parse_set_args(args.set))
    except ValueError as err:
        raise InputError(str(err)) from None
    article_text = read_text(args.article).strip()
    audio_bytes = read_bytes(args.audio)
    if not article_text:
        raise InputError(f"{args.article} is empty.")
    if not audio_bytes:
        raise InputError(f"{args.audio} is empty.")

    if args.key_points:
        key_points, version = load_key_points(args.key_points)
    else:
        key_points, trace = extract_with_trace(article_text, cfg, tag=args.tag)
        tracing.save_trace(cfg, trace)
        if key_points is None:
            return extraction_failed_result(
                trace, f"Couldn't extract key points: {trace['stages'][0]['error']}")
        version = trace["result"]["key_point_version"]

    return run_pipeline(
        cfg, article_text=article_text, key_points=key_points, key_point_version=version,
        audio_bytes=audio_bytes, audio_content_type=content_type_for(args.audio), tag=args.tag,
        retranscribe=args.retranscribe,
        audio={"path": str(args.audio), "filename": Path(args.audio).name, "bytes": len(audio_bytes),
               "sha256": hashlib.sha256(audio_bytes).hexdigest(), "content_type": content_type_for(args.audio)},
    )


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def main(argv=None):
    args = parse_args(argv)
    try:
        result = run(args)
    except InputError as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    write_json(args.out, result)
    cache = "cached transcript" if result["transcription_cache_used"] else "new transcript"
    print(f"{result['run_id']}  {result['status']}  ({cache})  -> {args.out}")
    if result["status"] != "feedback":
        print(f"  {result['message']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
