"""Downloads a public pull request from GitHub."""

import html
import os
import re
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from xml.etree import ElementTree

import certifi
import httpx

from .history import PastCommit

PULL_REQUEST = re.compile(r"https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)/pull/(\d+)\S*")
MAX_DIFF_BYTES = 3_000_000
MAX_FILE_BYTES = 300_000


class CannotDownload(Exception):
    """GitHub did not give us the pull request."""


@dataclass
class PullRequest:
    owner: str
    repo: str
    number: str
    title: str = ""
    created: float | None = None  # seconds since 1970, or None if GitHub won't say
    diff: str = ""

    @property
    def link(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}/pull/{self.number}"


class PatientClient(httpx.Client):
    """Asks once more when a connection drops, as long as the request only reads."""

    def send(self, request: httpx.Request, **options) -> httpx.Response:
        try:
            return super().send(request, **options)
        except httpx.TransportError:
            if request.method != "GET":
                raise
            time.sleep(1)
            return super().send(request, **options)


def new_client() -> httpx.Client:
    certificates = ssl.create_default_context()  # the computer's own trusted certificates
    certificates.load_verify_locations(certifi.where())
    headers = {"User-Agent": "ai-code-risk-checker"}
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    return PatientClient(timeout=15, follow_redirects=True, verify=certificates, headers=headers)


def download(link: str, client: httpx.Client) -> PullRequest:
    match = PULL_REQUEST.fullmatch(link.strip())
    if not match:
        raise CannotDownload("That is not a link to a GitHub pull request.")
    request = PullRequest(*match.groups())
    request.diff = _read(client, f"{request.link}.diff", MAX_DIFF_BYTES)
    request.title, request.created = _title_and_date(client, request)
    return request


def download_files(request: PullRequest, paths: list[str], client: httpx.Client) -> dict[str, str]:
    """The full text of some files as they look in the pull request."""
    base = f"https://raw.githubusercontent.com/{request.owner}/{request.repo}/refs/pull/{request.number}/head"

    def read(path: str) -> str | None:
        try:
            return _read(client, f"{base}/{httpx.URL(path=path).raw_path.decode()}", MAX_FILE_BYTES)
        except CannotDownload:
            return None

    with ThreadPoolExecutor(6) as pool:
        texts = pool.map(read, paths)
    return {path: text for path, text in zip(paths, texts, strict=True) if text is not None}


def _read(client: httpx.Client, url: str, limit: int) -> str:
    try:
        with client.stream("GET", url) as response:
            if response.status_code == 404:
                raise CannotDownload("GitHub could not find that pull request. Private projects can't be checked here.")
            if response.status_code != 200:
                raise CannotDownload(f"GitHub is not answering right now (code {response.status_code}). Please try again.")
            content = bytearray()
            for piece in response.iter_bytes():
                content += piece
                if len(content) > limit:
                    raise CannotDownload("That change is too large to check here (over 3 MB).")
    except httpx.HTTPError as error:
        raise CannotDownload("GitHub could not be reached. Please try again.") from error
    return content.decode("utf-8", "replace")


def _title_and_date(client: httpx.Client, request: PullRequest) -> tuple[str, float | None]:
    address = f"https://api.github.com/repos/{request.owner}/{request.repo}/pulls/{request.number}"
    try:
        answer = client.get(address)
        if answer.status_code == 200:
            details = answer.json()
            return details["title"], _seconds(details["created_at"])
        # GitHub limits how often its API can be used, so fall back to the web page.
        page = client.get(request.link).text
    except httpx.HTTPError:
        return "", None
    title = re.search(r"<title>(.*?) by \S+ · Pull Request #", page)
    date = re.search(r'<relative-time[^>]* datetime="([^"]+)"', page)
    return (html.unescape(title[1]) if title else ""), (_seconds(date[1]) if date else None)


def _seconds(date: str) -> float:
    return datetime.fromisoformat(date).timestamp()


def download_history(request: PullRequest, paths: list[str], client: httpx.Client) -> list[list[PastCommit]] | None:
    """Each file's commits from before the pull request was opened, or None if GitHub won't say."""
    if request.created is None:
        return None
    day_before = (datetime.fromtimestamp(request.created, UTC) - timedelta(days=1)).date()

    def read(path: str) -> list[PastCommit]:
        address = httpx.URL(
            f"https://github.com/{request.owner}/{request.repo}/commits/HEAD/{path}.atom", params={"until": str(day_before)}
        )
        answer = client.get(address)
        answer.raise_for_status()
        return _read_feed(answer.text)

    try:
        with ThreadPoolExecutor(5) as pool:
            return list(pool.map(read, paths))
    except (httpx.HTTPError, ElementTree.ParseError):
        return None


def _read_feed(text: str) -> list[PastCommit]:
    atom = {"a": "http://www.w3.org/2005/Atom"}
    return [
        PastCommit(
            _seconds(entry.findtext("a:updated", "", atom)),
            entry.findtext("a:title", "", atom).strip(),
            entry.findtext("a:author/a:name", "", atom),
        )
        for entry in ElementTree.fromstring(text).findall("a:entry", atom)
    ]
