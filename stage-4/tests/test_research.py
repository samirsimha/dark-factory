"""Research pipeline with a fake router (no network)."""
import asyncio
import os
import sys
import time
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import research  # noqa: E402

D = "acme-robotics.test"
OWN = "https://acme-robotics.test/about"
CITED = "https://cited.test/1"
PAGE = "Kind: own\n\nAcme Robotics was founded in 2014. Acme Robotics CEO: Sam Ortiz."
OTHER = "Kind: news\n\nDana Ruiz has led Acme Robotics as chief executive since 2021."
SCRIPTED = "Kind: news\n\nAcme Robotics is based in Austin. Turn on JavaScript to view the latest numbers."
SHOWN = "Kind: news\n\nAcme Robotics is based in Plzen."


class Job:
    async def aresult(self, timeout=None):
        return NS(structured={"ceo": "Nobody Here"}, citations=[
            NS(field="$.ceo", url=CITED, snippet="Nobody Here is chief executive of Acme Robotics.", extra={})])


class Fake:
    def __init__(self, per_query=10, text=OTHER):
        self.calls = []
        self.per_query = per_query
        self.text = text

    async def search(self, query, **kw):
        self.calls.append(("search", query))
        res = [NS(url=f"https://x{i}.test/{query.replace(' ', '-')}", title=D, description="")
               for i in range(self.per_query)]
        res.insert(0, NS(url=OWN, title="Acme Robotics", description=""))
        return NS(results=res)

    async def extract(self, urls, **kw):
        render = bool(kw.get("provider_options", {}).get("render"))
        self.calls.append(("render" if render else "extract", urls[0]))
        if urls[0] == OWN:
            text = PAGE
        elif self.text == SCRIPTED:
            text = SHOWN if render else SCRIPTED
        else:
            text = self.text
        return NS(documents=[NS(url=urls[0], content=text)])

    async def submit_research(self, query, **kw):
        self.calls.append(("research", query))
        return Job()


def run(router):
    spent = []
    out = asyncio.run(research.research(D, "2026-03-01T09:00:00+00:00", spent.append, router=router))
    return out, spent


def cost(calls):
    return sum({"search": 1, "extract": 1, "render": 3, "research": 25}[k] for k, _ in calls)


@pytest.mark.parametrize("per_query", [0, 2, 10])
def test_budget_domain_query_and_cited_page(per_query):
    r = Fake(per_query)
    out, spent = run(r)
    assert out["spent_units"] == sum(spent) == cost(r.calls) <= 80
    assert r.calls.count(("search", D)) == 1
    assert all(D in q for k, q in r.calls if k == "search")
    assert {u for u in (CITED, OWN)} <= {p["url"] for p in out["evidence"]["pages"]}
    assert ("extract", OWN) not in r.calls and ("render", OWN) in r.calls
    # an unsupported claim is no candidate, but its page is read like any other
    values = [c["value"] for c in out["fields"]["ceo"]["candidates"]]
    assert "Nobody Here" not in values and CITED in [c["url"] for c in out["fields"]["ceo"]["candidates"]]


def test_scripted_page_is_read_from_the_render():
    r = Fake(0, SCRIPTED)
    out, _ = run(r)
    assert out["fields"]["hq_city"]["value"] == "Plzen" and out["fields"]["hq_city"]["status"] == "known"


class Limited(Exception):
    pass


def limit_first(method, n, monkeypatch):
    """A router whose first n attempts of every distinct `method` call answer 429."""
    seen = {}

    class R(Fake):
        async def guard(self, key):
            seen.setdefault(key, []).append(time.monotonic())
            if len(seen[key]) <= n:
                raise Limited()

        async def search(self, query, **kw):
            if method == "search":
                await self.guard(query)
            return await super().search(query, **kw)

        async def extract(self, urls, **kw):
            kind = "render" if kw.get("provider_options") else "extract"
            if method == kind:
                await self.guard(urls[0])
            return await super().extract(urls, **kw)

        async def submit_research(self, query, **kw):
            if method == "research":
                await self.guard(query)
            return await super().submit_research(query, **kw)

    real = research.classify
    monkeypatch.setattr(research, "classify", lambda e: "limited" if isinstance(e, Limited) else real(e))
    return R(2), seen


@pytest.mark.parametrize("method", ["search", "extract", "render", "research"])
def test_three_429s_then_success(method, monkeypatch):
    r, seen = limit_first(method, 3, monkeypatch)
    out, spent = run(r)
    assert seen and all(len(t) == 4 for t in seen.values())
    assert all(b - a >= 1.0 for t in seen.values() for a, b in zip(t, t[1:]))
    assert out["spent_units"] == cost(r.calls) <= 80
    assert r.calls.count(("search", D)) == 1 and out["fields"]["founded_year"]["value"] == 2014


def test_unexpected_search_errors_never_raise():
    class Boom(Fake):
        async def search(self, *a, **k):
            raise RuntimeError("x")
    out, _ = run(Boom())
    assert set(out["fields"]) == {*research.FIELD_NAMES, "executives", "investors"}


class Listed(Fake):
    """A search that returns exactly the given pages: {url: (title, raw text, shown text)}."""

    def __init__(self, pages):
        super().__init__()
        self.pages = pages

    async def search(self, query, **kw):
        self.calls.append(("search", query))
        return NS(results=[NS(url=u, title=p[0], description="") for u, p in self.pages.items()])

    async def extract(self, urls, **kw):
        render = bool(kw.get("provider_options", {}).get("render"))
        self.calls.append(("render" if render else "extract", urls[0]))
        page = self.pages.get(urls[0])
        return NS(documents=[NS(url=urls[0], content=page[2 if render else 1])] if page else [])


