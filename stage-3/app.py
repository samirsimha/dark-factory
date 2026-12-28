"""Dossier service: HTTP API, in-memory store, background builds."""
import asyncio
import bisect
import hashlib
import hmac
import json
import os
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.parse import unquote

from aiohttp import web

import research as research_mod
import rules
import screens
import timeline

FIELD_NAMES = research_mod.FIELD_NAMES
MISSING = object()


class ApiError(Exception):
    def __init__(self, status, code, message=""):
        self.status, self.code, self.message = status, code, message or code


# ---------------------------------------------------------------- helpers

def jresp(status, body):
    return web.Response(
        status=status,
        body=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        content_type="application/json",
        charset="utf-8",
    )


def _reject_const(c):
    raise ValueError(c)


def parse_json(raw):
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_reject_const)
    except Exception:
        raise ApiError(400, "malformed_request", "body is not valid JSON")


def parse_object(raw):
    v = parse_json(raw)
    if not isinstance(v, dict):
        raise ApiError(400, "malformed_request", "body must be a JSON object")
    return v


_LOWER = {c: c + 32 for c in range(ord("A"), ord("Z") + 1)}
_LABEL = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?")


def normalise_domain(raw):
    d = raw.strip().translate(_LOWER)
    if d.endswith("."):
        d = d[:-1]
    if d.startswith("www."):
        d = d[4:]
    if len(d) > 253:
        raise ApiError(422, "validation_failed", "invalid domain")
    labels = d.split(".")
    if len(labels) < 2:
        raise ApiError(422, "validation_failed", "invalid domain")
    for lb in labels:
        if not (1 <= len(lb) <= 63) or not _LABEL.fullmatch(lb):
            raise ApiError(422, "validation_failed", "invalid domain")
    return d


_RFC3339 = re.compile(
    r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})")


def parse_timestamp(v):
    if not isinstance(v, str):
        raise ApiError(400, "malformed_request", "timestamp must be a string")
    if not _RFC3339.fullmatch(v):
        raise ApiError(422, "validation_failed", "invalid timestamp")
    try:
        s = v.replace("t", "T").replace("z", "Z")
        dt = datetime.fromisoformat(s)
    except ValueError:
        raise ApiError(422, "validation_failed", "invalid timestamp")
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ApiError(422, "validation_failed", "timestamp needs an offset")
    return dt


def str_field(body, name, required=True):
    if name not in body or body[name] is None:
        if required:
            raise ApiError(422, "validation_failed", f"{name} is required")
        return None
    v = body[name]
    if not isinstance(v, str):
        raise ApiError(400, "malformed_request", f"{name} must be a string")
    return v


# ---------------------------------------------------------------- passwords

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 12, 8, 1
_HASH_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="scrypt")


def hash_password(password, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P):
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${salt.hex()}${h.hex()}"


def verify_password(password, stored):
    try:
        parts = stored.split("$")
        if len(parts) == 6 and parts[0] == "scrypt":
            n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
            salt_hex, h_hex = parts[4], parts[5]
        else:  # legacy: salt$hash with the original parameters
            n, r, p = 16384, 8, 1
            salt_hex, h_hex = parts
        h = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex),
                           n=n, r=r, p=p, dklen=32)
        return hmac.compare_digest(h.hex(), h_hex)
    except Exception:
        return False


async def run_hash(fn, *args):
    """Run a password hash on the small dedicated pool, never on the event loop."""
    return await asyncio.get_running_loop().run_in_executor(_HASH_POOL, fn, *args)


# ---------------------------------------------------------------- store

class Store:
    """All service state. Every mutation happens synchronously (no awaits),
    so on a single event loop each is atomic."""

    def __init__(self):
        self.clock = None            # aware datetime, or None = follow system time
        self.users = {}              # id -> {id,email,display_name,password_hash}
        self.emails = {}             # lowercased email -> id
        self.tokens = {}             # token -> user id
        self.dossiers = {}           # domain -> dossier dict
        self.idem = {}               # (user,method,path,key) -> record
        self.dossier_seq = 0
        self.feed = []               # change and correction entries, seq ascending
        self.feed_seq = 0
        self.generation = 0
        self.tasks = set()

    def now(self):
        return self.clock if self.clock is not None else datetime.now(timezone.utc)

    def now_iso(self):
        return self.now().isoformat()


S = Store()


def no_evidence():
    return {"pages": [], "claims": []}


