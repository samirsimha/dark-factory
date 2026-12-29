"""Page kind, publication time, the selection rule and status: pure functions, no I/O."""
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

import support

KINDS = ("own", "filing", "news", "aggregator")
PROVIDERS = ("nimble", "tavily", "kernel", "browserbase")
INT_FIELDS = ("founded_year", "funding_total")
TITLES = tuple(support.TITLE_PHRASES)
ALL_FIELDS = (*support.FIELDS, "executives", "investors")
MAX_CANONICAL_HOPS = 3
_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?")
_ASCII_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

_RFC3339 = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?([Zz]|[+-][0-9]{2}:[0-9]{2})")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_AUTHORITY = {"own": 0, "filing": 0, "news": 1, "aggregator": 2, None: 2}


def parse_rfc3339(text):
    """An aware datetime, or None when `text` is not an RFC 3339 timestamp."""
    if not isinstance(text, str) or not _RFC3339.fullmatch(text):
        return None
    try:
        dt = datetime.fromisoformat(text.replace("t", "T").replace("z", "Z"))
    except ValueError:
        return None
    return dt if dt.utcoffset() is not None else None


def host_of(url):
    """The URL's host, normalised as a domain is (lower case, no final dot, no www.)."""
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    if host.endswith("."):
        host = host[:-1]
    return host[4:] if host.startswith("www.") else host


def norm_domain(raw):
    """A domain normalised as stage 1 section 4 says, or None when it is not one."""
    d = raw.strip().translate(_ASCII_LOWER)
    if d.endswith("."):
        d = d[:-1]
    if d.startswith("www."):
        d = d[4:]
    labels = d.split(".")
    ok = len(d) <= 253 and len(labels) >= 2 and all(
        1 <= len(x) <= 63 and _LABEL.fullmatch(x) for x in labels)
    return d if ok else None


def _web_url(raw):
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or norm_domain(parts.hostname or "") is None:
        return None
    return raw


def lineage(text):
    """The first valid line of each lineage header, None where there is none."""
    checks = {"Registrant": norm_domain, "Canonical": _web_url, "First-Published-By": norm_domain}
    out = dict.fromkeys(checks)
    for line in support.parse_page(text)[0]:
        name, sep, value = line.partition(":")
        if sep and name in checks and out[name] is None:
            out[name] = checks[name](value.strip())
    return out


def page_key(url):
    """What makes two URLs the same page: scheme, normalised host, path, query."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    return parts.scheme.lower(), host_of(url), parts.path or "/", parts.query


def _stated_kind(text):
    for line in support.parse_page(text)[0]:
        name, sep, value = line.partition(":")
        if sep and name == "Kind":
            return value.strip()
    return None


def original_url(url, text):
    """The Canonical URL that decides this page's origin, or None."""
    lines = lineage(text)
    target = lines["Canonical"]
    if lines["First-Published-By"] or not target or page_key(target) == page_key(url):
        return None
    return target


def origin(url, text, domain, find, hops=0):
    """The page's origin. `find(url)` is the text of a page held at that URL, or None."""
    lines = lineage(text)
    if lines["First-Published-By"]:
        return lines["First-Published-By"]
    target = original_url(url, text)
    if target:
        held = find(target) if hops < MAX_CANONICAL_HOPS else None
        if held is None:
            return host_of(target)
        return origin(target, held, domain, find, hops + 1)
    registrant = lines["Registrant"] or host_of(url)
    if _stated_kind(text) == "own" and registrant != host_of(url):
        return domain      # a lookalike
    return registrant


def origin_of(candidate):
    """A candidate's origin; one imported without it takes its URL's host."""
    return candidate.get("origin") or host_of(candidate["url"])


def page_meta(text, url, domain):
    """(kind, published_at or None) from a page's header lines. Only a page registered to
    the company is its `own`."""
    header, _ = support.parse_page(text)
    values = {}
    for line in header:
        name, sep, value = line.partition(":")
        if sep:
            values.setdefault(name, value.strip())
    kind = values.get("Kind")
    if kind not in KINDS:
        kind = "own" if host_of(url) == domain else "aggregator"
    if kind == "own" and (lineage(text)["Registrant"] or host_of(url)) != domain:
        kind = "aggregator"
    published = values.get("Published")
    return kind, published if parse_rfc3339(published) else None


def parse_date(text):
    """A date, or None when `text` is not a real calendar date as YYYY-MM-DD."""
    if not isinstance(text, str) or not _DATE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def true_from(text, published_at):
    """The date a page's evidence holds from: its first valid `Effective` header line,
    else the UTC date of its publication time, else None."""
    header, _ = support.parse_page(text)
    for line in header:
        name, sep, value = line.partition(":")
        if sep and name == "Effective" and parse_date(value.strip()):
            return value.strip()
    published = parse_rfc3339(published_at)
    if published is None:
        return None
    try:
        return published.astimezone(timezone.utc).date().isoformat()
    except (OverflowError, ValueError):   # outside the years a date can hold
        return None


def clean_value(value):
    return value.strip() if isinstance(value, str) else value


