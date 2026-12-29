"""What a dossier's completed builds say over time: pure functions, no I/O.

A build record is written once, when the build completes:
  {"time", "outcome": "ready" | "failed", "units"} and, when ready,
  {"fields", "versions": [{"url", "true_from"}], "pages", "claims"}.
`fields` holds all seven fields as they were answered after that build.
"""
from datetime import datetime

import rules


def instant(timestamp):
    """An aware datetime for a time this service has stored."""
    return datetime.fromisoformat(timestamp.replace("t", "T").replace("z", "Z"))


def _candidate_key(field, c):
    return field, c.get("title"), c["value"], c["url"], c["provider"]


def _first_learned(builds):
    seen = {}
    for b in builds:
        if b["outcome"] == "ready":
            for name, f in b["fields"].items():
                for c in f["candidates"]:
                    seen.setdefault(_candidate_key(name, c), c["learned_at"])
    return seen


def _members(field):
    """{title: (name, true_from)} of an `executives` field."""
    return {c["title"]: (c["value"], c.get("true_from"))
            for c in field["candidates"] if c["selected"]}


def _backing(name, field):
    """{member: the origins the field's candidates give it}. A single-valued field's one
    member is its value."""
    value = field["value"]
    if value is None:
        return {}
    if name == "executives":
        keys = {(m["title"], m["name"]) for m in value}
        key = lambda c: (c.get("title"), c["value"])
    else:
        keys = set(value) if name == "investors" else {value}
        key = lambda c: c["value"]
    out = {k: set() for k in keys}
    for c in field["candidates"]:
        if key(c) in out:
            out[key(c)].add(rules.origin_of(c))
    return out


def corroborations(ready):
    """For each of `ready` (the fields of the ready builds, in build order) {name: when its
    value got two standing origins, or None}. A member's standing origins are all those any
    build has given it since it last became a member; clock times are never compared."""
    state = {}   # (name, member) -> [standing origins, (build index, time) it reached two]
    out = []
    for n, (fields, time) in enumerate(ready):
        since = {}
        for name, field in fields.items():
            current = _backing(name, field)
            for key in [k for k in state if k[0] == name and k[1] not in current]:
                del state[key]
            reached = []
            for member, origins in current.items():
                standing = state.setdefault((name, member), [set(), None])
                standing[0] |= origins
                if standing[1] is None and len(standing[0]) >= 2:
                    standing[1] = (n, time)
                reached.append(standing[1])
            since[name] = max(reached)[1] if reached and None not in reached else None
        out.append(since)
    return out


def change_type(name, old, new):
    """`correction` or `change`, for two fields whose values differ."""
    if name == "investors":
        before, after = set(old["value"] or []), set(new["value"] or [])
        was = old["true_from"] if old["value"] is not None else None
        dates = {v: rules.earliest_date([c for c in new["candidates"] if c["value"] == v])
                 for v in after - before}
        corrected = not (before - after) and was is not None and all(
            d is not None and d <= was for d in dates.values())
        return "correction" if corrected else "change"
    if name == "executives":
        before, after = _members(old), _members(new)
        differing = [t for t in rules.TITLES
                     if before.get(t, (None,))[0] != after.get(t, (None,))[0]]
        pairs = [(before.get(t), after.get(t)) for t in differing]
    else:
        pairs = [tuple(None if f["value"] is None else (f["value"], f["true_from"])
                       for f in (old, new))]
    corrected = all(a is not None and b is not None and a[1] is not None and b[1] is not None
                    and b[1] <= a[1] for a, b in pairs)
    return "correction" if corrected else "change"


def entry(kind, field, learned_at):
    """A history entry for the selected value `field` holds."""
    known = field["value"] is not None
    return {"type": kind, "value": field["value"],
            "true_from": field["true_from"] if known else None, "learned_at": learned_at,
            "citations": field["citations"] if known else []}


def complete(builds, current, found, time):
    """The fields after a ready build that found `found` (without learned_at), and what
    changed: (fields, [(name, history entry, feed entry or None)]) in field order.
    `builds` are the earlier ones and `current` the fields before this build."""
    first = not any(b["outcome"] == "ready" for b in builds)
    learned = _first_learned(builds)
    fields, changes = {}, []
    for name in rules.ALL_FIELDS:
        old, new = current[name], dict(found[name])
        new["candidates"] = [dict(c, learned_at=learned.get(_candidate_key(name, c), time))
                             for c in new["candidates"]]
        known = new["value"] is not None
        differs = known if first else new["value"] != old["value"]
        if differs:
            kind = "initial" if first else change_type(name, old, new)
            feed = None if first else {
                "field": name, "type": kind, "from": old["value"], "to": new["value"],
                "true_from": new["true_from"], "learned_at": time}
            changes.append((name, entry(kind, new, time), feed))
        if known:
            new["learned_at"] = time if differs else old["learned_at"]
        fields[name] = new
    ready = [(b["fields"], b["time"]) for b in builds if b["outcome"] == "ready"]
    for name, since in corroborations(ready + [(fields, time)])[-1].items():
        fields[name]["corroborated_since"] = since
    return fields, changes


def ready_at(builds, when):
    """The ready builds at or before `when`, in build order."""
    return [b for b in builds if b["outcome"] == "ready" and instant(b["time"]) <= when]


def snapshot(builds, when):
    """The ready build as_of `when` answers with: the latest instant, then the last."""
    ready = ready_at(builds, when)
    if not ready:
        return None
    return max(enumerate(ready), key=lambda x: (instant(x[1]["time"]), x[0]))[1]


def spent_at(builds, when):
    return sum(b["units"] for b in builds if instant(b["time"]) <= when)


def candidates_at(builds, true_at):
    """{field: [candidate]} of the page versions holding on the date `true_at`, from
    ready builds given in build order."""
    live = {}   # url -> [[from, to or None, candidates]], from ascending
    for b in builds:
        by_url = {}
        for name, f in b["fields"].items():
            for c in f["candidates"]:
                by_url.setdefault(c["url"], []).append((name, c))
        versions = {v["url"]: v["true_from"] for v in b["versions"]}
        for url, start in versions.items():
            if start is None:       # holds on no date and replaces all before it
                live[url] = []
                continue
            kept = [v for v in live.get(url, []) if v[0] < start]
            if kept:
                kept[-1][1] = start
            kept.append([start, None, by_url.get(url, [])])
            live[url] = kept
    out = {name: [] for name in rules.ALL_FIELDS}
    for versions in live.values():
        for start, end, found in versions:
            if start <= true_at and (end is None or true_at < end):
                for name, c in found:
                    out[name].append(c)
    return out


def values_at(builds, true_at):
    found = candidates_at(builds, true_at)
    out = {}
    for name in rules.ALL_FIELDS:
        f = rules.result(name, found[name])
        out[name] = {"value": f["value"], "true_from": f["true_from"], "citations": f["citations"]}
    return out
