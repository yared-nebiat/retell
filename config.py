"""Retell configuration.

Every setting has a default in the Config class below. Values are applied in
this order (later wins):
  1. the defaults in Config
  2. the .env file and environment variables
  3. per-run overrides, e.g. the CLI's  --set PAUSE_THRESHOLD_SEC=1.5

Config is frozen: once a run starts, its settings can't change. The whole
config (minus API keys) is recorded with every run via to_dict().
"""

import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent

# Never written to traces or result files.
SECRET_KEYS = {"DEEPGRAM_API_KEY", "GEMINI_API_KEY"}


@dataclass(frozen=True)
class Config:
    # --- API keys (secrets; set in .env) ---
    DEEPGRAM_API_KEY: str = ""
    GEMINI_API_KEY: str = ""

    # --- Models (names change; check the provider docs) ---
    DEEPGRAM_MODEL: str = "nova-3"
    GEMINI_MODEL: str = ""  # no default on purpose: set it in .env
    LLM_TEMPERATURE: float = 0.0

    # --- LLM retries and rate limiting ---
    LLM_MAX_RETRIES: int = 3
    LLM_RETRY_BASE_DELAY_SEC: float = 2.0  # backoff waits 2, 4, 8, ... seconds
    LLM_CALL_DELAY_SEC: float = 0.0  # optional pause before every LLM call

    # --- Prompt versions (file names in prompts/, without .txt) ---
    PROMPT_EXTRACT_KEY_POINTS: str = "extract_key_points_v2"
    PROMPT_GUARD_TOPIC: str = "guard_topic_v1"
    PROMPT_CLASSIFY_FILLERS: str = "classify_fillers_v1"
    PROMPT_CONTENT_CHECK: str = "content_check_v1"
    PROMPT_VERIFY: str = "verify_v1"
    PROMPT_STRUCTURE_FEEDBACK: str = "structure_feedback_v1"

    # --- Feature flags ---
    VERIFICATION_ENABLED: bool = True
    FILLER_CLASSIFIER_ENABLED: bool = False
    DEEPGRAM_FILLER_WORDS: bool = True

    # --- Delivery metrics ---
    FILLER_WORDS: tuple = ("um", "uh", "erm", "mhm", "hmm")
    # Words/phrases that can be fillers or real words; judged in context by the
    # classifier (stage 5) only when FILLER_CLASSIFIER_ENABLED is true.
    CLASSIFIER_CANDIDATES: tuple = ("like", "you know", "basically", "so")
    WPM_INCLUDES_FILLERS: bool = False
    PAUSE_THRESHOLD_SEC: float = 2.0

    # --- Guard checks ---
    MIN_DURATION_SEC: float = 20.0
    MIN_WORDS: int = 30

    # --- Scheduling targets (stage 10) ---
    TARGET_COVERAGE_PCT: float = 80.0
    # Coverage % = (covered + PARTIAL_CREDIT * partial) / key points * 100
    PARTIAL_CREDIT: float = 0.5
    # Filler target: "absolute" = at most TARGET_MAX_FILLERS_PER_MIN;
    # "improvement" = at most TARGET_FILLER_IMPROVEMENT_PCT % of the first attempt's rate
    # (the first attempt itself uses the absolute target).
    FILLER_TARGET_MODE: str = "absolute"
    TARGET_MAX_FILLERS_PER_MIN: float = 4.0
    TARGET_FILLER_IMPROVEMENT_PCT: float = 75.0
    TARGET_MIN_WPM: float = 110.0
    TARGET_MAX_WPM: float = 170.0

    # --- Scheduling ---
    SCHEDULE_GAPS: tuple = (1, 3, 7)  # days between reviews (minutes in DEMO_MODE)
    STREAK_TO_COMPLETE: int = 2       # attempts in a row meeting the targets -> reading complete
    DEMO_MODE: bool = False           # true: return gaps are minutes instead of days

    # --- Failure simulation (for testing error handling) ---
    SIMULATE_TRANSCRIPTION_FAILURE: bool = False
    SIMULATE_LLM_FAILURE: bool = False

    # --- Paths (relative paths are relative to the project root) ---
    DB_PATH: str = "data/retell.db"
    RECORDINGS_DIR: str = "data/recordings"
    TRANSCRIPT_CACHE_DIR: str = "data/transcript_cache"
    TRACES_DIR: str = "traces"

    def to_dict(self):
        """The config as a plain dict for traces and results, without API keys."""
        return {k: v for k, v in asdict(self).items() if k not in SECRET_KEYS}


def parse_value(name, raw, kind):
    """Convert a raw string from .env or --set into the field's type."""
    if kind is bool:
        lowered = raw.strip().lower()
        if lowered in ("true", "1", "yes", "on"):
            return True
        if lowered in ("false", "0", "no", "off"):
            return False
        raise ValueError(f"{name}: expected true or false, got {raw!r}")
    if kind is tuple:
        return tuple(item.strip() for item in raw.split(",") if item.strip())
    try:
        return kind(raw.strip())
    except ValueError:
        raise ValueError(f"{name}: expected {kind.__name__}, got {raw!r}") from None


def load_config(overrides=None):
    """Build the Config for one run: defaults < .env/environment < overrides."""
    load_dotenv(PROJECT_ROOT / ".env")  # does not replace variables already set
    overrides = overrides or {}

    known = {f.name for f in fields(Config)}
    unknown = sorted(set(overrides) - known)
    if unknown:
        raise ValueError(f"Unknown config setting(s): {', '.join(unknown)}")

    values = {}
    for f in fields(Config):
        raw = overrides.get(f.name, os.environ.get(f.name))
        if raw is None or raw == "":
            continue  # keep the default
        values[f.name] = parse_value(f.name, raw, f.type) if isinstance(raw, str) else raw
    return Config(**values)


def parse_set_args(pairs):
    """Turn CLI arguments like ["A=1", "B=true"] into {"A": "1", "B": "true"}."""
    overrides = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise ValueError(f"--set expects FLAG=value, got {pair!r}")
        name, value = pair.split("=", 1)
        overrides[name.strip()] = value.strip()
    return overrides


def project_path(path):
    """Resolve a config path relative to the project root."""
    path = Path(path)
    return path if path.is_absolute() else PROJECT_ROOT / path
