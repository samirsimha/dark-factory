"""Browser tests against a running service and the mock web.

BASE_URL (service) and MOCK_URL (mock, admin token MOCK_TOKEN) must be set, and Playwright
installed; otherwise these are skipped. With S1_URL (a running stage 1 service on the same
mock) the upgrade test uses a real stage 1; without it, a stage 1 shaped export."""
import json
import os
import re
import time

import pytest

import mock_check as m
import rules  # noqa: E402  (mock_check puts the stage folder on the path)

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
pytestmark = pytest.mark.skipif(not os.environ.get("MOCK_URL"), reason="MOCK_URL not set")

BASE = m.BASE
S1 = os.environ.get("S1_URL")
NAMES = ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"]
DOM = "tidemark-energy.test"
ALL = ["search", "extract", "research"]


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser):
    context = browser.new_context()
    p = context.new_page()
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    yield p
    context.close()
    assert not errors


@pytest.fixture
def token():
    assert m.http(BASE, "POST", "/_test/reset", m.FIX)[0] == 204  # cancels old builds
    m.mock("POST", "/_mock/reset", {"epoch": 0})
    yield m.http(BASE, "POST", "/auth/login", {"email": "a@example.com", "password": "correct horse"})[1]["token"]
    m.mock("POST", "/_mock/reset", {"epoch": 0})


def delay(seconds):
    m.mock("POST", "/_mock/faults", {"provider": "nimble", "mode": "delay", "seconds": seconds, "methods": ALL})


def research_runs():
    return sum(c["method"] == "research" for c in m.mock("GET", "/_mock/log")[1]["calls"])


def login(page, path="/"):
    page.goto(BASE + path)
    page.get_by_test_id("login-email").fill("a@example.com")
    page.get_by_test_id("login-password").fill("correct horse")
    page.get_by_test_id("login-submit").click()
    expect(page.get_by_test_id("current-user")).to_contain_text("A")


def empty_fields():
    return {f: {"value": None, "status": "unknown", "citations": [], "candidates": []} for f in NAMES}


def cand(value, url, **kw):
    c = {"value": value, "url": url, "excerpt": "Stated here.", "provider": "nimble", "kind": None,
         "published_at": None, "retrieved_at": m.FIX["now"], "selected": True}
    return dict(c, **kw)


def field(*cands):
    top = cands[0]
    return {"value": top["value"], "citations": [], "candidates": list(cands),
            "status": "known" if len({c["value"] for c in cands}) == 1 else "contested"}


def as_older(export):
    """An export without the stage 3 marks, to carry dossiers in an earlier stage's shape."""
    for k in ("stage", "feed", "feed_seq"):
        export["state"].pop(k, None)
    return export


def import_dossiers(*dossiers):
    """Replace the dossiers, keeping accounts and tokens. dossiers: (domain, fields)."""
    state = as_older(m.http(BASE, "GET", "/_test/export")[1])
    state["state"]["dossiers"] = [
        {"dossier_id": f"d_{i + 1}", "domain": d, "state": "ready", "fields": f,
         "researched_at": m.FIX["now"], "spent_units": 7} for i, (d, f) in enumerate(dossiers)]
    state["state"]["dossier_seq"] = len(dossiers)
    assert m.http(BASE, "POST", "/_test/import", state)[0] == 204


def with_ceo(name):
    fields = empty_fields()
    fields["ceo"] = field(cand(name, "https://a.test/1"))
    return fields


def test_signup_login_logout_and_return(page, token):
    tid = page.get_by_test_id
    page.goto(BASE + "/signup")
    expect(tid("auth-error")).to_have_count(0)
    tid("signup-email").fill("new@example.com")
    tid("signup-password").fill("short")
    tid("signup-display-name").fill("Newcomer")
    tid("signup-submit").click()
    expect(tid("auth-error")).to_be_visible()
    tid("signup-password").fill("long enough password")
    tid("signup-submit").click()
    expect(tid("current-user")).to_contain_text("Newcomer")
    tid("logout-button").click()
    expect(tid("current-user")).to_have_count(0)
    page.goto(BASE + "/contested")
    expect(page).to_have_url(re.compile(r"/login\?next=%2Fcontested"))
    tid("login-email").fill("new@example.com")
    tid("login-password").fill("long enough password")
    tid("login-submit").click()
    expect(tid("empty-contested")).to_be_visible()