def blank_fields():
    return {n: rules.unknown_field() for n in rules.ALL_FIELDS}


def blank_history():
    return {n: [] for n in rules.ALL_FIELDS}


def reset_state(clock, users):
    """users: list of dicts with password_hash already computed."""
    for t in list(S.tasks):
        t.cancel()
    S.tasks = set()
    S.generation += 1
    S.clock = clock
    S.users = {u["id"]: u for u in users}
    S.emails = {u["email"].lower(): u["id"] for u in users}
    S.tokens = {}
    S.dossiers = {}
    S.idem = {}
    S.dossier_seq = 0
    S.feed = []
    S.feed_seq = 0


# ---------------------------------------------------------------- builds

def start_build(dossier):
    gen = S.generation
    build_time = S.now_iso()
    dossier["building"] = True
    dossier["pre_spent"] = dossier["spent_units"]
    dossier["state"] = "building"
    task = asyncio.get_running_loop().create_task(run_build(gen, dossier, build_time))
    S.tasks.add(task)
    task.add_done_callback(S.tasks.discard)


async def run_build(gen, dossier, build_time):
    result = None

    def on_spend(units):
        if gen == S.generation and S.dossiers.get(dossier["domain"]) is dossier:
            dossier["spent_units"] += units

    try:
        result = await research_mod.research(dossier["domain"], build_time, on_spend)
    except asyncio.CancelledError:
        raise
    except Exception:
        result = None
    if gen != S.generation or S.dossiers.get(dossier["domain"]) is not dossier:
        return
    finish_build(dossier, result, build_time)


def finish_build(dossier, result, build_time):
    """Record a completed build. No await: the build, its history, its feed entries and
    their seq all appear together."""
    units = dossier["spent_units"] - dossier["pre_spent"]
    if result is None or not result.get("any_call_succeeded"):
        dossier["builds"].append({"time": build_time, "outcome": "failed", "units": units})
        dossier["building"] = False
        dossier["state"] = dossier["last_state"] = "failed"
        return
    fields, changes = timeline.complete(dossier["builds"], dossier["fields"],
                                        result["fields"], build_time)
    dossier["builds"].append({
        "time": build_time, "outcome": "ready", "units": units, "fields": fields,
        "versions": result["versions"], **result["evidence"]})
    for name, entry, feed in changes:
        dossier["history"][name].append(entry)
        if feed:
            S.feed_seq += 1
            S.feed.append({"seq": S.feed_seq, "domain": dossier["domain"], **feed})
    dossier["fields"] = fields
    dossier["evidence"] = result["evidence"]
    dossier["researched_at"] = build_time
    dossier["building"] = False
    dossier["state"] = dossier["last_state"] = "ready"


# ---------------------------------------------------------------- auth

def authenticate(request):
    h = request.headers.get("Authorization", "")
    parts = h.split(" ")
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        raise ApiError(401, "unauthenticated", "missing or invalid token")
    uid = S.tokens.get(parts[1])
    if uid is None or uid not in S.users:
        raise ApiError(401, "unauthenticated", "missing or invalid token")
    return uid


def new_token(uid):
    t = secrets.token_urlsafe(32)
    S.tokens[t] = uid
    return t


_EMAIL = re.compile(r"[^@\s]+@[^@\s]+")


async def h_signup(request, raw):
    body = parse_object(raw)
    email = str_field(body, "email")
    password = str_field(body, "password")
    name = str_field(body, "display_name")
    if not _EMAIL.fullmatch(email):
        raise ApiError(422, "validation_failed", "invalid email")
    if len(password) < 8:
        raise ApiError(422, "validation_failed", "password too short")
    if not name.strip() or len(name) > 100:
        raise ApiError(422, "validation_failed", "invalid display_name")
    if email.lower() in S.emails:
        raise ApiError(409, "email_taken", "email already registered")
    ph = await run_hash(hash_password, password)
    if email.lower() in S.emails:
        raise ApiError(409, "email_taken", "email already registered")
    uid = "u_" + secrets.token_hex(8)
    S.users[uid] = {"id": uid, "email": email, "display_name": name, "password_hash": ph}
    S.emails[email.lower()] = uid
    token = new_token(uid)
    return jresp(201, {"user_id": uid, "display_name": name, "token": token})


