"""Shared test setup.

Every test runs with a clean environment: no .env file is loaded and no Retell
settings are inherited from the shell, so tests see only the Config defaults
plus whatever the test sets itself.

Tests never call Deepgram or Gemini: the real Gemini call is replaced with one
that fails loudly, and tests that need LLM output install a fake instead.
"""

import json
from dataclasses import fields

import pytest

import config
from pipeline import llm


@pytest.fixture(autouse=True)
def clean_config_env(monkeypatch):
    monkeypatch.setattr(config, "load_dotenv", lambda *args, **kwargs: None)
    for f in fields(config.Config):
        monkeypatch.delenv(f.name, raising=False)


@pytest.fixture(autouse=True)
def block_real_gemini(monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError("Tests must not call the real Gemini API; use the fake_gemini fixture.")
    monkeypatch.setattr(llm, "send_to_gemini", refuse)


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    """Point the database and traces at a temp folder and set fake Gemini settings."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("TRACES_DIR", str(tmp_path / "traces"))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setenv("GEMINI_MODEL", "fake-model")
    monkeypatch.setenv("LLM_RETRY_BASE_DELAY_SEC", "0")
    return tmp_path


@pytest.fixture
def fake_gemini(monkeypatch):
    """Replace the Gemini call with a scripted fake.

    Usage: fake_gemini([response1, response2, ...]). Each response is either a
    Python object (returned as JSON text) or an exception instance (raised).
    The fake records every prompt it receives in fake.prompts.
    """
    class FakeGemini:
        def __init__(self):
            self.responses = []
            self.prompts = []

        def __call__(self, responses):
            self.responses = list(responses)
            return self

        def send(self, cfg, prompt, schema):
            self.prompts.append(prompt)
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response if isinstance(response, str) else json.dumps(response)

    fake = FakeGemini()
    monkeypatch.setattr(llm, "send_to_gemini", fake.send)
    return fake
