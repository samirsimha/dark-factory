"""Imports from the stage 1, 2 and 3 services, the stage 4 round trip, and bad state.

BASE_URL=<stage 4> S1_URL=<stage 1> S2_URL=<stage 2> S3_URL=<stage 3> MOCK_URL=... CORPUS_DIR=... \\
    python -m pytest stage-4/tests/test_upgrade.py
All services use the same mock web."""
import copy
import os

import pytest

import service as sv
from test_history_mock import CORPUS, MOCK, build_of, literal_values, mock, select, served_version

BASE = os.environ.get("BASE_URL", "http://localhost:8000")
S1, S2, BASE_B = os.environ.get("S1_URL"), os.environ.get("S2_URL"), os.environ.get("BASE2_URL")
S3 = os.environ.get("S3_URL")
needs_old = pytest.mark.skipif(not (S1 and S2 and MOCK and CORPUS), reason="needs S1_URL, S2_URL, MOCK_URL, CORPUS_DIR")
needs_mock = pytest.mark.skipif(not MOCK, reason="needs MOCK_URL")

SIX = sv.NAMES[:6]
DOMAINS = ["tidemark-energy.test", "larkspur-health.test", "quillmate.test"]


def make_old(base):
    """Sign up, create and refresh on an earlier stage's service; what it then holds."""
    mock("POST", "/_mock/reset", {"epoch": 0})
    token = sv.reset(base)
    s, signed = sv.http(base, "POST", "/auth/signup",
                        {"email": "new@example.com", "password": "another secret", "display_name": "New"})
    assert s == 201
    replays = {}
    for d in DOMAINS:
        s, replays[d] = sv.http(base, "POST", "/dossiers", {"domain": d}, token, "c-" + d)
        assert s == 202
        sv.ready(base, token, d)
    sv.refresh(base, token, DOMAINS[0], "r1")
    return token, signed["token"], replays, sv.export(base)


def dated(export_dossier, source_stage):
    """The one build an earlier export describes, computed from the export itself."""
    pages = {p["url"]: p for p in (export_dossier.get("evidence") or {}).get("pages", [])}
    versions = {u: served_version(u, p["text"], export_dossier["domain"])[0] for u, p in pages.items()}
    if source_stage == 1:
        versions = {}
    cands = {n: {} for n in sv.NAMES}
    for n in SIX:
        f = export_dossier["fields"][n]
        if "candidates" in f:
            listed = f["candidates"]
        else:
            listed = list({c["url"]: dict(c, value=f["value"]) for c in f["citations"]}.values())
        for c in listed:
            versions.setdefault(c["url"], None)
            cands[n][(None, c["value"], c["url"])] = ((0,), versions[c["url"]])
    return versions, cands


