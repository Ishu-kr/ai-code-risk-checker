"""Check code from the terminal.

python -m riskcheck https://github.com/owner/project/pull/123
python -m riskcheck change.diff
git diff main | python -m riskcheck -
python -m riskcheck script.py --simplify      (prints a simpler version)
"""

import argparse
import sys
from pathlib import Path

from .changes import UnreadableDiff
from .cleanup import simplify
from .github import PULL_REQUEST, CannotDownload
from .report import as_markdown
from .review import NotUnderstood, review


def main() -> int:
    parser = argparse.ArgumentParser(prog="riskcheck", description="Check code written by AI tools.")
    parser.add_argument("what", help="a pull request link, a file with a diff or code, or - to read piped text")
    parser.add_argument("--simplify", action="store_true", help="print a simpler version of a Python file")
    options = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    if PULL_REQUEST.fullmatch(options.what):
        text = options.what
    elif options.what == "-":
        text = sys.stdin.read()
    else:
        text = Path(options.what).read_text(encoding="utf-8")
    try:
        print(simplify(text) if options.simplify else as_markdown(review(text)))
    except (UnreadableDiff, CannotDownload, NotUnderstood) as problem:
        print(problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
