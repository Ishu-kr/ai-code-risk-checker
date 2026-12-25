import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from riskcheck import github, github_check
from riskcheck.report import MARK, as_markdown
from riskcheck.web import SAFETY_HEADERS, app

DIFF = """diff --git a/shop/cart.py b/shop/cart.py
--- a/shop/cart.py
+++ b/shop/cart.py
@@ -1,2 +1,7 @@
 import os
+def total(items):
+    result = 0
+    for item in items:
+        result += item.price
+    return result
"""
SOURCE = "import os\ndef total(items):\n    result = 0\n    for item in items:\n        result += item.price\n    return result\n"
FEED = """<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Fix rounding</title><updated>2025-05-01T10:00:00Z</updated><author><name>asha</name></author></entry></feed>"""

site = TestClient(app)


def pretend_github(monkeypatch, answers):
    """Answer requests from a list of (part of the address, response) instead of the internet."""
    seen = []

    def answer(request):
        seen.append(request)
        for part, response in answers:
            if part in str(request.url):
                return response(request) if callable(response) else response
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(answer), follow_redirects=True)
    monkeypatch.setattr(github, "new_client", lambda: client)
    monkeypatch.setattr(github_check, "new_client", lambda: client)
    return seen


def test_home_page_and_test_results_are_served():
    page = site.get("/")
    assert page.status_code == 200
    assert "Content-Security-Policy" in page.headers
    assert site.get("/api/about").json()["results"]["changes"] > 1000


def test_vercel_sends_the_same_safety_headers():
    """Vercel serves the page files itself, so it needs its own copy of the headers."""
    settings = json.loads((Path(__file__).parents[1] / "vercel.json").read_text(encoding="utf-8"))
    assert {h["key"]: h["value"] for h in settings["headers"][0]["headers"]} == SAFETY_HEADERS


def test_checking_a_diff():
    result = site.post("/api/check", json={"text": DIFF}).json()
    assert result["kind"] == "diff"
    assert result["risk"]["level"] in ("low", "medium", "high")
    assert result["files"][0]["path"] == "shop/cart.py"
    (found,) = result["libraries"]  # spotted from the added lines alone
    assert (found["use"], found["line"], found["end_line"], found["lines_replaced"]) == ("sum", 3, 5, 3)


def test_checking_plain_code():
    result = site.post("/api/check", json={"text": SOURCE}).json()
    assert (result["kind"], result["risk"]) == ("code", None)
    assert [s["use"] for s in result["libraries"]] == ["sum"]


@pytest.mark.parametrize("text", ["hello, how are you?", "def broken(:", "https://example.com/pull/1", "https://github.com/a/b"])
def test_text_that_is_not_code_gets_a_helpful_message(text):
    answer = site.post("/api/check", json={"text": text})
    assert answer.status_code == 422
    assert "Paste" in answer.json()["detail"]


def test_checking_a_pull_request_link(monkeypatch):
    details = {"title": "Add totals", "created_at": "2025-05-03T09:00:00Z"}
    seen = pretend_github(
        monkeypatch,
        [
            ("/pull/7.diff", httpx.Response(200, text=DIFF)),
            ("api.github.com/repos/shop/app/pulls/7", httpx.Response(200, json=details)),
            ("raw.githubusercontent.com/shop/app/refs/pull/7/head/shop/cart.py", httpx.Response(200, text=SOURCE)),
            ("/commits/HEAD/shop/cart.py.atom?until=2025-05-02", httpx.Response(200, text=FEED)),
        ],
    )
    result = site.post("/api/check", json={"text": "https://github.com/shop/app/pull/7/files"}).json()
    assert (result["kind"], result["title"], result["score_note"]) == ("pull_request", "Add totals", "")
    assert [s["use"] for s in result["libraries"]] == ["sum"]  # found in an edited file, so its full text was read
    assert {request.url.host for request in seen} == {"github.com", "api.github.com", "raw.githubusercontent.com"}


