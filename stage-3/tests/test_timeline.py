"""Stage 3 pure rules: dates, history and feed typing, as_of, page versions."""
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import rules  # noqa: E402
import support  # noqa: E402
import timeline  # noqa: E402

D = "acme-robotics.test"
T1, T2, T3 = ("2026-03-01T09:00:00+00:00", "2026-04-01T09:00:00+00:00",
              "2026-05-01T09:00:00+00:00")


@pytest.mark.parametrize("line,published,want", [
    ("Effective: 2025-09-01", "2026-01-01T00:00:00Z", "2025-09-01"),
    ("Effective: 2025-02-29", "2026-01-01T00:00:00Z", "2026-01-01"),   # not a real date
    ("Effective: 2024-02-29", None, "2024-02-29"),
    ("Effective: 2025-9-1", None, None),
    ("Effective: 20250901", None, None),
    ("Effective: 2025-09-01T00:00:00Z", None, None),
    ("Effective: \u0662\u0660\u0662\u0665-09-01", None, None),
    ("Effective: 0000-01-01", None, None),
    ("Effective: soon\nEffective: 2025-01-02", None, "2025-01-02"),   # the first valid line
    ("Kind: own", "2025-03-01T23:30:00-05:00", "2025-03-02"),
    ("Kind: own", "2025-03-01T00:30:00+01:00", "2025-02-28"),
    ("Kind: own", "0001-01-01T00:00:00+05:00", None),
    ("Kind: own", "9999-12-31T23:00:00-05:00", None),
    ("Kind: own", None, None),
])
def test_true_from(line, published, want):
    assert rules.true_from(f"{line}\n\nText. Effective: 2001-01-01", published) == want


def test_title_values_follow_the_ceo_rules():
    assert support.title_values("Ana Silva is the Chief Financial Officer of Acme Robotics.", D) == [("cfo", "Ana Silva")]
    assert support.title_values("Acme Robotics CTO: Ben Okafor.", D) == [("cto", "Ben Okafor")]
    assert support.title_values("Acme Robotics COO Mia Chen and CTO Mia Chen spoke.", D) == [("coo", "Mia Chen"), ("cto", "Mia Chen")]
    for bad in ("Ana Silva is the former CFO of Acme Robotics.",
                "Ana Silva is the chief financial officer.",
                "Acme Robotics CFO Ana Silva met Ben Okafor.",
                "Acme Robotics is led by its CFO."):
        assert support.title_values(bad, D) == [], bad


def cand(value, url="https://a.test/1", since=None, title=None, **kw):
    c = {"value": value, "url": url, "excerpt": "x", "provider": "nimble", "kind": "news",
         "published_at": None, "retrieved_at": T1, "true_from": since}
    if title:
        c = {"title": title, **c}
    c.update(kw)
    return c


def found(**fields):
    out = {n: rules.unknown_field() for n in rules.ALL_FIELDS}
    for name, cands in fields.items():
        rule = rules.executives_result if name == "executives" else rules.field_result
        out[name] = rule(cands)
    return out


class Dossier:
    def __init__(self):
        self.builds, self.fields = [], found()
        self.history = {n: [] for n in rules.ALL_FIELDS}
        self.feed = []

    def build(self, time, **fields):
        new, changes = timeline.complete(self.builds, self.fields, found(**fields), time)
        self.builds.append({"time": time, "outcome": "ready", "units": 1, "fields": new,
                            "versions": []})
        self.fields = new
        for name, entry, feed in changes:
            self.history[name].append(entry)
            if feed:
                self.feed.append(feed)
        return [(n, e["type"]) for n, e, _ in changes]


def test_initial_then_nothing_for_the_same_value():
    d = Dossier()
    assert d.build(T1, ceo=[cand("A One", since="2021-01-01")]) == [("ceo", "initial")]
    assert d.feed == [] and d.fields["ceo"]["learned_at"] == T1
    assert d.fields["hq_city"]["learned_at"] is None and d.fields["hq_city"]["true_from"] is None
    assert d.build(T2, ceo=[cand("A One", since="2022-01-01", url="https://a.test/2")]) == []
    assert d.fields["ceo"]["learned_at"] == T1 and d.fields["ceo"]["true_from"] == "2022-01-01"
    assert d.fields["ceo"]["candidates"][0]["learned_at"] == T2


