"""API probes against a running service: BASE_URL=http://localhost:8000 pytest stage-4/tests"""
import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import pytest

BASE = os.environ.get("BASE_URL", "http://localhost:8000")
FIX = {"now": "2026-03-01T09:00:00+00:00", "users": [
    {"id": "u_ada", "email": "ada@example.com", "password": "correct horse", "display_name": "Ada"},
    {"id": "u_bob", "email": "bob@example.com", "password": "correct horse", "display_name": "Bob"}]}


def call(method, path, body=None, token=None, headers=None, raw=None):
    h = dict(headers or {})
    if token:
        h["Authorization"] = "Bearer " + token
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    if data is not None:
        h.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            b = r.read()
            return r.status, (json.loads(b) if b else None)
    except urllib.error.HTTPError as e:
        b = e.read()
        return e.code, (json.loads(b) if b else None)


def login(user="ada@example.com"):
    s, b = call("POST", "/auth/login", {"email": user, "password": "correct horse"})
    assert s == 200
    return b["token"]


@pytest.fixture(autouse=True)
def reset():
    assert call("POST", "/_test/reset", FIX)[0] == 204


def idem(k):
    return {"Idempotency-Key": k}


def code(r):
    return r[1]["error"]["code"]


def test_health_and_reset_users():
    assert call("GET", "/health") == (200, {"status": "ok"})
    s, b = call("POST", "/auth/login", {"email": "ada@example.com", "password": "correct horse"})
    assert s == 200 and b["user_id"] == "u_ada" and b["display_name"] == "Ada"
    assert call("POST", "/auth/login", {"email": "ada@example.com", "password": "x"})[0] == 401
    dup = dict(FIX, users=FIX["users"] + [dict(FIX["users"][0], id="u_x")])
    assert code(call("POST", "/_test/reset", dup)) == "validation_failed"
    assert call("POST", "/auth/login", {"email": "bob@example.com", "password": "correct horse"})[0] == 200


def test_signup_errors():
    ok = {"email": "a@b.co", "password": "longenough", "display_name": "A"}
    s, b = call("POST", "/auth/signup", ok)
    assert s == 201 and b["token"]
    assert code(call("POST", "/auth/signup", ok)) == "email_taken"
    for bad in ({"password": "short"}, {"email": "nope"}, {"display_name": ""}, {"display_name": "x" * 101}):
        s, b = call("POST", "/auth/signup", dict(ok, **dict({"email": "n@b.co"}, **bad)))
        assert (s, b["error"]["code"]) == (422, "validation_failed"), bad
    assert call("POST", "/auth/signup", raw=b"{nope")[0] == 400
    assert call("POST", "/auth/signup", dict(ok, display_name=5))[0] == 400


def test_auth_required_before_idem_key():
    assert code(call("POST", "/dossiers", {"domain": "a.test"})) == "unauthenticated"
    assert code(call("GET", "/dossiers", token="bogus")) == "unauthenticated"
    t = login()
    assert code(call("POST", "/dossiers", {"domain": "a.test"}, t)) == "missing_idempotency_key"
    assert call("POST", "/dossiers", {"domain": "a.test"}, t, idem(""))[0] == 400
    assert call("POST", "/dossiers", {"domain": "a.test"}, t, idem("k" * 256))[0] == 422


def test_domain_normalisation_and_validation():
    t = login()
    s, b = call("POST", "/dossiers", {"domain": " WWW.Acme-Robotics.TEST. "}, t, idem("1"))
    assert s == 202 and b["domain"] == "acme-robotics.test" and b["state"] == "building"
    s2, b2 = call("POST", "/dossiers", {"domain": "acme-robotics.test"}, t, idem("2"))
    assert s2 == 200 and b2["dossier_id"] == b["dossier_id"]
    for p in ("Acme-Robotics.TEST.", "www.acme-robotics.test"):
        assert call("GET", "/dossiers/" + p, token=t)[1]["dossier_id"] == b["dossier_id"]
    for i, bad in enumerate(("http://a.test", "a.test/x", "localhost", "-a.test", "a-.test", "a..test",
                             "a b.test", "", "a" * 64 + ".test", "ä.test")):
        r = call("POST", "/dossiers", {"domain": bad}, t, idem("bad%d" % i))
        assert (r[0], code(r)) == (422, "validation_failed"), bad
    assert code(call("POST", "/dossiers", {}, t, idem("m"))) == "validation_failed"
    assert call("POST", "/dossiers", {"domain": 5}, t, idem("n"))[0] == 400
    assert call("POST", "/dossiers", raw=b"[1]", token=t, headers=idem("o"))[0] == 400
    assert call("GET", "/dossiers/http%3A%2F%2Fx.test", token=t)[0] == 422
    assert call("GET", "/dossiers/nope.test", token=t)[0] == 404