async def h_login(request, raw):
    body = parse_object(raw)
    email = str_field(body, "email")
    password = str_field(body, "password")
    uid = S.emails.get(email.lower())
    user = S.users.get(uid) if uid else None
    ok = False
    if user is not None:
        ok = await run_hash(verify_password, password, user["password_hash"])
    if not ok:
        raise ApiError(401, "unauthenticated", "invalid credentials")
    if uid not in S.users:
        raise ApiError(401, "unauthenticated", "invalid credentials")
    token = new_token(uid)
    return jresp(200, {"user_id": uid, "display_name": user["display_name"], "token": token})


# ---------------------------------------------------------------- idempotency

def idem_key(request):
    k = request.headers.get("Idempotency-Key")
    if k is None or k == "":
        raise ApiError(400, "missing_idempotency_key", "Idempotency-Key required")
    return k


def idem_check_len(key):
    if not (1 <= len(key) <= 255):
        raise ApiError(422, "validation_failed", "Idempotency-Key must be 1..255 characters")


def idem_lookup(rec_key, canon):
    rec = S.idem.get(rec_key)
    if rec is None:
        return None
    if rec["canon"] != canon:
        raise ApiError(409, "idempotency_key_reuse", "key used with a different request")
    return jresp(200, rec["response"])


def idem_store(rec_key, canon, status, response):
    S.idem[rec_key] = {"canon": canon, "status": status, "response": response}


def dossier_summary(d):
    return {"dossier_id": d["dossier_id"], "domain": d["domain"], "state": d["state"]}


# ---------------------------------------------------------------- dossiers

async def h_create_dossier(request, raw):
    uid = authenticate(request)
    key = idem_key(request)
    body = parse_object(raw)
    idem_check_len(key)
    canon = json.dumps(body.get("domain", "\u0000missing"), sort_keys=True)
    rk = (uid, "POST", request.rel_url.raw_path, key)
    replay = idem_lookup(rk, canon)
    if replay is not None:
        return replay
    if "domain" not in body or body["domain"] is None:
        raise ApiError(422, "validation_failed", "domain is required")
    if not isinstance(body["domain"], str):
        raise ApiError(400, "malformed_request", "domain must be a string")
    domain = normalise_domain(body["domain"])
    d = S.dossiers.get(domain)
    if d is None:
        S.dossier_seq += 1
        d = {"dossier_id": f"d_{S.dossier_seq}", "domain": domain, "state": "building",
             "last_state": None, "fields": blank_fields(), "researched_at": None,
             "spent_units": 0, "pre_spent": 0, "building": False,
             "evidence": no_evidence(), "builds": [], "history": blank_history()}
        S.dossiers[domain] = d
        start_build(d)
        status = 202
    else:
        status = 200
    resp = dossier_summary(d)
    idem_store(rk, canon, status, resp)
    return jresp(status, resp)


async def h_refresh(request, domain_raw):
    uid = authenticate(request)
    key = idem_key(request)
    idem_check_len(key)
    canon = "refresh"
    rk = (uid, "POST", request.rel_url.raw_path, key)
    replay = idem_lookup(rk, canon)
    if replay is not None:
        return replay
    domain = normalise_domain(domain_raw)
    d = S.dossiers.get(domain)
    if d is None:
        raise ApiError(404, "not_found", "no such dossier")
    if not d["building"]:
        start_build(d)
    resp = {"dossier_id": d["dossier_id"], "domain": d["domain"], "state": "building"}
    idem_store(rk, canon, 202, resp)
    return jresp(202, resp)


def raw_params(request):
    """The query with only percent escapes decoded: a `+` in a timestamp's offset is a
    plus, not a space."""
    out = {}
    for part in request.rel_url.raw_query_string.split("&"):
        name, _, value = part.partition("=")
        out.setdefault(unquote(name), unquote(value))
    return out


def as_of_param(value):
    when = rules.parse_rfc3339(value)
    if when is None:
        raise ApiError(422, "validation_failed", "as_of must be an RFC 3339 timestamp with an offset")
    return when


def find_dossier(request, domain_raw):
    """The dossier a read names: authentication first, then the domain."""
    authenticate(request)
    domain = normalise_domain(domain_raw)
    return domain, S.dossiers.get(domain)


def _no_dossier():
    return ApiError(404, "not_found", "no such dossier")


