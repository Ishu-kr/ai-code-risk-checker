"""The pages must stay true to the test results, work without dead links, and be easy for search engines to read."""

import json
import re
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from riskcheck.web import app
from tests.make_sample import SAMPLE, SITE, make_sample

ADDRESS = "https://ai-code-risk-checker.vercel.app"
PAGES = {"/": "index.html", "/privacy/": "privacy/index.html", "/no-such-page": "404.html"}
RESULTS = json.loads((SITE.parent / "results.json").read_text(encoding="utf-8"))

site = TestClient(app)


def read(path: str) -> str:
    return (SITE / PAGES[path]).read_text(encoding="utf-8")


def test_the_sample_report_is_what_the_app_says_today():
    """If this fails, run: python -m tests.make_sample"""
    assert json.loads(SAMPLE.read_text(encoding="utf-8")) == json.loads(json.dumps(make_sample()))


def test_the_numbers_on_the_page_are_the_test_results():
    page = read("/")
    facts = dict(re.findall(r'data-fact="(\w+)">([\d,]+)<', page))
    inside = RESULTS["found_by_checking_riskiest_20_percent_inside_each_project"]
    assert facts == {
        "changes": f"{RESULTS['changes']:,}",
        "projects": str(RESULTS["projects"]),
        "high": f"{RESULTS['risk_levels'][2]['needed_fixing']:.0%}"[:-1],
        "inside_model": f"{inside['model']:.0%}"[:-1],
        "inside_biggest": f"{inside['biggest_changes_first']:.0%}"[:-1],
    }
    lanes = {name: int(found) for name, found in re.findall(r'data-lane="(\w+)">.*?<b>(\d+)</b>', page, re.DOTALL)}
    at_20_percent = {name: round(curve[3] * 100) for name, curve in RESULTS["found_by_share_checked"].items()}
    assert lanes == {**at_20_percent, "random": 20}


def test_the_drawing_shows_what_really_helps_the_model():
    top_five = list(RESULTS["most_useful_measurements"].items())[:5]
    assert [name for name, _ in top_five] == [
        "hard_coded_values",
        "conditions_added",
        "deepest_nesting",
        "code_lines",
        "days_since_change",
    ]
    page = read("/")
    title = re.search(r'<title id="weights">(.*?)</title>', page)[1]
    assert re.findall(r"\d+%", title) == [f"{share:.0%}" for _, share in top_five]
    widths = [int(width) for width in re.findall(r'<rect x="112" y="\d+" width="(\d+)"', page)]
    assert widths == [pytest.approx(share / top_five[0][1] * widths[0], abs=1) for _, share in top_five]


@pytest.mark.parametrize("path", PAGES)
def test_every_link_on_the_pages_leads_somewhere(path):
    page, home = read(path), read("/")
    for link in re.findall(r'(?:href|src)="([^"]+)"', page):
        if link.startswith(("https://", "mailto:")):
            continue
        address, _, place = link.partition("#")
        assert site.get(address or path).status_code == 200, link
        if place:
            assert f'id="{place}"' in (home if address in ("", "/") else page), link


@pytest.mark.parametrize("path", PAGES)
def test_the_site_does_not_link_to_its_source_code(path):
    assert "github.com/Ishu-kr" not in read(path)


def test_an_unknown_address_gets_the_not_found_page():
    answer = site.get("/no-such-page")
    assert answer.status_code == 404
    assert "There is no page here" in answer.text


@pytest.mark.parametrize("path", ["/", "/privacy/"])
def test_search_engines_get_a_title_a_summary_and_one_address(path):
    page = site.get(path).text
    title = re.search(r"<title>(.*?)</title>", page)[1]
    summary = re.search(r'name="description"\s+content="([^"]+)"', page)[1]
    assert len(title) <= 65
    assert 70 <= len(summary) <= 160
    assert f'<link rel="canonical" href="{ADDRESS}{path}" />' in page
    assert page.count("<h1") == 1
    assert "noindex" not in page


def test_search_engines_can_find_every_page():
    robots = site.get("/robots.txt").text
    assert "Disallow" not in robots
    assert f"Sitemap: {ADDRESS}/sitemap.xml" in robots
    names = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    listed = [place.text for place in ElementTree.fromstring(site.get("/sitemap.xml").text).findall("s:url/s:loc", names)]
    assert listed == [f"{ADDRESS}/", f"{ADDRESS}/privacy/"]


def test_the_page_describes_itself_to_search_engines_and_chat_apps():
    page = read("/")
    details = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.DOTALL)[1])
    assert (details["@type"], details["url"], details["offers"]["price"]) == ("WebApplication", f"{ADDRESS}/", "0")
    picture = re.search(r'property="og:image" content="([^"]+)"', page)[1]
    assert picture == f"{ADDRESS}/share.jpg"
    assert site.get("/share.jpg").headers["content-type"] == "image/jpeg"


def test_google_can_still_confirm_who_owns_the_site():
    """Google looks for this file again and again. Without it, the owner loses access to Search Console."""
    (proof,) = SITE.glob("google*.html")
    assert site.get(f"/{proof.name}").text.strip() == f"google-site-verification: {proof.name}"
