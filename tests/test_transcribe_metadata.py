"""The transcribe stage records the model version Deepgram reports (trace metadata only)."""

from config import load_config
from pipeline import transcribe
from tests.conftest import deepgram_response, spoken

MODEL_ID = "24deafc2-0f98-4cbe-96bc-82fa678de7ae"


def response_with_model(version="2026-11-13.34821"):
    response = deepgram_response(spoken("this is a short test of the transcription stage"))
    response["metadata"]["models"] = [MODEL_ID]
    response["metadata"]["model_info"] = {
        MODEL_ID: {"name": "general-nova-3", "version": version, "arch": "nova-3"}}
    return response


def test_stage_records_deepgram_model_version(app_env, fake_deepgram):
    fake_deepgram(response_with_model())
    _, stage = transcribe.transcribe(b"audio-a", "audio/mp4", load_config())
    assert stage["deepgram_model"] == {"id": MODEL_ID, "name": "general-nova-3",
                                       "version": "2026-11-13.34821", "arch": "nova-3"}


def test_cached_transcript_reports_the_model_that_made_it(app_env, fake_deepgram):
    cfg = load_config()
    fake_deepgram(response_with_model("2026-11-13.34821"))
    transcribe.transcribe(b"audio-b", "audio/mp4", cfg)
    fake_deepgram(response_with_model("2099-01-01.1"))
    _, stage = transcribe.transcribe(b"audio-b", "audio/mp4", cfg)
    assert stage["cache_used"] is True
    assert stage["deepgram_model"]["version"] == "2026-11-13.34821"


def test_model_version_does_not_change_the_transcript(app_env, fake_deepgram):
    plain = deepgram_response(spoken("this is a short test of the transcription stage"))
    fake_deepgram(plain)
    without, stage_without = transcribe.transcribe(b"audio-c", "audio/mp4", load_config())
    fake_deepgram(response_with_model())
    with_model, _ = transcribe.transcribe(b"audio-d", "audio/mp4", load_config())
    assert stage_without["deepgram_model"] is None
    assert without == with_model


def test_failed_transcription_has_no_model(app_env, fake_deepgram):
    fake_deepgram(RuntimeError("network down"))
    transcript, stage = transcribe.transcribe(b"audio-e", "audio/mp4", load_config())
    assert transcript is None and stage["deepgram_model"] is None
