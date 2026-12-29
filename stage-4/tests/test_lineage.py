"""Stage 4: lineage headers, origins, investors and corroboration, worked by hand."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import rules  # noqa: E402
import support  # noqa: E402
import timeline  # noqa: E402

D = "acme-robotics.test"
T1, T2, T3 = ("2026-03-01T09:00:00+00:00", "2026-04-01T09:00:00+00:00", "2026-05-01T09:00:00+00:00")


def page(*headers, body="Text."):
    return "\n".join(headers) + "\n\n" + body if headers else body


def origin(url, pages):
    held = {rules.page_key(u): t for u, t in pages.items()}
    return rules.origin(url, pages[url], D, lambda u: held.get(rules.page_key(u)))


def test_the_first_valid_line_of_each_header_counts():
    got = rules.lineage(page("Registrant: nodot", "Registrant: WWW.Reg.test.", "Registrant: other.test",
                             "Canonical: ftp://x.test/a", "Canonical: https://x.test/a",
                             "First-Published-By: First.TEST"))
    assert got == {"Registrant": "reg.test", "Canonical": "https://x.test/a", "First-Published-By": "first.test"}


def chain(n, last=("Registrant: filer.test",)):
    """c0 copies c1 copies ... copies c<n>."""
    pages = {f"https://c{i}.test/a": page(f"Canonical: https://c{i + 1}.test/a") for i in range(n)}
    pages[f"https://c{n}.test/a"] = page(*last)
    return pages


@pytest.mark.parametrize("links,want", [(1, "filer.test"), (2, "filer.test"), (3, "filer.test"),
                                        (4, "c4.test"), (5, "c4.test")])
def test_at_most_three_canonical_urls_are_followed(links, want):
    assert origin("https://c0.test/a", chain(links)) == want


def test_cycles_missing_originals_self_and_precedence():
    a, b = "https://a.test/x", "https://b.test/x"
    loop = {a: page(f"Canonical: {b}"), b: page(f"Canonical: {a}")}
    # a: b, a, b are the three; the fourth would be a again, and its host stands in
    assert origin(a, loop) == "a.test" and origin(b, loop) == "b.test"
    assert origin(a, {a: page("Canonical: https://www.gone.test/y")}) == "gone.test"
    same = {a: page("Canonical: https://WWW.a.test/x#top", "Registrant: owner.test")}
    assert origin(a, same) == "owner.test"
    both = {a: page("First-Published-By: wire.test", f"Canonical: {b}"), b: page("Registrant: b-owner.test")}
    assert origin(a, both) == "wire.test"
    via = {a: page(f"Canonical: {b}"), b: page("First-Published-By: wire.test", "Registrant: b-owner.test")}
    assert origin(a, via) == "wire.test"
    assert origin(a, {a: page("Kind: news")}) == "a.test"


def test_a_lookalike_has_the_companys_origin():
    look, copy = "https://acme-robotics.co.test/x", "https://m.test/x"
    pages = {look: page("Kind: own", "Registrant: squatter.test"), copy: page(f"Canonical: {look}")}
    assert origin(look, pages) == D == origin(copy, pages)
    assert rules.page_meta(pages[look], look, D)[0] == "aggregator"
    assert origin(look, {look: page("Kind: own")}) == "acme-robotics.co.test"   # its own registrant


@pytest.mark.parametrize("sentence,names", [
    ("Acme Robotics raised $40M in a round led by General Atlantic.", ["General Atlantic"]),
    ("Acme Robotics is led by Dana Ruiz.", []),
    ("Bluebird Capital led by Northwind Ventures, Acme Robotics said as investor.",
     ["Bluebird Capital", "Northwind Ventures"]),
    ("Acme Robotics raised $5M backed by Sequoia.", ["Sequoia"]),
    ("Northwind Ventures participated in the Acme Robotics round.", ["Northwind Ventures"]),
    ("Acme Robotics counts Ventures among its investors.", []),
    ("Northwind Ventures is not an investor in Acme Robotics.", []),
    ("Northwind Ventures is a former investor in Acme Robotics.", []),
    ("Northwind Ventures met Acme Robotics.", []),
    ("Northwind Ventures is an investor.", []),
])
def test_investor_names(sentence, names):
    assert support.investor_names(sentence, D) == names


RELEASE = "Northwind Ventures is an investor in Acme Robotics."


def found(*pages):
    """Fields of a build that read `pages`: (url, text)."""
    got = rules.candidates_from_pages([{"url": u, "text": t, "provider": "nimble"} for u, t in pages], D, T1)
    return {n: rules.result(n, got[n]) for n in rules.ALL_FIELDS}


def copy_of(url, of="https://wire.test/pr"):
    return url, page("Kind: news", f"Canonical: {of}", body=RELEASE)


def test_three_copies_of_a_release_are_one_source():
    out = found(copy_of("https://a.test/1"), copy_of("https://b.test/1"), copy_of("https://c.test/1"))
    f = out["investors"]
    assert (f["value"], f["status"], f["origins"], f["corroborated"]) == (None, "unknown", [], False)
    assert len(f["candidates"]) == 3 and not any(c["selected"] for c in f["candidates"])
    assert {c["origin"] for c in f["candidates"]} == {"wire.test"}
    named = found(("https://news.test/1", page("Kind: news", body="Dana Ruiz is the CEO of Acme Robotics.")))
    assert named["ceo"]["origins"] == ["news.test"] and not named["ceo"]["corroborated"]


def test_a_member_needs_the_company_a_filing_or_two_origins():
    own = ("https://acme-robotics.test/a", page("Kind: own", body="Acme Robotics is backed by Zed Capital."))
    two = [("https://n1.test/a", page("Kind: news", body=RELEASE)),
           ("https://n2.test/a", page("Kind: news", "Effective: 2024-05-02", body=RELEASE))]
    f = found(own, *two)["investors"]
    assert f["value"] == ["Northwind Ventures", "Zed Capital"] and f["status"] == "known"
    assert f["origins"] == ["acme-robotics.test", "n1.test", "n2.test"] and not f["corroborated"]
    assert f["true_from"] is None          # Zed's page has no date
    assert [c["url"] for c in f["citations"]] == ["https://n1.test/a", "https://n2.test/a", own[0]]


class Dossier:
    def __init__(self):
        self.builds, self.fields = [], {n: rules.unknown_field() for n in rules.ALL_FIELDS}

    def build(self, time, *pages):
        self.fields, changes = timeline.complete(self.builds, self.fields, found(*pages), time)
        self.builds.append({"time": time, "outcome": "ready", "units": 1, "fields": self.fields, "versions": []})
        return {n: e["type"] for n, e, _ in changes}


def ceo(host, name="Dana Ruiz", since=None):
    head = ["Kind: news"] + ([f"Effective: {since}"] if since else [])
    return f"https://{host}/a", page(*head, body=f"{name} is the CEO of Acme Robotics.")


def test_corroborated_since_counts_standing_origins():
    d = Dossier()
    d.build(T1, ceo("n1.test"))
    assert d.fields["ceo"]["corroborated_since"] is None
    d.build(T2, ceo("n2.test"))
    f = d.fields["ceo"]
    assert (f["corroborated"], f["corroborated_since"]) == (False, T2)
    d.build(T1, ceo("n1.test"))             # the clock stands behind: order is what counts
    assert d.fields["ceo"]["corroborated_since"] == T2


def test_a_value_that_returns_starts_again():
    d = Dossier()
    d.build(T1, ceo("n1.test"), ceo("n2.test"))
    assert d.fields["ceo"]["corroborated_since"] == T1
    d.build(T2, ceo("n3.test", "Lee Park"))
    assert d.fields["ceo"]["corroborated_since"] is None
    d.build(T3, ceo("n1.test"))
    assert d.fields["ceo"]["corroborated_since"] is None


def backer(host, name):
    return f"https://{host}/a", page("Kind: filing", "Effective: 2024-01-01",
                                     body=f"{name} is an investor in Acme Robotics.")


def test_each_investor_counts_from_when_it_joined():
    a, b = "Aa Capital", "Bb Capital"
    d = Dossier()
    d.build(T1, backer("n1.test", a), backer("n2.test", a), backer("n3.test", b))
    assert d.fields["investors"]["corroborated_since"] is None
    d.build(T2, backer("n1.test", a), backer("n4.test", b))
    f = d.fields["investors"]
    assert (f["corroborated"], f["corroborated_since"]) == (False, T2)
    d.build(T3, backer("n1.test", a))
    assert d.fields["investors"]["corroborated_since"] == T1


def news(host, name, since):
    head = ["Kind: filing"] + ([f"Effective: {since}"] if since else [])
    return f"https://{host}/a", page(*head, body=f"{name} is an investor in Acme Robotics.")


@pytest.mark.parametrize("first,second,want", [
    ([("a.test", "Aa Capital", "2024-01-01")],
     [("a.test", "Aa Capital", "2024-01-01"), ("b.test", "Bb Capital", "2023-01-01")], "correction"),
    ([("a.test", "Aa Capital", "2024-01-01")],
     [("a.test", "Aa Capital", "2024-01-01"), ("b.test", "Bb Capital", "2025-01-01")], "change"),
    ([("a.test", "Aa Capital", "2024-01-01")],
     [("a.test", "Aa Capital", "2024-01-01"), ("b.test", "Bb Capital", None)], "change"),
    ([("a.test", "Aa Capital", None)],
     [("a.test", "Aa Capital", None), ("b.test", "Bb Capital", "2023-01-01")], "change"),
    ([("a.test", "Aa Capital", "2024-01-01"), ("b.test", "Bb Capital", "2024-01-01")],
     [("a.test", "Aa Capital", "2024-01-01")], "change"),
    ([], [("b.test", "Bb Capital", "2023-01-01")], "change"),
])
def test_investor_entries(first, second, want):
    d = Dossier()
    d.build(T1, *[news(*x) for x in first])
    assert d.build(T2, *[news(*x) for x in second]) == {"investors": want}


def test_values_need_two_sources_holding():
    one = found(news("n1.test", "Aa Capital", "2020-01-01"))
    pages = [(u, t.replace("Kind: filing", "Kind: news")) for u, t in (
        news("n1.test", "Aa Capital", "2020-01-01"), news("n2.test", "Aa Capital", "2022-01-01"))]
    two = found(*pages)
    build = {"time": T1, "outcome": "ready", "units": 1, "fields": two,
             "versions": [{"url": "https://n1.test/a", "true_from": "2020-01-01"},
                          {"url": "https://n2.test/a", "true_from": "2022-01-01"}]}
    assert one["investors"]["value"] == ["Aa Capital"]
    assert timeline.values_at([build], "2021-01-01")["investors"]["value"] is None
    assert timeline.values_at([build], "2022-01-01")["investors"] == {
        "value": ["Aa Capital"], "true_from": "2020-01-01", "citations": two["investors"]["citations"]}
