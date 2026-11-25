"""Shared test setup.

Every test runs with a clean environment: no .env file is loaded and no Retell
settings are inherited from the shell, so tests see only the Config defaults
plus whatever the test sets itself. Tests never call Deepgram or Gemini.
"""

from dataclasses import fields

import pytest

import config


@pytest.fixture(autouse=True)
def clean_config_env(monkeypatch):
    monkeypatch.setattr(config, "load_dotenv", lambda *args, **kwargs: None)
    for f in fields(config.Config):
        monkeypatch.delenv(f.name, raising=False)