@pytest.mark.parametrize("old,new,want", [
    ("2021-01-01", "2022-01-01", "change"),
    ("2021-01-01", "2021-01-01", "correction"),
    ("2021-01-01", "2020-01-01", "correction"),
    (None, "2020-01-01", "change"),
    ("2021-01-01", None, "change"),
    (None, None, "change"),
])
def test_change_and_correction(old, new, want):
    d = Dossier()
    d.build(T1, ceo=[cand("A One", since=old)])
    assert d.build(T2, ceo=[cand("B Two", since=new)]) == [("ceo", want)]
    assert d.feed == [{"field": "ceo", "type": want, "from": "A One", "to": "B Two",
                       "true_from": new, "learned_at": T2}]


def test_correction_compares_with_the_date_just_before():
    d = Dossier()
    d.build(T1, ceo=[cand("A One", since="2025-01-01")])
    d.build(T2, ceo=[cand("A One", since="2020-01-01")])   # no entry, the date moved
    assert d.build(T3, ceo=[cand("B Two", since="2022-01-01")]) == [("ceo", "change")]


def test_appearing_and_disappearing_are_changes():
    d = Dossier()
    assert d.build(T1) == []
    assert d.build(T2, ceo=[cand("A One", since="2021-01-01")]) == [("ceo", "change")]
    assert d.build(T3) == [("ceo", "change")]
    assert d.history["ceo"][-1] == {"type": "change", "value": None, "true_from": None,
                                    "learned_at": T3, "citations": []}
    assert d.fields["ceo"]["learned_at"] is None


def test_a_value_that_returns_is_learned_again_but_its_candidate_is_not():
    d = Dossier()
    a, b = cand("A One"), cand("B Two", url="https://a.test/2")
    d.build(T1, ceo=[a])
    d.build(T2, ceo=[b])
    d.build(T3, ceo=[a])
    assert d.fields["ceo"]["learned_at"] == T3
    assert d.fields["ceo"]["candidates"][0]["learned_at"] == T1


def exe(title, name, since="2021-01-01", url="https://a.test/1"):
    return cand(name, url=url, since=since, title=title)


@pytest.mark.parametrize("before,after,want", [
    ([exe("cfo", "A One")], [exe("cfo", "B Two", "2020-01-01")], "correction"),
    ([exe("cfo", "A One")], [exe("cfo", "B Two", "2022-01-01")], "change"),
    ([exe("cfo", "A One")], [exe("cfo", "B Two", None)], "change"),
    ([exe("cfo", "A One", None)], [exe("cfo", "B Two")], "change"),
    ([exe("cfo", "A One")], [exe("cfo", "A One"), exe("cto", "C Three")], "change"),     # appears
    ([exe("cfo", "A One"), exe("cto", "C Three")], [exe("cfo", "A One")], "change"),     # leaves
    ([exe("cfo", "A One"), exe("cto", "C Three")],
     [exe("cfo", "B Two"), exe("cto", "D Four")], "correction"),
    ([exe("cfo", "A One"), exe("cto", "C Three")],
     [exe("cfo", "B Two"), exe("cto", "D Four", "2023-01-01")], "change"),
    # a title that does not differ takes no part, whatever its date does
    ([exe("cfo", "A One"), exe("cto", "C Three")],
     [exe("cfo", "B Two"), exe("cto", "C Three", "2025-01-01")], "correction"),
])
def test_executives_are_typed_by_title(before, after, want):
    d = Dossier()
    d.build(T1, executives=before)
    assert d.build(T2, executives=after) == [("executives", want)]


def test_executives_shape():
    f = rules.executives_result([
        exe("cto", "C Three", "2022-01-01"), exe("cfo", "A One", "2023-05-01"),
        exe("cfo", "B Two", url="https://a.test/2")])
    assert f["value"] == [{"title": "cfo", "name": "A One"}, {"title": "cto", "name": "C Three"}]
    assert f["status"] == "contested" and f["true_from"] == "2023-05-01"
    assert [(c["title"], c["value"], c["selected"]) for c in f["candidates"]] == [
        ("cfo", "A One", True), ("cfo", "B Two", False), ("cto", "C Three", True)]
    assert len(f["citations"]) == 2
    assert rules.executives_result([exe("cfo", "A One"), exe("cto", "C Three", None)])["true_from"] is None
    assert rules.executives_result([]) == rules.unknown_field()


