"""How busy, and how often fixed, the changed files were before this change.

Code that has needed many recent fixes is more likely to need another one.
"""

import math
import re
from collections.abc import Iterable
from dataclasses import dataclass

DAYS_TO_LOOK_BACK = 90
COMMITS_PER_FILE = 20  # GitHub's feed shows this many
FILES_TO_LOOK_AT = 10
DAY = 86400

LOOKS_LIKE_FIX = re.compile(
    r"\b(fix(es|ed|ing)?|bug(s|fix|fixes)?|hotfix|regress\w*|broken|breaks?|crash\w*|revert\w*|repair\w*)\b", re.IGNORECASE
)
HARMLESS_FIX = re.compile(
    r"\b(typos?|lint\w*|format(ting)?|prettier|whitespace|docs?|readme|changelog|comments?|spelling)\b", re.IGNORECASE
)
UNKNOWN = dict.fromkeys(
    ["past_changes", "past_changes_average", "past_fixes", "past_fix_share", "past_authors", "days_since_change"], math.nan
)


@dataclass(frozen=True)
class PastCommit:
    time: float  # seconds since 1970
    subject: str
    author: str = ""


def is_fix(subject: str) -> bool:
    return bool(LOOKS_LIKE_FIX.search(subject)) and not HARMLESS_FIX.search(subject)


def start_of_day(time: float) -> float:
    """GitHub's feed can only be asked for whole days, so training counts whole days too."""
    return time // DAY * DAY


def measure_history(files: Iterable[list[PastCommit]] | None, created: float) -> dict[str, float]:
    """`files` holds the recent commits of each changed file, or None if we could not get them."""
    if files is None:
        return UNKNOWN
    end = start_of_day(created)
    recent = [
        sorted((c for c in commits if end - DAYS_TO_LOOK_BACK * DAY <= c.time < end), key=lambda c: -c.time)[:COMMITS_PER_FILE]
        for commits in files
    ]
    counts = [len(commits) for commits in recent]
    fixes = [sum(is_fix(c.subject) for c in commits) for commits in recent]
    newest = max((commits[0].time for commits in recent if commits), default=None)
    return {
        "past_changes": max(counts, default=0),
        "past_changes_average": sum(counts) / len(counts) if counts else 0,
        "past_fixes": max(fixes, default=0),
        "past_fix_share": sum(fixes) / sum(counts) if sum(counts) else 0,
        "past_authors": max((len({c.author for c in commits}) for commits in recent), default=0),
        "days_since_change": DAYS_TO_LOOK_BACK if newest is None else (end - newest) / DAY,
    }
