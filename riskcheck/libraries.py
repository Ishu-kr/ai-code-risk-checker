"""Finds hand-written code that a well-known library already does.

Two kinds of clue are used: what a function is called (see library_list.py), and
the shape of the code itself, such as a loop that sleeps and tries again.
"""

import ast
import re
from dataclasses import dataclass
from itertools import pairwise

from .library_list import JAVASCRIPT_TASKS, PYTHON_TASKS, Task


@dataclass
class Suggestion:
    line: int
    end_line: int
    message: str
    use: str
    example: str
    builtin: bool

    @property
    def lines_replaced(self) -> int:
        return self.end_line - self.line + 1


# People add words around the same idea: _calculate_cosine_similarity_score, getFormatBytes.
EXTRA_WORDS = (
    r"_*(?:(?:get|calculate|calc|compute|make|create|generate|do|simple|custom|safe|manual|my)_?)?(?:{})"
    r"(?:_?(?:helper|util|fn|func|simple|manual|list|text|string|str|items|values?|data|score|name))?"
)


def find_in_python(code: str) -> list[Suggestion]:
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return []
    found, lines = [], code.split("\n")
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            source = "\n".join(lines[node.lineno - 1 : node.end_lineno])
            found += _match_name(node.name, node.lineno, node.end_lineno, source, PYTHON_TASKS)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Module):
            inside = [n for n in _own_nodes(node) if isinstance(n, WORTH_CHECKING)]
            for check in SHAPE_CHECKS:
                found += check(node, inside)
    return _without_overlaps(found)


MOST_FUNCTIONS = 200  # keeps a strange paste from taking minutes
KNOWN_JAVASCRIPT_NAME = re.compile(EXTRA_WORDS.format("|".join(f"(?:{task.name})" for task in JAVASCRIPT_TASKS)), re.IGNORECASE)
JAVASCRIPT_FUNCTION = re.compile(
    r"^[ \t]*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function\s+(\w+)|(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:function\b|(?:<[^>]*>)?\(|\w+\s*=>))",
    re.MULTILINE,
)


def find_in_javascript(code: str) -> list[Suggestion]:
    found, looked_at = [], 0
    for match in JAVASCRIPT_FUNCTION.finditer(code):
        name = match[1] or match[2]
        if looked_at == MOST_FUNCTIONS or not KNOWN_JAVASCRIPT_NAME.fullmatch(name):
            continue
        looked_at += 1
        body = _braces(code, match.start())
        start = code.count("\n", 0, match.start()) + 1
        found += _match_name(name, start, start + body.count("\n"), body, JAVASCRIPT_TASKS)
    return _without_overlaps(found)


def _braces(code: str, start: int) -> str:
    """The text of a function, from its first line to its closing brace."""
    depth, opened = 0, False
    for position in range(code.find("{", start), min(len(code), start + 20_000)):
        if code[position] == "{":
            depth, opened = depth + 1, True
        elif code[position] == "}":
            depth -= 1
        if opened and depth == 0:
            return code[start : position + 1]
    return code[start : code.find("\n", start)]


def _match_name(name: str, start: int, end: int, source: str, tasks: list[Task]) -> list[Suggestion]:
    for task in tasks:
        if end - start + 1 < task.min_lines or not re.fullmatch(EXTRA_WORDS.format(task.name), name, re.IGNORECASE):
            continue
        body = source.partition("\n")[2] or source
        if re.search(task.needs, body) and not _already_uses(task, body):
            message = f"`{name}` looks like hand-written {task.does}."
            return [Suggestion(start, end, message, task.use, task.example, task.builtin)]
    return []


def _already_uses(task: Task, body: str) -> bool:
    """True if the function already calls what we would suggest."""
    imported = re.findall(r"^(?:from (\S+) )?import \{? ?([\w.]+)", task.example, re.MULTILINE)
    names = {name for pair in imported for name in pair if name} | {task.use}
    return any(re.search(rf"\b{re.escape(name)}\b\s*[.(]", body) for name in names)


def _without_overlaps(found: list[Suggestion]) -> list[Suggestion]:
    """If two suggestions cover the same lines, keep the bigger one."""
    kept = []
    for suggestion in sorted(found, key=lambda s: (-s.lines_replaced, s.line)):
        if all(suggestion.end_line < other.line or suggestion.line > other.end_line for other in kept):
            kept.append(suggestion)
    return sorted(kept, key=lambda s: s.line)


# --- Checks that look at the shape of the code ---------------------------------


WORTH_CHECKING = (ast.For, ast.While, ast.If, ast.With, ast.Try, ast.Subscript, ast.Compare)


