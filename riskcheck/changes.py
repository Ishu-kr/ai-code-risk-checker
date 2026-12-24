"""Reads a code change (a diff) into simple objects the rest of the app can use."""

import posixpath
import re
from collections import Counter
from dataclasses import dataclass, field

from unidiff import PatchSet
from unidiff.errors import UnidiffParseError

HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$")


class UnreadableDiff(ValueError):
    """The text we were given is not a diff we can read."""


@dataclass
class FileChange:
    path: str
    status: str = "modified"  # added, modified, removed or renamed
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    added_line_numbers: list[int] = field(default_factory=list)
    # GitHub leaves out the text of very large files but still reports their size.
    added_count: int | None = None
    removed_count: int | None = None

    def __post_init__(self):
        if self.added_count is None:
            self.added_count = len(self.added)
        if self.removed_count is None:
            self.removed_count = len(self.removed)

    @property
    def size(self) -> int:
        return self.added_count + self.removed_count

    @property
    def folder(self) -> str:
        return posixpath.dirname(self.path)

    @property
    def extension(self) -> str:
        return posixpath.splitext(self.path)[1].lower()


@dataclass
class Change:
    files: list[FileChange]
    history: dict[str, float] | None = None  # from history.measure_history, if known


def read_diff(text: str) -> Change:
    """Turn the output of `git diff` (or a GitHub .diff page) into a Change."""
    try:
        patch = PatchSet(_recount_lines(text))
    except UnidiffParseError as error:
        raise UnreadableDiff(f"This does not look like a valid diff: {error}") from error
    if not patch:
        raise UnreadableDiff("No changed files were found in this diff.")
    return Change([_from_patched_file(f) for f in patch])


def _recount_lines(text: str) -> str:
    """Correct the line counts in a diff's @@ headers.

    Copying and pasting often drops blank lines at the end, and strict parsers
    then reject the whole diff.
    """
    lines = text.rstrip("\n").split("\n")
    header, old, new = None, 0, 0

    def finish():
        if header is not None:
            match = HUNK_HEADER.match(lines[header])
            lines[header] = f"@@ -{match[1]},{old} +{match[2]},{new} @@{match[3]}"

    for number, line in enumerate(lines):
        next_line = lines[number + 1] if number + 1 < len(lines) else ""
        starts_file = line.startswith("diff --git ") or (line.startswith("--- ") and next_line.startswith("+++ "))
        if starts_file or HUNK_HEADER.match(line):
            finish()
            header, old, new = None if starts_file else number, 0, 0
        elif header is not None and not line.startswith("\\"):
            if not line:
                lines[number] = " "  # a blank line that lost its leading space
            old += not line.startswith("+")
            new += not line.startswith("-")
    finish()
    return "\n".join(lines) + "\n"


def _from_patched_file(patched) -> FileChange:
    if patched.is_added_file:
        status = "added"
    elif patched.is_removed_file:
        status = "removed"
    elif patched.is_rename:
        status = "renamed"
    else:
        status = "modified"
    lines = [line for hunk in patched for line in hunk]
    added = [line for line in lines if line.is_added]
    return FileChange(
        path=patched.path,
        status=status,
        added=[line.value.rstrip("\r\n") for line in added],
        removed=[line.value.rstrip("\r\n") for line in lines if line.is_removed],
        added_line_numbers=[line.target_line_no for line in added],
    )


def split_patch(patch: str) -> tuple[list[str], list[str]]:
    """Split one file's patch, as GitHub's API returns it, into added and removed lines."""
    added, removed = [], []
    for line in patch.splitlines():
        if line.startswith("+"):
            added.append(line[1:])
        elif line.startswith("-"):
            removed.append(line[1:])
    return added, removed


def combine_commits(steps: list[FileChange]) -> FileChange:
    """Merge several commits to one file into the overall change.

    A line that one commit adds and a later commit removes never reaches the
    reviewer, so it is dropped from both sides.
    """
    if len(steps) == 1:
        return steps[0]
    added, removed = [], []
    for step in steps:
        undone = Counter(added) & Counter(step.removed)
        added = _drop(added, undone) + step.added
        removed += _drop(step.removed, undone)
    first, last = steps[0].status, steps[-1].status
    status = "added" if first == "added" and last != "removed" else last
    change = FileChange(steps[-1].path, status, added, removed)
    if any(step.size and not step.added and not step.removed for step in steps):  # some text is missing
        change.added_count = sum(step.added_count for step in steps)
        change.removed_count = sum(step.removed_count for step in steps)
    return change


def _drop(lines: list[str], unwanted: Counter) -> list[str]:
    left = Counter(unwanted)
    kept = []
    for line in lines:
        if left[line] > 0:
            left[line] -= 1
        else:
            kept.append(line)
    return kept
