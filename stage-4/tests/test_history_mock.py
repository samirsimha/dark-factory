"""Stage 3 against the mock web, two epochs, all sample companies, compared in full with
expectations computed here from the pages the mock served.

BASE_URL=... MOCK_URL=... CORPUS_DIR=<kit>/challenges/dossier/web/corpus/sample \\
    python -m pytest stage-3/tests/test_history_mock.py -s
key.json is not read. support.py (Appendix A) finds the statements; dates, selection,
history, feed and /values are written out again below, apart from the service's code."""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pytest

from test_api import call, idem, login

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import support  # noqa: E402

MOCK = os.environ.get("MOCK_URL")
CORPUS = os.environ.get("CORPUS_DIR")
pytestmark = pytest.mark.skipif(not (MOCK and CORPUS), reason="needs MOCK_URL and CORPUS_DIR")

SIX = ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"]
NAMES = SIX + ["executives"]
TITLES = ["cfo", "coo", "cto"]
T1, T2, T3 = ("2026-03-01T09:00:00+00:00", "2026-04-15T09:00:00+00:00", "2026-05-20T09:00:00+00:00")


def mock(method, path, body=None):
    import urllib.request
    req = urllib.request.Request(MOCK + path, data=json.dumps(body).encode() if body is not None else None,
                                 method=method, headers={"X-Mock-Admin": os.environ.get("MOCK_TOKEN", "local-admin"),
                                                         "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        b = r.read()
        return json.loads(b) if b else None


def corpus():
    sys.path.insert(0, str(Path(CORPUS).resolve().parent.parent))
    from mockweb.corpus import load
    return load(CORPUS)


# ---------------------------------------------------------------- expectations

def headers_of(text):
    header, _ = support.parse_page(text)
    out = {}
    for line in header:
        name, _, value = line.partition(":")
        out.setdefault(name, value.strip())
    return out


def stamp(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def served_version(url, text, domain):
    """(true_from, candidates) a page gives; candidates as (field, title, value, rank)."""
    h = headers_of(text)
    published = h.get("Published")
    since = h.get("Effective") or (stamp(published).astimezone(timezone.utc).date().isoformat()
                                   if published else None)
    host = url.split("/")[2].removeprefix("www.")
    kind = h.get("Kind") or ("own" if host == domain else "aggregator")
    if kind == "own" and h.get("Registrant", host).removeprefix("www.") != domain:
        kind = "aggregator"    # stage 4: only the company's own registrant
    rank = ({"own": 0, "filing": 0, "news": 1, "aggregator": 2}[kind],
            0 if published else 1, -stamp(published).timestamp() if published else 0, url)
    found = {(f, None, v) for f, v, _ in support.page_evidence(text, domain)}
    found |= {("executives", t, n) for t, n, _ in support.title_evidence(text, domain)}
    return since, [(f, t, v, rank) for f, t, v in found]


def select(cands):
    """cands: {(title, value, url): (rank, true_from)} of one field -> (value, true_from, status)."""
    def best(group):
        return min(group, key=lambda k: (group[k][0], k[1]))
    if not cands:
        return None, None, "unknown"
    if all(k[0] is None for k in cands):
        top = best(cands)
        return top[1], cands[top][1], "known" if len({k[1] for k in cands}) == 1 else "contested"
    members, dates, status = [], [], "known"
    for title in TITLES:
        group = {k: v for k, v in cands.items() if k[0] == title}
        if group:
            top = best(group)
            members.append({"title": title, "name": top[1]})
            dates.append(group[top][1])
            if len({k[1] for k in group}) > 1:
                status = "contested"
    return members, None if None in dates else max(dates), status


def build_of(versions):
    """{url: (true_from, candidates)} -> {field: {(title, value, url): (rank, true_from)}}."""
    out = {n: {} for n in NAMES}
    for url, (since, cands) in versions.items():
        for field, title, value, rank in cands:
            out[field][(title, value, url)] = (rank, since)
    return out


def title_dates(cands, members):
    return {m["title"]: (m["name"], min((v for k, v in cands.items() if k[:2] == (m["title"], m["name"])),
                                       key=lambda v: v[0])[1]) for m in members or []}


def type_of(field, old, new, old_build, new_build):
    if field == "executives":
        a, b = title_dates(old_build, old[0]), title_dates(new_build, new[0])
        pairs = [(a.get(t), b.get(t)) for t in TITLES
                 if (a.get(t) or (None,))[0] != (b.get(t) or (None,))[0]]
    else:
        pairs = [tuple(None if x[0] is None else (x[0], x[1]) for x in (old, new))]
    ok = all(p and q and p[1] and q[1] and q[1] <= p[1] for p, q in pairs)
    return "correction" if ok else "change"


def expect_timeline(builds):
    """builds: [(time, versions)] -> (per-build selections, history, feed, learned)."""
    selections, history, feed = [], {n: [] for n in NAMES}, []
    learned = {}
    for i, (when, versions) in enumerate(builds):
        cands = build_of(versions)
        now = {n: select(cands[n]) for n in NAMES}
        for n in NAMES:
            for key in cands[n]:
                learned.setdefault((n, *key), when)
            value, since, _ = now[n]
            if i == 0:
                if value is not None:
                    history[n].append(("initial", value, since, when))
                continue
            old = selections[-1][0][n]
            if value != old[0]:
                kind = type_of(n, old, now[n], selections[-1][1][n], cands[n])
                history[n].append((kind, value, since if value is not None else None, when))
                feed.append((n, kind, old[0], value, since, when))
        selections.append((now, cands))
    return selections, history, feed, learned


def literal_values(builds, date):
    """The spec's /values paragraph: versions per URL, in build order."""
    histories = {}
    for _, versions in builds:
        for url, version in versions.items():
            histories.setdefault(url, []).append(version)
    holding = {}
    for url, history in histories.items():
        replaced, stops = set(), {}
        for j, (later, _) in enumerate(history):
            for i in range(j):
                if i not in replaced and (later is None or (history[i][0] or "") >= later and history[i][0]):
                    replaced.add(i)
            earlier = [i for i in range(j) if i not in replaced]
            if earlier and later is not None:
                stops[earlier[-1]] = later
        for i, (start, cands) in enumerate(history):
            if i not in replaced and start and start <= date and (i not in stops or date < stops[i]):
                assert url not in holding, "two versions of one URL hold"
                holding[url] = (start, cands)
    cands = build_of(holding)
    return {n: select(cands[n])[:2] for n in NAMES}


# ---------------------------------------------------------------- driving the service

def wait_ready(token, domain, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        d = call("GET", "/dossiers/" + domain, token=token)[1]
        if d["state"] != "building":
            return d
        time.sleep(0.1)
    raise AssertionError("still building " + domain)


def observed(token, pages, epoch, domain, start):
    """Run one build (start()) with a clean mock log; what the mock served it."""
    mock("POST", "/_mock/reset", {"epoch": epoch})
    start()
    doc = wait_ready(token, domain)
    calls = mock("GET", "/_mock/log")["calls"]
    served = {}
    for c in calls:
        if c["method"] == "extract" and c["status"] == 200:
            for url in c["urls"]:
                page = pages.page(epoch, url)
                if page:
                    served[url] = page.initial if c["cost"] == 3 else page.served
    assert doc["state"] == "ready", domain
    cost = sum(c["cost"] for c in calls)
    bare = [c for c in calls if c["method"] == "search" and c["query"] == domain and c["status"] == 200]
    assert cost <= 80 and len(bare) == 1, (domain, cost, len(bare))
    versions = {u: served_version(u, t, domain) for u, t in served.items()}
    # nothing the company's findable pages show may be missing or be read from raw text only
    with open(os.path.join(CORPUS, domain + ".json")) as fh:
        cited = {e["url"] for e in json.load(fh)["research"]["nimble"].get(str(epoch), [])}
    missing = []
    for page in pages.pages(epoch):
        if page.company == domain and (page.searchable or page.url in cited):
            want = {c[:3] for c in served_version(page.url, page.initial, domain)[1]}
            have = {c[:3] for c in versions.get(page.url, (None, []))[1]}
            missing += [(page.url, *k) for k in want ^ have]
    assert not missing, (domain, epoch, missing)
    return versions, cost, doc


def seven(feed):
    return [c for c in feed if c["field"] != "investors"]


def compare_fields(got, selection, learned, cumulative, label):
    now, cands = selection
    assert list(got) == NAMES + ["investors"], label   # investors: test_lineage.py, mock_check.py
    for n in NAMES:
        f = got[n]
        value, since, status = now[n]
        assert (f["value"], f["true_from"], f["status"]) == (value, since, status), (label, n, f["value"], value)
        have = {(c.get("title"), c["value"], c["url"]): c for c in f["candidates"]}
        assert set(have) == set(cands[n]), (label, n, set(cands[n]) ^ set(have))
        for key, c in have.items():
            assert c["true_from"] == cands[n][key][1], (label, n, key, c["true_from"])
            assert c["learned_at"] == learned[(n, *key)], (label, n, key, c["learned_at"])
        picked = [(c.get("title"), c["value"]) for c in f["candidates"] if c["selected"]]
        want = [(m["title"], m["name"]) for m in value] if n == "executives" and value else (
            [(None, value)] if value is not None else [])
        assert picked == want, (label, n)
        entries = [e for e in cumulative[n]]
        assert f["learned_at"] == (entries[-1][3] if value is not None else None), (label, n, f["learned_at"])


@pytest.fixture(scope="module")
def two_epochs():
    pages = corpus()
    domains = sorted(f[:-5] for f in os.listdir(CORPUS) if f.endswith(".test.json"))
    assert call("POST", "/_test/reset", {"now": T1, "users": [
        {"id": "u1", "email": "ada@example.com", "password": "correct horse", "display_name": "Ada"}]})[0] == 204
    token = login()
    builds, units = {d: [] for d in domains}, {d: [] for d in domains}
    for epoch, when in ((0, T1), (1, T2)):
        if epoch:
            assert call("POST", "/_test/clock", {"now": when})[0] == 204
        for d in domains:
            path, body = ("/dossiers/%s/refresh" % d, None) if epoch else ("/dossiers", {"domain": d})
            versions, cost, _ = observed(token, pages, epoch, d,
                                         lambda: call("POST", path, body, token, idem(f"{d}-{epoch}")))
            builds[d].append((when, versions))
            units[d].append(cost)
    print("\nunits per company (epoch 0, epoch 1):", units)
    print("versions per build:", {d: [len(v) for _, v in builds[d]] for d in domains})
    print("executive titles found per build:", {d: [len({(c[1]) for _, cs in v.values() for c in cs if c[1]})
                                                    for _, v in builds[d]] for d in domains})
    return token, domains, builds, units


def test_fields_history_and_feed(two_epochs):
    token, domains, builds, units = two_epochs
    feed = []
    for d in domains:
        selections, history, changes, learned = expect_timeline(builds[d])
        for i, (when, _) in enumerate(builds[d]):
            got = call("GET", f"/dossiers/{d}?as_of={when}", token=token)[1]
            assert got["researched_at"] == when and got["spent_units"] == sum(units[d][:i + 1])
            upto = {n: [e for e in history[n] if e[3] <= when] for n in NAMES}
            compare_fields(got["fields"], selections[i], learned, upto, f"{d} e{i}")
        now = call("GET", "/dossiers/" + d, token=token)[1]
        assert now["fields"] == got["fields"]
        served = call("GET", f"/dossiers/{d}/history", token=token)[1]["fields"]
        for n in NAMES:
            assert [(e["type"], e["value"], e["true_from"], e["learned_at"]) for e in served[n]] == history[n], (d, n)
        feed += [(d, *c) for c in changes]
    got = call("GET", "/changes?limit=200", token=token)[1]
    assert not got["has_more"]
    got["changes"] = seven(got["changes"])
    assert [(c["domain"], c["field"], c["type"], c["from"], c["to"], c["true_from"], c["learned_at"])
            for c in got["changes"]] == feed
    assert [c["seq"] for c in got["changes"]] == sorted({c["seq"] for c in got["changes"]})
    kinds = sorted(c[2] for c in feed)
    print("feed:", len(feed), "entries,", kinds.count("change"), "change,", kinds.count("correction"), "correction")
    assert call("GET", f"/dossiers/{domains[0]}?as_of=2026-03-01T08:59:59Z", token=token)[0] == 404


def test_values_against_the_literal_rule(two_epochs):
    token, domains, builds, _ = two_epochs
    checked = 0
    for d in domains:
        dates = {since for _, versions in builds[d] for since, _ in versions.values() if since}
        dates = sorted(dates | {"1900-01-01", "2024-06-01", "2025-06-01", "2026-03-01", "2030-01-01"})
        for as_of, upto in ((T1, 1), ("2026-04-01T00:00:00Z", 1), (T2, 2), ("2027-01-01T00:00:00Z", 2)):
            for date in dates:
                s, got = call("GET", f"/dossiers/{d}/values?true_at={date}&as_of={as_of}", token=token)
                assert s == 200
                want = literal_values(builds[d][:upto], date)
                assert {n: (got["fields"][n]["value"], got["fields"][n]["true_from"]) for n in NAMES} == want, (d, date, as_of)
                for n, f in got["fields"].items():
                    assert bool(f["citations"]) == (f["value"] is not None)
                checked += 1
    print("/values answers compared:", checked)


def test_concurrent_refreshes_add_each_change_once(two_epochs):
    token, domains, _, _ = two_epochs
    before = seven(call("GET", "/changes?limit=200", token=token)[1]["changes"])
    assert call("POST", "/_test/clock", {"now": T3})[0] == 204
    one, rest = domains[0], domains
    mock("POST", "/_mock/reset", {"epoch": 0})
    with ThreadPoolExecutor(20) as pool:
        out = list(pool.map(lambda i: call("POST", f"/dossiers/{one}/refresh", None, token, idem(f"c{i}")), range(20)))
    assert all(s == 202 for s, _ in out)
    wait_ready(token, one)
    research = [c for c in mock("GET", "/_mock/log")["calls"] if c["method"] == "research"]
    assert len(research) == 1, "one build for twenty refreshes"
    with ThreadPoolExecutor(12) as pool:
        list(pool.map(lambda d: call("POST", f"/dossiers/{d}/refresh", None, token, idem("all-" + d)), rest))
    for d in rest:
        wait_ready(token, d)
    feed = seven(call("GET", "/changes?limit=200", token=token)[1]["changes"])
    seqs = [c["seq"] for c in feed]
    assert feed[:len(before)] == before and seqs == sorted(set(seqs))
    for d in domains:
        history = call("GET", f"/dossiers/{d}/history", token=token)[1]["fields"]
        for n in NAMES:
            entries = [(e["type"], e["value"], e["learned_at"]) for e in history[n] if e["type"] != "initial"]
            assert entries == [(c["type"], c["to"], c["learned_at"]) for c in feed
                               if c["domain"] == d and c["field"] == n], (d, n)
            values = [e["value"] for e in history[n]]
            assert all(a != b for a, b in zip(values, values[1:])), (d, n, "same value twice")
    paged, since = [], 0
    while True:
        page = call("GET", f"/changes?since={since}&limit=7", token=token)[1]
        paged += page["changes"]
        if not page["has_more"]:
            break
        since = page["changes"][-1]["seq"]
    assert seven(paged) == feed
