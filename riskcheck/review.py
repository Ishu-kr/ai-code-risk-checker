"""Runs every check on whatever the user gave us: a pull request link, a diff, or some code."""

import ast
import re
import textwrap
from dataclasses import asdict

from . import cleanup, github, libraries, risk
from .changes import Change, FileChange, read_diff
from .features import GENERATED_FILE, TEST_FILE, files_with_history, is_product_code
from .history import measure_history

JAVASCRIPT = re.compile(r"\.(js|jsx|ts|tsx|mjs)$", re.IGNORECASE)
MAX_FULL_FILES = 12  # how many edited files to download in full from GitHub
MAX_ITEMS = 40
LONGEST_FILE = 15_000  # lines; anything longer was made by a program
MAX_OLD_LINES = 24  # how much of the code a library could replace is shown
NO_HISTORY = (
    "GitHub did not share the history of these files just now, so this score uses only the change itself. "
    "Checking again may give a different score."
)


class NotUnderstood(ValueError):
    """We could not tell what the text is."""


def review(text: str) -> dict:
    text = text.replace("\r\n", "\n").strip("\ufeff\n") + "\n"
    if github.PULL_REQUEST.fullmatch(text.strip()):
        return review_pull_request(text.strip())
    if re.search(r"^(diff --git|--- \S+.*\n\+\+\+ \S+)", text, re.MULTILINE):
        return {"kind": "diff", **review_change(read_diff(text))}
    return {"kind": "code", **review_code(text)}


def review_pull_request(link: str) -> dict:
    with github.new_client() as client:
        request = github.download(link, client)
        change = read_diff(request.diff)
        sources = github.download_files(request, files_to_download(change), client)
        past = github.download_history(request, files_with_history(change.files), client)
        change.history = measure_history(past, request.created)
    return {
        "kind": "pull_request",
        "title": request.title or f"{request.owner}/{request.repo} #{request.number}",
        "link": request.link,
        "score_note": NO_HISTORY if past is None else "",
        **review_change(change, sources),
    }


def files_to_download(change: Change) -> list[str]:
    """Edited files we need in full; new files are already complete in the diff."""
    edited = [f.path for f in change.files if f.status in ("modified", "renamed") and _can_read(f)]
    return edited[:MAX_FULL_FILES]


def review_change(change: Change, sources: dict[str, str] | None = None) -> dict:
    result = {"libraries": [], "notes": [], "cleanups": []}
    for file in filter(_can_read, change.files):
        if file.status == "added":
            source = "\n".join(file.added) + "\n"
            _check_code(file.path, source, set(range(1, len(file.added) + 1)), result)
            _offer_cleanup(file.path, source, result)
        elif source := (sources or {}).get(file.path):
            _check_code(file.path, source, set(file.added_line_numbers), result)
        else:  # only part of the file is known, so check each added block on its own
            for first_line, block in _added_blocks(file):
                _check_code(file.path, block, set(range(1, block.count("\n") + 2)), result, first_line - 1)
    code_files = [f for f in change.files if is_product_code(f)]
    return {
        "risk": asdict(risk.score(change)) if code_files else None,
        "files": [_describe(f) for f in risk.riskiest_first(code_files, change)[:MAX_ITEMS]],
        "other_files": len(change.files) - len(code_files),
        **{name: items[:MAX_ITEMS] for name, items in result.items()},
    }


def review_code(code: str) -> dict:
    """Someone pasted plain code, so there is no change to score; everything else still works."""
    path = _guess_language(code)
    result = {"libraries": [], "notes": [], "cleanups": []}
    _check_code(path, code, set(range(1, code.count("\n") + 2)), result)
    _offer_cleanup(path, code, result)
    lines = code.rstrip("\n").split("\n")
    file = FileChange(path, "added", lines, [], list(range(1, len(lines) + 1)))
    return {"risk": None, "files": [_describe(file)], "other_files": 0, **result}


def _describe(file: FileChange) -> dict:
    spots = risk.spots_to_check(file)
    return {
        "path": file.path,
        "added": file.added_count,
        "removed": file.removed_count,
        "spots": [asdict(spot) for spot in spots],
        "lines": risk.lines_around(file, spots),
    }


def _can_read(file: FileChange) -> bool:
    readable = file.extension == ".py" or JAVASCRIPT.search(file.path)
    return bool(readable) and not TEST_FILE.search(file.path) and not GENERATED_FILE.search(file.path)


def _check_code(path: str, source: str, new_lines: set[int], result: dict, lines_before: int = 0) -> None:
    """Look for library and readability suggestions. `lines_before` is where this piece starts in its file."""
    if source.count("\n") > LONGEST_FILE:
        return
    is_python = path.endswith(".py")
    found = libraries.find_in_python(source) if is_python else libraries.find_in_javascript(source)
    for suggestion in found:
        covered = range(suggestion.line, suggestion.end_line + 1)
        if 2 * len(new_lines.intersection(covered)) >= len(covered):  # mostly new code, not old code nearby
            old_code = source.split("\n")[suggestion.line - 1 : suggestion.end_line][:MAX_OLD_LINES]
            place = {
                "path": path,
                "lines_replaced": suggestion.lines_replaced,
                "old_code": textwrap.dedent("\n".join(old_code)),
            }
            suggestion.line += lines_before
            suggestion.end_line += lines_before
            result["libraries"].append({**place, **asdict(suggestion)})
    for note in cleanup.readability_notes(source) if is_python else []:
        if note.line in new_lines:
            result["notes"].append({"path": path, "line": note.line + lines_before, "message": note.message})


def _offer_cleanup(path: str, source: str, result: dict) -> None:
    if path.endswith(".py"):
        simpler, removed = cleanup.remove_obvious_comments(source)
        result["cleanups"].append({"path": path, "before": source, "after": simpler, "comments_removed": len(removed)})


def _added_blocks(file: FileChange) -> list[tuple[int, str]]:
    """Runs of new lines that sit together, with the line each run starts on."""
    blocks, last = [], None
    for number, line in zip(file.added_line_numbers, file.added, strict=True):
        if number - 1 != last:
            blocks.append((number, []))
        blocks[-1][1].append(line)
        last = number
    return [(first, textwrap.dedent("\n".join(lines))) for first, lines in blocks]


def _guess_language(code: str) -> str:
    try:
        ast.parse(code)
    except (SyntaxError, ValueError):
        if re.search(r"\b(function|const|let|=>|import .* from|export)\b|=>", code):
            return "code.js"
        raise NotUnderstood(
            "Paste a link to a public GitHub pull request, a diff, or some Python or JavaScript code. "
            "If this is Python, it has a mistake that stops it from being read."
        ) from None
    if not re.search(r"[=(:]", code):
        raise NotUnderstood("That doesn't look like code. Paste a GitHub pull request link, a diff, or some code.")
    return "code.py"
