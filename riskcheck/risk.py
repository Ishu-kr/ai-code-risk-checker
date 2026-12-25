"""Scores a code change with the trained model and explains the score in plain words."""

import json
import math
import re
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .changes import Change, FileChange
from .features import LONGEST_LINE, is_product_code, measure

MODEL = json.loads((Path(__file__).parent / "risk_model.json").read_text(encoding="utf-8"))
MAX_REASONS = 4

# Each fact is shown next to the value for a typical AI-written change. {lines|line} means: many, or just one.
# The share of tests also moves the score, but it is left out here: nobody should write fewer tests to look less risky.
FACTS = {
    "lines_added": "Adds {value} {lines|line}",
    "lines_removed": "Removes or rewrites {value} {lines|line}",
    "removed_share": "{percent} of the changed lines are removals",
    "files_changed": "Changes {value} {files|file}",
    "folders_changed": "Reaches into {value} {folders|folder}",
    "biggest_file_change": "Changes {value} {lines|line} in a single file",
    "spread": "The change is spread over several files",
    "new_files": "Adds {value} new {files|file}",
    "deleted_files": "Deletes {value} {files|file}",
    "code_files": "Changes {value} code {files|file}",
    "code_lines": "Changes {value} {lines|line} of product code",
    "code_without_tests": "Changes code without touching any tests",
    "docs_files": "Changes {value} documentation {files|file}",
    "config_files": "Changes {value} settings {files|file}",
    "dependency_files": "Changes which outside packages are used",
    "database_files": "Changes the database structure",
    "sensitive_files": "Touches login, payment or security code",
    "existing_code_share": "{percent} of the code edits are in files that already existed",
    "conditions_added": "Adds {value} {lines that make|line that makes} decisions (if, for, while)",
    "conditions_removed": "Removes {value} {lines that make|line that makes} decisions",
    "error_handling": "Has {value} {lines|line} of error handling",
    "broad_catches": "Catches every kind of error in {value} {places|place}",
    "functions_added": "Adds or edits {value} {functions|function}",
    "concurrency": "Has {value} {lines that run|line that runs} things at the same time",
    "outside_calls": "Has {value} {lines that talk|line that talks} to other systems",
    "unfinished_notes": "Leaves {value} unfinished {notes|note}, such as TODO",
    "hard_coded_values": "Writes {value} fixed {values|value} into the code",
    "comment_share": "{percent} of the new lines are comments",
    "repeated_lines": "Repeats {value} {lines|line}",
    "deepest_nesting": "Has code nested {value} {levels|level} deep",
    "long_lines": "Has {value} very long {lines|line}",
    "past_changes": "Edits a file that was changed {value} {times|time} in the 90 days before",
    "past_changes_average": "The edited files changed {value} {times|time} each in the 90 days before",
    "past_fixes": "Edits a file that needed {value} {fixes|fix} in the 90 days before",
    "past_fix_share": "{percent} of recent changes to these files were fixes",
    "past_authors": "Edits a file that {value} {people|person} worked on recently",
    "days_since_change": "These files were last changed {value} {days|day} before this",
}
SHARES = {"removed_share", "existing_code_share", "comment_share", "past_fix_share"}
MANY_OR_ONE = re.compile(r"\{([^{}|]+)\|([^{}|]+)\}")
# These read as "yes, it does this", so they only make sense when the value is above zero.
YES_OR_NO = {"code_without_tests", "dependency_files", "database_files", "sensitive_files", "spread"}


@dataclass
class Risk:
    percentile: int  # riskier than this share of the AI-written changes we studied
    level: str  # low, medium or high
    needed_fixing: float  # how often changes at this level needed a fix
    reasons: list[str]


def score(change: Change) -> Risk:
    numbers = measure(change)
    total, effects = _add_up_trees([numbers[name] for name in MODEL["features"]])
    percentile = max(1, min(99, bisect_right(MODEL["score_at_percentile"], total) - 1))
    band = next(band for band in reversed(MODEL["levels"]) if percentile >= band["from"])
    return Risk(percentile, band["level"], band["needed_fixing"], _reasons(numbers, effects))


def _total(change: Change) -> float:
    numbers = measure(change)
    return _add_up_trees([numbers[name] for name in MODEL["features"]])[0]


