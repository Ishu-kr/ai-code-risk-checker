"""Makes AI-written Python easier for people to read ("humanise").

It removes comments that only repeat the code, then applies the safe fixes and
the formatter from Ruff, a standard clean-up library. None of this changes what
the code does. Things that need a person's judgement are returned as notes.
"""

import ast
import io
import json
import re
import subprocess
import sys
import tokenize
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

RUFF_SETTINGS = json.loads((Path(__file__).parent / "ruff_settings.json").read_text(encoding="utf-8"))

LONG_FUNCTION = 60
DEEP_NESTING = 5
MANY_INPUTS = 7


@dataclass
class Note:
    line: int
    message: str


# --- Comments that only repeat the code ----------------------------------------

KEEP_COMMENT = re.compile(
    r"noqa|type:|pylint|pragma|fmt:|coding[:=]|TODO|FIXME|HACK|NOTE|XXX|https?://|copyright|license|^#!|[=\-#*]{4,}"
    r"|\b(because|since|so that|otherwise|avoid|prevent|workaround|important|must|should|only|unless|until|before|after"
    r"|due|instead|default|optional|required|ensure|make sure|e\.g|i\.e|why|when|not|never|always)\b",
    re.IGNORECASE,
)
STEP_NUMBER = re.compile(r"^(step\s*)?\d+[.:)]\s*", re.IGNORECASE)
FILLER = {
    *("a", "an", "the", "this", "that", "these", "those", "it", "its", "is", "are", "be", "of", "to", "and", "or"),
    *("for", "in", "on", "with", "we", "our", "us", "all", "each", "every", "any", "if", "from", "into", "by", "as"),
    *("at", "new", "current", "given", "using", "use", "based", "up", "out"),
}
# Words that say what the next line's symbols already show.
SAID_BY_CODE = {
    r"initiali[sz]e|init|create|set|setup|define|assign|store|declare|build|make|prepare|get|fetch|retrieve|load|read"
    r"|calculate|compute|determine|extract|save": r"=",
    r"call|run|execute|invoke|perform|start|trigger|send|process": r"\(",
    r"loop|iterate|go|through|over": r"\b(for|while)\b",
    r"check|verify|validate|whether|test": r"\b(if|assert)\b",
    r"return|returns": r"\breturn\b",
    r"result|results|response|output|value|values": r"\b(return|\w*(result|response|output|value|res)\w*)\b",
    r"import|imports|libraries|modules|necessary|packages|dependencies": r"\bimport\b",
    r"print|display|show|log": r"\b(print|log\w*)\b",
    r"add|append|increment|increase|count|counter": r"append|\.add|\+=|insert",
    r"convert|cast|parse|transform": r"\b(int|str|float|bool|list|dict|loads|dumps|to_\w+)\(",
    r"raise|throw|error|exception": r"\braise\b",
    r"empty|list|array": r"\[",
    r"dict|dictionary|map|mapping": r"\{",
    r"variable|variables|function|method|class|object|instance|constant|constants": r"=|\bdef\b|\bclass\b",
    r"main|entry|point": r"main",
}


def remove_obvious_comments(code: str) -> tuple[str, list[Note]]:
    """Drop comments such as "# Return the result" above `return result`."""
    lines = code.splitlines(keepends=True)
    comments = _comments_on_their_own_line(code)
    removed = []
    for number, text in comments.items():
        in_a_block = number - 1 in comments or number + 1 in comments
        next_line = lines[number] if number < len(lines) else ""
        if not in_a_block and next_line.strip() and _repeats_the_code(text, next_line):
            removed.append(Note(number, text))
    unwanted = {note.line for note in removed}
    return "".join(line for number, line in enumerate(lines, 1) if number not in unwanted), removed


def _comments_on_their_own_line(code: str) -> dict[int, str]:
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(code).readline))
    except (tokenize.TokenError, SyntaxError):
        return {}
    return {t.start[0]: t.string for t in tokens if t.type == tokenize.COMMENT and t.line.strip() == t.string}


