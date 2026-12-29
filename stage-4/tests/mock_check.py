"""Acceptance check against the mock web (not a pytest module).
usage: BASE_URL=... MOCK_URL=... MOCK_TOKEN=local-admin \
       python stage-4/tests/mock_check.py <corpus_dir> [plain|weather|ratelimit|delay] [epoch ...]
The expected candidates are computed here: every searchable or research-cited page of the
company, its browser text, run through support.py. key.json is not read."""
import json
import os
import sys
import time
import urllib.error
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


def expected(corpus, domain, epoch):
    data = json.load(open(os.path.join(corpus, domain + ".json")))
    cited = {e["url"] for e in data["research"]["nimble"].get(str(epoch), [])}
    want = set()
    by_url = {p["url"]: p for p in data["pages"] if epoch in p["epochs"]}
    queue = [p for p in by_url.values() if p.get("searchable", True) or p["url"] in cited]
    taken = {p["url"] for p in queue}
    for p in queue:   # grows: a copy's original is fetched and read too
        original = (p.get("lineage") or {}).get("canonical")
        if original in by_url and original not in taken and not p["lineage"].get("first_published_by"):
            taken.add(original)
            queue.append(by_url[original])
    for p in queue:
        if p["url"] in by_url:
            text = "Kind: x\n\n" + p["text"]
            want |= {(f, v, p["url"]) for f, v, _ in support.page_evidence(text, domain)}
            want |= {("executives", n, p["url"]) for _, n, _ in support.title_evidence(text, domain)}
            want |= {("investors", n, p["url"]) for n, _ in support.investor_evidence(text, domain)}
    return want


def run_build(domain, token, key):
    t0 = time.time()
    auth = {"Authorization": "Bearer " + token}
    s, b = http(BASE, "POST", "/dossiers", {"domain": domain}, dict(auth, **{"Idempotency-Key": key}))
    assert s == 202, (s, b)
    while True:
        s, d = http(BASE, "GET", "/dossiers/" + domain, headers=auth)
        if d["state"] != "building":
            return d, time.time() - t0
        if time.time() - t0 > 90:
            raise SystemExit("build timeout " + domain)
        time.sleep(0.1)


def main():
    corpus = sys.argv[1]
    mode = sys.argv[2] if len(sys.argv) > 2 else "plain"
    epochs = [int(e) for e in sys.argv[3:]] or [0]
    domains = sorted(f[:-5] for f in os.listdir(corpus) if f.endswith(".test.json"))
    bad = 0
    for epoch in epochs:
        for dom in domains:
            assert http(BASE, "POST", "/_test/reset", FIX)[0] == 204
            token = http(BASE, "POST", "/auth/login",
                         {"email": "a@example.com", "password": "correct horse"})[1]["token"]
            mock("POST", "/_mock/reset", {"epoch": epoch})
            if mode == "weather":
                mock("POST", "/_mock/weather", {"on": True})
            if mode == "ratelimit":
                mock("POST", "/_mock/faults", {"provider": "nimble", "mode": "rate_limit",
                                              "methods": ["search", "extract", "research"]})
            if mode == "delay":
                mock("POST", "/_mock/faults", {"provider": "nimble", "mode": "delay", "seconds": 0.95,
                                              "methods": ["search", "extract", "research"]})
            d, secs = run_build(dom, token, f"k-{dom}-{epoch}-{mode}")
            calls = mock("GET", "/_mock/log")[1]["calls"]
            got = {(f, c["value"], c["url"]) for f, v in d["fields"].items() for c in v["candidates"]}
            want = expected(corpus, dom, epoch)
            problems = []
            cost = sum(c["cost"] for c in calls)
            if cost > 80 or cost != d["spent_units"]:
                problems.append(f"spent {d['spent_units']} logged {cost}")
            bare = [c for c in calls if c["method"] == "search" and c["query"] == dom and c["status"] == 200]
            if len(bare) != 1:
                problems.append(f"{len(bare)} answered bare-domain searches")
            if d["state"] != "ready":
                problems.append("state " + d["state"])
            if mode in ("plain", "delay") and secs >= 10:
                problems.append(f"{secs:.1f}s")
            problems += [f"MISSING {x}" for x in sorted(want - got, key=str)]
            problems += [f"EXTRA {x}" for x in sorted(got - want, key=str)]
            read = {u for c in calls if c["method"] == "extract" and c["status"] == 200 for u in c["urls"]}
            searches = sum(c["method"] == "search" and c["status"] == 200 for c in calls)
            renders = sum(c["method"] == "extract" and c["cost"] == 3 for c in calls)
            print(f"e{epoch} {dom}: {secs:.1f}s units={cost} searches={searches} read={len(read)} "
                  f"renders={renders} candidates={len(got)}/{len(want)}", flush=True)
            for p in problems:
                print("   PROBLEM:", p)
            bad += bool(problems)
    print("builds with problems:", bad)


if __name__ == "__main__":
    main()
