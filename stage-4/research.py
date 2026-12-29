"""Research pipeline: gathers evidence through web_router (Nimble only) and decides the six fields.

Interface used by app.py:
    await research(domain, clock_time, on_spend=None)
        -> {"fields", "evidence", "spent_units", "any_call_succeeded"}
`on_spend(units)` is called as each provider call is accounted for.
"""
import asyncio
import os
import re
import time
import weakref
from urllib.parse import urlparse

import rules
import support

FIELD_NAMES = ["legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total"]
BUDGET = 80
RESEARCH_COST = 25
SEARCH_COST = 1
EXTRACT_COST = 1
RENDER_COST = 3
CITED_RESERVE = 14         # units kept back for the pages research claims cite
MAX_SEARCHES = 18
RESULTS_PER_SEARCH = 10
SEARCH_ROUNDS = 3          # rounds after the first; each round's queries run together
ROUND_QUERIES = 4
EXTRACT_CONCURRENCY = 24
# Later than this, no new batch of other results is started. Off the live provider this
# protects the 10 s bound, so it holds only while that bound does (stage 1 section 8): every
# call answered within SLOW_CALL, and waits after a 429 not counted (stage 2, Rate limits).
# Live providers are slower: a build does not stop gathering for time in its first 120 s.
UNNAMED_SECONDS = 6
SLOW_CALL = 1.2            # one second to answer, plus this client's own overhead
LIVE_GATHER_SECONDS = 120
ATTEMPTS = 4               # a call answered 429 is made up to this many times
RATE_WAIT = 1.05           # the same call < 1 s after a 429 is refused again
RETRY_WAIT = 1.1           # other refusals
# an empty base URL would make every call fail: treat it as unset
if os.environ.get("NIMBLE_BASE_URL", None) == "":
    os.environ.pop("NIMBLE_BASE_URL")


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
    """'limited' (429, free), 'refused' (other error status, free), 'nopage' (answered,
    nothing for the URL) or 'lost' (billed)."""
    try:
        from nimble_python import APIConnectionError, APIStatusError
    except Exception:  # pragma: no cover
        APIStatusError = APIConnectionError = ()
    for e in _chain(exc):
        if APIConnectionError and isinstance(e, APIConnectionError):
            return "lost"  # includes timeouts
        if APIStatusError and isinstance(e, APIStatusError):
            return "limited" if getattr(e, "status_code", None) == 429 else "refused"
    if "no URL could be extracted" in str(exc) or "fetched nothing" in str(exc):
        return "nopage"
    return "lost"


def text_of(value):
    """Provider text as it can be stored and sent: a lone surrogate becomes `?`."""
    return value.encode("utf-8", "replace").decode("utf-8")


# ---------------------------------------------------------------- ledger

class Pool:
    """The budget the builds of one batch share, on top of each build's own."""

    def __init__(self, budget):
        self.budget = budget
        self.spent = 0
        self.reserved = 0
        self.waiters = []

    async def settled(self):
        """Until a call holding a reservation has been answered."""
        waiter = asyncio.get_running_loop().create_future()
        self.waiters.append(waiter)
        await waiter

    def wake(self):
        waiters, self.waiters = self.waiters, []
        for w in waiters:
            if not w.done():
                w.set_result(None)


class Ledger:
    """One build's units. `meter`, when given, is told of each call as it is sent and as it
    is answered, so that a stop in between loses nothing."""

    def __init__(self, on_spend, meter=None, pool=None):
        self.spent = 0
        self.reserved = 0
        self.on_spend = on_spend
        self.meter = meter
        self.pool = pool

    def total(self):
        return self.spent + self.reserved

    def room(self):
        """Units that further calls could still take. What other builds of a batch hold
        reserved is not subtracted: it may come back."""
        room = BUDGET - self.total()
        if self.pool:
            room = min(room, self.pool.budget - self.pool.spent)
        return room

    async def reserve(self, cost, keep=0):
        """Take cost from the build's budget and the batch's, both at once, or from neither.
        While others hold units of the pool, waits to see how many come back."""
        while True:
            if self.total() + cost + keep > BUDGET:
                return False
            pool = self.pool
            if pool is None or pool.spent + pool.reserved + cost <= pool.budget:
                self.reserved += cost
                if pool:
                    pool.reserved += cost
                return True
            if not pool.reserved:
                return False
            await pool.settled()

    def _tell(self, fn, *args):
        try:
            fn(*args)
        except Exception:
            pass

    def sent(self, cost):
        if self.meter:
            self._tell(self.meter.sent, cost)

    def answered(self, cost, billed):
        if self.meter:
            self._tell(self.meter.answered, cost, billed)
        elif billed and self.on_spend:
            self._tell(self.on_spend, billed)

    def settle(self, reserved, actual):
        self.reserved -= reserved
        self.spent += actual
        if self.pool:
            self.pool.reserved -= reserved
            self.pool.spent += actual
            self.pool.wake()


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


