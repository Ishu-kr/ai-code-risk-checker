"""Runs inside GitHub Actions: checks a pull request and leaves one comment on it.

The comment is updated each time new code is pushed. This only reads the change;
it never runs code from the pull request.
"""

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

import httpx

from .changes import read_diff
from .features import files_with_history
from .github import PULL_REQUEST, new_client
from .history import COMMITS_PER_FILE, PastCommit, measure_history, start_of_day
from .report import MARK, as_markdown
from .review import files_to_download, review_change

WEBSITE = "https://ai-code-risk-checker.vercel.app"


def main() -> int:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    pull = event["pull_request"]
    api = f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/{os.environ['GITHUB_REPOSITORY']}"
    with new_client() as client:
        diff = client.get(f"{api}/pulls/{pull['number']}", headers={"Accept": "application/vnd.github.diff"})
        diff.raise_for_status()
        change = read_diff(diff.text)
        created = datetime.fromisoformat(pull["created_at"]).timestamp()
        past = [_read_history(client, api, path, created) for path in files_with_history(change.files)]
        change.history = measure_history(past, created)
        sources = {path: text for path in files_to_download(change) if (text := _read_file(client, api, path, pull["head"]["sha"]))}
        report = f"{MARK}\n{as_markdown(review_change(change, sources))}{_link_to_website(event)}"
        _show_on_run_page(report)
        try:
            _comment(client, f"{api}/issues", pull["number"], report)
        except httpx.HTTPStatusError as error:
            if error.response.status_code != 403:
                raise
            print("This run may not comment (normal for pull requests from forks). The report is on the run's summary page.")
    return 0


def _link_to_website(event: dict) -> str:
    """The website can only read public pull requests on github.com, so others get no link."""
    link = event["pull_request"]["html_url"]
    if event["repository"]["private"] or not PULL_REQUEST.fullmatch(link):
        return ""
    return f"\n\n[See the full report]({WEBSITE}/?check={quote(link, safe='')})"


def _read_file(client: httpx.Client, api: str, path: str, commit: str) -> str | None:
    answer = client.get(f"{api}/contents/{path}", params={"ref": commit}, headers={"Accept": "application/vnd.github.raw+json"})
    return answer.text if answer.status_code == 200 else None


def _read_history(client: httpx.Client, api: str, path: str, created: float) -> list[PastCommit]:
    until = datetime.fromtimestamp(start_of_day(created), UTC).isoformat()
    answer = client.get(f"{api}/commits", params={"path": path, "until": until, "per_page": COMMITS_PER_FILE})
    answer.raise_for_status()
    return [
        PastCommit(
            datetime.fromisoformat(item["commit"]["committer"]["date"]).timestamp(),
            item["commit"]["message"].partition("\n")[0],
            item["commit"]["author"]["name"],
        )
        for item in answer.json()
    ]


def _comment(client: httpx.Client, issues: str, number: int, report: str) -> None:
    existing = client.get(f"{issues}/{number}/comments", params={"per_page": 100})
    existing.raise_for_status()
    mine = next((c for c in existing.json() if (c["body"] or "").startswith(MARK)), None)
    if mine:
        client.patch(f"{issues}/comments/{mine['id']}", json={"body": report}).raise_for_status()
    else:
        client.post(f"{issues}/{number}/comments", json={"body": report}).raise_for_status()


def _show_on_run_page(report: str) -> None:
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as page:
            page.write(report + "\n")


if __name__ == "__main__":
    sys.exit(main())