def test_routes_test_ids_and_presence_rules(page, token):
    tid = page.get_by_test_id
    login(page)
    expect(tid("empty-dossiers")).to_be_visible()
    expect(tid("dossier-list")).to_have_count(0)
    tid("research-domain").fill("WWW.Tidemark-Energy.test.")
    tid("research-submit").click()
    expect(page).to_have_url(f"{BASE}/dossiers/{DOM}")
    expect(tid("dossier-state")).to_have_text("ready", use_inner_text=False)
    assert tid("dossier-domain").text_content() == DOM
    doc = m.http(BASE, "GET", "/dossiers/" + DOM, headers={"Authorization": "Bearer " + token})[1]
    expect(tid("dossier-spent")).to_have_attribute("data-units", str(doc["spent_units"]))
    expect(tid("dossier-researched-at")).to_be_visible()
    order = page.locator("[data-testid^='field-'][data-status]").evaluate_all("n => n.map(e => e.dataset.testid)")
    assert order == ["field-" + f for f in NAMES]
    for name, f in ((n, doc["fields"][n]) for n in NAMES):   # executives takes no test id
        expect(tid("field-" + name)).to_have_attribute("data-status", f["status"])
        expect(tid("field-contested-" + name)).to_have_count(int(f["status"] == "contested"))
        if f["value"] is None:
            expect(tid("field-value-" + name)).to_have_count(0)
        else:
            expect(tid("field-value-" + name)).to_have_attribute("data-value", str(f["value"]))
        for n, c in enumerate(f["citations"], 1):
            cite = tid(f"citation-{name}-{n}")
            expect(cite).to_contain_text(c["excerpt"])
            expect(cite).to_have_attribute("data-provider", c["provider"])
            expect(cite.locator("a")).to_have_attribute("href", c["url"])
    tid("dossier-evidence-link").click()
    for name, f in ((n, doc["fields"][n]) for n in NAMES):   # executives takes no test id
        expect(tid("evidence-" + name)).to_be_visible()
        expect(tid("evidence-empty-" + name)).to_have_count(int(not f["candidates"]))
        for n, c in enumerate(f["candidates"], 1):
            node = tid(f"candidate-{name}-{n}")
            for attr, want in (("value", c["value"]), ("provider", c["provider"]), ("kind", c["kind"] or ""),
                               ("url", c["url"]), ("published-at", c["published_at"] or ""),
                               ("selected", "true" if c["selected"] else "false")):
                expect(node).to_have_attribute("data-" + attr, str(want))
    contested = [f for f in NAMES if doc["fields"][f]["status"] == "contested"]
    assert contested
    page.goto(BASE + "/contested")
    for name in contested:
        item = tid(f"contested-item-{DOM}-{name}")
        expect(item).to_have_attribute("data-value", str(doc["fields"][name]["value"]))
        expect(item).to_have_attribute("href", f"/dossiers/{DOM}/evidence")
    page.goto(BASE + "/")
    item = tid("dossier-item-" + DOM)
    expect(item).to_have_attribute("data-state", "ready")
    expect(item).to_contain_text(doc["fields"]["legal_name"]["value"])
    tid("dossier-search").fill("no such company")
    expect(tid("empty-dossiers")).to_be_visible()
    for path in ("/dossiers/missing.test", "/dossiers/not_a_domain", "/dossiers/missing.test/evidence"):
        page.goto(BASE + path)
        expect(tid("dossier-not-found")).to_be_visible()
        expect(tid("field-ceo")).to_have_count(0)


def test_existing_domain_opens_without_a_build(page, token):
    login(page)
    m.run_build(DOM, token, "other-client")
    page.get_by_test_id("research-domain").fill(DOM)
    page.get_by_test_id("research-submit").click()
    expect(page.get_by_test_id("dossier-state")).to_have_text("ready")
    assert research_runs() == 1