def h_get_dossier(request, domain_raw):
    domain, d = find_dossier(request, domain_raw)
    params = raw_params(request)
    when = as_of_param(params["as_of"]) if "as_of" in params else None
    if d is None:
        raise _no_dossier()
    if when is not None:
        build = timeline.snapshot(d["builds"], when)
        if build is None:
            raise ApiError(404, "not_found", "no dossier at that time")
        return jresp(200, {
            "dossier_id": d["dossier_id"], "domain": domain, "state": "ready",
            "researched_at": build["time"],
            "spent_units": d.get("earlier_units", 0) + timeline.spent_at(d["builds"], when),
            "fields": build["fields"],
        })
    return jresp(200, {
        "dossier_id": d["dossier_id"], "domain": d["domain"], "state": d["state"],
        "researched_at": d["researched_at"], "spent_units": d["spent_units"],
        "fields": d["fields"],
    })


def h_values(request, domain_raw):
    domain, d = find_dossier(request, domain_raw)
    params = raw_params(request)
    true_at = params.get("true_at")
    if rules.parse_date(true_at) is None:
        raise ApiError(422, "validation_failed", "true_at must be a YYYY-MM-DD date")
    as_of = params.get("as_of", S.now_iso())
    when = as_of_param(as_of)
    if d is None:
        raise _no_dossier()
    builds = timeline.ready_at(d["builds"], when)
    if not builds:
        raise ApiError(404, "not_found", "no dossier at that time")
    return jresp(200, {"domain": domain, "true_at": true_at, "as_of": as_of,
                       "fields": timeline.values_at(builds, true_at)})


def h_history(request, domain_raw):
    domain, d = find_dossier(request, domain_raw)
    if d is None:
        raise _no_dossier()
    return jresp(200, {"domain": domain, "fields": d["history"]})


def h_changes(request):
    authenticate(request)
    q = request.rel_url.query
    since = int_param(q, "since", 0, 0)
    limit = int_param(q, "limit", 50, 1, 200)
    start = bisect.bisect_right(S.feed, since, key=lambda e: e["seq"])
    return jresp(200, {"changes": S.feed[start:start + limit],
                       "has_more": start + limit < len(S.feed)})


_DIGITS = re.compile(r"[0-9]+")


def int_param(q, name, default, lo, hi=None):
    if name not in q:
        return default
    v = q[name]
    if not _DIGITS.fullmatch(v):
        raise ApiError(422, "validation_failed", f"{name} must be an integer")
    if len(v) > 18:  # beyond any real page; avoid int() digit-limit errors
        if hi is not None:
            raise ApiError(422, "validation_failed", f"{name} out of range")
        return 10 ** 18
    n = int(v)
    if n < lo or (hi is not None and n > hi):
        raise ApiError(422, "validation_failed", f"{name} out of range")
    return n


def h_list_dossiers(request):
    authenticate(request)
    q = request.rel_url.query
    limit = int_param(q, "limit", 50, 1, 200)
    offset = int_param(q, "offset", 0, 0)
    needle = q.get("q", "").lower()
    items = []
    for domain in sorted(S.dossiers):
        d = S.dossiers[domain]
        ln = d["fields"]["legal_name"]["value"]
        if needle and needle not in domain.lower() and not (
                ln is not None and needle in ln.lower()):
            continue
        items.append({"dossier_id": d["dossier_id"], "domain": domain, "state": d["state"],
                      "legal_name": ln, "researched_at": d["researched_at"],
                      "spent_units": d["spent_units"]})
    page = items[offset:offset + limit]
    return jresp(200, {"dossiers": page, "has_more": offset + limit < len(items)})


# ---------------------------------------------------------------- control

async def h_reset(request, raw):
    body = parse_object(raw)
    if "now" not in body or body["now"] is None:
        raise ApiError(422, "validation_failed", "now is required")
    clock = parse_timestamp(body["now"])
    users_in = body.get("users", [])
    if users_in is None:
        users_in = []
    if not isinstance(users_in, list):
        raise ApiError(400, "malformed_request", "users must be a list")
    users, seen_e, seen_i = [], set(), set()
    for u in users_in:
        if not isinstance(u, dict):
            raise ApiError(400, "malformed_request", "user must be an object")
        uid = str_field(u, "id")
        email = str_field(u, "email")
        pw = str_field(u, "password")
        name = str_field(u, "display_name", required=False)
        if name is None:
            name = email.split("@")[0]
        if not uid or not email:
            raise ApiError(422, "validation_failed", "user id and email required")
        if email.lower() in seen_e or uid in seen_i:
            raise ApiError(422, "validation_failed", "duplicate user")
        seen_e.add(email.lower())
        seen_i.add(uid)
        users.append({"id": uid, "email": email, "display_name": name, "_pw": pw})
    hashes = await asyncio.gather(*[run_hash(hash_password, u["_pw"]) for u in users])
    for u, h in zip(users, hashes):
        u["password_hash"] = h
        del u["_pw"]
    reset_state(clock, users)
    return web.Response(status=204)


