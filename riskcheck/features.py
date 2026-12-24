"""Turns a code change into the numbers the risk model looks at.

Training and the live app both use this file, so the model always sees the same
numbers it learned from.
"""

import math
import re
from collections import Counter

from .changes import Change, FileChange
from .history import FILES_TO_LOOK_AT, UNKNOWN

CODE_FILE = re.compile(
    r"\.(py|js|jsx|ts|tsx|mjs|vue|svelte|go|java|kt|cs|rs|rb|php|c|cc|cpp|h|hpp|swift|scala|dart|ex|sql|sh)$",
    re.IGNORECASE,
)
TEST_FILE = re.compile(
    r"(^|/)(tests?|__tests__|specs?|e2e|testing|fixtures|testdata)/|(^|/)test_|[._-](test|spec)s?\.|Tests?\.\w+$",
    re.IGNORECASE,
)
GENERATED_FILE = re.compile(
    r"\.lock$|[-.]lock\.(json|yaml)$|go\.sum$|\.min\.\w+$|\.snap$|\.pb\.\w+$|generated|(^|/)(dist|vendor|node_modules)/",
    re.IGNORECASE,
)
DOCS_FILE = re.compile(r"\.(md|mdx|rst|txt|adoc)$|(^|/)docs?/", re.IGNORECASE)
CONFIG_FILE = re.compile(r"\.(json|ya?ml|toml|ini|cfg|conf|env|properties|gradle|xml|csproj)$|(^|/)(Dockerfile|Makefile)$", re.IGNORECASE)
DEPENDENCY_FILE = re.compile(
    r"(^|/)(package\.json|requirements[^/]*\.txt|pyproject\.toml|go\.mod|Cargo\.toml|Gemfile|pom\.xml|build\.gradle\S*)$"
    r"|\.csproj$",
    re.IGNORECASE,
)
DATABASE_FILE = re.compile(r"\.sql$|(^|/)migrations?/|schema\.\w+$", re.IGNORECASE)
SENSITIVE_FILE = re.compile(
    r"auth|log[-_]?in|sign[-_]?in|password|credential|token|secret|crypt|payment|billing|invoice|permission|security"
    r"|session|jwt",
    re.IGNORECASE,
)

COMMENT = re.compile(r"^\s*(#|//|/\*|\*|--|<!--)")
CONDITION = re.compile(r"\b(if|elif|else|switch|case|when|unless|while|for)\b|&&|\|\||\?\?")
ERROR_HANDLING = re.compile(r"\b(try|catch|except|rescue|finally|raise|throw|panic|recover)\b|err != nil")
BROAD_CATCH = re.compile(r"except\s*(Exception)?\s*(as \w+)?:|catch\s*(\((\w+|Exception \w+|_)?\))?\s*\{?\s*\}?\s*$")
NEW_FUNCTION = re.compile(r"^\s*(async\s+)?(def|func|fn|fun|function)\b|=>\s*\{?$|^\s*(public|private|protected|internal|static)\b.*\(")
CONCURRENCY = re.compile(r"\b(async|await|thread|lock|mutex|goroutine|chan|promise|concurrent|synchronized)\b", re.IGNORECASE)
OUTSIDE_WORLD = re.compile(r"https?://|\b(fetch|axios|requests?|http\w*|urllib|socket|subprocess|exec|spawn)\b", re.IGNORECASE)
UNFINISHED = re.compile(r"\b(TODO|FIXME|HACK|XXX|for now|placeholder|not implemented|mock(ed)?)\b", re.IGNORECASE)
HARD_CODED_VALUE = re.compile(r"[\"'][^\"']{6,}[\"']|\b\d{3,}\b")


LONGEST_LINE = 300  # anything longer is data, not something a person wrote


def is_product_code(file: FileChange) -> bool:
    return bool(CODE_FILE.search(file.path)) and not TEST_FILE.search(file.path) and not GENERATED_FILE.search(file.path)