def test_refused_research(page, token):
    login(page)
    page.get_by_test_id("research-domain").fill("not a domain")
    page.get_by_test_id("research-submit").click()
    expect(page.get_by_test_id("research-error")).to_be_visible()
    expect(page.get_by_test_id("research-uncertain")).to_have_count(0)


def hold_reads(page, domain, count):
    """Keep each dossier read's answer, as of when it was sent, until the test releases it."""
    held = []
    def handler(route):
        if route.request.resource_type != "fetch" or len(held) >= count:
            return route.fallback()
        held.append((route, route.fetch()))
    page.route(f"**/dossiers/{domain}", handler)
    return held


def until(page, condition, seconds=30):
    end = time.time() + seconds
    while not condition():
        assert time.time() < end, "condition not met"
        page.wait_for_timeout(50)


def test_latest_read_wins(page, token):
    login(page)
    import_dossiers((DOM, with_ceo("First Person")))
    page.goto(f"{BASE}/dossiers/{DOM}")
    value = page.get_by_test_id("field-value-ceo")
    expect(value).to_have_text("First Person")
    held = hold_reads(page, DOM, 2)
    import_dossiers((DOM, with_ceo("Older Read")))
    page.get_by_test_id("dossier-reload").click()
    until(page, lambda: len(held) == 1)
    import_dossiers((DOM, with_ceo("Newer Read")))
    page.get_by_test_id("dossier-reload").click()
    until(page, lambda: len(held) == 2)
    for route, response in reversed(held):
        route.fulfill(response=response)
        page.wait_for_timeout(300)
    expect(value).to_have_text("Newer Read")


def test_a_read_from_before_a_refresh_does_not_stop_the_wait(page, token):
    login(page)
    m.run_build(DOM, token, "k1")
    page.goto(f"{BASE}/dossiers/{DOM}")
    expect(page.get_by_test_id("dossier-state")).to_have_text("ready")
    held = hold_reads(page, DOM, 1)
    page.get_by_test_id("dossier-reload").click()
    until(page, lambda: len(held) == 1)
    delay(3)
    page.get_by_test_id("dossier-refresh").click()
    expect(page.get_by_test_id("dossier-state")).to_have_text("building")
    held[0][0].fulfill(response=held[0][1])
    page.wait_for_timeout(500)
    expect(page.get_by_test_id("dossier-state")).to_have_text("building")
    expect(page.get_by_test_id("dossier-state")).to_have_text("ready", timeout=40000)


def test_follows_a_build_another_client_started(page, token):
    login(page)
    m.run_build(DOM, token, "k1")
    page.goto(f"{BASE}/dossiers/{DOM}")
    expect(page.get_by_test_id("dossier-state")).to_have_text("ready")
    delay(3)
    headers = {"Authorization": "Bearer " + token, "Idempotency-Key": "theirs"}
    assert m.http(BASE, "POST", f"/dossiers/{DOM}/refresh", headers=headers)[0] == 202
    page.get_by_test_id("dossier-refresh").click()
    expect(page.get_by_test_id("dossier-state")).to_have_text("building")
    expect(page.get_by_test_id("dossier-state")).to_have_text("ready", timeout=40000)
    assert research_runs() == 2  # the first build and theirs


def lose(page, pattern, commit, keys, service=None):
    """Drop the response to each POST, before or after the service has handled it."""
    def handler(route):
        if route.request.method != "POST":
            return route.fallback()
        keys.append((route.request.headers["idempotency-key"], route.request.post_data))
        if commit:
            route.fetch(url=route.request.url.replace(BASE, service or BASE))
        return route.abort()
    page.route(pattern, handler)


@pytest.mark.parametrize("commit", [False, True])
def test_lost_research_response(page, token, commit):
    tid = page.get_by_test_id
    login(page)
    keys = []
    lose(page, "**/dossiers", commit, keys)
    tid("research-domain").fill(DOM)
    tid("research-submit").click()
    expect(tid("research-uncertain")).not_to_be_empty()
    expect(tid("research-error")).to_have_count(0)
    page.unroute("**/dossiers")
    page.on("request", lambda r: r.method == "POST" and keys.append(
        (r.headers.get("idempotency-key"), r.post_data)))
    tid("research-submit").click()
    expect(tid("dossier-state")).to_have_text("ready", timeout=30000)
    expect(tid("research-uncertain")).to_have_count(0)
    assert keys[0] == keys[-1] and research_runs() == 1