def ready(time, fields=None, versions=(), outcome="ready", units=1):
    b = {"time": time, "outcome": outcome, "units": units}
    if outcome == "ready":
        b.update(fields=fields or found(), versions=list(versions))
    return b


def test_as_of_takes_the_latest_instant_then_the_last_build():
    a = ready("2026-03-01T09:00:00+00:00")
    b = ready("2026-03-01T11:00:00+02:00")          # the same instant
    failed = ready("2026-03-01T09:00:00Z", outcome="failed", units=5)
    later = ready("2026-03-02T09:00:00+00:00")
    builds = [a, b, failed, later]
    when = rules.parse_rfc3339("2026-03-01T04:00:00-05:00")
    assert timeline.snapshot(builds, when) is b
    assert timeline.spent_at(builds, when) == 7
    assert timeline.snapshot(builds, rules.parse_rfc3339("2026-03-01T08:59:59Z")) is None


def version_build(*versions):
    """A build from (url, true_from, [names]) triples."""
    cands = [cand(n, url=u, since=s) for u, s, names in versions for n in names]
    return ready(T1, found(ceo=cands), [{"url": u, "true_from": s} for u, s, _ in versions])


def holding(builds, date):
    return sorted(c["value"] for c in timeline.candidates_at(builds, date)["ceo"])


U = "https://a.test/1"


def test_a_later_version_ends_the_earlier_one():
    b = [version_build((U, "2020-01-01", ["A A"])), version_build((U, "2022-01-01", ["B B"]))]
    assert holding(b, "2019-12-31") == []
    assert holding(b, "2021-12-31") == ["A A"] and holding(b, "2022-01-01") == ["B B"]


def test_equal_and_earlier_dates_replace():
    b = [version_build((U, "2020-01-01", ["A A"])), version_build((U, "2020-01-01", ["B B"]))]
    assert holding(b, "2020-01-01") == ["B B"]
    b.append(version_build((U, "2019-01-01", ["C C"])))
    assert holding(b, "2019-06-01") == ["C C"] == holding(b, "2025-01-01")


def test_three_deep_the_last_survivor_is_ended_again():
    b = [version_build((U, "2010-01-01", ["A A"])), version_build((U, "2020-01-01", ["B B"])),
         version_build((U, "2015-01-01", ["C C"]))]
    assert holding(b, "2014-12-31") == ["A A"] and holding(b, "2015-01-01") == ["C C"]
    assert holding(b, "2021-01-01") == ["C C"]


def test_null_and_empty_versions():
    a = version_build((U, "2020-01-01", ["A A"]))
    assert holding([a, version_build((U, None, ["B B"]))], "2021-01-01") == []
    after_null = [a, version_build((U, None, [])), version_build((U, "2022-01-01", ["C C"]))]
    assert holding(after_null, "2021-01-01") == [] and holding(after_null, "2022-01-01") == ["C C"]
    emptied = [a, version_build((U, "2022-01-01", []))]
    assert holding(emptied, "2021-01-01") == ["A A"] and holding(emptied, "2022-01-01") == []
    # a URL a build did not gather is untouched by it
    assert holding([a, version_build(("https://a.test/2", "2000-01-01", ["Z Z"]))], "2021-01-01") == ["A A", "Z Z"]


def literal(history, date):
    """The spec's /values paragraph, word for word, for one URL: versions in build order."""
    replaced, stops = set(), {}
    for j, later in enumerate(history):
        for i in range(j):
            if i not in replaced and (later is None or (history[i] is not None and history[i] >= later)):
                replaced.add(i)
        earlier = [i for i in range(j) if i not in replaced]
        if earlier and later is not None:
            stops[earlier[-1]] = later
    return [i for i, start in enumerate(history)
            if i not in replaced and start is not None and start <= date
            and (i not in stops or date < stops[i])]


def test_versions_against_the_literal_rule():
    rng = random.Random(3)
    dates = [f"20{y:02d}-01-01" for y in range(10, 18)]
    for _ in range(3000):
        history = [rng.choice(dates + [None]) for _ in range(rng.randint(1, 7))]
        builds = [version_build((U, s, [f"N{i} N"])) for i, s in enumerate(history)]
        for date in dates:
            assert holding(builds, date) == sorted(f"N{i} N" for i in literal(history, date)), (history, date)