def _repeats_the_code(comment: str, code_line: str) -> bool:
    if KEEP_COMMENT.search(comment) or not comment.isascii():  # we can only judge English comments
        return False
    text = STEP_NUMBER.sub("", comment.lstrip("# ").strip())
    words = [word for word in re.findall(r"[a-z]+", text.lower()) if word not in FILLER]
    if not 2 <= len(words) <= 7:  # a single word is usually a section label, which helps the reader
        return False
    names = {_root(word) for word in re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", code_line).lower())}
    return all(_root(word) in names or _said_by_code(word, code_line) for word in words)


def _said_by_code(word: str, code_line: str) -> bool:
    return any(re.fullmatch(words, word) and re.search(code, code_line) for words, code in SAID_BY_CODE.items())


def _root(word: str) -> str:
    """Treat "items", "item" and "adding", "add" as the same word."""
    return re.sub(r"(ies|es|s|ing|ed|e)$", "", word) if len(word) > 3 else word


# --- Safe simplifications, done by Ruff -----------------------------------------


def simplify(code: str) -> str:
    """Remove obvious comments, apply Ruff's safe fixes and format the result."""
    simpler, _ = remove_obvious_comments(code)
    rules = RUFF_SETTINGS["lint"]["select"]
    length, version = str(RUFF_SETTINGS["line-length"]), RUFF_SETTINGS["target-version"]
    options = ["--quiet", "--isolated", "--target-version", version, "--line-length", length]
    fixed = _ruff("check", "--fix", "--select", ",".join(rules), *options, text=simpler)
    return _ruff("format", *options, text=fixed)


def _ruff(*arguments: str, text: str) -> str:
    command = [sys.executable, "-m", "ruff", *arguments, "--stdin-filename", "code.py", "-"]
    done = subprocess.run(command, input=text, capture_output=True, text=True, encoding="utf-8", timeout=30, check=False)
    return done.stdout or text  # code that Ruff cannot read is returned unchanged


# --- Notes for a person to decide on ----------------------------------------------

VAGUE_FUNCTION = re.compile(r"(do|process|handle|run|helper|my)_?(it|stuff|things?|something|data|function|func|helper)|func\d*")
NUMBERED_NAME = re.compile(r"(data|result|temp|tmp|val|value|var|item|obj|list|dict|res|output|response)_?\d+")


def readability_notes(code: str) -> list[Note]:
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return []
    notes = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            notes += _function_notes(node)
        elif isinstance(node, ast.ExceptHandler) and _hides_errors(node):
            notes.append(Note(node.lineno, "This catches every error and hides it, so real problems will go unnoticed."))
    numbered = {n.id: n.lineno for n in ast.walk(tree) if isinstance(n, ast.Name) and NUMBERED_NAME.fullmatch(n.id)}
    if len(numbered) > 1:
        names = ", ".join(f"`{name}`" for name in sorted(numbered)[:3])
        notes.append(Note(min(numbered.values()), f"Names like {names} don't say what they hold."))
    return sorted(notes + _repeated_blocks(code), key=lambda note: note.line)


def _function_notes(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[Note]:
    name, line, notes = function.name, function.lineno, []
    length = function.end_lineno - line + 1
    inputs = len(function.args.posonlyargs + function.args.args + function.args.kwonlyargs)
    if length > LONG_FUNCTION:
        notes.append(Note(line, f"`{name}` is {length} lines long. Splitting it up would make it easier to follow."))
    if _nesting(function) >= DEEP_NESTING:
        notes.append(Note(line, f"`{name}` has code nested {_nesting(function)} levels deep. Returning early would flatten it."))
    if inputs >= MANY_INPUTS and name != "__init__":
        notes.append(Note(line, f"`{name}` takes {inputs} inputs. Grouping related ones would make it easier to call."))
    if VAGUE_FUNCTION.fullmatch(name):
        notes.append(Note(line, f"The name `{name}` doesn't say what it does."))
    explained = _docstring_length(function)
    if explained > 8 and explained > (length - explained) * 1.5:
        notes.append(Note(line, f"The description of `{name}` is longer than the code it explains."))
    return notes


def _nesting(node: ast.AST, depth: int = 0) -> int:
    deepest = depth
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        is_block = isinstance(child, ast.If | ast.For | ast.AsyncFor | ast.While | ast.With | ast.AsyncWith | ast.Try)
        is_elif = isinstance(node, ast.If) and isinstance(child, ast.If) and node.orelse == [child]
        deepest = max(deepest, _nesting(child, depth + (is_block and not is_elif)))
    return deepest


def _docstring_length(function: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    first = function.body[0]
    is_docstring = isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str)
    return first.end_lineno - first.lineno + 1 if is_docstring else 0


def _hides_errors(handler: ast.ExceptHandler) -> bool:
    catches_all = handler.type is None or ast.unparse(handler.type) in ("Exception", "BaseException")
    return catches_all and all(isinstance(step, ast.Pass | ast.Continue) for step in handler.body)


def _repeated_blocks(code: str, size: int = 6) -> list[Note]:
    """The same run of lines appearing twice, which usually wants a shared function."""
    lines = [(n, text.strip()) for n, text in enumerate(code.splitlines(), 1) if len(text.strip()) > 3 and text.strip()[0] != "#"]
    places = defaultdict(list)
    for start in range(len(lines) - size + 1):
        window = lines[start : start + size]
        if sum(len(text) > 15 for _, text in window) >= size - 2:
            places[tuple(text for _, text in window)].append(window[0][0])
    for first, second, *_ in (found for found in places.values() if len(found) > 1):
        if second - first >= size:
            return [Note(second, f"These lines repeat the ones from line {first}. A shared function would avoid the copy.")]
    return []
