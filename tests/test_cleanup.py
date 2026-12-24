import ast

import pytest

from riskcheck.cleanup import readability_notes, remove_obvious_comments, simplify


@pytest.mark.parametrize(
    ("comment", "line"),
    [
        ("# Return the result", "return result"),
        ("# Initialize the client", "client = Client()"),
        ("# Loop through the users", "for user in users:\n    pass"),
        ("# Step 2: Load the settings", "settings = load_settings()"),
    ],
)
def test_comments_that_repeat_the_code_are_removed(comment, line):
    code = f"def f(users, result):\n    {comment}\n    {line.replace(chr(10), chr(10) + '    ')}\n"
    assert comment not in remove_obvious_comments(code)[0]


@pytest.mark.parametrize(
    "comment",
    [
        "# Return early because the cache is cold",  # says why
        "# TODO return the result",
        "# noqa: E501",
        "# Tools",  # a section label
        "# 結果を返す result",  # a language we cannot judge
        "# Retry window agreed with the bank",
    ],
)
def test_useful_comments_are_kept(comment):
    code = f"def f(result):\n    {comment}\n    return result\n"
    assert remove_obvious_comments(code) == (code, [])


def test_text_that_only_looks_like_a_comment_is_kept():
    code = 'text = """\n# Return the result\nreturn result\n"""\n'
    assert remove_obvious_comments(code) == (code, [])


def test_simplify_removes_clutter_but_keeps_the_behaviour():
    code = """import os
import json
from typing import Optional

def label(name: Optional[str]) -> str:
    # Check the name
    if name:
        return f"{str(name)}"
    else:
        return "unknown"
"""
    simpler = simplify(code)
    assert "import os" not in simpler
    assert "else" not in simpler
    before, after = {}, {}
    exec(code, before)  # our own sample above, not outside code
    exec(simpler, after)
    assert [before["label"](x) for x in ("a", None)] == [after["label"](x) for x in ("a", None)]


def test_code_with_mistakes_is_returned_unchanged():
    assert simplify("def broken(:\n") == "def broken(:\n"
    assert readability_notes("def broken(:\n") == []


def test_notes_point_at_real_problems():
    body = "\n".join(f"    step_{n} = {n}" for n in range(70))
    code = f"def process_data():\n{body}\n    try:\n        save()\n    except Exception:\n        pass\n"
    ast.parse(code)
    messages = " ".join(note.message for note in readability_notes(code))
    assert "75 lines long" in messages
    assert "doesn't say what it does" in messages
    assert "hides it" in messages


def test_tidy_code_gets_no_notes():
    assert readability_notes("def add(first, second):\n    return first + second\n") == []