def test_an_unknown_date_is_admitted_instead_of_guessed(monkeypatch):
    """Guessing today's date would measure the files' history at the wrong time and quietly change the score."""
    seen = pretend_github(
        monkeypatch,
        [
            ("/pull/7.diff", httpx.Response(200, text=DIFF)),
            ("api.github.com", httpx.Response(403)),
            ("/pull/7", httpx.Response(200, text="<title>Please sign in</title>")),
            (".atom", httpx.Response(200, text=FEED)),
        ],
    )
    result = site.post("/api/check", json={"text": "https://github.com/shop/app/pull/7"}).json()
    assert "did not share the history" in result["score_note"]
    assert "did not share the history" in as_markdown(result)
    assert result["risk"] == site.post("/api/check", json={"text": DIFF}).json()["risk"]  # the same score as with no history
    assert not [request for request in seen if ".atom" in str(request.url)]


def test_missing_pull_request_gives_a_clear_message(monkeypatch):
    pretend_github(monkeypatch, [])
    answer = site.post("/api/check", json={"text": "https://github.com/shop/app/pull/404"})
    assert answer.status_code == 422
    assert "could not find" in answer.json()["detail"]


def test_github_limits_fall_back_to_the_web_page(monkeypatch):
    page = '<title>Fix &amp; tidy by asha · Pull Request #7 · shop/app</title><relative-time datetime="2025-05-03T09:00:00Z">'
    pretend_github(monkeypatch, [("api.github.com", httpx.Response(403)), ("/pull/7", httpx.Response(200, text=page))])
    title, created = github._title_and_date(github.new_client(), github.PullRequest("shop", "app", "7"))
    assert (title, created) == ("Fix & tidy", 1746262800)


@pytest.mark.parametrize(("method", "tries"), [("GET", 2), ("POST", 1)])
def test_only_reading_is_tried_again_after_a_dropped_connection(monkeypatch, method, tries):
    """Sending a comment twice would be worse than not sending it."""
    seen = []

    def drop(transport, request):
        seen.append(request.method)
        raise httpx.RemoteProtocolError("Server disconnected")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", drop)
    monkeypatch.setattr(github.time, "sleep", lambda seconds: None)
    with github.new_client() as client, pytest.raises(httpx.RemoteProtocolError):
        client.request(method, "https://api.github.com/repos/shop/app")
    assert seen == [method] * tries


@pytest.mark.parametrize("already_commented", [False, True])
def test_the_github_check_leaves_exactly_one_comment(monkeypatch, tmp_path, already_commented):
    pull = {"number": 7, "created_at": "2025-05-03T09:00:00Z", "head": {"sha": "abc"}, "html_url": "https://github.com/shop/app/pull/7"}
    event = {"pull_request": pull, "repository": {"private": False}}
    (tmp_path / "event.json").write_text(json.dumps(event), encoding="utf-8")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
    monkeypatch.setenv("GITHUB_REPOSITORY", "shop/app")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    earlier = [{"id": 5, "body": f"{MARK}\nold"}] if already_commented else [{"id": 4, "body": "Nice work!"}]
    seen = pretend_github(
        monkeypatch,
        [
            ("/pulls/7", httpx.Response(200, text=DIFF)),
            ("/contents/shop/cart.py", httpx.Response(200, text=SOURCE)),
            ("/commits?", httpx.Response(200, json=[])),
            ("/comments", lambda request: httpx.Response(200, json=earlier if request.method == "GET" else {})),
        ],
    )
    assert github_check.main() == 0
    written = [(r.method, r.url.path) for r in seen if r.method != "GET"]
    assert written == [
        ("PATCH", "/repos/shop/app/issues/comments/5") if already_commented else ("POST", "/repos/shop/app/issues/7/comments")
    ]
    report = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "Use a library instead" in report
    assert "/?check=https%3A%2F%2Fgithub.com%2Fshop%2Fapp%2Fpull%2F7)" in report


@pytest.mark.parametrize(
    ("link", "private"),
    [("https://github.com/shop/app/pull/7", True), ("https://git.company.example/shop/app/pull/7", False)],
)
def test_pull_requests_the_website_cannot_read_get_no_link(link, private):
    assert github_check._link_to_website({"pull_request": {"html_url": link}, "repository": {"private": private}}) == ""
