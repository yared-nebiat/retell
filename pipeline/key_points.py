"""Key point helpers: validation, version hashing, and sanity checks.

A key point list looks like:
    [{"id": "kp1", "text": "...", "quote": "..."}, ...]

The same format is used for Gemini's output (after normalizing), the developer
edit form, and key point JSON files. A file may also wrap the list as
{"key_points": [...]}.
"""

import hashlib
import json
import re

MIN_KEY_POINTS = 5
MAX_KEY_POINTS = 7


def normalize_key_points(data):
    """Validate key points and return a clean list of {"id", "text", "quote"}.

    Missing ids are filled in by position (kp1, kp2, ...). Raises ValueError
    with a readable message if the data has the wrong shape.
    """
    if isinstance(data, dict):
        data = data.get("key_points")
    if not isinstance(data, list) or not data:
        raise ValueError("Key points must be a non-empty list.")

    clean, seen_ids = [], set()
    for position, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Key point {position} must be an object with 'text' and 'quote'.")
        text = str(item.get("text") or "").strip()
        if not text:
            raise ValueError(f"Key point {position} has no text.")
        kp_id = str(item.get("id") or f"kp{position}").strip()
        if kp_id in seen_ids:
            raise ValueError(f"Duplicate key point id: {kp_id}")
        seen_ids.add(kp_id)
        clean.append({"id": kp_id, "text": text, "quote": str(item.get("quote") or "").strip()})
    return clean


def hash_key_points(key_points):
    """A short, stable version id: the same key points always give the same hash."""
    canonical = json.dumps(key_points, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


def _simplify(text):
    """Lowercase, straighten curly quotes, and collapse whitespace, for loose matching."""
    text = text.lower()
    for curly, straight in (("‘", "'"), ("’", "'"), ("“", '"'), ("”", '"')):
        text = text.replace(curly, straight)
    return re.sub(r"\s+", " ", text).strip()


def check_key_points(key_points, article_text):
    """Return warnings (strings) about key points; an empty list means no problems.

    Checks the count (5-7) and that each quote really appears in the article.
    Warnings are shown to the developer and recorded in traces; they don't block saving.
    """
    warnings = []
    if not MIN_KEY_POINTS <= len(key_points) <= MAX_KEY_POINTS:
        warnings.append(f"Expected {MIN_KEY_POINTS}-{MAX_KEY_POINTS} key points, got {len(key_points)}.")
    article = _simplify(article_text)
    for kp in key_points:
        if not kp["quote"]:
            warnings.append(f"{kp['id']}: no supporting quote.")
        elif _simplify(kp["quote"]) not in article:
            warnings.append(f"{kp['id']}: quote not found word for word in the article.")
    return warnings
