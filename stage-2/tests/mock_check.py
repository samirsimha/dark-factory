"""Acceptance check against the mock web (not a pytest module).
usage: BASE_URL=http://localhost:8000 MOCK_URL=http://localhost:8080 MOCK_TOKEN=local-admin \
       python stage-1/tests/mock_check.py <corpus_dir>"""
import json
import os
import re
import sys
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import support  # noqa: E402

BASE = os.environ.get("BASE_URL", "http://localhost:8000")
MOCK = os.environ.get("MOCK_URL", "http://localhost:8080")
TOK = os.environ.get("MOCK_TOKEN", "local-admin")
FIX = {"now": "2026-03-01T09:00:00+00:00", "users": [
    {"id": "u1", "email": "a@example.com", "password": "correct horse", "display_name": "A"}]}


def http(base, method, path, body=None, headers=None):
    h = dict(headers or {})
    data = json.dumps(body).encode() if body is not None else None
    if data:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            b = r.read()
            return r.status, json.loads(b) if b else None
    except urllib.error.HTTPError as e:
        b = e.read()
        return e.code, json.loads(b) if b else None


def mock(method, path, body=None):
    return http(MOCK, method, path, body, {"X-Mock-Admin": TOK})


def run_build(domain, token, key):
    t0 = time.time()
    s, b = http(BASE, "POST", "/dossiers", {"domain": domain}, {"Authorization": "Bearer " + token, "Idempotency-Key": key})
    assert s in (200, 202), (s, b)
    while True:
        s, d = http(BASE, "GET", "/dossiers/" + domain, headers={"Authorization": "Bearer " + token})
        if d["state"] != "building":
            return d, time.time() - t0
        if time.time() - t0 > 30:
            raise SystemExit("build timeout " + domain)
        time.sleep(0.1)


def check(domain, d, secs, log, problems):
    calls = log["calls"]
    cost = sum(c["cost"] for c in calls)
    if cost > 80:
        problems.append(f"cost {cost} > 80")
    if d["spent_units"] != cost:
        problems.append(f"spent_units {d['spent_units']} != logged {cost}")
    dq = [c for c in calls if c["method"] == "search" and c["query"] == domain and c["status"] == 200]
    if len(dq) != 1:
        problems.append(f"{len(dq)} successful domain-query searches")
    if any(c["provider"] != "nimble" for c in calls):
        problems.append("non-nimble call")
    if any(c.get("render") for c in calls):
        problems.append("render used")
    served = {}
    for c in calls:
        for s in c.get("served", []):
            if s.get("url"):
                served.setdefault(s["url"], []).append(s["text"])
    for f, v in d["fields"].items():
        assert (v["status"] == "known") == (v["value"] is not None)
        for c in v["citations"]:
            texts = served.get(c["url"], [])
            ok = False
            for t in texts:
                _, prose = support.parse_page(t)
                if c["excerpt"] in support.collapse(prose):
                    ok = True
            if not ok:
                problems.append(f"citation not in served prose: {f} {c['url']}")
            if not support.supports(c["excerpt"], f, v["value"], domain):
                problems.append(f"citation does not support: {f}")
    if d["state"] != "ready":
        problems.append("state " + d["state"])
    if secs >= 10:
        problems.append(f"{secs:.1f}s")


def main():
    corpus = sys.argv[1]
    domains = sorted(f[:-5] for f in os.listdir(corpus) if f.endswith(".test.json"))
    assert http(BASE, "POST", "/_test/reset", FIX)[0] == 204
    token = http(BASE, "POST", "/auth/login", {"email": "a@example.com", "password": "correct horse"})[1]["token"]
    bad = 0
    for dom in domains:
        mock("POST", "/_mock/reset", {"epoch": 0})
        d, secs = run_build(dom, token, "k-" + dom)
        log = mock("GET", "/_mock/log")[1]
        problems = []
        check(dom, d, secs, log, problems)
        known = {f: v["value"] for f, v in d["fields"].items() if v["status"] == "known"}
        print(f"{dom}: {d['state']} {secs:.1f}s spent={d['spent_units']} calls={len(log['calls'])} known={known}")
        for p in problems:
            print("   PROBLEM:", p)
        bad += bool(problems)
    print("companies with problems:", bad)


main()