def files_with_history(files: list[FileChange]) -> list[str]:
    """The existing code files whose past is worth looking up, biggest changes first."""
    existing = [f for f in files if is_product_code(f) and f.status != "added"]
    return [f.path for f in sorted(existing, key=lambda f: -f.size)[:FILES_TO_LOOK_AT]]


def measure(change: Change) -> dict[str, float]:
    """Everything the model needs to know about one change."""
    files = [f for f in change.files if not GENERATED_FILE.search(f.path)] or change.files
    return {**_size(files), **_kinds_of_files(files), **_code(files), **(change.history or UNKNOWN)}


def _size(files: list[FileChange]) -> dict[str, float]:
    sizes = [f.size for f in files]
    total = sum(sizes) or 1
    return {
        "lines_added": sum(f.added_count for f in files),
        "lines_removed": sum(f.removed_count for f in files),
        "removed_share": sum(f.removed_count for f in files) / total,
        "files_changed": len(files),
        "folders_changed": len({f.folder for f in files}),
        "biggest_file_change": max(sizes, default=0),
        "spread": -sum(s / total * math.log2(s / total) for s in sizes if s),  # 0 when it is all in one file
        "new_files": sum(f.status == "added" for f in files),
        "deleted_files": sum(f.status == "removed" for f in files),
    }


def _kinds_of_files(files: list[FileChange]) -> dict[str, float]:
    code = [f for f in files if is_product_code(f)]
    tests = [f for f in files if TEST_FILE.search(f.path)]
    code_lines, test_lines = sum(f.size for f in code), sum(f.size for f in tests)
    return {
        "code_files": len(code),
        "code_lines": code_lines,
        "test_share": test_lines / (code_lines + test_lines) if code_lines + test_lines else 0,
        "code_without_tests": float(bool(code) and not tests),
        "docs_files": sum(bool(DOCS_FILE.search(f.path)) for f in files),
        "config_files": sum(bool(CONFIG_FILE.search(f.path)) for f in files),
        "dependency_files": sum(bool(DEPENDENCY_FILE.search(f.path)) for f in files),
        "database_files": sum(bool(DATABASE_FILE.search(f.path)) for f in files),
        "sensitive_files": sum(bool(SENSITIVE_FILE.search(f.path)) for f in code),
    }


def _code(files: list[FileChange]) -> dict[str, float]:
    code = [f for f in files if is_product_code(f)]
    added = [line[:LONGEST_LINE] for f in code for line in f.added if line.strip()]
    removed = [line[:LONGEST_LINE] for f in code for line in f.removed if line.strip()]
    working = [line for line in added if not COMMENT.match(line)]
    count = len(added) or 1
    in_existing_files = sum(f.size for f in code if f.status != "added")
    long_enough = Counter(line.strip() for line in working if len(line.strip()) > 15)

    def matching(pattern: re.Pattern, lines: list[str] = working) -> int:
        return sum(bool(pattern.search(line)) for line in lines)

    return {
        "existing_code_share": in_existing_files / (sum(f.size for f in code) or 1),
        "conditions_added": matching(CONDITION),
        "conditions_removed": matching(CONDITION, removed),
        "error_handling": matching(ERROR_HANDLING),
        "broad_catches": matching(BROAD_CATCH),
        "functions_added": matching(NEW_FUNCTION),
        "concurrency": matching(CONCURRENCY),
        "outside_calls": matching(OUTSIDE_WORLD),
        "unfinished_notes": matching(UNFINISHED, added),
        "hard_coded_values": matching(HARD_CODED_VALUE),
        "comment_share": (len(added) - len(working)) / count,
        "repeated_lines": sum(times - 1 for times in long_enough.values()),
        "deepest_nesting": max((_indent(line) for line in working), default=0),
        "long_lines": sum(len(line) > 120 for line in working),
    }


def _indent(line: str) -> float:
    space = line[: len(line) - len(line.lstrip())]
    return space.count("\t") + space.count(" ") / 4
