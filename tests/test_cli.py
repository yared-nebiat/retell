"""Milestone 8: python -m retell.run / retell.extract and the transcription cache (fakes only)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

import db
from config import PROJECT_ROOT, load_config, project_path
from retell import extract as extract_cli
from retell import run as run_cli
from tests.conftest import deepgram_response, spoken
from tests.test_attempts import ARTICLE, CONTENT, KEY_POINTS, SPEECH, STRUCTURE, TOPIC_OK

VERIFY_OK = {"key_point_checks": [], "wrong_claim_checks": []}
PIPELINE_OK = [TOPIC_OK, CONTENT, VERIFY_OK, STRUCTURE]


@pytest.fixture
def files(app_env):
    (app_env / "article.txt").write_text(ARTICLE, encoding="utf-8")
    (app_env / "talk.m4a").write_bytes(b"the same recording, byte for byte")
    (app_env / "kp.json").write_text(json.dumps(KEY_POINTS), encoding="utf-8")
    return app_env


def cli(files, *extra, out="result.json"):
    argv = ["--article", str(files / "article.txt"), "--audio", str(files / "talk.m4a"),
            "--out", str(files / out), *extra]
    code = run_cli.main(argv)
    result = json.loads((files / out).read_text(encoding="utf-8")) if (files / out).exists() else None
    return code, result


def read_trace(files, run_id):
    return json.loads((files / "traces" / f"{run_id}.json").read_text(encoding="utf-8"))


# --- the same audio, many times ---

def test_cli_runs_identical_audio_repeatedly_and_reuses_the_transcript(files, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    results = []
    for n in range(3):
        fake_gemini(PIPELINE_OK)
        code, result = cli(files, "--key-points", str(files / "kp.json"), "--tag", "consistency/c01",
                           out=f"r{n}.json")
        assert code == 0
        results.append(result)

    assert [r["status"] for r in results] == ["feedback"] * 3          # no duplicate refusal
    assert len({r["run_id"] for r in results}) == 3                    # three separate runs
    assert [r["transcription_cache_used"] for r in results] == [False, True, True]
    assert len(fake_deepgram.calls) == 1                               # Deepgram called once
    assert len({r["transcript"] for r in results}) == 1                # same transcript every time
    for r in results:
        stage = read_trace(files, r["run_id"])["stages"][0]
        assert stage["cache_used"] == r["transcription_cache_used"]
        assert read_trace(files, r["run_id"])["tag"] == "consistency/c01"
    with db.session(project_path(load_config().DB_PATH)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 0     # CLI stores no attempts
        assert conn.execute("SELECT COUNT(*) FROM traces").fetchone()[0] == 3


def test_retranscribe_bypasses_the_cache(files, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini(PIPELINE_OK)
    cli(files, "--key-points", str(files / "kp.json"))
    fake_gemini(PIPELINE_OK)
    _, result = cli(files, "--key-points", str(files / "kp.json"), "--retranscribe")
    assert result["transcription_cache_used"] is False and len(fake_deepgram.calls) == 2
    assert read_trace(files, result["run_id"])["stages"][0]["inputs"]["retranscribe"] is True


def test_changing_a_deepgram_setting_is_a_new_cache_entry(files, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini(PIPELINE_OK)
    cli(files, "--key-points", str(files / "kp.json"))
    fake_gemini(PIPELINE_OK)
    _, result = cli(files, "--key-points", str(files / "kp.json"), "--set", "DEEPGRAM_FILLER_WORDS=false")
    assert result["transcription_cache_used"] is False and len(fake_deepgram.calls) == 2
    assert result["config"]["DEEPGRAM_FILLER_WORDS"] is False


def test_failed_transcriptions_are_not_cached(files, fake_deepgram, fake_gemini):
    fake_deepgram({"results": {}})                                  # unexpected format
    fake_gemini([])
    _, result = cli(files, "--key-points", str(files / "kp.json"))
    assert result["status"] == "error"
    assert list((files / "transcript_cache").glob("*.json")) == []      # nothing cached


def test_unreadable_cache_file_is_ignored(files, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini(PIPELINE_OK)
    cli(files, "--key-points", str(files / "kp.json"))
    for path in (files / "transcript_cache").glob("*.json"):
        path.write_text("not json", encoding="utf-8")
    fake_gemini(PIPELINE_OK)
    _, result = cli(files, "--key-points", str(files / "kp.json"))
    assert result["status"] == "feedback" and result["transcription_cache_used"] is False


# --- key points ---

def test_without_key_points_the_cli_extracts_them_first(files, fake_deepgram, fake_gemini):
    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini([{"key_points": [{"text": kp["text"], "quote": kp["quote"]} for kp in KEY_POINTS]}] + PIPELINE_OK)
    code, result = cli(files, "--tag", "t")
    assert code == 0 and result["status"] == "feedback"
    kinds = sorted(json.loads(p.read_text(encoding="utf-8"))["kind"] for p in (files / "traces").glob("*.json"))
    assert kinds == ["attempt", "extract_key_points"]


def test_failed_extraction_still_writes_result_json(files, fake_deepgram, fake_gemini):
    fake_gemini(["not json"])
    code, result = cli(files)
    assert code == 0 and result["status"] == "error"
    assert "Couldn't extract key points" in result["message"]
    assert set(result) >= {"run_id", "key_point_verdicts", "wrong_claims", "delivery_metrics", "feedback_text",
                           "config", "prompt_versions", "git_commit", "transcription_cache_used"}
    assert fake_deepgram.calls == []                                     # pipeline never started


def test_extract_cli_output_feeds_the_run_cli(files, fake_deepgram, fake_gemini):
    fake_gemini([{"key_points": [{"text": kp["text"], "quote": kp["quote"]} for kp in KEY_POINTS]}])
    assert extract_cli.main(["--article", str(files / "article.txt"), "--out", str(files / "kp_out.json")]) == 0
    saved = json.loads((files / "kp_out.json").read_text(encoding="utf-8"))
    assert [kp["id"] for kp in saved["key_points"]] == ["kp1", "kp2"] and saved["key_point_version"]

    fake_deepgram(deepgram_response(spoken(SPEECH)))
    fake_gemini(PIPELINE_OK)
    _, result = cli(files, "--key-points", str(files / "kp_out.json"))
    assert result["key_point_version"] == saved["key_point_version"]


def test_extract_cli_failure_exit_code(files, fake_gemini, capsys):
    fake_gemini(["not json"])
    assert extract_cli.main(["--article", str(files / "article.txt"), "--out", str(files / "x.json")]) == 1
    assert not (files / "x.json").exists()
    assert "couldn't extract key points" in capsys.readouterr().err


# --- bad input: exit 2, nothing run ---

@pytest.mark.parametrize("extra, message", [
    (["--set", "NO_SUCH_FLAG=1"], "Unknown config setting"),
    (["--set", "MIN_WORDS=many"], "expected int"),
    (["--set", "missing-equals"], "FLAG=value"),
    (["--key-points", "nope.json"], "Can't read"),
])
def test_bad_input_exits_2_without_running(files, fake_gemini, capsys, extra, message):
    fake_gemini([])
    code, result = cli(files, *extra)
    assert code == 2 and result is None
    assert message in capsys.readouterr().err


def test_missing_audio_exits_2(files, capsys):
    code = run_cli.main(["--article", str(files / "article.txt"), "--audio", str(files / "nope.m4a"),
                         "--out", str(files / "r.json")])
    assert code == 2 and "Can't read" in capsys.readouterr().err


def test_content_type_from_extension():
    assert run_cli.content_type_for("a.M4A") == "audio/mp4"
    assert run_cli.content_type_for("a.webm") == "audio/webm"
    assert run_cli.content_type_for("a.xyz") == "application/octet-stream"


@pytest.mark.parametrize("module", ["retell.run", "retell.extract"])
def test_modules_run_with_python_dash_m(module):
    done = subprocess.run([sys.executable, "-m", module, "--help"], cwd=PROJECT_ROOT,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and "--article" in done.stdout