def _own_nodes(function: ast.AST):
    """Everything inside a function, but not inside functions nested in it."""
    waiting = list(ast.iter_child_nodes(function))
    while waiting:
        node = waiting.pop()
        yield node
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.Lambda):
            waiting += ast.iter_child_nodes(node)


def _calls(node: ast.AST, *names: str) -> bool:
    return any(isinstance(n, ast.Call) and ast.unparse(n.func) in names for n in ast.walk(node))


def retry_loop(function: ast.AST, inside: list[ast.AST]) -> list[Suggestion]:
    found = []
    for loop in inside:
        if not isinstance(loop, ast.For | ast.While):
            continue
        catches = [n for n in ast.walk(loop) if isinstance(n, ast.Try) and n.handlers]
        counts_tries = re.search(r"attempt|retr(y|ies)|tries", ast.unparse(loop), re.IGNORECASE)
        if catches and counts_tries and _calls(loop, "time.sleep", "asyncio.sleep", "sleep"):
            example = """from tenacity import retry, stop_after_attempt, wait_exponential

@retry(stop=stop_after_attempt(3), wait=wait_exponential())
def call_service(): ..."""
            found.append(Suggestion(loop.lineno, loop.end_lineno, "This is a hand-written retry loop.", "tenacity", example, False))
    return found


def counting_loop(function: ast.AST, inside: list[ast.AST]) -> list[Suggestion]:
    """d[x] = d.get(x, 0) + 1 inside a loop."""
    for loop in inside:
        if isinstance(loop, ast.For) and len(loop.body) == 1 and isinstance(loop.body[0], ast.Assign):
            step = loop.body[0]
            target = step.targets[0]
            if isinstance(target, ast.Subscript) and ast.unparse(step.value) == (
                f"{ast.unparse(target.value)}.get({ast.unparse(target.slice)}, 0) + 1"
            ):
                example = f"from collections import Counter\ncounts = Counter({_as_items(loop, target.slice)})"
                message = "This loop counts how often each thing appears."
                return [Suggestion(loop.lineno, loop.end_lineno, message, "collections.Counter", example, True)]
    return []


def _as_items(loop: ast.For, key: ast.expr) -> str:
    items, item = ast.unparse(loop.iter), ast.unparse(loop.target)
    return items if ast.unparse(key) == item else f"{ast.unparse(key)} for {item} in {items}"


def grouping_loop(function: ast.AST, inside: list[ast.AST]) -> list[Suggestion]:
    """if key not in groups: groups[key] = [] — then append."""
    for node in inside:
        if not (isinstance(node, ast.If) and len(node.body) == 1 and not node.orelse and isinstance(node.body[0], ast.Assign)):
            continue
        test, step = node.test, node.body[0]
        starts_empty = ast.unparse(step.value) in ("[]", "list()", "set()", "{}", "0")
        if isinstance(test, ast.Compare) and isinstance(test.ops[0], ast.NotIn) and starts_empty:
            group = ast.unparse(test.comparators[0])
            if ast.unparse(step.targets[0]) == f"{group}[{ast.unparse(test.left)}]":
                kind = {"[]": "list", "list()": "list", "set()": "set", "{}": "dict", "0": "int"}[ast.unparse(step.value)]
                example = f"from collections import defaultdict\n{group} = defaultdict({kind})"
                message = f"`{group}` is filled in by hand for each new key."
                return [Suggestion(node.lineno, node.end_lineno, message, "collections.defaultdict", example, True)]
    return []


def unique_loop(function: ast.AST, inside: list[ast.AST]) -> list[Suggestion]:
    """if x not in seen: seen.add(x); result.append(x)"""
    for loop in inside:
        if isinstance(loop, ast.For) and len(loop.body) == 1 and isinstance(loop.body[0], ast.If):
            item, check = ast.unparse(loop.target), loop.body[0]
            steps = sorted(ast.unparse(step) for step in check.body)
            seen = re.fullmatch(rf"{re.escape(item)} not in (\w+)", ast.unparse(check.test))
            if seen and len(steps) == 2 and f"{seen[1]}.add({item})" in steps and any(s.endswith(f".append({item})") for s in steps):
                example = f"unique = list(dict.fromkeys({ast.unparse(loop.iter)}))"
                message = "This loop removes duplicates while keeping the order."
                return [Suggestion(loop.lineno, loop.end_lineno, message, "dict.fromkeys", example, True)]
    return []