async def h_clock(request, raw):
    body = parse_object(raw)
    if "now" not in body or body["now"] is None:
        raise ApiError(422, "validation_failed", "now is required")
    dt = parse_timestamp(body["now"])
    if dt < S.now():
        raise ApiError(422, "validation_failed", "clock cannot move backwards")
    S.clock = dt
    return web.Response(status=204)


def h_export(request):
    dossiers = []
    for d in S.dossiers.values():
        dossiers.append({
            "dossier_id": d["dossier_id"], "domain": d["domain"],
            "state": (d["last_state"] or "failed") if d["building"] else d["state"],
            "fields": d["fields"], "researched_at": d["researched_at"],
            "spent_units": d["pre_spent"] if d["building"] else d["spent_units"],
            "evidence": d["evidence"],
        })
    idem = [{"user_id": k[0], "method": k[1], "path": k[2], "key": k[3],
             "canon": r["canon"], "status": r["status"], "response": r["response"]}
            for k, r in S.idem.items()]
    state = {
        "users": [dict(u) for u in S.users.values()],
        "tokens": [{"token": t, "user_id": u} for t, u in S.tokens.items()],
        "dossiers": dossiers,
        "idempotency": idem,
        "dossier_seq": S.dossier_seq,
    }
    out = json.loads(json.dumps({"track": "dossier", "format_version": 1, "state": state}))
    return jresp(200, out)


def _bad(msg="invalid state"):
    raise ApiError(422, "validation_failed", msg)


def _check(cond, msg="invalid state"):
    if not cond:
        _bad(msg)


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


_SEQ_ID = re.compile(r"d_([0-9]{1,18})")


def _value_ok(field, v):
    if field in rules.INT_FIELDS:
        return _is_int(v)
    return isinstance(v, str)


def _strings(obj, keys):
    return isinstance(obj, dict) and all(isinstance(obj.get(k), str) for k in keys)


def _import_candidate(field, c):
    """A validated stage 2 candidate (its `selected` is derived again)."""
    _check(_strings(c, ("url", "excerpt", "provider", "retrieved_at")), "candidate")
    _check(c["provider"] in rules.PROVIDERS, "candidate provider")
    _check(_value_ok(field, c.get("value")), "candidate value")
    _check(c.get("true_from") is None or rules.parse_date(c["true_from"]), "candidate true_from")
    _check(c.get("learned_at") is None or rules.parse_rfc3339(c["learned_at"]), "candidate learned_at")
    _check("kind" in c and (c["kind"] is None or c["kind"] in rules.KINDS), "candidate kind")
    _check("published_at" in c and (c["published_at"] is None
           or rules.parse_rfc3339(c["published_at"]) is not None), "candidate published_at")
    _check(isinstance(c.get("selected"), bool), "candidate selected")
    out = {k: c[k] for k in ("value", "url", "excerpt", "provider", "kind",
                              "published_at", "retrieved_at")}
    out["true_from"] = c.get("true_from")
    out["learned_at"] = c.get("learned_at") or c["retrieved_at"]
    if field == "executives":
        _check(c.get("title") in rules.TITLES, "candidate title")
        out = {"title": c["title"], **out}
    return out


def _from_citations(field, fv, researched_at):
    """Stage 1 field: one candidate per (value, URL) its citations hold."""
    _check(fv.get("status") in ("known", "unknown"), "field status")
    if fv["value"] is None:
        return []
    _check(_value_ok(field, fv["value"]), "field value")
    out = {}
    for c in fv["citations"]:
        _check(_strings(c, ("url", "excerpt", "provider")), "citation")
        _check(c["provider"] in rules.PROVIDERS, "citation provider")
        _check(researched_at is not None, "researched_at missing")
        out.setdefault(c["url"], {
            "value": fv["value"], "url": c["url"], "excerpt": c["excerpt"],
            "provider": c["provider"], "kind": None, "published_at": None,
            "retrieved_at": researched_at, "true_from": None, "learned_at": researched_at})
    return list(out.values())


