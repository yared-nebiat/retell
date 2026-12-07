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
from pipeline import llm, transcribe


@pytest.fixture(autouse=True)
def clean_config_env(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "load_dotenv", lambda *args, **kwargs: None)
    for f in fields(config.Config):
        monkeypatch.delenv(f.name, raising=False)
    # Every test gets its own empty transcription cache (never the real data/ folder).
    monkeypatch.setenv("TRANSCRIPT_CACHE_DIR", str(tmp_path / "transcript_cache"))


@pytest.fixture(autouse=True)
def block_real_gemini(monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError("Tests must not call the real Gemini API; use the fake_gemini fixture.")
    monkeypatch.setattr(llm, "send_to_gemini", refuse)


@pytest.fixture(autouse=True)
def block_real_deepgram(monkeypatch):
    def refuse(*args, **kwargs):
        raise RuntimeError("Tests must not call the real Deepgram API; use the fake_deepgram fixture.")
    monkeypatch.setattr(transcribe, "send_to_deepgram", refuse)


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    """Point the database, traces, and recordings at a temp folder; set fake API settings."""
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setenv("TRACES_DIR", str(tmp_path / "traces"))
    monkeypatch.setenv("RECORDINGS_DIR", str(tmp_path / "recordings"))
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    monkeypatch.setenv("GEMINI_MODEL", "fake-model")
    monkeypatch.setenv("DEEPGRAM_API_KEY", "fake-key")
    monkeypatch.setenv("LLM_RETRY_BASE_DELAY_SEC", "0")
    return tmp_path


def deepgram_response(words, duration=None):
    """A minimal Deepgram response from (word, start, end) tuples."""
    word_objects = [{"word": w.lower().strip(".,!?"), "punctuated_word": w, "start": s, "end": e,
                     "confidence": 0.99} for w, s, e in words]
    transcript = " ".join(w for w, _, _ in words)
    if duration is None:
        duration = (words[-1][2] + 1.0) if words else 5.0
    return {"metadata": {"duration": duration},
            "results": {"channels": [{"alternatives": [{"transcript": transcript,
                                                        "words": word_objects}]}]}}


def spoken(text, start=1.0, seconds_per_word=0.4):
    """(word, start, end) tuples for text spoken at an even pace."""
    words = []
    for i, word in enumerate(text.split()):
        t = start + i * seconds_per_word
        words.append((word, round(t, 2), round(t + seconds_per_word, 2)))
    return words


@pytest.fixture
def fake_deepgram(monkeypatch):
    """Replace the Deepgram call: fake_deepgram(response_or_exception). Records calls in fake.calls."""
    class FakeDeepgram:
        def __init__(self):
            self.response = None
            self.calls = []

        def __call__(self, response):
            self.response = response
            return self

        def send(self, cfg, audio_bytes, content_type):
            self.calls.append({"bytes": len(audio_bytes), "content_type": content_type})
            if isinstance(self.response, Exception):
                raise self.response
            return self.response

    fake = FakeDeepgram()
    monkeypatch.setattr(transcribe, "send_to_deepgram", fake.send)
    return fake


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