def check_imported(export, token, extra_token, replays, source_stage):
    old = {d["domain"]: d for d in export["state"]["dossiers"]}
    sv.reset(BASE)     # an import keeps this service's clock
    r = sv.import_(BASE, export)
    assert r == (204, None), r
    assert sv.http(BASE, "GET", "/dossiers", token=token)[0] == 200
    assert sv.http(BASE, "GET", "/dossiers", token=extra_token)[0] == 200
    assert sv.http(BASE, "POST", "/auth/login", {"email": "new@example.com", "password": "another secret"})[0] == 200
    assert sv.http(BASE, "GET", "/changes", token=token)[1] == {"changes": [], "has_more": False}
    for d in DOMAINS:
        assert sv.http(BASE, "POST", "/dossiers", {"domain": d}, token, "c-" + d) == (200, replays[d])
        src = old[d]
        at = src["researched_at"]
        got = sv.http(BASE, "GET", "/dossiers/" + d, token=token)[1]
        assert got["researched_at"] == at and got["spent_units"] == src["spent_units"]
        assert got["fields"]["executives"]["status"] == "unknown" and not got["fields"]["executives"]["candidates"]
        versions, cands = dated(src, source_stage)
        for n in SIX:
            f, was = got["fields"][n], src["fields"][n]
            assert (f["value"], f["status"]) == (was["value"], was["status"]), (d, n)
            assert f["learned_at"] == (at if f["value"] is not None else None)
            for c in f["candidates"]:
                assert c["learned_at"] == at and c["true_from"] == versions[c["url"]], (d, n, c)
        history = sv.http(BASE, "GET", f"/dossiers/{d}/history", token=token)[1]["fields"]
        for n in sv.NAMES:
            f = got["fields"][n]
            want = [] if f["value"] is None else [("initial", f["value"], f["true_from"], at, f["citations"])]
            assert [(e["type"], e["value"], e["true_from"], e["learned_at"], e["citations"])
                    for e in history[n]] == want, (d, n)
        assert sv.http(BASE, "GET", f"/dossiers/{d}?as_of={at.replace('+', '%2B')}", token=token)[1]["fields"] == got["fields"]
        assert sv.http(BASE, "GET", f"/dossiers/{d}?as_of=2026-03-01T08:59:59Z", token=token)[0] == 404
        for date in ("2019-06-01", "2025-06-01", "2030-01-01"):
            values = sv.http(BASE, "GET", f"/dossiers/{d}/values?true_at={date}", token=token)[1]["fields"]
            for n in SIX:
                holding = {k: v for k, v in cands[n].items() if v[1] and v[1] <= date}
                assert (values[n]["value"] is None) == (not holding), (d, n, date)
                if holding:
                    assert values[n]["value"] in {k[1] for k in holding}
            assert values["executives"]["value"] is None
    # the first build after the import compares with the imported values
    before = {d: sv.http(BASE, "GET", "/dossiers/" + d, token=token)[1] for d in DOMAINS}
    mock("POST", "/_mock/reset", {"epoch": 1})
    assert sv.http(BASE, "POST", "/_test/clock", {"now": sv.T2})[0] == 204
    feed = []
    for d in DOMAINS:
        after = sv.refresh(BASE, token, d, "after-" + d)
        for n in sv.NAMES:
            if after["fields"][n]["value"] != before[d]["fields"][n]["value"]:
                feed.append((d, n, before[d]["fields"][n]["value"], after["fields"][n]["value"]))
        assert after["spent_units"] > before[d]["spent_units"]
    got = sv.http(BASE, "GET", "/changes?limit=200", token=token)[1]["changes"]
    assert [(c["domain"], c["field"], c["from"], c["to"]) for c in got] == feed
    assert all(c["learned_at"] == sv.T2 for c in got)
    assert any(c["field"] == "executives" and c["from"] is None and c["type"] == "change" for c in got)
    print(f"stage {source_stage}: {len(got)} feed entries after the refresh")


@needs_old
@pytest.mark.parametrize("stage", [1, 2])
def test_import_from_an_earlier_stage(stage):
    token, extra, replays, export = make_old(S1 if stage == 1 else S2)
    check_imported(export, token, extra, replays, stage)


@needs_old
def test_chain_stage1_to_stage2_to_stage3():
    token, extra, replays, export = make_old(S1)
    assert sv.import_(S2, export)[0] == 204
    chained = sv.export(S2)
    assert all(d["evidence"]["pages"] == [] for d in chained["state"]["dossiers"])
    check_imported(chained, token, extra, replays, 2)


@pytest.mark.skipif(not (S1 and S2 and S3 and MOCK and CORPUS), reason="needs S1_URL, S2_URL, S3_URL")
def test_chain_stage1_to_stage4():
    token, extra, replays, export = make_old(S1)
    assert sv.import_(S2, export)[0] == 204
    assert sv.import_(S3, sv.export(S2))[0] == 204
    chained = sv.export(S3)
    assert chained["state"]["stage"] == 3
    check_imported(chained, token, extra, replays, 2)


