import json
import math
from collections import Counter
from pathlib import Path

import pytest

from riskcheck.changes import Change, FileChange
from riskcheck.features import measure
from riskcheck.history import DAY, PastCommit, measure_history
from riskcheck.risk import FACTS, MODEL, _describe, _reasons, score, spots_to_check


def new_file(path, lines, status="added"):
    return FileChange(path, status, lines, [], list(range(1, len(lines) + 1)))


SMALL = Change([new_file("shop/tax.py", ["RATE = 0.18"], "modified")])
LARGE = Change(
    [
        new_file(f"shop/part_{n}.py", [f"{'    ' * (i % 7)}if order_{i} and stock_{i} > {i}00: save('item {i}')" for i in range(120)])
        for n in range(8)
    ]
)


def test_a_large_complicated_change_scores_higher_than_a_tiny_one():
    small, large = score(SMALL), score(LARGE)
    assert small.level == "low"
    assert large.percentile > small.percentile + 30
    assert large.needed_fixing > small.needed_fixing
    assert large.reasons


@pytest.mark.parametrize(
    ("name", "value", "sentence"),
    [
        ("outside_calls", 1, "Has 1 line that talks to other systems"),
        ("outside_calls", 3, "Has 3 lines that talk to other systems"),
        ("past_authors", 1, "Edits a file that 1 person worked on recently"),
        ("days_since_change", 0.2, "These files were last changed 0 days before this"),
        ("past_fixes", 1, "Edits a file that needed 1 fix in the 90 days before"),
    ],
)
def test_reasons_read_correctly_for_one_and_for_many(name, value, sentence):
    assert _describe(name, value).startswith(f"{sentence} (typical: ")


def test_having_tests_is_never_given_as_a_reason_for_risk():
    numbers = measure(LARGE) | {"test_share": 0.5}
    (reason,) = _reasons(numbers, Counter(test_share=9.0, files_changed=1.0))
    assert reason.startswith("Changes 8 files")


def test_no_reason_shows_leftover_template_marks():
    assert not [text for name in FACTS for value in (0, 1, 2) if set("{|}") & set(text := _describe(name, value))]


def test_the_accuracy_curve_agrees_with_the_headline_result():
    results = json.loads((Path(__file__).parents[1] / "riskcheck" / "results.json").read_text(encoding="utf-8"))
    for name, curve in results["found_by_share_checked"].items():
        assert len(curve) == 20  # one value for every 5% checked
        assert curve == sorted(curve)
        assert curve[-1] == 1
        assert curve[3] == results["on_unseen_projects"][name]["found_by_checking_riskiest_20_percent"]


def test_every_measurement_the_model_uses_is_provided():
    assert set(MODEL["features"]) <= set(measure(SMALL))


def test_tests_docs_and_generated_files_are_not_counted_as_code():
    change = Change([new_file(path, ["x = 1"] * 50) for path in ("tests/test_a.py", "docs/guide.md", "app.min.js", "src/app.py")])
    numbers = measure(change)
    assert (numbers["code_files"], numbers["docs_files"], numbers["code_lines"]) == (1, 1, 50)


def test_history_counts_only_the_90_days_before_the_change():
    created = 200 * DAY + 3600
    commits = [
        PastCommit(199 * DAY, "fix: crash on empty cart", "a"),
        PastCommit(150 * DAY, "Fix typo in docs", "b"),
        PastCommit(100 * DAY, "too old", "c"),
        PastCommit(200 * DAY + 60, "same day, so not yet known", "d"),
    ]
    numbers = measure_history([commits, []], created)
    assert (numbers["past_changes"], numbers["past_fixes"], numbers["past_authors"]) == (2, 1, 2)
    assert numbers["days_since_change"] == 1


def test_unknown_history_is_marked_as_missing():
    assert all(math.isnan(value) for value in measure_history(None, 0).values())


def test_dangerous_lines_are_pointed_out():
    lines = [
        'api_key = "live_sk_9f8e7d6c5b4a"',
        "rows = run(f\"SELECT * FROM users WHERE id = '{user}'\")",
        "requests.get(url, verify=False)",
        "total = price * count",
    ]
    assert [spot.line for spot in spots_to_check(new_file("shop/pay.py", lines))] == [1, 2, 3]


def test_ordinary_lines_are_not_pointed_out():
    lines = ['api_key = os.environ["API_KEY"]', 'password_field = "password"', "except ValueError:", 'query = "SELECT 1"']
    assert spots_to_check(new_file("shop/pay.py", lines)) == []
