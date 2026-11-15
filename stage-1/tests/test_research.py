"""Research pipeline with a fake router (no network)."""
import asyncio
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import research  # noqa: E402

D = "acme-robotics.test"
PAGE = "Kind: own\nFacts: {}\n\nAcme Robotics was founded in 2014. Acme Robotics CEO: Sam Ortiz.\nAcme Robotics has raised $12M."


class Job:
    async def aresult(self, timeout=None):
        return NS(structured={"ceo": "Dana Ruiz"}, citations=[
            NS(field="$.ceo", url="https://a.test/1", snippet="Dana Ruiz has led Acme Robotics as chief executive.", extra={})])


class Fake:
    def __init__(self, many=60):
        self.calls = []
        self.many = many

    async def search(self, query, **kw):
        self.calls.append(("search", query))
        res = [NS(url=f"https://x{i}.test/{query.replace(' ', '-')}", title=D, description="") for i in range(10)]
        res[0] = NS(url="https://a.test/1", title="Acme Robotics", description="")
        return NS(results=res)

    async def extract(self, urls, **kw):
        self.calls.append(("extract", urls[0]))
        return NS(documents=[NS(url=urls[0], content=PAGE if urls[0] == "https://a.test/1"
                                else "Dana Ruiz has led Acme Robotics as chief executive since 2021.")])

    async def submit_research(self, query, **kw):
        self.calls.append(("research", query))
        return Job()


def run(router):
    spent = []
    out = asyncio.run(research.research(D, "t", spent.append, router=router))
    return out, spent


def test_budget_and_domain_query():
    r = Fake()
    out, spent = run(r)
    assert out["spent_units"] == sum(spent) <= 80
    assert [c for c in r.calls if c == ("search", D)] == [("search", D)]
    assert sum(1 for c in r.calls if c[0] == "research") == 1
    assert out["any_call_succeeded"]


def test_fields_and_citations():
    out, _ = run(Fake())
    f = out["fields"]
    assert f["founded_year"]["value"] == 2014 and f["funding_total"]["value"] == 12000000
    # two supported ceo values: Sam Ortiz (one page) vs Dana Ruiz (many pages + claim)
    assert f["ceo"]["value"] == "Dana Ruiz"
    for c in f["ceo"]["citations"]:
        assert c["provider"] == "nimble" and "Dana Ruiz" in c["excerpt"]
    assert f["hq_city"] == {"value": None, "status": "unknown", "citations": []}


def test_unexpected_search_errors_never_raise():
    class Boom(Fake):
        async def search(self, *a, **k):
            raise RuntimeError("x")
    out, _ = run(Boom())
    assert set(out["fields"]) == set(research.FIELD_NAMES)
