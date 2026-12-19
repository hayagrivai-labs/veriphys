"""The HTML report shows text that an attacker may control."""

import re
from html.parser import HTMLParser

import pytest
from support import contract_of, edit, judge, program

from veriphys.reporting.html import render_html

PAYLOADS = [
    "<script>alert(1)</script>",
    '"><img src=x onerror=alert(1)>',
    "</title><script>alert(2)</script>",
    "{{ 7 * 7 }}{% for x in y %}",
    "javascript:alert(3)",
    "&lt;b&gt;",
]


class Audit(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.attributes = set(), []

    def handle_starttag(self, tag, attributes):
        self.tags.add(tag)
        self.attributes += [(tag, key, value) for key, value in attributes]


@pytest.fixture(scope="module")
def page():
    joined = " ".join(PAYLOADS)

    def poison(document):
        document["metadata"]["title"] = joined
        document["claims"][0]["statement"] = joined
        document["claims"][0]["applicability"]["scope"] = joined
        document["limitations"] = [joined]
        for item in document["verification"]["tolerances"].values():
            item["rationale"] = joined

    contract = edit(contract_of("exponential-decay"), poison)
    source = program(f"def solve(**inputs):\n    raise ValueError({joined!r})\n", joined)
    return render_html(judge(contract, source).report)


def test_hostile_text_stays_text(page):
    audit = Audit()
    audit.feed(page)
    assert audit.tags.isdisjoint(
        {"script", "img", "iframe", "object", "embed", "form", "a", "link"}
    )
    assert not [item for item in audit.attributes if item[1].startswith("on")]
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "{{ 7 * 7 }}" in page  # template syntax in data is not evaluated


def test_page_loads_nothing(page):
    audit = Audit()
    audit.feed(page)
    assert not [item for item in audit.attributes if item[1] in {"src", "href", "action"}]
    assert "default-src 'none'" in page
    assert not re.search(r"url\(|@import", page)


def test_page_states_what_the_spec_requires(page):
    for text in ("Claims", "Checks", "What the reference routes share", "Assurance profile",
                 "Mutation analysis", "Meta-assurance", "Limitations", "Identity and environment",
                 "NOT_RUN", "NOT SANDBOXED", "Finite sampling does not prove"):  # fmt: skip
        assert text in page
    assert "certified" not in page.lower()
