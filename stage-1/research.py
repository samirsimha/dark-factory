"""Research pipeline: gathers evidence through web_router (Nimble only) and decides the six fields.

Interface used by app.py:
    await research(domain, clock_time, on_spend=None)
        -> {"fields", "spent_units", "any_call_succeeded"}
`on_spend(units)` is called as each provider call is accounted for.
"""
import asyncio
import os
import time
from urllib.parse import urlparse

import support

FIELD_NAMES = ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"]
BUDGET = 80
RESEARCH_COST = 25
SEARCH_COST = 1
EXTRACT_COST = 1
CITATION_RESERVE = 5       # units kept back for pages a research claim cites
MAX_CITATIONS = 10
EXTRACT_CONCURRENCY = 8
RETRY_WAIT = 1.1           # a call repeated < 1 s after a refusal is refused again

# an empty base URL would make every call fail: treat it as unset
if os.environ.get("NIMBLE_BASE_URL", None) == "":
    os.environ.pop("NIMBLE_BASE_URL")


def unknown_field():
    return {"value": None, "status": "unknown", "citations": []}


def is_live():
    base = os.environ.get("NIMBLE_BASE_URL")
    return not base or urlparse(base).hostname == "sdk.nimbleway.com"


# ---------------------------------------------------------------- error classes

def _chain(exc):
    seen = []
    while exc is not None and exc not in seen:
        seen.append(exc)
        exc = getattr(exc, "original", None) or exc.__cause__ or exc.__context__
    return seen


def classify(exc):
    """'refused' (error status, free), 'nopage' (answered, nothing for the URL) or 'lost' (billed)."""
    try:
        from nimble_python import APIConnectionError, APIStatusError
    except Exception:  # pragma: no cover
        APIStatusError = APIConnectionError = ()
    for e in _chain(exc):
        if APIConnectionError and isinstance(e, APIConnectionError):
            return "lost"  # includes timeouts
        if APIStatusError and isinstance(e, APIStatusError):
            return "refused"
    if "no URL could be extracted" in str(exc) or "fetched nothing" in str(exc):
        return "nopage"
    return "lost"


# ---------------------------------------------------------------- ledger

class Ledger:
    def __init__(self, on_spend):
        self.spent = 0
        self.reserved = 0
        self.on_spend = on_spend

    def total(self):
        return self.spent + self.reserved

    def reserve(self, cost, keep=0):
        if self.total() + cost + keep > BUDGET:
            return False
        self.reserved += cost
        return True

    def settle(self, reserved, actual):
        self.reserved -= reserved
        self.spent += actual
        if actual and self.on_spend:
            try:
                self.on_spend(actual)
            except Exception:
                pass


# ---------------------------------------------------------------- router

_router = None


def get_router():
    global _router
    if _router is None:
        from web_router import AsyncWebRouter
        timeout = 60  # never abandon an answering provider early, live or mock
        _router = AsyncWebRouter("nimble", provider_config={
            "nimble": {"max_retries": 0, "timeout": timeout}})
    return _router


def research_schema():
    types = {"founded_year": "integer", "funding_total": "integer"}
    props = {f: {"type": [types.get(f, "string"), "null"]} for f in FIELD_NAMES}
    return {"type": "object", "properties": props, "required": FIELD_NAMES,
            "additionalProperties": False}


# ---------------------------------------------------------------- build

