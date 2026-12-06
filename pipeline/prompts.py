"""Load versioned prompt files and fill in their data.

Prompt files live in prompts/<version>.txt (e.g. extract_key_points_v1.txt).
Data goes into {{NAME}} placeholders, which sit between delimiter lines such as
<<<ARTICLE_START>>> and <<<ARTICLE_END>>>. The prompt tells the model that text
between delimiters is data, not instructions.
"""

import re

from config import PROJECT_ROOT

PROMPTS_DIR = PROJECT_ROOT / "prompts"
PLACEHOLDER = re.compile(r"\{\{([A-Z_]+)\}\}")


def load_prompt(version):
    """Read the prompt template for a version name like 'extract_key_points_v1'."""
    return (PROMPTS_DIR / f"{version}.txt").read_text(encoding="utf-8")


def clean_data(text):
    """Remove '<<<' and '>>>' from data so it can't fake or close a delimiter."""
    return str(text).replace("<<<", "").replace(">>>", "")


def fill_prompt(template, **values):
    """Replace each {{NAME}} with values["NAME"], in a single pass.

    Single pass means text inserted for one placeholder is never scanned again,
    so an article that contains "{{TRANSCRIPT}}" can't pull in other data.
    """
    missing = set(PLACEHOLDER.findall(template)) - set(values)
    if missing:
        raise ValueError(f"No value given for placeholder(s): {', '.join(sorted(missing))}")
    return PLACEHOLDER.sub(lambda match: clean_data(values[match.group(1)]), template)