def _import_fields(f, researched_at):
    """Fields of an export, with value, status and citations derived again."""
    _check(isinstance(f, dict) and set(FIELD_NAMES) <= set(f) <= set(rules.ALL_FIELDS), "fields")
    executives = f.get("executives")
    f = {name: f[name] for name in FIELD_NAMES}
    for fv in f.values():
        _check(isinstance(fv, dict) and isinstance(fv.get("citations"), list)
               and "value" in fv, "field")
    stage2 = ["candidates" in fv for fv in f.values()]
    _check(all(stage2) or not any(stage2), "mixed field formats")
    out = {}
    for name in FIELD_NAMES:
        fv = f[name]
        if stage2[0]:
            _check(fv.get("status") in ("known", "contested", "unknown"), "field status")
            _check(isinstance(fv["candidates"], list), "candidates")
            cands = [_import_candidate(name, c) for c in fv["candidates"]]
            keys = {(rules.clean_value(c["value"]), c["url"]) for c in cands}
            _check(len(keys) == len(cands), "duplicate candidate")
        else:
            cands = _from_citations(name, fv, researched_at)
        out[name] = rules.field_result(cands)
    cands = []
    if executives is not None:
        _check(isinstance(executives, dict) and isinstance(executives.get("candidates"), list),
               "executives")
        cands = [_import_candidate("executives", c) for c in executives["candidates"]]
    out["executives"] = rules.executives_result(cands)
    for name, field in out.items():
        if field["value"] is not None:
            field["learned_at"] = researched_at
    return out


def _import_timeline(fields, evidence, researched_at, spent):
    """A dossier's builds and history from imported fields: one ready build."""
    history = blank_history()
    if researched_at is None:
        return {"builds": [], "history": history, "earlier_units": spent}
    versions = {c["url"]: c["true_from"] for f in fields.values() for c in f["candidates"]}
    for name, field in fields.items():
        if field["value"] is not None:
            history[name].append(timeline.entry("initial", field, researched_at))
    build = {"time": researched_at, "outcome": "ready", "units": spent, "fields": fields,
             "versions": [{"url": u, "true_from": t} for u, t in versions.items()], **evidence}
    return {"builds": [build], "history": history, "earlier_units": 0}


def _import_evidence(ev):
    if ev is None:
        return no_evidence()
    _check(isinstance(ev, dict) and isinstance(ev.get("pages"), list)
           and isinstance(ev.get("claims"), list), "evidence")
    for p in ev["pages"]:
        _check(_strings(p, ("url", "provider", "text")) and isinstance(p.get("rendered"), bool)
               and p["provider"] in rules.PROVIDERS, "evidence page")
    for c in ev["claims"]:
        _check(_strings(c, ("field", "url", "excerpt")) and "value" in c, "evidence claim")
    return {"pages": ev["pages"], "claims": ev["claims"]}


