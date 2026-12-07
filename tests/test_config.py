"""Tests for config.py: defaults, precedence, type conversion, and bad input."""

import dataclasses

import pytest

from config import Config, load_config, parse_set_args


def test_defaults_when_nothing_is_set(monkeypatch):
    monkeypatch.delenv("TRANSCRIPT_CACHE_DIR")   # set to a temp folder for every test in conftest
    cfg = load_config()
    assert cfg == Config()
    assert cfg.PAUSE_THRESHOLD_SEC == 2.0
    assert cfg.VERIFICATION_ENABLED is True
    assert cfg.FILLER_CLASSIFIER_ENABLED is False
    assert cfg.WPM_INCLUDES_FILLERS is False


def test_environment_overrides_default(monkeypatch):
    monkeypatch.setenv("PAUSE_THRESHOLD_SEC", "2.5")
    assert load_config().PAUSE_THRESHOLD_SEC == 2.5


def test_per_run_override_beats_environment(monkeypatch):
    monkeypatch.setenv("PAUSE_THRESHOLD_SEC", "2.5")
    cfg = load_config({"PAUSE_THRESHOLD_SEC": "1.5"})
    assert cfg.PAUSE_THRESHOLD_SEC == 1.5


def test_empty_environment_value_keeps_default(monkeypatch):
    monkeypatch.setenv("MIN_WORDS", "")
    assert load_config().MIN_WORDS == Config().MIN_WORDS


def test_set_args_are_converted_to_field_types():
    cfg = load_config(parse_set_args([
        "PAUSE_THRESHOLD_SEC=1.5",
        "MIN_WORDS=10",
        "VERIFICATION_ENABLED=false",
        "DEMO_MODE=1",
        "FILLER_WORDS=um, uh ,like",
    ]))
    assert cfg.PAUSE_THRESHOLD_SEC == 1.5
    assert cfg.MIN_WORDS == 10
    assert cfg.VERIFICATION_ENABLED is False
    assert cfg.DEMO_MODE is True
    assert cfg.FILLER_WORDS == ("um", "uh", "like")


def test_set_value_may_contain_equals_sign():
    assert parse_set_args(["GEMINI_MODEL=a=b"]) == {"GEMINI_MODEL": "a=b"}


@pytest.mark.parametrize("pairs, message", [
    (["NOPE=1"], "Unknown config setting"),
    (["DEMO_MODE=maybe"], "expected true or false"),
    (["MIN_WORDS=ten"], "expected int"),
    (["PAUSE_THRESHOLD_SEC=long"], "expected float"),
    (["MIN_WORDS"], "expects FLAG=value"),
])
def test_bad_input_raises_clear_error(pairs, message):
    with pytest.raises(ValueError, match=message):
        load_config(parse_set_args(pairs))


def test_config_is_frozen():
    cfg = load_config()
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.PAUSE_THRESHOLD_SEC = 3.0


def test_to_dict_leaves_out_api_keys(monkeypatch):
    monkeypatch.setenv("DEEPGRAM_API_KEY", "secret-dg")
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gm")
    recorded = load_config().to_dict()
    assert "DEEPGRAM_API_KEY" not in recorded
    assert "GEMINI_API_KEY" not in recorded
    assert "secret" not in str(recorded)
    assert recorded["PAUSE_THRESHOLD_SEC"] == 2.0