# ---------------------------------------------------------------- load

# Each provider call costs CPU on the one event loop. With hundreds of builds running, an
# API request would wait behind all of their calls; this bounds what it can wait behind.
CALLS_AT_ONCE = 128
_gates = weakref.WeakKeyDictionary()   # event loop -> semaphore


def gate():
    loop = asyncio.get_running_loop()
    g = _gates.get(loop)
    if g is None:
        g = _gates[loop] = asyncio.Semaphore(CALLS_AT_ONCE)
    return g


# ---------------------------------------------------------------- page tests

# Wording that says a script fills part of a page. A false alarm costs a render (3 units);
# a miss reads a wrong value, so this is deliberately broad.
_SCRIPTED = re.compile(
    r"java\s?script|\bloading\b|\bloads?\b|please wait|real[- ]?time|in your browser|"
    r"\bscripts?\b|\benable (?:js|java)|\bjs\b|placeholder|"
    r"\b(?:figures?|numbers?|data|values?|content|details|statistics|stats|totals?)\b[^.\n]{0,60}"
    r"\b(?:live|updat\w*|refresh\w*|appear\w*|browser)\b|"
    r"\b(?:live|latest|current|updated)\b[^.\n]{0,30}\b(?:figures?|numbers?|data|values?|totals?)\b",
    re.IGNORECASE)


def looks_scripted(text):
    _, prose = support.parse_page(text)
    return bool(_SCRIPTED.search(prose))


_TITLE_NOISE = {"the", "a", "an", "of", "at", "on", "to", "in", "and", "for", "with", "its"}


def title_words(title, skip):
    return [w for w in re.findall(r"[a-z0-9]+", title.lower())
            if w not in _TITLE_NOISE and w not in skip]


# ---------------------------------------------------------------- build

