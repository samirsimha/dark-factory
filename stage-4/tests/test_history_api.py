"""The stage 3 routes against a running service (BASE_URL); no mock web needed: builds
there find nothing, and dossiers with values come from an import."""
import json
import time
import urllib.error
import urllib.request

from test_api import BASE, call, code, idem, login, reset  # noqa: F401  (reset is autouse)

T = "2026-03-01T09:00:00+00:00"


def imported():
    cite = {"url": "https://a.test/1", "excerpt": "Acme CEO: Dana Ruiz.", "provider": "nimble"}
    fields = {f: {"value": None, "status": "unknown", "citations": []} for f in (
        "legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total")}
    fields["ceo"] = {"value": "Dana Ruiz", "status": "known", "citations": [cite]}
    token = login()
    state = call("GET", "/_test/export")[1]["state"]
    for k in ("stage", "feed", "feed_seq"):
        del state[k]     # the dossier below has an earlier stage's shape
    state["dossiers"] = [{"dossier_id": "d_1", "domain": "acme.test", "state": "ready",
                          "fields": fields, "researched_at": T, "spent_units": 33}]
    assert call("POST", "/_test/import", {"track": "dossier", "format_version": 1, "state": state})[0] == 204
    return token


def test_as_of():
    t = imported()
    for q in (T, T.replace("+", "%2B"), "2026-03-01T10:00:00+01:00", "2030-01-01T00:00:00Z"):
        s, b = call("GET", "/dossiers/acme.test?as_of=" + q, token=t)
        assert s == 200 and b["state"] == "ready" and b["researched_at"] == T and b["spent_units"] == 33, q
        f = b["fields"]["ceo"]
        assert (f["value"], f["true_from"], f["learned_at"]) == ("Dana Ruiz", None, T)
        assert list(b["fields"])[-2:] == ["executives", "investors"] and b["fields"]["executives"]["status"] == "unknown"
    assert code(call("GET", "/dossiers/acme.test?as_of=2026-03-01T08:59:59Z", token=t)) == "not_found"
    for q in ("", "x", "2026-03-01", "2026-03-01T09:00:00", "2026-03-01T09:00:00%20Z", "2026-13-01T00:00:00Z"):
        assert code(call("GET", "/dossiers/acme.test?as_of=" + q, token=t)) == "validation_failed", q
    assert code(call("GET", "/dossiers/nope.test?as_of=" + T, token=t)) == "not_found"
    assert code(call("GET", "/dossiers/nope.test?as_of=x", token=t)) == "validation_failed"
    assert code(call("GET", "/dossiers/bad?as_of=x", token=t)) == "validation_failed"
    assert code(call("GET", "/dossiers/acme.test?as_of=x")) == "unauthenticated"


def test_values():
    t = imported()
    s, b = call("GET", f"/dossiers/acme.test/values?true_at=2025-06-01&as_of={T}", token=t)
    assert s == 200 and b["domain"] == "acme.test" and b["true_at"] == "2025-06-01" and b["as_of"] == T
    assert len(b["fields"]) == 8
    assert b["fields"]["ceo"] == {"value": None, "true_from": None, "citations": []}  # undated
    assert call("GET", "/dossiers/acme.test/values?true_at=2025-06-01", token=t)[1]["as_of"] == T
    for q in ("", "?true_at=", "?true_at=2025-6-1", "?true_at=2025-02-30", "?true_at=2025-06-01&as_of=",
              "?true_at=2025-06-01&as_of=nope"):
        assert code(call("GET", "/dossiers/acme.test/values" + q, token=t)) == "validation_failed", q
    assert code(call("GET", "/dossiers/acme.test/values?true_at=2025-06-01&as_of=2020-01-01T00:00:00Z", token=t)) == "not_found"
    assert code(call("GET", "/dossiers/nope.test/values?true_at=2025-06-01", token=t)) == "not_found"
    assert code(call("GET", "/dossiers/acme.test/values?true_at=2025-06-01")) == "unauthenticated"