@pytest.mark.parametrize("commit", [False, True])
def test_lost_refresh_response(page, token, commit):
    tid = page.get_by_test_id
    login(page)
    m.run_build(DOM, token, "k1")
    page.goto(f"{BASE}/dossiers/{DOM}")
    expect(tid("dossier-state")).to_have_text("ready")
    keys = []
    lose(page, "**/refresh", commit, keys)
    tid("dossier-refresh").click()
    expect(tid("refresh-uncertain")).not_to_be_empty()
    expect(tid("refresh-error")).to_have_count(0)
    page.unroute("**/refresh")
    page.on("request", lambda r: r.method == "POST" and keys.append(
        (r.headers.get("idempotency-key"), r.post_data)))
    tid("dossier-refresh").click()
    expect(tid("refresh-uncertain")).to_have_count(0)
    expect(tid("dossier-state")).to_have_text("ready", timeout=30000)
    page.wait_for_timeout(500)
    assert keys[0] == keys[-1] and research_runs() == 2


def as_stage1(export):
    """The stage 1 shape of an export: no candidates, no evidence."""
    as_older(export)
    for d in export["state"]["dossiers"]:
        d.pop("evidence", None)
        d["fields"].pop("executives", None)
        for f in d["fields"].values():
            f.pop("candidates", None)
            f["status"] = "unknown" if f["value"] is None else "known"
    return export


def test_upgrade_with_an_open_browser(page, token):
    tid = page.get_by_test_id
    old = S1 or BASE
    if S1:
        assert m.http(S1, "POST", "/_test/reset", m.FIX)[0] == 204

    def to_old(route):
        request = route.request
        if "text/html" in request.headers.get("accept", "") or "/ui/" in request.url:
            return route.continue_()
        return route.fulfill(response=route.fetch(url=request.url.replace(BASE, old)))

    page.route("**/*", to_old)
    login(page)
    tid("research-domain").fill(DOM)
    tid("research-submit").click()
    expect(tid("dossier-state")).to_have_text("ready", timeout=30000)
    keys = []
    lose(page, "**/refresh", True, keys, old)
    tid("dossier-refresh").click()
    expect(tid("refresh-uncertain")).to_be_visible()
    page.wait_for_timeout(1500)
    export = m.http(old, "GET", "/_test/export")[1]
    if not S1:
        export = as_stage1(export)
    assert m.http(BASE, "POST", "/_test/import", export)[0] == 204
    page.unroute("**/refresh")
    page.unroute("**/*")
    runs = research_runs()
    tid("dossier-refresh").click()
    expect(tid("refresh-uncertain")).to_have_count(0)
    expect(tid("current-user")).to_contain_text("A")
    expect(tid("dossier-state")).to_have_text("ready")
    expect(tid("field-value-legal_name")).to_be_visible()
    assert research_runs() == runs
    page.get_by_role("link", name="Dossiers", exact=True).click()
    expect(tid("dossier-item-" + DOM)).to_be_visible()


def test_more_than_200_dossiers(page, token):
    fields = empty_fields()
    fields["ceo"] = field(cand("A One", "https://a.test/1"), cand("B Two", "https://a.test/2", selected=False))
    domains = [f"c{i:03d}.test" for i in range(205)]
    import_dossiers(*[(d, empty_fields()) for d in domains[:-1]], (domains[-1], fields))
    login(page)
    expect(page.locator("[data-testid^='dossier-item-']")).to_have_count(205)
    assert page.locator("[data-testid^='dossier-item-']").evaluate_all(
        "n => n.map(e => e.dataset.testid)") == ["dossier-item-" + d for d in domains]
    page.goto(BASE + "/contested")
    expect(page.get_by_test_id(f"contested-item-{domains[-1]}-ceo")).to_contain_text("B Two", timeout=30000)