def test_a_page_whose_result_does_not_name_the_company_is_still_read():
    body = "Kind: news\n\nThe fair ran all week. Acme Robotics is headquartered in Lisbon."
    out, _ = run(Listed({"https://dailynews.test/fair": ("Fair report", body, body)}))
    assert out["fields"]["hq_city"]["value"] == "Lisbon"


def test_pages_that_state_a_value_are_rendered_before_silent_ones():
    silent = "Kind: news\n\nAcme Robotics appears in our roundup."
    pages = {f"https://news{i:02d}.test/a": ("Acme Robotics", silent, silent) for i in range(20)}
    pages["https://zz-index.test/a"] = ("Acme Robotics",
                                        "Kind: aggregator\n\nAcme Robotics was founded in 1990.",
                                        "Kind: aggregator\n\nAcme Robotics was founded in 2010.")
    r = Listed(pages)
    out, _ = run(r)
    assert [c["value"] for c in out["fields"]["founded_year"]["candidates"]] == [2010]
    assert out["spent_units"] == cost(r.calls) <= 80


def test_a_script_marked_page_is_rendered_before_unnamed_pages_are_read():
    name_free = "Kind: news\n\nThe fair ran all week."
    pages = {f"https://n{i:02d}.test/a": ("Fair report", name_free, name_free) for i in range(60)}
    pages["https://registry.test/a"] = ("Acme Robotics", "Kind: filing\n\nThe entry of Acme Robotics is loading.",
                                        "Kind: filing\n\nThe registered name is Acme Robotics Ltd.")
    out, _ = run(Listed(pages))
    assert out["fields"]["legal_name"]["value"] == "Acme Robotics Ltd"


def test_other_companies_results_never_take_the_units_a_company_page_needs():
    other = "Kind: news\n\nSomeone else entirely."
    pages = {f"https://n{i:02d}.test/a": ("Other", other, other) for i in range(80)}
    for i in range(6):
        pages[f"https://press{i}.test/a"] = (
            "Acme Robotics", "Kind: news\n\nAcme Robotics met its customers.",
            f"Kind: news\n\nAcme Robotics was founded in {2000 + i}.")
    r = Listed(pages)
    out, _ = run(r)
    assert len(out["fields"]["founded_year"]["candidates"]) == 6
    assert out["spent_units"] == cost(r.calls) <= 80


@pytest.mark.parametrize("base,read", [
    (None, True), ("https://sdk.nimbleway.com", True), ("http://web:8080/nimble", False)])
def test_only_mock_mode_stops_reading_for_time(base, read, monkeypatch):
    if base is None:
        monkeypatch.delenv("NIMBLE_BASE_URL", raising=False)
    else:
        monkeypatch.setenv("NIMBLE_BASE_URL", base)
    monkeypatch.setattr(research, "UNNAMED_SECONDS", 0)   # as if the build were already slow
    body = "Kind: news\n\nThe fair ran all week. Acme Robotics is headquartered in Lisbon."
    out, _ = run(Listed({"https://dailynews.test/fair": ("Fair report", body, body)}))
    assert (out["fields"]["hq_city"]["value"] == "Lisbon") is read


FAIR = "Kind: news\n\nThe fair ran all week. Acme Robotics is headquartered in Lisbon."
FAIR_PAGES = {"https://dailynews.test/fair": ("Fair report", FAIR, FAIR)}


@pytest.mark.parametrize("method", ["search", "extract", "research", "poll"])
def test_one_slow_call_lifts_the_time_cutoff(method, monkeypatch):
    monkeypatch.setenv("NIMBLE_BASE_URL", "http://web:8080/nimble")
    monkeypatch.setattr(research, "UNNAMED_SECONDS", 0)
    monkeypatch.setattr(research, "SLOW_CALL", 0.05)

    async def slow(name):
        if name == method:
            await asyncio.sleep(0.1)

    class PolledJob(Job):
        """Waits as the SDK's job does: status requests until it is done."""
        async def astatus(self):
            await slow("poll")

        async def aresult(self, timeout=None):
            await self.astatus()
            return await super().aresult()

    class R(Listed):
        async def search(self, query, **kw):
            await slow("search")
            return await super().search(query, **kw)

        async def extract(self, urls, **kw):
            await slow("extract")
            return await super().extract(urls, **kw)

        async def submit_research(self, query, **kw):
            await slow("research")
            return PolledJob()

    out, _ = run(R(FAIR_PAGES))
    assert out["fields"]["hq_city"]["value"] == "Lisbon"


def test_waits_after_a_429_do_not_count_toward_the_time_cutoff(monkeypatch):
    monkeypatch.setenv("NIMBLE_BASE_URL", "http://web:8080/nimble")
    monkeypatch.setattr(research, "UNNAMED_SECONDS", 0.2)
    monkeypatch.setattr(research, "RATE_WAIT", 0.3)
    real = research.classify
    monkeypatch.setattr(research, "classify", lambda e: "limited" if isinstance(e, Limited) else real(e))
    seen = {}

    class R(Listed):
        async def search(self, query, **kw):
            seen[query] = seen.get(query, 0) + 1
            if seen[query] <= 3:
                raise Limited()
            return await super().search(query, **kw)

    out, _ = run(R(FAIR_PAGES))
    assert out["fields"]["hq_city"]["value"] == "Lisbon"
