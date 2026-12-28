"""Page kind, publication time, the selection rule and status: pure functions, no I/O."""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import support

KINDS = ("own", "filing", "news", "aggregator")
PROVIDERS = ("nimble", "tavily", "kernel", "browserbase")
INT_FIELDS = ("founded_year", "funding_total")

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


def page_meta(text, url, domain):
    """(kind, published_at or None) from a page's header lines."""
    header, _ = support.parse_page(text)
    values = {}
    for line in header:
        name, sep, value = line.partition(":")
        if sep:
            values.setdefault(name, value.strip())
    kind = values.get("Kind")
    if kind not in KINDS:
        kind = "own" if host_of(url) == domain else "aggregator"
    published = values.get("Published")
    return kind, published if parse_rfc3339(published) else None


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


def field_result(candidates):
    """A field (value, status, citations, candidates) from its candidates."""
    ranked = sorted(candidates, key=rank_key)
    if not ranked:
        return {"value": None, "status": "unknown", "citations": [], "candidates": []}
    ranked = [dict(c, value=clean_value(c["value"]), selected=i == 0) for i, c in enumerate(ranked)]
    value = ranked[0]["value"]
    status = "known" if all(c["value"] == value for c in ranked) else "contested"
    citations = [{"url": c["url"], "excerpt": c["excerpt"], "provider": c["provider"]}
                 for c in ranked if c["value"] == value]
    return {"value": value, "status": status, "citations": citations, "candidates": ranked}


def candidates_from_pages(pages, domain, retrieved_at):
    """{field: [candidate]} from served pages ({url, provider, text}), one per
    (field, value, url)."""
    out = {f: [] for f in support.FIELDS}
    seen = set()
    for page in pages:
        url, text = page["url"], page["text"]
        kind, published = page_meta(text, url, domain)
        for field, value, excerpt in support.page_evidence(text, domain):
            value = clean_value(value)
            key = (field, value, url)
            if key in seen:
                continue
            seen.add(key)
            out[field].append({
                "value": value, "url": url, "excerpt": excerpt, "provider": page["provider"],
                "kind": kind, "published_at": published, "retrieved_at": retrieved_at})
    return out