def test_markup_in_page_data_is_text(page, token):
    nasty = '<img src=x onerror="window.pwned=1"><b>bold</b>'
    fields = empty_fields()
    fields["ceo"] = field(cand(nasty, "javascript:window.pwned=2", excerpt=nasty))
    fields["ceo"]["citations"] = []
    import_dossiers((DOM, fields))
    login(page)
    page.goto(f"{BASE}/dossiers/{DOM}")
    expect(page.get_by_test_id("field-value-ceo")).to_have_text(nasty)
    expect(page.get_by_test_id("citation-ceo-1")).to_contain_text(nasty)
    expect(page.get_by_test_id("citation-ceo-1").locator("a")).not_to_have_attribute("href", re.compile("."))
    page.goto(f"{BASE}/dossiers/{DOM}/evidence")
    expect(page.get_by_test_id("candidate-ceo-1")).to_contain_text(nasty)
    assert page.evaluate("window.pwned") is None
    assert page.locator("main img, main b b").count() == 0


def test_shared_route_is_json_without_html_accept(token):
    import urllib.request
    m.run_build(DOM, token, "k1")
    for accept, kind in (("application/json", "application/json"), ("*/*", "application/json"),
                         ("text/html,application/xhtml+xml", "text/html")):
        req = urllib.request.Request(f"{BASE}/dossiers/{DOM}", headers={
            "Accept": accept, "Authorization": "Bearer " + token})
        with urllib.request.urlopen(req) as r:
            assert r.headers["Content-Type"].startswith(kind)
            assert r.headers["Vary"] == "Accept" and r.headers["Cache-Control"] == "no-store"
            json.loads(r.read()) if kind == "application/json" else r.read()


# ---------------------------------------------------------------- executives (stage 3)

def import_executives(domain, people, investors=()):
    """A dossier whose one build found `people`: (title, name, url), and `investors`: (name, url)."""
    cands = [{"title": t, "value": n, "url": u, "excerpt": f"{n} is the {t.upper()}.", "provider": "nimble",
              "kind": None, "published_at": None, "retrieved_at": m.FIX["now"], "true_from": None,
              "learned_at": m.FIX["now"], "origin": rules.host_of(u)} for t, n, u in people]
    fields = {name: rules.unknown_field() for name in rules.ALL_FIELDS}
    fields["executives"] = rules.executives_result(cands)
    if cands:
        fields["executives"]["learned_at"] = m.FIX["now"]
    money = [{"value": n, "url": u, "excerpt": f"{n} invested.", "provider": "nimble", "kind": "filing",
              "published_at": None, "retrieved_at": m.FIX["now"], "true_from": None,
              "learned_at": m.FIX["now"], "origin": rules.host_of(u)} for n, u in investors]
    fields["investors"] = rules.investors_result(money)
    if money:
        fields["investors"]["learned_at"] = m.FIX["now"]
    build = {"time": m.FIX["now"], "outcome": "ready", "units": 7, "fields": fields, "versions": [],
             "pages": [], "claims": []}
    state = m.http(BASE, "GET", "/_test/export")[1]
    state["state"].update(dossier_seq=1, feed=[], feed_seq=0, dossiers=[{
        "dossier_id": "d_1", "domain": domain, "state": "ready", "fields": fields, "researched_at": m.FIX["now"],
        "spent_units": 7, "evidence": {"pages": [], "claims": []}, "builds": [build], "history": {n: [] for n in rules.ALL_FIELDS}, "earlier_units": 0}])
    assert m.http(BASE, "POST", "/_test/import", state)[0] == 204


def executives_section(page):
    section = page.get_by_role("region", name="Executives")
    expect(section).to_be_visible()
    expect(section.locator("[data-testid]")).to_have_count(0)
    assert section.get_attribute("data-testid") is None
    return section