class Build:
    def __init__(self, domain, on_spend, router=None):
        self.domain = domain
        self.name = domain.split(".")[0].replace("-", " ")
        self.led = Ledger(on_spend)
        self.router = router or get_router()
        self.any_ok = False
        self.live = is_live()
        self.pages = {}        # url -> served text (extract), insertion ordered
        self.page_order = []   # gathered URLs, most relevant first
        self.evidence = []     # research-claim evidence: (field, value, url, excerpt)
        self.claims = None     # (structured, citations) once research finished
        self.verified = False
        self.sem = asyncio.Semaphore(EXTRACT_CONCURRENCY)
        self.tried = set()     # URLs an extract was already attempted for

    # -- accounted call -------------------------------------------------
    async def call(self, cost, fn, keep=0):
        """Run fn() after reserving cost. Returns (outcome, value): outcome in
        ok | refused | lost | nopage | skipped."""
        if not self.led.reserve(cost, keep):
            return "skipped", None
        actual = cost
        try:
            val = await fn()
            return "ok", val
        except asyncio.CancelledError:
            raise
        except Exception as e:
            kind = classify(e)
            if kind == "refused":
                actual = 0
            return kind, e
        finally:
            self.led.settle(cost, actual)

    def _answered(self, outcome):
        if outcome in ("ok", "nopage"):
            self.any_ok = True

    # -- searches -------------------------------------------------------
    async def search(self, query, retries):
        results = []
        for attempt in range(retries + 1):
            out, val = await self.call(SEARCH_COST, lambda: self.router.search(
                query, provider="nimble", max_results=10, search_depth="lite"))
            self._answered(out)
            if out == "ok":
                return list(val.results)
            if out == "refused" and attempt < retries:
                await asyncio.sleep(RETRY_WAIT)
                continue
            break
        return results

    def queries(self):
        n = self.name
        return [n, f"{n} CEO", f"{n} headquarters", f"{n} founded", f"{n} employees",
                f"{n} funding", f"{n} legal name"]

    # -- extraction -----------------------------------------------------
    async def extract(self, url, keep):
        if url in self.tried:
            return
        self.tried.add(url)
        async with self.sem:
            for attempt in range(2):
                out, val = await self.call(EXTRACT_COST, lambda: self.router.extract(
                    [url], provider="nimble", format="markdown"), keep=keep)
                self._answered(out)
                if out == "ok":
                    docs = [d for d in val.documents if d.content]
                    if docs:
                        self.pages[url] = docs[0].content
                    return
                if out == "refused" and attempt == 0:
                    await asyncio.sleep(RETRY_WAIT)
                    continue
                return

    # -- research run ---------------------------------------------------
    async def research_run(self, deadline):
        query = (f"Research the company with the web domain {self.domain}: find its "
                 + ", ".join(FIELD_NAMES) + ".")
        job = None
        for attempt in range(3):
            out, val = await self.call(RESEARCH_COST, lambda: self.router.submit_research(
                query, provider="nimble", output_schema=research_schema()))
            self._answered(out)
            if out == "ok":
                job = val
                break
            if out == "refused" and attempt < 2:
                await asyncio.sleep(RETRY_WAIT)
                continue
            return
        try:
            remaining = max(1.0, deadline - time.monotonic())
            resp = await job.aresult(timeout=remaining)
        except asyncio.CancelledError:
            raise
        except Exception:
            return
        self.claims = (resp.structured if isinstance(resp.structured, dict) else {},
                       list(resp.citations or []))

    # -- pipeline -------------------------------------------------------
    async def run(self, deadline):
        # research is reserved first so searches/extracts can never starve it
        research_task = asyncio.ensure_future(self.research_run(deadline))
        await asyncio.sleep(0)  # let it reserve its units before anything else
        domain_task = asyncio.ensure_future(self.search(self.domain, retries=2))
        other = [asyncio.ensure_future(self.search(q, retries=1)) for q in self.queries()]
        try:
            lists = await asyncio.gather(domain_task, *other)
            await self.gather_pages(lists)
            await asyncio.gather(research_task, return_exceptions=True)
            await self.verify_claims()
            self.verified = True
        finally:
            for t in [research_task, domain_task, *other]:
                if not t.done():
                    t.cancel()

    async def gather_pages(self, lists):
        score = {}
        dom, nm = self.domain.lower(), self.name.lower()
        for qi, results in enumerate(lists):
            for rank, r in enumerate(results):
                u = r.url
                if not u or not u.lower().startswith(("http://", "https://")):
                    continue
                hay = f"{u} {r.title} {r.description}".lower()
                ent = score.setdefault(u, [0, 0, 99])
                if dom in hay or nm in hay:
                    ent[0] = 1
                ent[1] += 1
                ent[2] = min(ent[2], rank)
        urls = sorted(score, key=lambda u: (-score[u][0], -score[u][1], score[u][2], u))
        # leave room for the research run (if still pending) and for cited pages
        n = max(0, BUDGET - self.led.total() - CITATION_RESERVE)
        urls = urls[:n]
        await asyncio.gather(*[self.extract(u, CITATION_RESERVE) for u in urls])
        self.page_order = urls

    async def verify_claims(self, fetch=True):
        if not self.claims:
            return
        structured, citations = self.claims
        need = []
        for c in citations:
            if c.url and c.url not in self.pages and c.url not in need:
                need.append(c.url)
        if fetch:
            await asyncio.gather(*[self.extract(u, 0) for u in need])
        for c in citations:
            path = (c.field or "")
            fname = path[2:] if path.startswith("$.") else path.lstrip("$.")
            if fname not in FIELD_NAMES:
                continue
            value = normalise_claim(fname, structured.get(fname))
            if value is None:
                continue
            excerpts = [c.snippet] if c.snippet else []
            excerpts += [e for e in (c.extra or {}).get("excerpts", []) if isinstance(e, str)]
            good = [collapse_strip(e) for e in excerpts
                    if 1 <= len(collapse_strip(e)) <= 500
                    and support.supports(e, fname, value, self.domain)]
            if not good or not c.url:
                continue
            text = self.pages.get(c.url)
            if text is None:
                # the page could not be fetched: the research run itself served this excerpt
                # for this URL, so keep it unless it looks like a header line
                for ex in good:
                    if not support._is_header_line(ex):
                        self.evidence.append((fname, value, c.url, ex))
                        break
                continue
            _, prose = support.parse_page(text)
            cp = support.collapse(prose)
            for ex in good:
                if ex in cp:
                    self.evidence.append((fname, value, c.url, ex))
                    break

    # -- decision -------------------------------------------------------
    def decide(self):
        fields = {f: unknown_field() for f in FIELD_NAMES}
        evidence = []
        ordered = [u for u in self.page_order if u in self.pages] + \
                  [u for u in self.pages if u not in self.page_order]
        for u in ordered:
            for f, v, ex in support.page_evidence(self.pages[u], self.domain):
                evidence.append((f, v, u, ex))
        evidence += self.evidence
        for f in FIELD_NAMES:
            groups = {}  # value -> ordered list of (url, excerpt)
            order = []
            for ef, v, url, ex in evidence:
                if ef != f:
                    continue
                key = (type(v).__name__, v)
                if key not in groups:
                    groups[key] = []
                    order.append(key)
                if (url, ex) not in groups[key]:
                    groups[key].append((url, ex))
            if not groups:
                continue
            best = max(order, key=lambda k: (len(groups[k]), -order.index(k)))
            cites = groups[best][:MAX_CITATIONS]
            fields[f] = {"value": best[1], "status": "known",
                         "citations": [{"url": u, "excerpt": ex, "provider": "nimble"}
                                       for u, ex in cites]}
        return fields


def collapse_strip(s):
    return support.collapse(s).strip()


def normalise_claim(field, v):
    if v is None or isinstance(v, bool):
        return None
    if field in ("founded_year", "funding_total"):
        if isinstance(v, int):
            return v
        if isinstance(v, float) and v == int(v):
            return int(v)
        if isinstance(v, str) and v.strip().isdigit():
            return int(v.strip())
        return None
    return v.strip() if isinstance(v, str) and v.strip() else None


async def research(domain, clock_time, on_spend=None, router=None):
    b = Build(domain, on_spend, router)
    hard_stop = 280.0
    deadline = time.monotonic() + hard_stop
    try:
        await asyncio.wait_for(b.run(deadline), timeout=hard_stop)
    except asyncio.CancelledError:
        raise
    except Exception:  # includes the hard-stop timeout: finish with what we have
        pass
    try:  # claims/pages already received still count; no further provider calls
        if b.claims and not b.verified:
            await b.verify_claims(fetch=False)
    except Exception:
        pass
    return {"fields": b.decide(), "spent_units": b.led.spent,
            "any_call_succeeded": b.any_ok}
