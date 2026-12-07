"""Small text helpers shared by several stages."""

import re

CURLY_TO_STRAIGHT = {"‘": "'", "’": "'", "“": '"', "”": '"'}


def simplify(text):
    """Lowercase, straighten curly quotes, drop punctuation, and collapse whitespace.

    Used for loose "does this excerpt appear in that text" checks, so that
    differences in case, quote style, punctuation, or line breaks don't matter.
    Apostrophes inside words are kept ("don't" stays "don't").
    """
    text = str(text).lower()
    for curly, straight in CURLY_TO_STRAIGHT.items():
        text = text.replace(curly, straight)
    text = re.sub(r"[^\w\s']", " ", text)       # punctuation -> space
    text = re.sub(r"(?<!\w)'|'(?!\w)", " ", text)  # quote marks that aren't apostrophes
    return re.sub(r"\s+", " ", text).strip()


def loosely_contains(haystack, needle):
    """True if needle appears in haystack, ignoring case, punctuation, and spacing."""
    needle = simplify(needle)
    return bool(needle) and needle in simplify(haystack)
