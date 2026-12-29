"""Small client shared by the upgrade and restart tests."""
import json
import time
import urllib.error
import urllib.request

T1, T2, T3 = ("2026-03-01T09:00:00+00:00", "2026-04-15T09:00:00+00:00", "2026-05-20T09:00:00+00:00")
ADA = {"id": "u1", "email": "ada@example.com", "password": "correct horse", "display_name": "Ada"}
NAMES = ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total", "executives", "investors"]


def http(base, method, path, body=None, token=None, key=None, headers=None):
    h = dict(headers or {})
    if token:
        h["Authorization"] = "Bearer " + token
    if key:
        h["Idempotency-Key"] = key
    data = json.dumps(body).encode() if body is not None else None
    if data:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            b = r.read()
            return r.status, json.loads(b) if b else None
    except urllib.error.HTTPError as e:
        b = e.read()
        return e.code, json.loads(b) if b else None


def reset(base, now=T1):
    assert http(base, "POST", "/_test/reset", {"now": now, "users": [ADA]})[0] == 204
    return log_in(base)


def log_in(base):
    s, b = http(base, "POST", "/auth/login", {"email": ADA["email"], "password": ADA["password"]})
    assert s == 200, b
    return b["token"]


def ready(base, token, domain, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        d = http(base, "GET", "/dossiers/" + domain, token=token)[1]
        if d["state"] != "building":
            return d
        time.sleep(0.1)
    raise AssertionError("still building " + domain)


def create(base, token, domain, key):
    s, b = http(base, "POST", "/dossiers", {"domain": domain}, token, key)
    assert s in (200, 202), b
    return ready(base, token, domain)


def refresh(base, token, domain, key):
    s, b = http(base, "POST", f"/dossiers/{domain}/refresh", None, token, key)
    assert s == 202, b
    return ready(base, token, domain)


def export(base):
    s, b = http(base, "GET", "/_test/export")
    assert s == 200
    return b


def import_(base, state):
    return http(base, "POST", "/_test/import", state)


def all_reads(base, token):
    """Every read the service offers, at several times."""
    out = {"list": http(base, "GET", "/dossiers?limit=200", token=token),
           "changes": http(base, "GET", "/changes?limit=200", token=token)}
    since, pages = 0, []
    while True:
        s, page = http(base, "GET", f"/changes?since={since}&limit=3", token=token)
        pages.append(page)
        if not page["has_more"]:
            break
        since = page["changes"][-1]["seq"]
    out["changes paged"] = pages
    times = ["2026-03-01T08:59:59Z", T1, "2026-04-01T00:00:00%2B02:00", T2, T3, "2030-01-01T00:00:00Z"]
    for d in out["list"][1]["dossiers"]:
        dom = d["domain"]
        out[dom] = http(base, "GET", "/dossiers/" + dom, token=token)
        out[dom, "history"] = http(base, "GET", f"/dossiers/{dom}/history", token=token)
        for t in times:
            out[dom, t] = http(base, "GET", f"/dossiers/{dom}?as_of={t}", token=token)
            for date in ("2019-06-01", "2024-06-01", "2025-06-01", "2026-03-01", "2030-01-01"):
                out[dom, t, date] = http(base, "GET", f"/dossiers/{dom}/values?true_at={date}&as_of={t}", token=token)
    return out