def test_history_and_changes():
    t = imported()
    s, b = call("GET", "/dossiers/acme.test/history", token=t)
    assert s == 200 and b["domain"] == "acme.test" and len(b["fields"]) == 8
    assert b["fields"]["ceo"] == [{"type": "initial", "value": "Dana Ruiz", "true_from": None, "learned_at": T,
                                   "citations": [{"url": "https://a.test/1", "excerpt": "Acme CEO: Dana Ruiz.",
                                                  "provider": "nimble"}]}]
    assert b["fields"]["hq_city"] == []
    assert call("GET", "/changes", token=t) == (200, {"changes": [], "has_more": False})
    assert code(call("GET", "/dossiers/nope.test/history", token=t)) == "not_found"
    assert code(call("GET", "/dossiers/acme.test/history")) == "unauthenticated"
    assert code(call("GET", "/changes")) == "unauthenticated"
    assert code(call("GET", "/dossiers/acme.test/other", token=t)) in ("not_found", "validation_failed")


def test_feed_paging_and_json_whatever_accept_says():
    t = imported()
    # a build that finds nothing after the import: ceo disappears, one change
    assert call("POST", "/dossiers/acme.test/refresh", None, t, idem("r"))[0] == 202
    for _ in range(200):
        d = call("GET", "/dossiers/acme.test", token=t)[1]
        if d["state"] != "building":
            break
        time.sleep(0.1)
    feed = call("GET", "/changes", token=t)[1]
    if d["state"] == "ready":
        assert [(c["field"], c["type"], c["from"], c["to"]) for c in feed["changes"]] == [
            ("ceo", "change", "Dana Ruiz", None)]
        seq = feed["changes"][0]["seq"]
        assert seq > 0 and call("GET", f"/changes?since={seq}", token=t)[1] == {"changes": [], "has_more": False}
        assert call("GET", f"/changes?since={seq - 1}&limit=1", token=t)[1]["has_more"] is False
    else:
        assert feed == {"changes": [], "has_more": False}
    for q in ("since=-1", "since=x", "since=1.5", "limit=0", "limit=201", "limit=x"):
        assert code(call("GET", "/changes?" + q, token=t)) == "validation_failed", q
    assert call("GET", "/changes?since=99999999999999999999&limit=200", token=t)[0] == 200
    for path in ("/changes", "/dossiers/acme.test/history", "/dossiers/acme.test/values?true_at=2025-01-01"):
        req = urllib.request.Request(BASE + path, headers={"Accept": "text/html", "Authorization": "Bearer " + t})
        with urllib.request.urlopen(req, timeout=10) as r:
            assert r.headers["Content-Type"].startswith("application/json") and json.load(r)
    req = urllib.request.Request(BASE + "/dossiers/acme.test", headers={"Accept": "text/html"})
    with urllib.request.urlopen(req, timeout=10) as r:
        assert r.headers["Content-Type"].startswith("text/html")


def test_text_that_cannot_be_sent_is_refused_and_export_keeps_working():
    t = imported()
    before = call("GET", "/_test/export")
    bad = "x\ud800"
    account = {"email": "n@example.com", "password": "long enough", "display_name": "N"}
    for field, value in (("email", "\udc00s@example.com"), ("display_name", bad), ("password", "correct horse\ud800")):
        assert code(call("POST", "/auth/signup", dict(account, **{field: value}))) == "validation_failed", field
    user = {"id": "u9", "email": "u9@example.com", "password": "correct horse", "display_name": bad}
    assert code(call("POST", "/_test/reset", {"now": T, "users": [user]})) == "validation_failed"
    key = {"Idempotency-Key": "k\u00ff\u00fe"}            # sent as two bytes that are not UTF-8
    assert code(call("POST", "/dossiers", {"domain": "b.test"}, t, key)) == "validation_failed"
    for breaker in (lambda s: s["users"][0].update(display_name=bad),
                    lambda s: s["tokens"][0].update(user_id=[]),
                    lambda s: s["tokens"][0].update(user_id={}),
                    lambda s: s["dossiers"][0]["history"]["ceo"][0].update(value=bad),
                    lambda s: s["dossiers"][0]["builds"][0].update(extra=bad)):
        state = call("GET", "/_test/export")[1]
        breaker(state["state"])
        assert code(call("POST", "/_test/import", state)) == "validation_failed"
    assert call("GET", "/_test/export") == before
    # as before: text in a member the service does not read, and a key in valid UTF-8
    assert call("POST", "/dossiers", {"domain": "b.test", "note": bad}, t, idem("n"))[0] == 202
    assert call("POST", "/dossiers", {"domain": "c.test"}, t, {"Idempotency-Key": "\u00c3\u00a9"})[0] == 202
    assert call("GET", "/_test/export")[0] == 200