@needs_old
def test_stage2_kept_pages_give_dates():
    _, _, _, export = make_old(S2)
    sv.reset(BASE)
    assert sv.import_(BASE, export)[0] == 204
    token = sv.log_in(BASE)
    seen = 0
    for src in export["state"]["dossiers"]:
        versions = {p["url"]: served_version(p["url"], p["text"], src["domain"]) for p in src["evidence"]["pages"]}
        # executives stays unknown although kept pages state titles
        assert any(c[1] for _, cs in versions.values() for c in cs) or src["domain"] == "quillmate.test"
        for date in ("2024-06-01", "2025-06-01", "2026-03-01", "2030-01-01"):
            got = sv.http(BASE, "GET", f"/dossiers/{src['domain']}/values?true_at={date}", token=token)[1]["fields"]
            want = literal_values([(sv.T1, {u: (since, [c for c in cs if c[0] != "executives"])
                                            for u, (since, cs) in versions.items()})], date)
            for n in SIX:
                assert (got[n]["value"], got[n]["true_from"]) == want[n], (src["domain"], date, n)
                seen += got[n]["value"] is not None
    assert seen > 20


def several_builds(base=None):
    base = base or BASE
    token = sv.reset(base)
    mock("POST", "/_mock/reset", {"epoch": 0})
    for d in DOMAINS:
        sv.create(base, token, d, "c-" + d)
    assert sv.http(base, "POST", "/_test/clock", {"now": sv.T2})[0] == 204
    mock("POST", "/_mock/reset", {"epoch": 1})
    for d in DOMAINS:
        sv.refresh(base, token, d, "r2-" + d)
    assert sv.http(base, "POST", "/_test/clock", {"now": sv.T3})[0] == 204
    mock("POST", "/_mock/faults", {"provider": "nimble", "mode": "error", "methods": ["search", "extract", "research"]})
    assert sv.refresh(base, token, DOMAINS[1], "failed")["state"] == "failed"
    mock("POST", "/_mock/reset", {"epoch": 0})
    sv.refresh(base, token, DOMAINS[0], "r3")
    return token


@needs_mock
def test_stage4_round_trip_changes_nothing():
    token = several_builds()
    s, batch = sv.http(BASE, "POST", "/batches", {"domains": DOMAINS[:1] + ["windrush-bakery.test"],
                                                  "budget_units": 100}, token, "batch")
    assert s == 202, batch
    sv.ready(BASE, token, "windrush-bakery.test")
    batch = sv.http(BASE, "GET", "/batches/" + batch["batch_id"], token=token)[1]
    reads, state = sv.all_reads(BASE, token), sv.export(BASE)
    assert len(state["state"]["feed"]) > 3
    sv.reset(BASE)
    assert sv.import_(BASE, state)[0] == 204
    assert sv.all_reads(BASE, token) == reads
    assert sv.export(BASE) == state
    assert sv.http(BASE, "GET", "/batches/" + batch["batch_id"], token=token) == (200, batch)
    if BASE_B:   # into a service that never saw it
        sv.reset(BASE_B, sv.T3)
        assert sv.import_(BASE_B, state)[0] == 204
        assert sv.all_reads(BASE_B, token) == reads
        assert sv.export(BASE_B) == state