def parse_import(obj):
    _check(obj.get("track") == "dossier", "wrong track")
    _check(_is_int(obj.get("format_version")) and obj["format_version"] == 1, "wrong version")
    st = obj.get("state")
    _check(isinstance(st, dict), "state missing")
    for k in ("users", "tokens", "dossiers", "idempotency"):
        _check(isinstance(st.get(k), list), f"state.{k} missing")
    _check(_is_int(st.get("dossier_seq")) and st["dossier_seq"] >= 0, "dossier_seq")
    users, emails = {}, {}
    for u in st["users"]:
        _check(isinstance(u, dict))
        for k in ("id", "email", "display_name", "password_hash"):
            _check(isinstance(u.get(k), str))
        _check(u["id"] not in users and u["email"].lower() not in emails, "duplicate user")
        users[u["id"]] = {k: u[k] for k in ("id", "email", "display_name", "password_hash")}
        emails[u["email"].lower()] = u["id"]
    tokens = {}
    for t in st["tokens"]:
        _check(isinstance(t, dict) and isinstance(t.get("token"), str)
               and t.get("user_id") in users)
        tokens[t["token"]] = t["user_id"]
    dossiers, ids = {}, set()
    for d in st["dossiers"]:
        _check(isinstance(d, dict))
        for k in ("dossier_id", "domain"):
            _check(isinstance(d.get(k), str))
        _check(d.get("state") in ("ready", "failed"))
        _check(d.get("researched_at") is None or rules.parse_rfc3339(d["researched_at"]) is not None)
        _check(_is_int(d.get("spent_units")) and d["spent_units"] >= 0)
        fields = _import_fields(d.get("fields"), d["researched_at"])
        evidence = _import_evidence(d.get("evidence"))
        _check(d["domain"] not in dossiers and d["dossier_id"] not in ids, "duplicate dossier")
        ids.add(d["dossier_id"])
        dossiers[d["domain"]] = {
            "dossier_id": d["dossier_id"], "domain": d["domain"], "state": d["state"],
            "last_state": d["state"], "fields": fields, "evidence": evidence,
            "researched_at": d["researched_at"],
            "spent_units": d["spent_units"], "pre_spent": d["spent_units"], "building": False,
            **_import_timeline(fields, evidence, d["researched_at"], d["spent_units"])}
    idem = {}
    for r in st["idempotency"]:
        _check(isinstance(r, dict))
        for k in ("user_id", "method", "path", "key", "canon"):
            _check(isinstance(r.get(k), str))
        _check(_is_int(r.get("status")) and "response" in r)
        idem[(r["user_id"], r["method"], r["path"], r["key"])] = {
            "canon": r["canon"], "status": r["status"], "response": r["response"]}
    seq = st["dossier_seq"]
    if seq > 10 ** 18:
        _bad("dossier_seq")
    for d in dossiers.values():
        m = _SEQ_ID.fullmatch(d["dossier_id"])
        if m:
            seq = max(seq, int(m.group(1)))
    return users, emails, tokens, dossiers, idem, seq


async def h_import(request, raw):
    obj = parse_object(raw)
    users, emails, tokens, dossiers, idem, seq = parse_import(obj)
    for t in list(S.tasks):
        t.cancel()
    S.tasks = set()
    S.generation += 1
    S.users, S.emails, S.tokens = users, emails, tokens
    S.dossiers, S.idem = dossiers, idem
    S.dossier_seq = seq
    S.feed, S.feed_seq = [], 0
    return web.Response(status=204)


# ---------------------------------------------------------------- dispatch

async def dispatch(request):
    path = request.rel_url.path
    method = request.method
    raw = None
    if method == "GET" and path == "/health":
        return jresp(200, {"status": "ok"})
    if method == "GET":
        page = screens.answer(request)
        if page is not None:
            return page
    if method == "GET" and path == "/_test/export":
        return h_export(request)
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        raw = await request.read()

    if method == "POST":
        if path == "/_test/reset":
            return await h_reset(request, raw)
        if path == "/_test/clock":
            return await h_clock(request, raw)
        if path == "/_test/import":
            return await h_import(request, raw)
        if path == "/auth/signup":
            return await h_signup(request, raw)
        if path == "/auth/login":
            return await h_login(request, raw)
        if path == "/dossiers":
            return await h_create_dossier(request, raw)
        if path.startswith("/dossiers/") and path.endswith("/refresh") and len(path) > 18:
            return await h_refresh(request, path[len("/dossiers/"):-len("/refresh")])
    elif method == "GET":
        if path == "/dossiers":
            return h_list_dossiers(request)
        if path == "/changes":
            return h_changes(request)
        if path.startswith("/dossiers/") and len(path) > 10:
            rest = path[len("/dossiers/"):]
            domain, _, leaf = rest.partition("/")
            if leaf == "values":
                return h_values(request, domain)
            if leaf == "history":
                return h_history(request, domain)
            return h_get_dossier(request, rest)
    raise ApiError(404, "not_found", "no such route")


@web.middleware
async def errors(request, handler):
    try:
        return await handler(request)
    except ApiError as e:
        return jresp(e.status, {"error": {"code": e.code, "message": e.message}})
    except web.HTTPRequestEntityTooLarge:
        return jresp(400, {"error": {"code": "malformed_request", "message": "body too large"}})
    except asyncio.CancelledError:
        raise
    except Exception as e:  # never leak a traceback
        return jresp(500, {"error": {"code": "internal_error", "message": type(e).__name__}})


def make_app():
    app = web.Application(middlewares=[screens.shared_route_headers, errors], client_max_size=512 * 1024 * 1024)
    app.router.add_route("*", "/{tail:.*}", dispatch)
    return app


if __name__ == "__main__":
    web.run_app(make_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8080") or 8080),
                access_log=None, backlog=256)
