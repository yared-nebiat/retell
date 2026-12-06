"""Tests for the shared LLM call: retries, error handling, and failure simulation."""

import httpx2
import pytest
from google.genai import errors

from config import load_config
from pipeline.llm import LLMError, call_llm

SCHEMA = {"type": "object"}


def api_error(code, message="boom"):
    return errors.APIError(code, {"error": {"code": code, "message": message, "status": "X"}})


def test_success_returns_parsed_json(app_env, fake_gemini):
    fake_gemini([{"answer": 42}])
    parsed, call = call_llm(load_config(), "prompt", SCHEMA)
    assert parsed == {"answer": 42}
    assert call["retries"] == []
    assert call["error"] is None
    assert call["raw_output"] == '{"answer": 42}'


def test_rate_limit_is_retried_and_recorded(app_env, fake_gemini):
    fake_gemini([api_error(429, "quota"), api_error(503), {"ok": True}])
    parsed, call = call_llm(load_config(), "prompt", SCHEMA)
    assert parsed == {"ok": True}
    assert [r["attempt"] for r in call["retries"]] == [1, 2]
    assert "rate limit" in call["retries"][0]["error"]


def test_backoff_doubles(app_env, fake_gemini, monkeypatch):
    waits = []
    monkeypatch.setattr("pipeline.llm.time.sleep", waits.append)
    fake_gemini([api_error(429), api_error(429), {"ok": True}])
    _, call = call_llm(load_config({"LLM_RETRY_BASE_DELAY_SEC": "2"}), "prompt", SCHEMA)
    assert waits == [2.0, 4.0]
    assert [r["wait_sec"] for r in call["retries"]] == [2.0, 4.0]


def test_network_error_is_retried(app_env, fake_gemini):
    fake_gemini([httpx2.ConnectError("no route"), {"ok": True}])
    _, call = call_llm(load_config(), "prompt", SCHEMA)
    assert len(call["retries"]) == 1
    assert "Could not reach Gemini" in call["retries"][0]["error"]


def test_gives_up_after_max_retries(app_env, fake_gemini):
    fake_gemini([api_error(429)] * 4)  # first try + 3 retries
    with pytest.raises(LLMError, match="rate limit") as caught:
        call_llm(load_config(), "prompt", SCHEMA)
    assert len(caught.value.call["retries"]) == 3
    assert caught.value.call["error"]


def test_client_error_is_not_retried(app_env, fake_gemini):
    fake_gemini([api_error(400, "bad request"), {"never": "used"}])
    with pytest.raises(LLMError, match="HTTP 400") as caught:
        call_llm(load_config(), "prompt", SCHEMA)
    assert caught.value.call["retries"] == []


def test_invalid_json_is_an_error(app_env, fake_gemini):
    fake_gemini(["not json"])
    with pytest.raises(LLMError, match="not valid JSON") as caught:
        call_llm(load_config(), "prompt", SCHEMA)
    assert caught.value.call["raw_output"] == "not json"


def test_missing_settings_fail_before_calling(app_env, fake_gemini, monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL")
    fake_gemini([])
    with pytest.raises(LLMError, match="GEMINI_API_KEY and GEMINI_MODEL"):
        call_llm(load_config(), "prompt", SCHEMA)
    assert fake_gemini.prompts == []


def test_simulated_failure(app_env, fake_gemini):
    fake_gemini([{"ok": True}])
    with pytest.raises(LLMError, match="Simulated"):
        call_llm(load_config({"SIMULATE_LLM_FAILURE": "true"}), "prompt", SCHEMA)
    assert fake_gemini.prompts == []