@needs_mock
def test_bad_stage4_state_changes_nothing():
    token = several_builds()
    assert sv.http(BASE, "POST", "/batches", {"domains": DOMAINS[:2], "budget_units": 50}, token, "b")[0] == 202
    good, reads = sv.export(BASE), sv.all_reads(BASE, token)

    def first_ready(s):
        return next(b for b in s["dossiers"][0]["builds"] if b["outcome"] == "ready")

    def ceo(s):
        return first_ready(s)["fields"]["ceo"]

    breakers = {
        "stage": lambda s: s.update(stage=5),
        "batches missing": lambda s: s.pop("batches"),
        "batch_seq": lambda s: s.update(batch_seq=-1),
        "batch owner": lambda s: s["batches"][0].update(user_id="nobody"),
        "batch unknown dossier": lambda s: s["batches"][0].update(domains=["nobody.test"]),
        "batch repeats": lambda s: s["batches"][0].update(domains=DOMAINS[:1] * 2),
        "batch overspent": lambda s: s["batches"][0].update(spent_units=51),
        "batch budget": lambda s: s["batches"][0].update(budget_units=True),
        "candidate origin": lambda s: ceo(s)["candidates"][0].pop("origin"),
        "bad origin": lambda s: ceo(s)["candidates"][0].update(origin="Not A Domain"),
        "origins": lambda s: ceo(s).update(origins=["nobody.test"]),
        "corroborated": lambda s: ceo(s).update(corroborated=not ceo(s)["corroborated"]),
        "corroborated_since": lambda s: ceo(s).update(corroborated_since=sv.T3),
        "surrogate": lambda s: ceo(s)["candidates"][0].update(excerpt="\ud800"),
        "feed missing": lambda s: s.pop("feed"),
        "feed seq order": lambda s: s["feed"].reverse(),
        "feed seq type": lambda s: s["feed"][0].update(seq="1"),
        "feed domain": lambda s: s["feed"][0].update(domain="nobody.test"),
        "feed type": lambda s: s["feed"][0].update(type="initial"),
        "feed value": lambda s: s["feed"][0].update(to={"x": 1}),
        "feed_seq behind": lambda s: s.update(feed_seq=0),
        "builds": lambda s: s["dossiers"][0].pop("builds"),
        "build outcome": lambda s: first_ready(s).update(outcome="done"),
        "build time": lambda s: first_ready(s).update(time="yesterday"),
        "build units": lambda s: first_ready(s).update(units=-1),
        "build units total": lambda s: first_ready(s).update(units=first_ready(s)["units"] + 1),
        "build field missing": lambda s: first_ready(s)["fields"].pop("executives"),
        "field value": lambda s: ceo(s).update(value="Someone Else"),
        "field status": lambda s: ceo(s).update(status="unknown"),
        "field learned_at": lambda s: ceo(s).update(learned_at=None),
        "candidate true_from": lambda s: ceo(s)["candidates"][0].update(true_from="2025-02-30"),
        "candidate learned_at": lambda s: ceo(s)["candidates"][0].pop("learned_at"),
        "version": lambda s: first_ready(s)["versions"][0].update(true_from="soon"),
        "page": lambda s: first_ready(s)["pages"][0].pop("text"),
        "claims": lambda s: first_ready(s).pop("claims"),
        "history field": lambda s: s["dossiers"][0]["history"].pop("ceo"),
        "history type": lambda s: s["dossiers"][0]["history"]["ceo"][0].update(type="first"),
        "history time": lambda s: s["dossiers"][0]["history"]["ceo"][0].update(learned_at=5),
        "history citations": lambda s: s["dossiers"][0]["history"]["ceo"][0].update(citations=[1]),
        "earlier_units": lambda s: s["dossiers"][0].update(earlier_units=None),
        "researched_at": lambda s: s["dossiers"][0].update(researched_at=sv.T1),
        "fields gone": lambda s: s["dossiers"][0].pop("fields"),
        "fields null": lambda s: s["dossiers"][0].update(fields=None),
        "fields without ceo": lambda s: s["dossiers"][0]["fields"].pop("ceo"),
        "fields changed": lambda s: s["dossiers"][0]["fields"]["ceo"].update(value="Someone Else"),
        "evidence number": lambda s: s["dossiers"][0].update(evidence=5),
        "evidence changed": lambda s: s["dossiers"][0]["evidence"]["pages"].pop(),
    }
    for name, break_it in breakers.items():
        bad = copy.deepcopy(good)
        break_it(bad["state"])
        status, body = sv.import_(BASE, bad)
        assert (status, body["error"]["code"]) == (422, "validation_failed"), (name, status, body)
    assert sv.all_reads(BASE, token) == reads and sv.export(BASE) == good


