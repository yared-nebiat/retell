"""The one shared Gemini call that every LLM stage uses.

call_llm() sends a prompt, asks for JSON matching a schema, retries rate
limits / server errors / network errors with exponential backoff, and returns
the parsed JSON plus a record of the call (prompt, raw output, retries, error)
for the trace.

send_to_gemini() is the only function that touches the Gemini SDK. Tests
replace it, so tests never call the real API.
"""

import json
import time

import httpx2  # the HTTP library google-genai 3.x uses; network errors come from here
from google import genai
from google.genai import errors, types

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
REQUEST_TIMEOUT_MS = 60_000


class LLMError(Exception):
    """An LLM call failed for good. `call` holds the record for the trace."""

    def __init__(self, message, call):
        super().__init__(message)
        self.call = call


def send_to_gemini(cfg, prompt, schema):
    """Send one prompt to Gemini and return the response text (a JSON string)."""
    client = genai.Client(
        api_key=cfg.GEMINI_API_KEY,
        # attempts=1 turns off the SDK's own retries: call_llm() does the retrying,
        # so every retry is visible in the trace.
        http_options=types.HttpOptions(
            timeout=REQUEST_TIMEOUT_MS,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )
    response = client.models.generate_content(
        model=cfg.GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=cfg.LLM_TEMPERATURE,
            response_mime_type="application/json",
            response_json_schema=schema,
        ),
    )
    return response.text


def is_retryable(err):
    """Rate limits, server errors, and network problems are worth retrying."""
    if isinstance(err, errors.APIError):
        return err.code in RETRYABLE_STATUS_CODES
    return isinstance(err, httpx2.TransportError)


def describe_error(err):
    """A short, human-readable error message for the trace and the user."""
    if isinstance(err, errors.APIError):
        if err.code == 429:
            return f"Gemini rate limit reached (HTTP 429): {err.message}"
        return f"Gemini API error (HTTP {err.code}): {err.message}"
    if isinstance(err, httpx2.TransportError):
        return f"Could not reach Gemini ({type(err).__name__}): {err}"
    return f"{type(err).__name__}: {err}"


def call_llm(cfg, prompt, schema):
    """Send one prompt and return (parsed_json, call_record). Raises LLMError on failure."""
    call = {
        "model": cfg.GEMINI_MODEL,
        "temperature": cfg.LLM_TEMPERATURE,
        "raw_output": None,
        "retries": [],
        "error": None,
    }

    if not cfg.GEMINI_API_KEY or not cfg.GEMINI_MODEL:
        call["error"] = "GEMINI_API_KEY and GEMINI_MODEL must be set in .env."
        raise LLMError(call["error"], call)
    if cfg.SIMULATE_LLM_FAILURE:
        call["error"] = "Simulated LLM failure (SIMULATE_LLM_FAILURE=true)."
        raise LLMError(call["error"], call)

    for attempt in range(1, cfg.LLM_MAX_RETRIES + 2):  # first try + LLM_MAX_RETRIES retries
        if cfg.LLM_CALL_DELAY_SEC > 0:
            time.sleep(cfg.LLM_CALL_DELAY_SEC)
        try:
            call["raw_output"] = send_to_gemini(cfg, prompt, schema)
            break
        except Exception as err:
            message = describe_error(err)
            if not is_retryable(err) or attempt > cfg.LLM_MAX_RETRIES:
                call["error"] = message
                raise LLMError(message, call) from err
            wait = cfg.LLM_RETRY_BASE_DELAY_SEC * 2 ** (attempt - 1)  # 2, 4, 8, ...
            call["retries"].append({"attempt": attempt, "error": message, "wait_sec": wait})
            time.sleep(wait)

    try:
        parsed = json.loads(call["raw_output"])
    except (TypeError, json.JSONDecodeError) as err:
        call["error"] = f"Gemini returned output that is not valid JSON: {err}"
        raise LLMError(call["error"], call) from err
    return parsed, call


def run_llm_stage(name, prompt_version, prompt, schema, cfg, inputs):
    """Run one LLM stage's call and build its trace record.

    Returns (parsed_json, stage_record). parsed_json is None if the call failed;
    stage_record["error"] then says why. The calling stage validates the parsed
    JSON and fills in stage_record["parsed_output"] and ["warnings"].
    """
    started = time.monotonic()
    stage = {
        "stage": name,
        "prompt_version": prompt_version,
        "inputs": inputs,
        "prompt": prompt,
        "raw_output": None,
        "parsed_output": None,
        "warnings": [],
        "retries": [],
        "error": None,
        "duration_sec": None,
    }
    parsed = None
    try:
        parsed, call = call_llm(cfg, prompt, schema)
    except LLMError as err:
        call = err.call
    stage["raw_output"] = call["raw_output"]
    stage["retries"] = call["retries"]
    stage["error"] = call["error"]
    stage["duration_sec"] = round(time.monotonic() - started, 2)
    return parsed, stage