def adding_up_loop(function: ast.AST, inside: list[ast.AST]) -> list[Suggestion]:
    """total = 0, then a loop that only does total += ..."""
    found = []
    for node in [function, *inside]:
        body = getattr(node, "body", None)
        for before, loop in pairwise(body) if isinstance(body, list) else ():
            if isinstance(before, ast.Assign) and isinstance(loop, ast.For) and len(loop.body) == 1 and not loop.orelse:
                step, name = loop.body[0], ast.unparse(before.targets[0])
                adds = isinstance(step, ast.AugAssign) and isinstance(step.op, ast.Add) and ast.unparse(step.target) == name
                if adds and ast.unparse(before.value) in ("0", "0.0") and not _calls(step, "await"):
                    value, item, items = (ast.unparse(n) for n in (step.value, loop.target, loop.iter))
                    example = f"{name} = sum({items if value == item else f'{value} for {item} in {items}'})"
                    message = "This loop only adds things up."
                    found.append(Suggestion(before.lineno, loop.end_lineno, message, "sum", example, True))
    return found


def finding_files(function: ast.AST, inside: list[ast.AST]) -> list[Suggestion]:
    for loop in inside:
        if isinstance(loop, ast.For) and _calls(loop.iter, "os.walk"):
            if re.search(r"\bnot \w+\.endswith|\belse\b", ast.unparse(loop)):
                continue  # it handles every other file, so searching for one ending would be wrong
            endings = re.findall(r"\.endswith\('(\.\w+)'\)", ast.unparse(loop))
            folder = ast.unparse(loop.iter.args[0]) if isinstance(loop.iter, ast.Call) and loop.iter.args else "folder"
            if len(endings) == 1 and len(ast.unparse(loop).split("\n")) <= 8:
                example = f"from pathlib import Path\nfor file in Path({folder}).rglob('*{endings[0]}'): ..."
                message = "This walks through folders by hand to find files."
                return [Suggestion(loop.lineno, loop.end_lineno, message, "pathlib", example, True)]
    return []


def csv_by_hand(function: ast.AST, inside: list[ast.AST]) -> list[Suggestion]:
    for loop in inside:
        if isinstance(loop, ast.For):
            text = ast.unparse(loop)
            reads_lines = re.search(r"\b(line|row)\w*(\.strip\(\)|\.rstrip\([^)]*\))?\.split\(','\)", text)
            if reads_lines and "csv" not in text:
                example = "import csv\nfor row in csv.DictReader(file): ..."
                message = "This splits CSV lines on commas, which breaks when a value contains a comma."
                return [Suggestion(loop.lineno, loop.end_lineno, message, "csv", example, True)]
    return []


def arguments_by_hand(function: ast.AST, inside: list[ast.AST]) -> list[Suggestion]:
    uses = [n for n in inside if isinstance(n, ast.Subscript) and ast.unparse(n.value) == "sys.argv"]
    flags = [n for n in inside if isinstance(n, ast.Compare) and "sys.argv" in ast.unparse(n)
             and re.search(r"'--?\w", ast.unparse(n))]  # fmt: skip
    if len(uses) >= 3 or flags:
        lines = [n.lineno for n in uses + flags]
        example = "import argparse\nparser = argparse.ArgumentParser()\nparser.add_argument('file')\noptions = parser.parse_args()"
        message = "Command-line options are read by hand."
        return [Suggestion(min(lines), max(lines), message, "argparse", example, True)]
    return []


def threads_by_hand(function: ast.AST, inside: list[ast.AST]) -> list[Suggestion]:
    loops = [n for n in inside if isinstance(n, ast.For)]
    starts = [n for n in loops if _calls(n, "threading.Thread", "Thread")]
    joins = [n for n in loops if re.search(r"\.join\(\)", ast.unparse(n))]
    if starts and joins:
        example = """from concurrent.futures import ThreadPoolExecutor
with ThreadPoolExecutor(8) as pool:
    results = list(pool.map(work, items))"""
        first, last = min(n.lineno for n in starts), max(n.end_lineno for n in joins)
        message = "Threads are started and joined by hand."
        return [Suggestion(first, last, message, "concurrent.futures", example, True)]
    return []


def many_type_checks(function: ast.AST, inside: list[ast.AST]) -> list[Suggestion]:
    if isinstance(function, ast.Module):
        return []
    checks = [n for n in inside if isinstance(n, ast.If) and "isinstance(" in ast.unparse(n.test)
              and any(isinstance(s, ast.Raise) for s in n.body)]  # fmt: skip
    if len(checks) >= 4:
        example = "from pydantic import BaseModel\n\nclass Order(BaseModel):\n    id: int\n    email: str"
        message = f"{len(checks)} type checks are written by hand here."
        return [Suggestion(min(n.lineno for n in checks), max(n.end_lineno for n in checks), message, "pydantic", example, False)]
    return []


SHAPE_CHECKS = [
    retry_loop,
    counting_loop,
    grouping_loop,
    unique_loop,
    adding_up_loop,
    finding_files,
    csv_by_hand,
    arguments_by_hand,
    threads_by_hand,
    many_type_checks,
]