def rank_key(candidate):
    """Sorts candidates highest first: authority, recency, URL, provider, value."""
    published = parse_rfc3339(candidate.get("published_at"))
    value = clean_value(candidate["value"])
    return (
        _AUTHORITY[candidate.get("kind")],
        (1, timedelta(0)) if published is None else (0, _EPOCH - published),
        candidate["url"],
        PROVIDERS.index(candidate["provider"]),
        (0, value, "") if isinstance(value, int) else (1, 0, value),
    )


def _ranked(candidates):
    ranked = sorted(candidates, key=rank_key)
    return [dict(c, value=clean_value(c["value"]), selected=i == 0) for i, c in enumerate(ranked)]


def _citations(ranked, value):
    return [{"url": c["url"], "excerpt": c["excerpt"], "provider": c["provider"]}
            for c in ranked if c["value"] == value]


def _field(value, status, since, citations, candidates, backing=()):
    """`backing` is, for each member of the value, the candidates that state it."""
    origins = [{origin_of(c) for c in group} for group in backing]
    # learned_at and corroborated_since are set when a build completes (timeline.py)
    return {"value": value, "status": status, "true_from": since, "learned_at": None,
            "citations": citations, "candidates": candidates,
            "origins": sorted(set().union(*origins)),
            "corroborated": bool(origins) and all(len(o) >= 2 for o in origins),
            "corroborated_since": None}


def unknown_field():
    return _field(None, "unknown", None, [], [])


def field_result(candidates):
    """A field from its candidates."""
    ranked = _ranked(candidates)
    if not ranked:
        return unknown_field()
    value = ranked[0]["value"]
    status = "known" if all(c["value"] == value for c in ranked) else "contested"
    return _field(value, status, ranked[0].get("true_from"), _citations(ranked, value), ranked,
                  [[c for c in ranked if c["value"] == value]])


def executives_result(candidates):
    """The `executives` field: the selection rule run for each title separately."""
    members, citations, everyone, dates, backing = [], [], [], [], []
    status = "known"
    for title in TITLES:
        ranked = _ranked([c for c in candidates if c["title"] == title])
        if not ranked:
            continue
        name = ranked[0]["value"]
        members.append({"title": title, "name": name})
        citations += _citations(ranked, name)
        backing.append([c for c in ranked if c["value"] == name])
        everyone += ranked
        dates.append(ranked[0].get("true_from"))
        if any(c["value"] != name for c in ranked):
            status = "contested"
    if not members:
        return unknown_field()
    since = None if None in dates else max(dates)
    return _field(members, status, since, citations, everyone, backing)


def earliest_date(candidates):
    return min((c["true_from"] for c in candidates if c.get("true_from")), default=None)


def investors_result(candidates):
    """The `investors` field: every name the company's own pages or a filing states, or
    that two origins state. Never contested."""
    ranked = sorted(candidates, key=rank_key)
    named = {}
    for c in ranked:
        named.setdefault(clean_value(c["value"]), []).append(c)
    members = sorted(n for n, cs in named.items()
                     if any(c["kind"] in ("own", "filing") for c in cs)
                     or len({origin_of(c) for c in cs}) >= 2)
    ranked = [dict(c, value=clean_value(c["value"]), selected=clean_value(c["value"]) in members)
              for c in ranked]
    backing = [[c for c in ranked if c["value"] == n] for n in members]
    if not members:
        return dict(unknown_field(), candidates=ranked)
    dates = [earliest_date(group) for group in backing]
    since = None if None in dates else max(dates)
    citations = [x for n in members for x in _citations(ranked, n)]
    return _field(members, "known", since, citations, ranked, backing)


def result(name, candidates):
    """The field `name` from its candidates."""
    rule = {"executives": executives_result, "investors": investors_result}.get(name, field_result)
    return rule(candidates)


def candidates_from_pages(pages, domain, retrieved_at):
    """{field: [candidate]} from served pages ({url, provider, text}), one per
    (field, value, url); those of `executives` carry their title."""
    out = {f: [] for f in ALL_FIELDS}
    seen = set()
    held = {}
    for page in pages:
        held.setdefault(page_key(page["url"]), page["text"])
    for page in pages:
        url, text = page["url"], page["text"]
        kind, published = page_meta(text, url, domain)
        rest = {"url": url, "provider": page["provider"], "kind": kind,
                "published_at": published, "retrieved_at": retrieved_at,
                "true_from": true_from(text, published),
                "origin": origin(url, text, domain, lambda u: held.get(page_key(u)))}
        found = [(f, None, v, x) for f, v, x in support.page_evidence(text, domain)]
        found += [("executives", t, v, x) for t, v, x in support.title_evidence(text, domain)]
        found += [("investors", None, v, x) for v, x in support.investor_evidence(text, domain)]
        for field, title, value, excerpt in found:
            value = clean_value(value)
            key = (field, title, value, url)
            if key in seen:
                continue
            seen.add(key)
            head = {"title": title} if title else {}
            out[field].append({**head, "value": value, "excerpt": excerpt, **rest})
    return out