def test_idempotency():
    t, t2 = login(), login("bob@example.com")
    s, b = call("POST", "/dossiers", {"domain": "x.test", "junk": 1}, t, idem("k"))
    assert s == 202
    assert call("POST", "/dossiers", {"junk": 2, "domain": "x.test"}, t, idem("k")) == (200, b)
    assert code(call("POST", "/dossiers", {"domain": "X.test"}, t, idem("k"))) == "idempotency_key_reuse"
    assert code(call("POST", "/dossiers", {"domain": "!!"}, t, idem("k"))) == "idempotency_key_reuse"
    assert code(call("POST", "/dossiers", {}, t, idem("k"))) == "idempotency_key_reuse"
    assert call("POST", "/dossiers", {"domain": "y.test"}, t2, idem("k"))[0] == 202
    assert call("POST", "/dossiers", {"domain": "bad"}, t, idem("z"))[0] == 422
    assert call("POST", "/dossiers", {"domain": "z.test"}, t, idem("z"))[0] == 202
    time.sleep(0.2)
    r = call("POST", "/dossiers/x.test/refresh", None, t, idem("k"))
    assert r[0] == 202 and r[1]["state"] == "building"
    assert call("POST", "/dossiers/x.test/refresh", {"a": 1}, t, idem("k")) == (200, r[1])
    assert call("POST", "/dossiers/y.test/refresh", None, t, idem("k"))[0] == 202
    assert call("POST", "/dossiers/nope.test/refresh", None, t, idem("q"))[0] == 404
    assert call("POST", "/dossiers/nope.test/refresh", None, t, idem("q"))[0] == 404


def test_build_lifecycle_and_get():
    t = login()
    call("POST", "/dossiers", {"domain": "acme.test"}, t, idem("1"))
    for _ in range(50):
        s, b = call("GET", "/dossiers/acme.test", token=t)
        if b["state"] != "building":
            break
        time.sleep(0.1)
    assert b["state"] == "ready" and b["researched_at"] == "2026-03-01T09:00:00+00:00"
    assert b["spent_units"] >= 0 and len(b["fields"]) == 8
    for f in b["fields"].values():
        assert (f["status"] != "unknown") == (f["value"] is not None) == bool(f["citations"])
        assert bool(f["candidates"]) == (f["value"] is not None)
    assert call("POST", "/_test/clock", {"now": "2026-03-02T09:00:00+02:00"})[0] == 204
    assert code(call("POST", "/_test/clock", {"now": "2026-03-01T00:00:00+00:00"})) == "validation_failed"
    assert code(call("POST", "/_test/clock", {"now": "2026-03-05T00:00:00"})) == "validation_failed"
    call("POST", "/dossiers/acme.test/refresh", None, t, idem("r"))
    for _ in range(100):
        if call("GET", "/dossiers/acme.test", token=t)[1]["state"] != "building":
            break
        time.sleep(0.1)
    assert call("GET", "/dossiers/acme.test", token=t)[1]["researched_at"] == "2026-03-02T09:00:00+02:00"


def test_list():
    t = login()
    for i, d in enumerate(["b.test", "a.test", "c-co.test"]):
        call("POST", "/dossiers", {"domain": d}, t, idem(str(i)))
    s, b = call("GET", "/dossiers", token=t)
    assert [x["domain"] for x in b["dossiers"]] == ["a.test", "b.test", "c-co.test"] and not b["has_more"]
    s, b = call("GET", "/dossiers?limit=1&offset=1", token=t)
    assert [x["domain"] for x in b["dossiers"]] == ["b.test"] and b["has_more"]
    assert [x["domain"] for x in call("GET", "/dossiers?q=CO", token=t)[1]["dossiers"]] == ["c-co.test"]
    assert len(call("GET", "/dossiers?q=", token=t)[1]["dossiers"]) == 3
    for q in ("limit=0", "limit=201", "offset=-1", "limit=1e9", "limit=4.0", "limit=+4", "offset=x"):
        assert call("GET", "/dossiers?" + q, token=t)[0] == 422, q
    assert call("GET", "/dossiers?foo=1", token=t)[0] == 200


def test_concurrency():
    t = login()
    with ThreadPoolExecutor(50) as ex:
        rs = list(ex.map(lambda i: call("POST", "/dossiers", {"domain": "race.test"}, t, idem("c%d" % i)), range(50)))
    assert [r[0] for r in rs].count(202) == 1 and all(r[0] in (200, 202) for r in rs)
    assert len({r[1]["dossier_id"] for r in rs}) == 1
    with ThreadPoolExecutor(20) as ex:
        rs = list(ex.map(lambda i: call("POST", "/dossiers", {"domain": "same.test"}, t, idem("one")), range(20)))
    assert [r[0] for r in rs].count(202) == 1 and [r[0] for r in rs].count(200) == 19
    assert len({json.dumps(r[1], sort_keys=True) for r in rs}) == 1
    assert len(call("GET", "/dossiers", token=t)[1]["dossiers"]) == 2


