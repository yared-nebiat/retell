"""Compare key point extraction across prompt versions on the same article.

Usage (from the project root, venv active):
    python scripts/compare_extract.py --reading-id 1
    python scripts/compare_extract.py --article path/to/article.txt --out evidence/compare.md
    python scripts/compare_extract.py --reading-id 1 --versions extract_key_points_v1 extract_key_points_v2

Each version makes one real Gemini call (uses free-tier quota) and writes a trace
tagged "compare/extract". Nothing is saved as key points: this only compares.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # so project modules import

import db  # noqa: E402
from config import load_config, project_path  # noqa: E402
from pipeline import tracing  # noqa: E402
from pipeline.extract_key_points import extract_key_points  # noqa: E402
from pipeline.key_points import hash_key_points  # noqa: E402


def load_article(args, cfg):
    """Return (title, article_text, reading_id) from --reading-id or --article."""
    if args.reading_id is not None:
        with db.session(project_path(cfg.DB_PATH)) as conn:
            reading = db.get_reading(conn, args.reading_id)
        if reading is None:
            sys.exit(f"Reading {args.reading_id} not found.")
        return reading["title"], reading["article_text"], args.reading_id
    path = Path(args.article)
    return path.name, path.read_text(encoding="utf-8"), None


def run_version(article, version, reading_id, tag):
    """Run stage 1 with one prompt version, save its trace, and return Markdown lines."""
    cfg = load_config({"PROMPT_EXTRACT_KEY_POINTS": version})
    trace = tracing.start_trace(cfg, kind="extract_key_points", reading_id=reading_id, tag=tag)
    trace["prompt_versions"] = {"extract_key_points": version}
    key_points, stage = extract_key_points(article, cfg)
    trace["stages"].append(stage)
    trace["status"] = "ok" if key_points else "error"
    if key_points:
        trace["result"] = {"key_point_version": hash_key_points(key_points), "key_points": key_points}
    tracing.save_trace(cfg, trace)

    lines = [f"## {version}", "",
             f"Run `{trace['run_id']}` · {stage['duration_sec']}s · retries: {len(stage['retries'])}", ""]
    if stage["error"]:
        return lines + [f"**Error:** {stage['error']}", ""]
    for number, kp in enumerate(key_points, start=1):
        lines += [f"{number}. **{kp['text']}**", f"   > {kp['quote']}", ""]
    lines.append("Warnings: " + ("; ".join(stage["warnings"]) if stage["warnings"] else "none"))
    return lines + [""]


def main():
    parser = argparse.ArgumentParser(description="Compare key point extraction prompt versions.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--reading-id", type=int, help="Use the article of a saved reading")
    source.add_argument("--article", help="Path to an article .txt file")
    parser.add_argument("--versions", nargs="+",
                        default=["extract_key_points_v1", "extract_key_points_v2"])
    parser.add_argument("--tag", default="compare/extract")
    parser.add_argument("--out", help="Also write the comparison to this Markdown file")
    args = parser.parse_args()

    cfg = load_config()
    db.init_db(project_path(cfg.DB_PATH))
    title, article, reading_id = load_article(args, cfg)

    lines = [f"# Key point extraction: {' vs. '.join(args.versions)}", "",
             f"- Article: {title} ({len(article)} characters)",
             f"- Model: {cfg.GEMINI_MODEL}, temperature {cfg.LLM_TEMPERATURE}",
             f"- Git commit: {tracing.git_commit()}", ""]
    for version in args.versions:
        lines += run_version(article, version, reading_id, args.tag)

    report = "\n".join(lines)
    print(report)
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
        print(f"\nSaved to {args.out}")


if __name__ == "__main__":
    main()
