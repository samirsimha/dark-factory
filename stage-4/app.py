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

import db as db_mod
import research as research_mod
import rules
import screens
import timeline

FIELD_NAMES = research_mod.FIELD_NAMES
DATA_DIR = os.environ.get("DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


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


def check_text(value, what):
    """Refuse text that cannot be written as UTF-8 (a lone surrogate from a `\\ud800`
    escape or from header bytes) anywhere in `value`: once stored it could not be sent."""
    todo = [value]
    while todo:
        v = todo.pop()
        if isinstance(v, str):
            try:
                v.encode("utf-8")
            except UnicodeEncodeError:
                raise ApiError(422, "validation_failed", f"{what} is not valid Unicode text")
        elif isinstance(v, dict):
            todo.extend(v)
            todo.extend(v.values())
        elif isinstance(v, list):
            todo.extend(v)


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
        self.batches = {}            # batch id -> batch dict
        self.batch_seq = 0
        self.feed = []               # change and correction entries, seq ascending
        self.feed_seq = 0
        self.generation = 0
        self.tasks = set()

    def now(self):
        return self.clock if self.clock is not None else datetime.now(timezone.utc)

    def now_iso(self):
        return self.now().isoformat()


S = Store()
DB = None    # opened and read back before the service listens


def no_evidence():
    return {"pages": [], "claims": []}


def blank_fields():
    return {n: rules.unknown_field() for n in rules.ALL_FIELDS}


def blank_history():
    return {n: [] for n in rules.ALL_FIELDS}


def stop_builds():
    for t in list(S.tasks):
        t.cancel()
    S.tasks = set()
    S.generation += 1


def replace_state(users, tokens, idem, dossiers, seq, feed, feed_seq, clock, batches=None, batch_seq=0):
    """Reset and import: the whole state, stored in one transaction and only then
    swapped in, so that a failed write leaves both as they were."""
    with DB.tx():
        DB.clear()
        DB.put_value("clock", clock.isoformat() if clock else None)
        DB.put_value("dossier_seq", seq)
        DB.put_value("feed_seq", feed_seq)
        DB.put_value("batch_seq", batch_seq)
        for batch in (batches or {}).values():
            DB.put_batch(batch)
        for u in users.values():
            DB.put_user(u)
        for token, uid in tokens.items():
            DB.put_token(token, uid)
        for key, record in idem.items():
            DB.put_idem(key, record)
        for d in dossiers.values():
            DB.put_dossier(d)
            for build in d["builds"]:
                DB.add_build(d["domain"], build)
            for field, entries in d["history"].items():
                for entry in entries:
                    DB.add_history(d["domain"], field, entry)
        for entry in feed:
            DB.add_feed(entry)
    stop_builds()
    S.clock = clock
    S.users = users
    S.emails = {u["email"].lower(): u["id"] for u in users.values()}
    S.tokens, S.idem, S.dossiers = tokens, idem, dossiers
    S.dossier_seq, S.feed, S.feed_seq = seq, feed, feed_seq
    S.batches, S.batch_seq = batches or {}, batch_seq


def current_of(builds):
    """What a dossier shows now: the last ready build's fields, evidence and time."""
    for b in reversed(builds):
        if b["outcome"] == "ready":
            return b["fields"], {"pages": b["pages"], "claims": b["claims"]}, b["time"]
    return blank_fields(), no_evidence(), None


def load_state():
    """Read the store back. A build a stop cut off becomes a failed build with the units
    it had spent; it is not run again, which could pass its budget."""
    data = DB.load()
    values = data["values"]
    S.clock = datetime.fromisoformat(values["clock"]) if values.get("clock") else None
    S.dossier_seq = values.get("dossier_seq", 0)
    S.feed_seq = values.get("feed_seq", 0)
    S.users = {u["id"]: u for u in data["users"]}
    S.emails = {u["email"].lower(): u["id"] for u in data["users"]}
    S.tokens, S.idem, S.feed = data["tokens"], data["idem"], data["feed"]
    S.dossiers = {}
    S.batch_seq = values.get("batch_seq", 0)
    S.batches = {b["batch_id"]: b for b in data["batches"]}
    for batch in S.batches.values():
        if batch["pending"] or batch["in_flight"]:   # what was out when it stopped counts
            batch["spent_units"] += batch["in_flight"]
            batch.update(in_flight=0, pending=[])
    builds, history = {}, {}
    for domain, build in data["builds"]:
        builds.setdefault(domain, []).append(build)
    for domain, field, entry in data["history"]:
        history.setdefault(domain, blank_history())[field].append(entry)
    for d in data["dossiers"]:
        domain = d["domain"]
        d["builds"] = builds.get(domain, [])
        d["history"] = history.get(domain) or blank_history()
        cut_off = None
        flight, d["in_flight"] = d.get("in_flight") or 0, 0
        if d["building"]:
            d["spent_units"] += flight
            cut_off = {"time": d["build_time"], "outcome": "failed",
                       "units": d["spent_units"] - d["pre_spent"]}
            d["builds"].append(cut_off)
            d.update(building=False, state="failed", last_state="failed", pre_spent=d["spent_units"])
        d["fields"], d["evidence"], _ = current_of(d["builds"])
        S.dossiers[domain] = d
        if cut_off:
            with DB.tx():
                DB.add_build(domain, cut_off)
                DB.put_dossier(d)
    # after the dossiers: each of the two is correct by itself if the service stops between
    with DB.tx():
        for batch in S.batches.values():
            DB.put_batch(batch)


# ---------------------------------------------------------------- builds

class Meter:
    """Stores a build's calls, on the dossier and on its batch, as they are made."""

    def __init__(self, gen, dossier, batch):
        self.gen, self.dossier, self.batch = gen, dossier, batch

    def _add(self, flight, billed):
        d = self.dossier
        if self.gen != S.generation or S.dossiers.get(d["domain"]) is not d:
            return
        d["in_flight"] += flight
        d["spent_units"] += billed
        if self.batch:
            self.batch["in_flight"] += flight
            self.batch["spent_units"] += billed
        with DB.tx():
            DB.put_dossier(d)
            if self.batch:
                DB.put_batch(self.batch)

    def sent(self, cost):
        self._add(cost, 0)

    def answered(self, cost, billed):
        self._add(-cost, billed)


def start_build(dossier, batch=None, **limits):
    gen = S.generation
    build_time = S.now_iso()
    dossier["build_time"] = build_time
    dossier["building"] = True
    dossier["pre_spent"] = dossier["spent_units"]
    dossier["state"] = "building"
    task = asyncio.get_running_loop().create_task(run_build(gen, dossier, build_time, batch, limits))
    S.tasks.add(task)
    task.add_done_callback(S.tasks.discard)


async def run_build(gen, dossier, build_time, batch, limits):
    result = None
    try:
        result = await research_mod.research(dossier["domain"], build_time,
                                             meter=Meter(gen, dossier, batch), **limits)
    except asyncio.CancelledError:
        raise
    except Exception:
        result = None
    if gen != S.generation or S.dossiers.get(dossier["domain"]) is not dossier:
        return
    finish_build(dossier, result, build_time, batch)


def finish_build(dossier, result, build_time, batch=None):
    """Record a completed build. No await: the build, its history, its feed entries and
    their seq all appear together."""
    units = dossier["spent_units"] - dossier["pre_spent"]
    domain = dossier["domain"]
    if batch and domain in batch["pending"]:
        batch["pending"].remove(domain)
    if result is None or not result.get("any_call_succeeded"):
        build = {"time": build_time, "outcome": "failed", "units": units}
        dossier["builds"].append(build)
        dossier["building"] = False
        dossier["state"] = dossier["last_state"] = "failed"
        with DB.tx():
            DB.add_build(domain, build)
            DB.put_dossier(dossier)
            if batch:
                DB.put_batch(batch)
        return
    fields, changes = timeline.complete(dossier["builds"], dossier["fields"],
                                        result["fields"], build_time)
    build = {"time": build_time, "outcome": "ready", "units": units, "fields": fields,
             "versions": result["versions"], **result["evidence"]}
    dossier["builds"].append(build)
    added = []
    for name, entry, feed in changes:
        dossier["history"][name].append(entry)
        if feed:
            S.feed_seq += 1
            added.append({"seq": S.feed_seq, "domain": domain, **feed})
    S.feed.extend(added)
    dossier["fields"] = fields
    dossier["evidence"] = result["evidence"]
    dossier["researched_at"] = build_time
    dossier["building"] = False
    dossier["state"] = dossier["last_state"] = "ready"
    with DB.tx():
        DB.add_build(domain, build)
        DB.put_dossier(dossier)
        for name, entry, _ in changes:
            DB.add_history(domain, name, entry)
        for entry in added:
            DB.add_feed(entry)
        DB.put_value("feed_seq", S.feed_seq)
        if batch:
            DB.put_batch(batch)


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
    check_text([email, password, name], "the account")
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
    with DB.tx():
        DB.put_user(S.users[uid])
        DB.put_token(token, uid)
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
    with DB.tx():
        DB.put_token(token, uid)
    return jresp(200, {"user_id": uid, "display_name": user["display_name"], "token": token})


# ---------------------------------------------------------------- idempotency

def idem_key(request):
    k = request.headers.get("Idempotency-Key")
    if k is None or k == "":
        raise ApiError(400, "missing_idempotency_key", "Idempotency-Key required")
    return k


def idem_check_len(key):
    check_text(key, "Idempotency-Key")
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

def new_dossier(domain):
    S.dossier_seq += 1
    d = {"dossier_id": f"d_{S.dossier_seq}", "domain": domain, "state": "building",
         "last_state": None, "fields": blank_fields(), "researched_at": None,
         "spent_units": 0, "pre_spent": 0, "building": False, "build_time": None,
         "evidence": no_evidence(), "builds": [], "history": blank_history(),
         "earlier_units": 0, "in_flight": 0}
    S.dossiers[domain] = d
    return d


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
    created = d is None
    if created:
        d = new_dossier(domain)
        start_build(d)
        status = 202
    else:
        status = 200
    resp = dossier_summary(d)
    idem_store(rk, canon, status, resp)
    with DB.tx():
        if created:
            DB.put_dossier(d)
            DB.put_value("dossier_seq", S.dossier_seq)
        DB.put_idem(rk, S.idem[rk])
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
    started = not d["building"]
    if started:
        start_build(d)
    resp = {"dossier_id": d["dossier_id"], "domain": d["domain"], "state": "building"}
    idem_store(rk, canon, 202, resp)
    with DB.tx():
        if started:
            DB.put_dossier(d)
        DB.put_idem(rk, S.idem[rk])
    return jresp(202, resp)


# ---------------------------------------------------------------- batches

MAX_BATCH_DOMAINS = 50
MAX_BATCH_BUDGET = 100_000
RESEARCH_FIRST_UNITS = 45    # per new company; below this research waits for the cheap calls


def batch_view(batch):
    return {"batch_id": batch["batch_id"], "state": "running" if batch["pending"] else "done",
            "budget_units": batch["budget_units"], "spent_units": batch["spent_units"],
            "dossiers": [{"domain": n, "state": S.dossiers[n]["state"]} for n in batch["domains"]]}


async def h_create_batch(request, raw):
    uid = authenticate(request)
    key = idem_key(request)
    body = parse_object(raw)
    idem_check_len(key)
    canon = json.dumps([body.get("domains", "\u0000missing"), body.get("budget_units", "\u0000missing")],
                       sort_keys=True)
    rk = (uid, "POST", request.rel_url.raw_path, key)
    replay = idem_lookup(rk, canon)
    if replay is not None:
        return replay
    given = body.get("domains")
    if given is None:
        raise ApiError(422, "validation_failed", "domains is required")
    if not isinstance(given, list):
        raise ApiError(400, "malformed_request", "domains must be a list")
    if not 1 <= len(given) <= MAX_BATCH_DOMAINS:
        raise ApiError(422, "validation_failed", "domains must name 1..50 companies")
    if not all(isinstance(n, str) for n in given):
        raise ApiError(400, "malformed_request", "a domain must be a string")
    domains = [normalise_domain(n) for n in given]
    if len(set(domains)) != len(domains):
        raise ApiError(422, "validation_failed", "a domain is named twice")
    budget = body.get("budget_units")
    if not _is_int(budget) or not 1 <= budget <= MAX_BATCH_BUDGET:
        raise ApiError(422, "validation_failed", "budget_units must be an integer 1..100000")
    new = [n for n in domains if n not in S.dossiers]
    S.batch_seq += 1
    batch = {"batch_id": f"b_{S.batch_seq}", "user_id": uid, "budget_units": budget, "spent_units": 0,
             "in_flight": 0, "domains": domains, "pending": list(new)}
    S.batches[batch["batch_id"]] = batch
    pool = research_mod.Pool(budget)
    created = []
    for domain in new:
        d = new_dossier(domain)
        start_build(d, batch, pool=pool, research_last=budget < RESEARCH_FIRST_UNITS * len(new))
        created.append(d)
    resp = batch_view(batch)
    idem_store(rk, canon, 202, resp)
    with DB.tx():
        DB.put_batch(batch)
        for d in created:
            DB.put_dossier(d)
        DB.put_value("dossier_seq", S.dossier_seq)
        DB.put_value("batch_seq", S.batch_seq)
        DB.put_idem(rk, S.idem[rk])
    return jresp(202, resp)


def h_get_batch(request, batch_id):
    uid = authenticate(request)
    batch = S.batches.get(batch_id)
    if batch is None or batch["user_id"] != uid:
        raise ApiError(404, "not_found", "no such batch")
    return jresp(200, batch_view(batch))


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
    check_text([[u.get(k) for k in ("id", "email", "password", "display_name")]
                for u in users_in if isinstance(u, dict)], "a user")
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
    replace_state({u["id"]: u for u in users}, {}, {}, {}, 0, [], 0, clock)
    return web.Response(status=204)


async def h_clock(request, raw):
    body = parse_object(raw)
    if "now" not in body or body["now"] is None:
        raise ApiError(422, "validation_failed", "now is required")
    dt = parse_timestamp(body["now"])
    if dt < S.now():
        raise ApiError(422, "validation_failed", "clock cannot move backwards")
    S.clock = dt
    with DB.tx():
        DB.put_value("clock", dt.isoformat())
    return web.Response(status=204)


def exported_batch(batch):
    """A batch as `done`: the dossiers its running builds work on are exported as they were
    before those builds, so what they have spent is left out."""
    running = [S.dossiers[n] for n in batch["pending"]]
    return {"batch_id": batch["batch_id"], "user_id": batch["user_id"],
            "budget_units": batch["budget_units"], "domains": batch["domains"],
            "spent_units": batch["spent_units"] - sum(d["spent_units"] - d["pre_spent"] for d in running)}


def h_export(request):
    dossiers = []
    for d in S.dossiers.values():
        dossiers.append({
            "dossier_id": d["dossier_id"], "domain": d["domain"],
            "state": (d["last_state"] or "failed") if d["building"] else d["state"],
            "fields": d["fields"], "researched_at": d["researched_at"],
            "spent_units": d["pre_spent"] if d["building"] else d["spent_units"],
            "evidence": d["evidence"], "builds": d["builds"], "history": d["history"],
            "earlier_units": d["earlier_units"],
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
        "batches": [exported_batch(b) for b in S.batches.values()], "batch_seq": S.batch_seq,
        # stage 1 requires format_version 1, so the stage 4 shape is marked here
        "stage": 4, "feed": S.feed, "feed_seq": S.feed_seq,
    }
    return jresp(200, {"track": "dossier", "format_version": 1, "state": state})


def _bad(msg="invalid state"):
    raise ApiError(422, "validation_failed", msg)


def _check(cond, msg="invalid state"):
    if not cond:
        _bad(msg)


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


_SEQ_ID = re.compile(r"d_([0-9]{1,18})")
_BATCH_ID = re.compile(r"b_([0-9]{1,18})")


def _value_ok(field, v):
    if field in rules.INT_FIELDS:
        return _is_int(v)
    return isinstance(v, str)


def _strings(obj, keys):
    return isinstance(obj, dict) and all(isinstance(obj.get(k), str) for k in keys)


def _is_date(v):
    return v is None or rules.parse_date(v) is not None


def _is_time(v):
    return rules.parse_rfc3339(v) is not None


def _import_candidate(field, c):
    """A validated candidate of a stage 2 or stage 3 export (`selected` is derived again)."""
    _check(_strings(c, ("url", "excerpt", "provider", "retrieved_at")), "candidate")
    _check(c["provider"] in rules.PROVIDERS, "candidate provider")
    _check(_value_ok(field, c.get("value")), "candidate value")
    _check("kind" in c and (c["kind"] is None or c["kind"] in rules.KINDS), "candidate kind")
    _check("published_at" in c and (c["published_at"] is None or _is_time(c["published_at"])),
           "candidate published_at")
    _check(isinstance(c.get("selected"), bool), "candidate selected")
    return {k: c[k] for k in ("value", "url", "excerpt", "provider", "kind",
                              "published_at", "retrieved_at")}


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
        out.setdefault(c["url"], {
            "value": fv["value"], "url": c["url"], "excerpt": c["excerpt"],
            "provider": c["provider"], "kind": None, "published_at": None,
            "retrieved_at": researched_at})
    return list(out.values())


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


def _upgrade_dossier(d, domain):
    """A stage 1 or stage 2 dossier: at most one ready build, at its researched_at, holding
    what the export holds; one `initial` entry per field with a value. `executives` has no
    candidates, whatever the kept pages say."""
    researched_at, spent = d.get("researched_at"), d["spent_units"]
    f = d.get("fields")
    _check(isinstance(f, dict) and set(f) == set(FIELD_NAMES), "fields")
    for fv in f.values():
        _check(isinstance(fv, dict) and isinstance(fv.get("citations"), list)
               and "value" in fv, "field")
    stage2 = ["candidates" in fv for fv in f.values()]
    _check(all(stage2) or not any(stage2), "mixed field formats")
    evidence = _import_evidence(d.get("evidence"))
    pages = {p["url"]: p for p in evidence["pages"]}
    dates = {url: rules.true_from(p["text"], rules.page_meta(p["text"], url, domain)[1])
             for url, p in pages.items()}
    fields, versions = {}, dict(dates)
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
        _check(researched_at is not None or not cands, "researched_at missing")
        for c in cands:
            # with no kept page at all the state began in stage 1: its dates are unknown
            if c["url"] in pages:
                c["true_from"] = dates[c["url"]]
            else:
                c["true_from"] = rules.true_from("", c["published_at"]) if pages else None
            c["learned_at"] = c["retrieved_at"]
            c["origin"] = rules.host_of(c["url"])     # the export records none
            versions.setdefault(c["url"], c["true_from"])
        fields[name] = rules.field_result(cands)
        if fields[name]["value"] is not None:
            fields[name]["learned_at"] = researched_at
    fields["executives"] = rules.unknown_field()
    fields["investors"] = rules.unknown_field()
    for name, since in timeline.corroborations([(fields, researched_at)])[0].items():
        fields[name]["corroborated_since"] = since
    history = blank_history()
    if researched_at is None:    # never built: the next ready build is its first
        return [], history, spent
    for name, field in fields.items():
        if field["value"] is not None:
            history[name].append(timeline.entry("initial", field, researched_at))
    build = {"time": researched_at, "outcome": "ready", "units": spent, "fields": fields,
             "versions": [{"url": u, "true_from": t} for u, t in versions.items()], **evidence}
    return [build], history, 0


def _value_shape(name, v):
    if v is None:
        return True
    if name == "investors":
        return isinstance(v, list) and len(v) > 0 and all(isinstance(x, str) for x in v)
    if name != "executives":
        return _value_ok(name, v)
    return (isinstance(v, list) and len(v) > 0
            and all(_strings(m, ("title", "name")) and set(m) == {"title", "name"}
                    and m["title"] in rules.TITLES for m in v))


NEW_KEYS = ("origins", "corroborated", "corroborated_since")    # what stage 4 added to a field
STAGE3_NAMES = tuple(n for n in rules.ALL_FIELDS if n != "investors")


def _stage3_field(field):
    return {k: v for k, v in field.items() if k not in NEW_KEYS}


def _is_origin(c):
    o = c.get("origin")     # a URL's host is one even where it is not a domain
    return isinstance(o, str) and (o == rules.host_of(c["url"]) or rules.norm_domain(o) == o)


def _check_field(name, fv, stage):
    """A stored field must be exactly what the selection rule makes of its candidates."""
    _check(isinstance(fv, dict) and isinstance(fv.get("candidates"), list), "build field")
    for c in fv["candidates"]:
        _import_candidate(name, c)
        _check("true_from" in c and _is_date(c["true_from"]), "candidate true_from")
        _check(_is_time(c.get("learned_at")), "candidate learned_at")
        _check(name != "executives" or c.get("title") in rules.TITLES, "candidate title")
        _check(stage == 3 or _is_origin(c), "candidate origin")
    want = rules.result(name, fv["candidates"])
    if stage == 3:
        want = _stage3_field(want)
    else:   # the value of corroborated_since is checked against all the builds together
        want["corroborated_since"] = fv.get("corroborated_since")
    if want["value"] is not None:
        _check(_is_time(fv.get("learned_at")), "field learned_at")
        want["learned_at"] = fv["learned_at"]
    _check(want == fv, "field does not follow from its candidates")


def _check_build(b, stage):
    _check(isinstance(b, dict) and b.get("outcome") in ("ready", "failed"), "build")
    _check(_is_time(b.get("time")), "build time")
    _check(_is_int(b.get("units")) and b["units"] >= 0, "build units")
    if b["outcome"] == "failed":
        return
    fields = b.get("fields")
    names = STAGE3_NAMES if stage == 3 else rules.ALL_FIELDS
    _check(isinstance(fields, dict) and set(fields) == set(names), "build fields")
    for name, fv in fields.items():
        _check_field(name, fv, stage)
    _check("pages" in b and "claims" in b, "build evidence")
    _import_evidence(b)
    _check(isinstance(b.get("versions"), list), "versions")
    for v in b["versions"]:
        _check(_strings(v, ("url",)) and "true_from" in v and _is_date(v["true_from"]), "version")


def _check_history(history, names):
    _check(isinstance(history, dict) and set(history) == set(names), "history")
    for name, entries in history.items():
        _check(isinstance(entries, list), "history")
        for e in entries:
            _check(isinstance(e, dict) and set(e) == {"type", "value", "true_from", "learned_at", "citations"},
                   "history entry")
            _check(e["type"] in ("initial", "change", "correction"), "history type")
            _check(_value_shape(name, e["value"]), "history value")
            _check(_is_date(e["true_from"]) and _is_time(e["learned_at"]), "history times")
            _check(isinstance(e["citations"], list)
                   and all(_strings(c, ("url", "excerpt", "provider")) for c in e["citations"]), "history citations")


def _from_stage3(build):
    """A ready build of a stage 3 export with what stage 4 adds but corroborated_since.
    Nothing is read again: kinds and values stay, and each candidate's origin is its URL's."""
    fields = {}
    for name, old in build["fields"].items():
        field = rules.result(name, [dict(c, origin=rules.host_of(c["url"])) for c in old["candidates"]])
        if "learned_at" in old:
            field["learned_at"] = old["learned_at"]
        fields[name] = field
    fields["investors"] = rules.unknown_field()
    return dict(build, fields=fields)


def _kept_dossier(d, stage):
    """A stage 3 or stage 4 dossier: every part checked, a stage 3 one then given the new keys."""
    builds, history, earlier = d.get("builds"), d.get("history"), d.get("earlier_units")
    _check(isinstance(builds, list), "builds")
    for b in builds:
        _check_build(b, stage)
    names = STAGE3_NAMES if stage == 3 else rules.ALL_FIELDS
    _check_history(history, names)
    _check(_is_int(earlier) and earlier >= 0, "earlier_units")
    _check(earlier + sum(b["units"] for b in builds) == d["spent_units"], "units do not add up")
    fields, evidence, researched_at = current_of(builds)
    if stage == 3 and researched_at is None:
        fields = {n: _stage3_field(rules.unknown_field()) for n in names}
    _check(researched_at == d.get("researched_at"), "researched_at does not match the builds")
    _check(d.get("fields") == fields, "fields do not match the builds")
    _check(d.get("evidence") == evidence, "evidence does not match the builds")
    if stage == 3:
        builds = [_from_stage3(b) if b["outcome"] == "ready" else b for b in builds]
        history = dict(history, investors=[])
    ready = [b for b in builds if b["outcome"] == "ready"]
    walk = timeline.corroborations([(b["fields"], b["time"]) for b in ready])
    for b, since in zip(ready, walk):
        for name, field in b["fields"].items():
            if stage == 3:
                field["corroborated_since"] = since[name]
            _check(field["corroborated_since"] == since[name], "corroborated_since does not follow")
    return builds, history, earlier


def _import_batches(st, users, dossiers):
    batches, seq = st.get("batches"), st.get("batch_seq")
    _check(isinstance(batches, list) and _is_int(seq) and 0 <= seq <= 10 ** 18, "batches")
    out = {}
    for b in batches:
        _check(_strings(b, ("batch_id", "user_id")) and b["batch_id"] not in out, "batch")
        _check(b["user_id"] in users, "batch owner")
        budget, spent, domains = b.get("budget_units"), b.get("spent_units"), b.get("domains")
        _check(_is_int(budget) and 1 <= budget <= MAX_BATCH_BUDGET, "batch budget")
        _check(_is_int(spent) and 0 <= spent <= budget, "batch spending")
        _check(isinstance(domains, list) and 1 <= len(domains) <= MAX_BATCH_DOMAINS
               and all(isinstance(n, str) and n in dossiers for n in domains)
               and len(set(domains)) == len(domains), "batch dossiers")
        out[b["batch_id"]] = {"batch_id": b["batch_id"], "user_id": b["user_id"], "budget_units": budget,
                              "spent_units": spent, "in_flight": 0, "domains": domains, "pending": []}
        m = _BATCH_ID.fullmatch(b["batch_id"])
        if m:
            seq = max(seq, int(m.group(1)))
    return out, seq


def _check_feed(feed, feed_seq, dossiers, names):
    _check(isinstance(feed, list) and _is_int(feed_seq) and feed_seq >= 0, "feed")
    last = 0
    for e in feed:
        _check(isinstance(e, dict) and set(e) == {"seq", "domain", "field", "type", "from", "to",
                                                  "true_from", "learned_at"}, "feed entry")
        _check(_is_int(e["seq"]) and e["seq"] > last, "feed seq")
        last = e["seq"]
        _check(isinstance(e["domain"], str) and e["domain"] in dossiers, "feed domain")
        _check(e["field"] in names and e["type"] in ("change", "correction"), "feed kind")
        _check(_value_shape(e["field"], e["from"]) and _value_shape(e["field"], e["to"]), "feed values")
        _check(_is_date(e["true_from"]) and _is_time(e["learned_at"]), "feed times")
    _check(last <= feed_seq <= 10 ** 18, "feed_seq")


def parse_import(obj):
    """The state an export holds, checked in full before anything is changed."""
    _check(obj.get("track") == "dossier", "wrong track")
    _check(_is_int(obj.get("format_version")) and obj["format_version"] == 1, "wrong version")
    st = obj.get("state")
    _check(isinstance(st, dict), "state missing")
    for k in ("users", "tokens", "dossiers", "idempotency"):
        _check(isinstance(st.get(k), list), f"state.{k} missing")
    _check(_is_int(st.get("dossier_seq")) and st["dossier_seq"] >= 0, "dossier_seq")
    stage = st.get("stage")     # stages 1 and 2 wrote none
    _check("stage" not in st or (_is_int(stage) and stage in (3, 4)), "stage")
    users, emails = {}, set()
    for u in st["users"]:
        _check(isinstance(u, dict))
        for k in ("id", "email", "display_name", "password_hash"):
            _check(isinstance(u.get(k), str))
        _check(u["id"] not in users and u["email"].lower() not in emails, "duplicate user")
        users[u["id"]] = {k: u[k] for k in ("id", "email", "display_name", "password_hash")}
        emails.add(u["email"].lower())
    tokens = {}
    for t in st["tokens"]:
        _check(_strings(t, ("token", "user_id")) and t["user_id"] in users, "token")
        tokens[t["token"]] = t["user_id"]
    dossiers, ids = {}, set()
    for d in st["dossiers"]:
        _check(isinstance(d, dict))
        for k in ("dossier_id", "domain"):
            _check(isinstance(d.get(k), str))
        _check(d.get("state") in ("ready", "failed"))
        _check(d.get("researched_at") is None or _is_time(d["researched_at"]), "researched_at")
        _check(_is_int(d.get("spent_units")) and d["spent_units"] >= 0)
        _check(d["domain"] not in dossiers and d["dossier_id"] not in ids, "duplicate dossier")
        ids.add(d["dossier_id"])
        builds, history, earlier = _kept_dossier(d, stage) if stage else _upgrade_dossier(d, d["domain"])
        fields, evidence, _ = current_of(builds)
        dossiers[d["domain"]] = {
            "dossier_id": d["dossier_id"], "domain": d["domain"], "state": d["state"],
            "last_state": d["state"], "researched_at": d.get("researched_at"),
            "spent_units": d["spent_units"], "pre_spent": d["spent_units"],
            "building": False, "build_time": None, "earlier_units": earlier, "in_flight": 0,
            "fields": fields, "evidence": evidence, "builds": builds, "history": history}
    idem = {}
    for r in st["idempotency"]:
        _check(isinstance(r, dict))
        for k in ("user_id", "method", "path", "key", "canon"):
            _check(isinstance(r.get(k), str))
        _check(_is_int(r.get("status")) and "response" in r)
        idem[(r["user_id"], r["method"], r["path"], r["key"])] = {
            "canon": r["canon"], "status": r["status"], "response": r["response"]}
    seq = st["dossier_seq"]
    _check(seq <= 10 ** 18, "dossier_seq")
    for d in dossiers.values():
        m = _SEQ_ID.fullmatch(d["dossier_id"])
        if m:
            seq = max(seq, int(m.group(1)))
    feed, feed_seq = [], 0
    if stage:
        feed, feed_seq = st.get("feed"), st.get("feed_seq")
        _check_feed(feed, feed_seq, dossiers, STAGE3_NAMES if stage == 3 else rules.ALL_FIELDS)
    batches, batch_seq = _import_batches(st, users, dossiers) if stage == 4 else ({}, 0)
    return users, tokens, idem, dossiers, seq, feed, feed_seq, batches, batch_seq


async def h_import(request, raw):
    obj = parse_object(raw)
    check_text(obj.get("state"), "state")
    *state, batches, batch_seq = parse_import(obj)
    # the clock is this service's, not the export's
    replace_state(*state, S.clock, batches, batch_seq)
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
        if path == "/batches":
            return await h_create_batch(request, raw)
        if path.startswith("/dossiers/") and path.endswith("/refresh") and len(path) > 18:
            return await h_refresh(request, path[len("/dossiers/"):-len("/refresh")])
    elif method == "GET":
        if path == "/dossiers":
            return h_list_dossiers(request)
        if path == "/changes":
            return h_changes(request)
        if path.startswith("/batches/") and len(path) > 9:
            return h_get_batch(request, path[len("/batches/"):])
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


def open_store(directory=DATA_DIR):
    global DB
    DB = db_mod.Db(directory)
    load_state()


def make_app():
    if DB is None:
        open_store()
    app = web.Application(middlewares=[screens.shared_route_headers, errors], client_max_size=512 * 1024 * 1024)
    app.router.add_route("*", "/{tail:.*}", dispatch)
    return app


if __name__ == "__main__":
    web.run_app(make_app(), host="0.0.0.0", port=int(os.environ.get("PORT", "8080") or 8080),
                access_log=None, backlog=256)
