"""Writes the sample report that the home page shows: the app's real answer to its own example diff.

Usage: python -m tests.make_sample
"""

import json
from pathlib import Path

from riskcheck.cleanup import simplify
from riskcheck.review import review

SITE = Path(__file__).parents[1] / "riskcheck" / "site"
SAMPLE = SITE / "sample.json"


def example(name: str) -> str:
    """One of the texts in examples.js, as the page would send it."""
    text = (SITE / "examples.js").read_text(encoding="utf-8")
    body = text.split(f"const {name} = `", 1)[1].split("`;\n", 1)[0]
    return body.replace("\\`", "`").replace("\\${", "${").replace("\\\\", "\\")


def make_sample() -> dict:
    result = review(example("diff"))
    for cleanup in result["cleanups"]:
        cleanup["simpler"] = simplify(cleanup["before"])  # so the page need not load the clean-up tool to show it
    return result


if __name__ == "__main__":
    SAMPLE.write_text(json.dumps(make_sample(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