@needs_mock
def test_import_without_researched_at_makes_the_next_build_the_first():
    token = sv.reset(BASE)
    fields = {n: {"value": None, "status": "unknown", "citations": []} for n in SIX}
    state = sv.export(BASE)["state"]
    for k in ("stage", "feed", "feed_seq"):
        del state[k]
    state["dossiers"] = [{"dossier_id": "d_1", "domain": DOMAINS[0], "state": "failed", "fields": fields,
                          "researched_at": None, "spent_units": 9}]
    assert sv.import_(BASE, {"track": "dossier", "format_version": 1, "state": state})[0] == 204
    assert sv.http(BASE, "GET", f"/dossiers/{DOMAINS[0]}?as_of={sv.T3.replace('+', '%2B')}", token=token)[0] == 404
    mock("POST", "/_mock/reset", {"epoch": 0})
    after = sv.refresh(BASE, token, DOMAINS[0], "first")
    history = sv.http(BASE, "GET", f"/dossiers/{DOMAINS[0]}/history", token=token)[1]["fields"]
    assert {e["type"] for es in history.values() for e in es} == {"initial"}
    assert sv.http(BASE, "GET", "/changes", token=token)[1]["changes"] == []
    at = sv.http(BASE, "GET", f"/dossiers/{DOMAINS[0]}?as_of={sv.T1.replace('+', '%2B')}", token=token)[1]
    assert at["spent_units"] == after["spent_units"] > 9


def without_new(value):
    """An answer with what stage 4 adds taken away."""
    if isinstance(value, dict):
        return {k: without_new(v) for k, v in value.items()
                if k not in ("investors", "origins", "origin", "corroborated", "corroborated_since")}
    if isinstance(value, (list, tuple)):
        return type(value)(without_new(v) for v in value)
    return value


@pytest.mark.skipif(not (S3 and MOCK), reason="needs S3_URL, MOCK_URL")
def test_import_from_stage_3_keeps_every_build():
    token = several_builds(S3)
    reads, export = sv.all_reads(S3, token), sv.export(S3)
    assert export["state"]["stage"] == 3 and len(export["state"]["feed"]) > 3
    sv.reset(BASE, sv.T3)
    r = sv.import_(BASE, export)
    assert r == (204, None), r
    got = sv.all_reads(BASE, token)
    assert without_new(got) == without_new(reads)
    for d in DOMAINS:
        for answer in (got[d], got[d, sv.T2]):
            fields = answer[1]["fields"]
            assert fields["investors"]["status"] == "unknown" and not fields["investors"]["candidates"]
            assert fields["ceo"]["corroborated"] == (len(fields["ceo"]["origins"]) > 1)
            assert all(c["origin"] for c in fields["ceo"]["candidates"])
        assert got[d, "history"][1]["fields"]["investors"] == []
    state = sv.export(BASE)
    assert state["state"]["stage"] == 4 and state["state"]["batches"] == []
    sv.reset(BASE)
    assert sv.import_(BASE, state)[0] == 204 and sv.export(BASE) == state
    for name, break_it in {
            "fields changed": lambda s: s["dossiers"][0]["fields"]["ceo"].update(value="Someone Else"),
            "stage 4 keys": lambda s: s["dossiers"][0]["fields"]["ceo"].update(origins=[]),
            "history": lambda s: s["dossiers"][0]["history"].pop("ceo"),
            "units": lambda s: s["dossiers"][0].update(spent_units=1)}.items():
        bad = copy.deepcopy(export)
        break_it(bad["state"])
        status, body = sv.import_(BASE, bad)
        assert (status, body["error"]["code"]) == (422, "validation_failed"), (name, status, body)
    assert sv.export(BASE) == state


def places(node, path=()):
    """The path of every value in a JSON document, one of each shape in a list."""
    items = node.items() if isinstance(node, dict) else enumerate(node[:2]) if isinstance(node, list) else ()
    for key, child in items:
        yield path + (key,)
        yield from places(child, path + (key,))


@needs_mock
@pytest.mark.parametrize("source", [3, 4])
def test_a_value_of_the_wrong_type_never_breaks_the_import(source):
    base = BASE if source == 4 else S3
    if not base:
        pytest.skip("needs S3_URL")
    token = several_builds(base)
    if source == 4:
        assert sv.http(BASE, "POST", "/batches", {"domains": DOMAINS[:2], "budget_units": 50}, token, "b")[0] == 202
    good = sv.export(base)
    failed = []
    for path in places(good["state"]):
        for odd in ({"a": 1}, [{"a": 1}], 7.5):
            bad = copy.deepcopy(good)
            node = bad["state"]
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = odd
            status = sv.import_(BASE, bad)[0]
            if status not in (204, 422):
                failed.append((path, odd, status))
    assert not failed, (len(failed), failed[:20])