def _add_up_trees(values: list[float]) -> tuple[float, Counter]:
    """Walk each decision tree, noting how much each measurement moved the score."""
    total, effects = 0.0, Counter()
    for node in MODEL["trees"]:
        while len(node) > 1:
            feature, limit, missing_goes_left, average, left, right = node
            value = values[feature]
            goes_left = missing_goes_left if math.isnan(value) else value <= limit
            child = left if goes_left else right
            child_average = child[0] if len(child) == 1 else child[3]
            effects[MODEL["features"][feature]] += child_average - average
            node = child
        total += node[0]
    return total, effects


def _reasons(numbers: dict[str, float], effects: Counter) -> list[str]:
    reasons = []
    for name, effect in effects.most_common():
        if effect < 0.03 or len(reasons) == MAX_REASONS:
            break
        if name in FACTS and (numbers[name] or name not in YES_OR_NO):
            reasons.append(_describe(name, numbers[name]))
    return reasons


def _describe(name: str, value: float) -> str:
    typical = MODEL["typical"][name]
    if name in YES_OR_NO:
        return FACTS[name] + "."
    if name in SHARES:
        return f"{FACTS[name].format(percent=f'{value:.0%}')} (typical: {typical:.0%})."
    fact = MANY_OR_ONE.sub(lambda words: words[2 if round(value) == 1 else 1], FACTS[name])
    return f"{fact.format(value=f'{value:,.0f}')} (typical: {typical:,.0f})."


# --- Where to look first -----------------------------------------------------------


def riskiest_first(files: list[FileChange], change: Change) -> list[FileChange]:
    """Order files by how risky each one would be as a change of its own."""
    alone = {id(f): _total(Change([f])) for f in files}
    return sorted(files, key=lambda f: -alone[id(f)])


@dataclass
class Spot:
    line: int
    message: str
    code: str


WORTH_A_LOOK = [
    (r"(password|passwd|secret|api_?key|access_?token)\w*[\"']?\s*[:=]\s*[\"'](?=[^\"']*\d)(?=[^\"']*[a-z])[^\"'\s{}$<>]{8,}[\"']",
     "A password or key may be written directly in the code."),
    (r"[\"'`](SELECT|INSERT INTO|UPDATE|DELETE FROM)\b.*(\{\w|\$\{|%s[\"'] ?%|[\"'] ?\+)",
     "This builds a database query from text, which can let attackers change it."),
    (r"\b(eval|exec)\(|shell ?= ?True|new Function\(", "This runs text as code. Make sure users can't control it."),
    (r"verify ?= ?False|rejectUnauthorized: ?false|InsecureSkipVerify", "This turns off a security check on connections."),
    (r"dangerouslySetInnerHTML|\.innerHTML ?= ?(?![\"'`]{2})", "This puts raw HTML on the page, which can let in unsafe scripts."),
    (r"^\s*except\s*(Exception)?\s*(as \w+)?:\s*(pass)?$|catch\s*(\(\w*\))?\s*\{\s*\}",
     "This catches every error, so real problems may go unnoticed."),
    (r"\b(TODO|FIXME|HACK|XXX)\b|not implemented|raise NotImplementedError", "This part looks unfinished."),
]  # fmt: skip
WORTH_A_LOOK = [(re.compile(pattern, re.IGNORECASE), message) for pattern, message in WORTH_A_LOOK]


def spots_to_check(file: FileChange, limit: int = 5) -> list[Spot]:
    if not is_product_code(file):
        return []
    found = []
    for number, line in zip(file.added_line_numbers, file.added, strict=True):
        message = next((message for pattern, message in WORTH_A_LOOK if pattern.search(line[:LONGEST_LINE])), None)
        if message:
            found.append(Spot(number, message, line.strip()[:160]))
    return found[:limit]


def lines_around(file: FileChange, spots: list[Spot], reach: int = 2) -> list[tuple[int, str]]:
    """The new lines next to each spot, so a reader can see where it sits."""
    wanted = {number for spot in spots for number in range(spot.line - reach, spot.line + reach + 1)}
    return [(n, line[:LONGEST_LINE]) for n, line in zip(file.added_line_numbers, file.added, strict=True) if n in wanted]
