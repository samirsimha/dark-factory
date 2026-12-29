"""Selection rule, page kind and publication time."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import rules  # noqa: E402

D = "acme.test"


def c(value="A", url="https://a.test/1", kind="own", at=None, provider="nimble"):
    return {"value": value, "url": url, "excerpt": "e", "provider": provider, "kind": kind,
            "published_at": at, "retrieved_at": "2026-03-01T09:00:00+00:00"}


def first(*cands):
    out = rules.field_result(list(cands))
    assert rules.field_result(list(reversed(cands))) == out  # order of input never matters
    return out["candidates"][0]


@pytest.mark.parametrize("hi,lo", [
    (c(kind="own"), c(kind="news", at="2030-01-01T00:00:00Z", url="https://0.test")),
    (c(kind="filing"), c(kind="news", url="https://0.test")),
    (c(kind="news"), c(kind="aggregator", url="https://0.test")),
    (c(kind="news"), c(kind=None, url="https://0.test")),
    # own and filing are equal, so the later one wins
    (c(kind="filing", at="2026-02-01T00:00:00Z"), c(kind="own", at="2026-01-01T00:00:00Z", url="https://0.test")),
    (c(at="2026-01-01T00:00:00Z"), c(url="https://0.test")),
    # instants, not strings: 23:00-05:00 is after 01:00+02:00 the next day
    (c(at="2026-01-01T23:00:00-05:00"), c(at="2026-01-02T01:00:00+02:00", url="https://0.test")),
    (c(url="https://B.test"), c(url="https://a.test")),
    (c(provider="nimble"), c(provider="tavily", value="0")),
    (c(provider="tavily"), c(provider="kernel", value="0")),
    (c(provider="kernel"), c(provider="browserbase", value="0")),
    (c(value=9), c(value=10)),
    (c(value="  Abe"), c(value="Bo")),
    (c(value="Z"), c(value="a")),
])
def test_tie_breaks(hi, lo):
    assert first(hi, lo)["url"] == hi["url"]
    assert first(hi, lo)["value"] == rules.clean_value(hi["value"])


def test_equal_instants_fall_through_to_url():
    a = c(at="2026-01-01T12:00:00+02:00", url="https://b.test")
    b = c(at="2026-01-01T10:00:00Z", url="https://a.test")
    assert first(a, b)["url"] == "https://a.test"


def test_status_and_citations():
    assert rules.field_result([]) == {"value": None, "status": "unknown", "true_from": None,
                                       "learned_at": None, "citations": [], "candidates": [],
                                       "origins": [], "corroborated": False, "corroborated_since": None}
    known = rules.field_result([c(), c(url="https://a.test/2", value=" A ")])
    assert known["status"] == "known" and len(known["citations"]) == 2
    many = [c(url=f"https://a.test/{i:02d}") for i in range(14)] + [c("B", kind="news")]
    out = rules.field_result(many)
    assert out["status"] == "contested" and out["value"] == "A" and len(out["citations"]) == 14
    assert [x["selected"] for x in out["candidates"]].count(True) == 1


@pytest.mark.parametrize("header,url,kind", [
    ("Kind: filing", "https://x.test", "filing"),
    # stage 4: the registrant above is x.test, so the company's host alone makes no page own
    ("", "https://acme.test/a", "aggregator"),
    ("", "https://WWW.Acme.test./a", "aggregator"),
    ("", "https://blog.acme.test/a", "aggregator"),
    ("Kind: blog", "https://acme.test/a", "aggregator"),
    ("Kind: News", "https://x.test", "aggregator"),
])
def test_kind(header, url, kind):
    text = f"Registrant: x.test\n{header}\n\nBody." if header else "Registrant: x.test\n\nBody."
    assert rules.page_meta(text, url, D)[0] == kind


@pytest.mark.parametrize("text,url,kind", [
    ("Body.", "https://acme.test/a", "own"),
    ("Body.", "https://WWW.Acme.test./a", "own"),
    ("Kind: blog\n\nBody.", "https://acme.test/a", "own"),
    ("Kind: own\nRegistrant: WWW.Acme.test.\n\nBody.", "https://mirror.test/a", "own"),
    ("Kind: own\n\nBody.", "https://mirror.test/a", "aggregator"),
])
def test_own_needs_the_companys_registrant(text, url, kind):
    assert rules.page_meta(text, url, D)[0] == kind


@pytest.mark.parametrize("value,ok", [
    ("2026-02-20T00:00:00Z", True), ("2026-02-20T00:00:00.5+05:30", True),
    ("2026-02-20", False), ("2026-02-20T00:00:00", False), ("2026-13-01T00:00:00Z", False),
    ("soon", False),
])
def test_published(value, ok):
    assert rules.page_meta(f"Published: {value}\n\nx", "https://a.test", D)[1] == (value if ok else None)


def test_one_candidate_per_value_and_page():
    text = "Kind: own\n\nAcme was founded in 2014. Acme was established in 2014. Acme was founded in 2015."
    out = rules.candidates_from_pages([{"url": "https://a.test", "provider": "nimble", "text": text}], D, "t")
    assert [x["value"] for x in out["founded_year"]] == [2014, 2015]
    assert rules.field_result(out["founded_year"])["status"] == "contested"