def test_executives_known_and_contested(page, token):
    login(page)
    import_executives(DOM, [("cto", "Ben Okafor", "https://a.test/cto"), ("cfo", "Ana Silva", "https://a.test/cfo"),
                            ("cfo", "Mia Chen", "https://b.test/cfo")])
    page.goto(f"{BASE}/dossiers/{DOM}")
    section = executives_section(page)
    cards = section.get_by_role("article")
    expect(cards).to_have_count(2)
    expect(cards.nth(0)).to_contain_text("Chief financial officer")
    expect(cards.nth(0)).to_contain_text("Ana Silva")
    expect(cards.nth(0)).to_contain_text("Sources disagree. Also reported: Mia Chen.")
    expect(cards.nth(0).locator("figure")).to_have_count(1)
    expect(cards.nth(0).locator("a")).to_have_attribute("href", "https://a.test/cfo")
    expect(cards.nth(1)).to_contain_text("Chief technology officer")
    expect(cards.nth(1)).to_contain_text("Known")
    expect(section).not_to_contain_text("Chief operating officer")
    # the counts, the evidence screen and /contested stay on the six fields
    expect(page.get_by_text("0 known · 0 contested · 6 unknown")).to_be_visible()
    page.get_by_test_id("dossier-evidence-link").click()
    expect(page.get_by_test_id("evidence-ceo")).to_be_visible()
    expect(page.get_by_text("Ana Silva")).to_have_count(0)
    page.goto(BASE + "/contested")
    expect(page.get_by_test_id("empty-contested")).to_be_visible()


def test_executives_unknown_and_imported_from_stage_2(page, token):
    login(page)
    import_executives(DOM, [])
    page.goto(f"{BASE}/dossiers/{DOM}")
    expect(executives_section(page)).to_contain_text("No chief financial, operating or technology officer was found.")
    import_dossiers((DOM, with_ceo("Dana Ruiz")))      # a stage 2 export's shape
    page.get_by_test_id("dossier-reload").click()
    expect(page.get_by_test_id("field-value-ceo")).to_have_text("Dana Ruiz")
    expect(executives_section(page)).to_contain_text("was found.")


def test_executives_long_names_do_not_scroll_sideways(page, token):
    page.set_viewport_size({"width": 375, "height": 800})
    login(page)
    long = "Maximiliana" + "bartholomew" * 8 + " Featherstonehaugh" + "worthington" * 6
    import_executives(DOM, [("cfo", long, "https://" + "very-long-host-name-" * 3 + ".test/x"),
                            ("cfo", long + "son", "https://a.test/y")])
    page.goto(f"{BASE}/dossiers/{DOM}")
    expect(executives_section(page)).to_contain_text(long)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")


def investors_section(page):
    section = page.get_by_role("region", name="Investors")
    expect(section).to_be_visible()
    expect(section.locator("[data-testid]")).to_have_count(0)
    assert section.get_attribute("data-testid") is None
    return section


def test_investors_known_and_unknown(page, token):
    login(page)
    import_executives(DOM, [], [("Northwind Ventures", "https://a.test/x"), ("Bluebird Capital", "https://b.test/y")])
    page.goto(f"{BASE}/dossiers/{DOM}")
    cards = investors_section(page).get_by_role("article")
    expect(cards).to_have_count(2)
    expect(cards.nth(0)).to_contain_text("Bluebird Capital")
    expect(cards.nth(0).locator("a")).to_have_attribute("href", "https://b.test/y")
    expect(page.get_by_text("0 known · 0 contested · 6 unknown")).to_be_visible()
    page.goto(BASE + "/contested")
    expect(page.get_by_test_id("empty-contested")).to_be_visible()
    import_executives(DOM, [])
    page.goto(f"{BASE}/dossiers/{DOM}")
    expect(investors_section(page)).to_contain_text("No investor is confirmed")


def test_investors_long_names_do_not_scroll_sideways(page, token):
    page.set_viewport_size({"width": 375, "height": 800})
    login(page)
    long = "Maximiliana" + "bartholomew" * 8 + " Featherstonehaugh" + "worthington" * 6 + " Capital"
    import_executives(DOM, [], [(long, "https://" + "very-long-host-name-" * 3 + ".test/x")])
    page.goto(f"{BASE}/dossiers/{DOM}")
    expect(investors_section(page)).to_contain_text(long)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
