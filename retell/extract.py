"""Command-line entry point: extract and save key points only (stage 1).

    python -m retell.extract --article <path.txt> --out <key_points.json> [--set FLAG=value ...] [--tag <text>]

Writes {"run_id", "key_point_version", "key_points": [{"id", "text", "quote"}, ...], "warnings"}.
That file can be passed to `python -m retell.run --key-points`, so several runs
are judged against the same frozen key points. Edit it by hand if needed: the
version is recomputed from the key points when it's loaded.

Exit codes: 0 = written; 1 = extraction failed (see the trace); 2 = bad arguments or input.
"""

import argparse
import sys

from config import load_config, parse_set_args
from pipeline import tracing
from pipeline.extract_key_points import extract_with_trace
from retell.run import InputError, read_text, write_json


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m retell.extract",
                                     description="Extract key points from an article and save them as JSON.")
    parser.add_argument("--article", required=True, help="article text file (UTF-8)")
    parser.add_argument("--out", required=True, help="where to write key_points.json")
    parser.add_argument("--set", action="append", default=[], metavar="FLAG=value",
                        help="override a config value (repeatable)")
    parser.add_argument("--tag", help="free text recorded in the trace")
    args = parser.parse_args(argv)

    try:
        cfg = load_config(parse_set_args(args.set))
        article_text = read_text(args.article).strip()
    except (ValueError, InputError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 2
    if not article_text:
        print(f"error: {args.article} is empty.", file=sys.stderr)
        return 2

    key_points, trace = extract_with_trace(article_text, cfg, tag=args.tag)
    tracing.save_trace(cfg, trace)
    if key_points is None:
        print(f"error: couldn't extract key points: {trace['stages'][0]['error']} (trace {trace['run_id']})",
              file=sys.stderr)
        return 1

    write_json(args.out, {"run_id": trace["run_id"], **trace["result"]})
    print(f"{trace['run_id']}  {len(key_points)} key points, version {trace['result']['key_point_version']}"
          f"  -> {args.out}")
    for warning in trace["result"]["warnings"]:
        print(f"  warning: {warning}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