def test_export_import():
    t = login()
    s, first = call("POST", "/dossiers", {"domain": "e.test"}, t, idem("k"))
    for _ in range(100):
        if call("GET", "/dossiers/e.test", token=t)[1]["state"] != "building":
            break
        time.sleep(0.1)
    s, exp = call("GET", "/_test/export")
    assert s == 200 and exp["track"] == "dossier" and exp["format_version"] == 1
    before = call("GET", "/dossiers/e.test", token=t)[1]
    call("POST", "/_test/reset", dict(FIX, users=[]))
    assert call("GET", "/dossiers", token=t)[0] == 401
    assert call("POST", "/_test/import", exp)[0] == 204
    assert call("POST", "/_test/import", exp)[0] == 204
    assert call("GET", "/dossiers/e.test", token=t)[1] == before
    assert call("POST", "/dossiers", {"domain": "e.test"}, t, idem("k")) == (200, first)
    assert call("POST", "/auth/login", {"email": "ada@example.com", "password": "correct horse"})[0] == 200
    for bad in (dict(exp, track="x"), dict(exp, format_version=2), {"track": "dossier", "format_version": 1},
                dict(exp, state={})):
        assert call("POST", "/_test/import", bad)[0] == 422
    assert call("POST", "/_test/import", raw=b"{")[0] == 400
    assert call("GET", "/dossiers/e.test", token=t)[1] == before


def test_huge_numbers_never_500():
    t = login()
    big = "1" * 5000
    s, b = call("GET", "/dossiers?offset=" + big, token=t)
    assert s == 200 and b == {"dossiers": [], "has_more": False}
    assert call("GET", "/dossiers?limit=" + big, token=t)[0] == 422


def test_bad_import_leaves_state_untouched():
    t = login()
    call("POST", "/dossiers", {"domain": "e.test"}, t, idem("k"))
    for _ in range(100):
        if call("GET", "/dossiers/e.test", token=t)[1]["state"] != "building":
            break
        time.sleep(0.1)
    exp = call("GET", "/_test/export")[1]
    d = dict(exp["state"]["dossiers"][0], dossier_id="d_²")
    bad = dict(exp, state=dict(exp["state"], dossiers=[d], users=[]))
    assert call("POST", "/_test/import", bad)[0] in (204, 422)
    # an id like d_<5000 digits> must also not 500
    d2 = dict(exp["state"]["dossiers"][0], dossier_id="d_" + "7" * 5000)
    assert call("POST", "/_test/import", dict(exp, state=dict(exp["state"], dossiers=[d2])))[0] in (204, 422)


def cand(value, url, **kw):
    c = {"value": value, "url": url, "excerpt": "x", "provider": "nimble", "kind": None,
         "published_at": None, "retrieved_at": FIX["now"], "selected": True}
    c.update(kw)
    return c


def state_with(fields, **extra):
    d = {"dossier_id": "d_1", "domain": "acme.test", "state": "ready", "fields": fields,
         "researched_at": FIX["now"], "spent_units": 3}
    d.update(extra)
    return {"track": "dossier", "format_version": 1, "state": {
        "users": [], "tokens": [], "dossiers": [d], "idempotency": [], "dossier_seq": 1}}


def empty_fields(**over):
    names = ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"]
    out = {n: {"value": None, "status": "unknown", "citations": [], "candidates": []} for n in names}
    out.update(over)
    return out


def test_stage1_fields_import_into_candidates():
    fields = empty_fields(ceo={"value": "Dana Ruiz", "status": "known", "citations": [
        {"url": "https://a.test/1", "excerpt": "one", "provider": "nimble"},
        {"url": "https://a.test/1", "excerpt": "two", "provider": "nimble"},
        {"url": "https://a.test/0", "excerpt": "three", "provider": "nimble"}]})
    for f in fields.values():
        f.pop("candidates", None)
    assert call("POST", "/_test/import", state_with(fields))[0] == 204
    out = call("GET", "/_test/export")[1]["state"]["dossiers"][0]["fields"]["ceo"]
    assert [c["url"] for c in out["candidates"]] == ["https://a.test/0", "https://a.test/1"]
    assert [c["selected"] for c in out["candidates"]] == [True, False]
    assert out["status"] == "known" and len(out["citations"]) == 2
    assert all(c["kind"] is None and c["published_at"] is None
               and c["retrieved_at"] == FIX["now"] for c in out["candidates"])


@pytest.mark.parametrize("bad", [
    {"value": 1}, {"kind": "blog"}, {"provider": "exa"}, {"published_at": "yesterday"},
    {"url": None}, {"selected": "yes"}])
def test_bad_candidate_is_422_and_changes_nothing(bad):
    good = empty_fields(ceo={"value": "A B", "status": "known", "citations": [],
                             "candidates": [cand("A B", "https://a.test/1")]})
    assert call("POST", "/_test/import", state_with(good))[0] == 204
    before = call("GET", "/_test/export")[1]
    wrong = empty_fields(ceo={"value": "A B", "status": "known", "citations": [],
                              "candidates": [dict(cand("A B", "https://a.test/1"), **bad)]})
    assert code(call("POST", "/_test/import", state_with(wrong))) == "validation_failed"
    assert call("GET", "/_test/export")[1] == before


def test_bad_evidence_is_422():
    body = state_with(empty_fields(), evidence={"pages": [{"url": "u"}], "claims": []})
    assert code(call("POST", "/_test/import", body)) == "validation_failed"