class Build:
    def __init__(self, domain, clock_time, on_spend, router=None, meter=None, pool=None,
                 research_last=False):
        self.domain = domain
        self.clock_time = clock_time
        self.name = domain.split(".")[0].replace("-", " ")
        self.led = Ledger(on_spend, meter, pool)
        self.pool = pool
        self.research_last = research_last
        self.made = 0          # calls sent
        self.router = router or get_router()
        self.any_ok = False
        self.pages = {}        # url -> {"url", "provider", "rendered", "text"}
        self.claims = []       # [{"field", "value", "url", "excerpt"}]
        self.tasks = {}        # url -> the task reading it
        self.results = {}      # url -> (search result title, hit count, best rank)
        self.named = set()     # URLs a search result or a research claim ties to the company
        self.unnamed = []      # found URLs whose result text does not name the company
        self.tried_render = set()
        self.skipped = set()   # URLs not read because of the units kept back
        self.sem = asyncio.Semaphore(EXTRACT_CONCURRENCY)
        self.reading = {}      # page key -> the task reading that page
        self.held = {}         # page key -> the URL it is held under
        self.traces = []       # tasks following Canonical lines to originals
        self.searches = 0
        self.slow = False      # some call took longer than SLOW_CALL to answer
        self.limit_waits = 0   # calls now waiting to repeat after a 429
        self.limit_since = 0.0
        self.limit_time = 0.0  # seconds during which at least one call was so waiting

    async def timed(self, fn):
        start = time.monotonic()
        try:
            return await fn()
        finally:
            if time.monotonic() - start > SLOW_CALL:
                self.slow = True

    async def wait_after_429(self):
        if not self.limit_waits:
            self.limit_since = time.monotonic()
        self.limit_waits += 1
        try:
            await asyncio.sleep(RATE_WAIT)
        finally:
            self.limit_waits -= 1
            if not self.limit_waits:
                self.limit_time += time.monotonic() - self.limit_since

    def may_read_more(self, started):
        """Whether there is still time to start reading another batch of results."""
        elapsed = time.monotonic() - started
        if is_live():
            return elapsed < LIVE_GATHER_SECONDS
        return self.slow or elapsed - self.limit_time < UNNAMED_SECONDS

    def own(self, url):
        return rules.host_of(url) == self.domain

    # -- accounted call -------------------------------------------------
    async def call(self, cost, fn, keep=0, retries=1):
        """Reserve cost, run fn(), retry refusals, account. Returns (outcome, value):
        outcome in ok | refused | limited | lost | nopage | skipped. A 429 is repeated after
        a second, up to ATTEMPTS calls; other error statuses `retries` times."""
        if not await self.led.reserve(cost, keep):
            return "skipped", None
        actual = 0      # units billed so far
        flying = False
        try:
            limited = refused = 0
            while True:
                error = None
                async with gate():
                    self.led.sent(cost)
                    flying = True
                    self.made += 1
                    actual = cost  # billed unless an error status says otherwise
                    try:
                        val = await self.timed(fn)
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        error, kind = e, classify(e)
                if error is not None and kind in ("limited", "refused"):
                    actual = 0
                self.led.answered(cost, actual)
                flying = False
                if error is None:
                    self.any_ok = True
                    return "ok", val
                if kind == "nopage":
                    self.any_ok = True
                if kind not in ("limited", "refused"):
                    return kind, error
                if kind == "limited":
                    limited += 1
                    if limited >= ATTEMPTS:
                        return kind, error
                    await self.wait_after_429()
                else:
                    refused += 1
                    if refused > retries:
                        return kind, error
                    await asyncio.sleep(RETRY_WAIT)
        finally:
            if flying:  # cut off while the call was out
                self.led.answered(cost, actual)
            self.led.settle(cost, actual)

    # -- searches -------------------------------------------------------
    async def search(self, query, retries=1):
        out, val = await self.call(SEARCH_COST, lambda: self.router.search(
            query, provider="nimble", max_results=RESULTS_PER_SEARCH, search_depth="lite"), retries=retries)
        return list(val.results) if out == "ok" else []

    def first_queries(self):
        d = self.domain
        return [f"{d} CEO chief executive leadership team",
                f"{d} headquartered head office based in",
                f"{d} founded established incorporated year",
                f"{d} employs employees staff headcount",
                f"{d} raised funding investment investors led backed participated",
                f"{d} legal name registered company",
                f"{d} CFO COO CTO chief financial operating technology officer"]

    def next_queries(self, fresh, used):
        """Queries built from the titles and sites of the pages the last round found."""
        out = []
        skip = set(re.findall(r"[a-z0-9]+", self.domain.lower()))
        seen_words = set()
        for url in sorted(fresh, key=lambda u: self.results[u][2], reverse=True):
            words = title_words(self.results[url][0], skip)
            if not words or set(words) <= seen_words:
                words = title_words(rules.host_of(url).rsplit(".", 1)[0], skip)
            if not words:
                continue
            seen_words.update(words)
            q = f"{self.domain} " + " ".join(words[:8])
            if q not in used:
                used.add(q)
                out.append(q)
            if len(out) == ROUND_QUERIES:
                break
        return out

    def take(self, results):
        """Record search results. New pages that name the company are read at once; the
        others wait, since a result's snippet may stop before the page names it. Returns
        the new URLs that name it."""
        fresh = []
        for rank, r in enumerate(results):
            u = text_of(r.url or "")
            if not u or not u.lower().startswith(("http://", "https://")) or u in self.results:
                continue
            self.results[u] = (text_of(r.title or ""), 1, rank)
            hay = f"{u} {r.title} {r.description}".lower()
            if self.own(u) or self.domain in hay or self.name.lower() in hay:
                fresh.append(u)
                self.named.add(u)
            else:
                self.unnamed.append(u)
        for u in sorted(fresh, key=lambda u: (not self.own(u), self.results[u][2])):
            self.read(u, CITED_RESERVE)
        return fresh

    async def run_round(self, queries, retries=1):
        queries = queries[:max(0, MAX_SEARCHES - self.searches)]
        self.searches += len(queries)
        lists = await asyncio.gather(*[self.search(q, retries) for q in queries])
        return [u for results in lists for u in self.take(results)]

    async def discover(self):
        async def bare():
            self.searches += 1
            return self.take(await self.search(self.domain, retries=2))
        a, b = await asyncio.gather(bare(), self.run_round(self.first_queries()))
        fresh, used = a + b, set()
        # Seven queries that together found no more pages than one result list holds: that is
        # all there is, and the units are better spent reading it. Otherwise look further.
        if len(fresh) <= RESULTS_PER_SEARCH:
            return
        variants = [f"{self.domain} news announcement update", f"{self.domain} company profile directory listing",
                    f"{self.domain} about us", f"{self.domain} interview spotlight review"]
        for n in range(SEARCH_ROUNDS):
            queries = self.next_queries(fresh, used)
            if n == 0:
                queries = variants + queries
            if not queries:
                break
            fresh = await self.run_round(queries)
            if not fresh:
                break

    # -- reading pages --------------------------------------------------
    def read(self, url, keep):
        task = self.tasks.get(url)
        if task is None:
            key = rules.page_key(url)
            task = self.reading.get(key)
            if task is None:
                task = self.reading[key] = asyncio.ensure_future(self._read(url, keep))
            self.tasks[url] = task
        return task

    async def _read(self, url, keep):
        async with self.sem:
            await self.extract(url, self.own(url), keep)

    async def extract(self, url, render, keep):
        options = {"provider_options": {"render": True}} if render else {}
        out, val = await self.call(RENDER_COST if render else EXTRACT_COST, lambda: self.router.extract(
            [url], provider="nimble", format="markdown", **options), keep=keep)
        if out == "ok":
            docs = [d for d in val.documents if d.content]
            if docs:
                self.pages[url] = {"url": url, "provider": "nimble", "rendered": render,
                                   "text": text_of(docs[0].content)}
                self.held[rules.page_key(url)] = url
                self.follow(url)
        elif out == "skipped":
            self.skipped.add(url)

    # -- originals ------------------------------------------------------
    def holds_candidate(self, page):
        return bool(self.states_something(page))

    def follow(self, url):
        """Fetch the originals a page with candidates needs for its origin, at once, so
        that the chain runs beside the searches."""
        page = self.pages[url]
        if rules.original_url(url, page["text"]) and self.holds_candidate(page):
            self.traces.append(asyncio.ensure_future(self.trace(url)))

    async def trace(self, url):
        text = self.pages[url]["text"]
        for _ in range(rules.MAX_CANONICAL_HOPS):
            url = rules.original_url(url, text)
            if url is None:
                return
            key = rules.page_key(url)
            if key not in self.held:
                self.named.add(url)
                await asyncio.shield(self.read(url, 0))
            if key not in self.held:
                return
            text = self.pages[self.held[key]]["text"]

    async def settle(self):
        """Until every read and every chain of originals has ended."""
        while True:
            waiting = [t for t in [*self.tasks.values(), *self.traces] if not t.done()]
            if not waiting:
                return
            await asyncio.gather(*waiting)

    # -- research run ---------------------------------------------------
    async def research_run(self, deadline):
        query = (f"Research the company with the web domain {self.domain}: find its "
                 + ", ".join(FIELD_NAMES) + ".")
        out, job = await self.call(RESEARCH_COST, lambda: self.router.submit_research(
            query, provider="nimble", output_schema=research_schema()), retries=2)
        if out != "ok":
            return
        poll = getattr(job, "astatus", None)
        if poll:   # each status request is a call too; the wait for the job is not one
            job.astatus = lambda: self.timed(poll)
        try:
            resp = await job.aresult(timeout=max(1.0, deadline - time.monotonic()))
        except asyncio.CancelledError:
            raise
        except Exception:
            return
        structured = resp.structured if isinstance(resp.structured, dict) else {}
        for c in resp.citations or []:
            url = c.url
            if not url or not url.lower().startswith(("http://", "https://")):
                continue
            path = c.field or ""
            field = path[2:] if path.startswith("$.") else path.lstrip("$.")
            excerpts = [c.snippet] if c.snippet else []
            excerpts += [e for e in (c.extra or {}).get("excerpts", []) if isinstance(e, str)]
            value = structured.get(field) if field in FIELD_NAMES else None
            if not isinstance(value, (str, int, type(None))):
                value = None
            self.claims.append({"field": text_of(field),
                                "value": text_of(value) if isinstance(value, str) else value,
                                "url": text_of(url),
                                "excerpt": text_of(excerpts[0]) if excerpts else ""})

    async def read_cited(self):
        urls = list(dict.fromkeys(c["url"] for c in self.claims))
        self.named.update(urls)
        await asyncio.gather(*[self.read(u, 0) for u in urls])
        await self.settle()
        # pages the reserve stopped get another try: cited ones first, then the rest
        for group in (urls, sorted(self.skipped, key=lambda u: (not self.own(u), u))):
            again = [u for u in group if u in self.skipped]
            self.skipped.difference_update(again)
            await asyncio.gather(*[self.extract(u, self.own(u), 0) for u in again])
            await self.settle()

    # -- rendering ------------------------------------------------------
    def states_something(self, page):
        return bool(support.page_evidence(page["text"], self.domain)
                    or support.title_evidence(page["text"], self.domain)
                    or support.investor_evidence(page["text"], self.domain))

    def mentions(self, page):
        """Whether the page's text names the company at all."""
        text = page["text"].lower()
        return self.domain in text or self.name.lower() in text

    async def render(self, wanted):
        """Render the raw pages `wanted` accepts while units last: script-marked pages
        first, then by authority."""
        def key(page):
            kind, published = rules.page_meta(page["text"], page["url"], self.domain)
            return (not looks_scripted(page["text"]), rules.rank_key(
                {"value": "", "url": page["url"], "provider": "nimble",
                 "kind": kind, "published_at": published}))
        raw = sorted((p for p in self.pages.values()
                      if not p["rendered"] and p["url"] not in self.tried_render and wanted(p)), key=key)
        chosen = raw[:max(0, self.led.room() // RENDER_COST)]
        self.tried_render.update(p["url"] for p in chosen)
        await asyncio.gather(*[self.extract(p["url"], True, 0) for p in chosen])
        await self.settle()

    def of_company(self, page):
        return page["url"] in self.named or self.mentions(page)

    async def finish(self, started):
        """Spend what is left. First every page of the company is checked in a browser:
        those that state a value, then script-marked ones, then silent ones (a browser may
        show what the raw text does not). Only then are the other results read, a few at a
        time, so that each one that turns out to name the company can still be rendered."""
        await self.render(self.states_something)
        await self.render(lambda p: self.of_company(p) and looks_scripted(p["text"]))
        await self.render(self.of_company)
        waiting = sorted((u for u in self.unnamed if u not in self.tasks),
                         key=lambda u: (self.results[u][2], u))
        while waiting and self.may_read_more(started):
            room = self.led.room()
            if room < EXTRACT_COST + RENDER_COST:
                break
            size = room // (EXTRACT_COST + RENDER_COST)
            batch, waiting = waiting[:size], waiting[size:]
            await asyncio.gather(*[self.read(u, 0) for u in batch])
            await self.settle()
            await self.render(self.of_company)

    # -- pipeline -------------------------------------------------------
    async def run(self, deadline):
        started = time.monotonic()
        # research is reserved first so searches and extracts can never starve it; but where a
        # batch cannot afford it for every company, the cheap calls go first
        research_task = None
        if not self.research_last:
            research_task = asyncio.ensure_future(self.research_run(deadline))
            await asyncio.sleep(0)
        try:
            await self.discover()
            await self.settle()
            if research_task is None:
                await self.finish(started)
                research_task = asyncio.ensure_future(self.research_run(deadline))
            await research_task
            await self.read_cited()
            await self.finish(started)
        finally:
            for t in [research_task, *self.tasks.values(), *self.traces]:
                if t is None:
                    continue
                if not t.done():
                    t.cancel()

    def result(self):
        pages = list(self.pages.values())
        found = rules.candidates_from_pages(pages, self.domain, self.clock_time)
        fields = {f: rules.field_result(found[f]) for f in FIELD_NAMES}
        fields["executives"] = rules.executives_result(found["executives"])
        fields["investors"] = rules.investors_result(found["investors"])
        # a version of every page served, whether or not it states anything
        versions = [{"url": p["url"], "true_from": rules.true_from(
            p["text"], rules.page_meta(p["text"], p["url"], self.domain)[1])} for p in pages]
        return {"fields": fields, "versions": versions,
                "evidence": {"pages": pages, "claims": self.claims},
                "spent_units": self.led.spent,
                # a company the batch had no units left for is ready with nothing known
                "any_call_succeeded": self.any_ok or (self.pool is not None and not self.made)}


async def research(domain, clock_time, on_spend=None, router=None, meter=None, pool=None,
                   research_last=False):
    b = Build(domain, clock_time, on_spend, router, meter, pool, research_last)
    hard_stop = 280.0
    deadline = time.monotonic() + hard_stop
    try:
        await asyncio.wait_for(b.run(deadline), timeout=hard_stop)
    except asyncio.CancelledError:
        raise
    except Exception:  # includes the hard-stop timeout: finish with what was read
        pass
    return b.result()
