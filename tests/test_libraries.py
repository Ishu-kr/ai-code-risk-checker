import pytest

from riskcheck.libraries import find_in_javascript, find_in_python

RETRY = """
def fetch(url):
    for attempt in range(3):
        try:
            return get(url)
        except TimeoutError:
            time.sleep(2 ** attempt)
"""
GROUP = """
def by_city(people):
    groups = {}
    for person in people:
        if person.city not in groups:
            groups[person.city] = []
        groups[person.city].append(person)
    return groups
"""
COUNT = """
def count_words(words):
    counts = {}
    for word in words:
        counts[word] = counts.get(word, 0) + 1
    return counts
"""
TOTAL = """
def bill(items):
    total = 0
    for item in items:
        total += item.price
    return total
"""
PASSWORD = """
def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()
"""
FIND_FILES = """
def pages(folder):
    for root, _, files in os.walk(folder):
        for name in files:
            if name.endswith('.html'):
                show(name)
"""


@pytest.mark.parametrize(
    ("code", "library"),
    [
        (RETRY, "tenacity"),
        (GROUP, "collections.defaultdict"),
        (COUNT, "collections.Counter"),
        (TOTAL, "sum"),
        (PASSWORD, "argon2-cffi"),
        (FIND_FILES, "pathlib"),
    ],
)
def test_finds_hand_written_python(code, library):
    assert [s.use for s in find_in_python(code)] == [library]


def test_file_search_that_skips_one_type_is_left_alone():
    """Suggesting rglob('*.json') here would pick exactly the wrong files."""
    code = FIND_FILES.replace("if name.endswith", "if not name.endswith")
    assert find_in_python(code) == []


@pytest.mark.parametrize(
    "code",
    [
        "def slug(title):\n    text = title.replace('_', ' ')\n    text = text.strip()\n    return slugify(text)\n",
        "def chunk(items):\n    return items\n",
        "def retry_payment(order):\n    order.attempts += 1\n    order.save()\n    return order\n",
        "def broken(:\n",
    ],
)
def test_ordinary_code_gets_no_suggestion(code):
    assert find_in_python(code) == []


def test_finds_hand_written_javascript():
    code = """
export const formatBytes = (bytes) => {
  if (bytes === 0) return '0 B';
  const i = Math.floor(Math.log(bytes) / Math.log(1024));
  return `${bytes / 1024 ** i} ${['B', 'KB', 'MB'][i]}`;
};

function Card({ title }) {
  return title;
}
"""
    (found,) = find_in_javascript(code)
    assert (found.use, found.line, found.end_line) == ("pretty-bytes", 2, 6)
