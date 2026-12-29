"""Batches: the shared budget, against the mock web's own call log; validation; failure.

BASE_URL=<this stage's service> MOCK_URL=<its mock web> python -m pytest tests/test_batches.py"""
import asyncio
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

import service as sv

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import research  # noqa: E402

BASE, MOCK = os.environ.get("BASE_URL"), os.environ.get("MOCK_URL")
served = pytest.mark.skipif(not (BASE and MOCK), reason="needs BASE_URL, MOCK_URL")
DOMAINS = ["tidemark-energy.test", "larkspur-health.test", "quillmate.test"]


def test_pool_is_shared_and_never_overdrawn():
    async def run():
        pool = research.Pool(5)
        a, b = research.Ledger(None, pool=pool), research.Ledger(None, pool=pool)
        assert await a.reserve(3)
        assert await b.reserve(1)
        later = asyncio.ensure_future(b.reserve(3))    # does not fit while others hold units
        await asyncio.sleep(0)
        assert not later.done()
        a.settle(3, 0)                                 # refused calls cost nothing
        assert await later
        b.settle(1, 1)
        b.settle(3, 3)
        assert pool.spent == 4 and pool.reserved == 0 and a.room() == 1
        assert await a.reserve(1) and not await b.reserve(research.BUDGET + 1)
        a.settle(1, 1)
        assert not await a.reserve(1)                  # nothing held, nothing left: not made

    asyncio.run(run())


def mock(method, path, body=None):
    return sv.http(MOCK, method, path, body, headers={"X-Mock-Admin": "local-admin"})


def billed():
    return sum(c["cost"] for c in mock("GET", "/_mock/log")[1]["calls"])


def fresh():
    token = sv.reset(BASE)
    mock("POST", "/_mock/reset", {"epoch": 0})
    return token


def start(token, domains, budget, key="k"):
    return sv.http(BASE, "POST", "/batches", {"domains": domains, "budget_units": budget}, token, key)


def done(token, batch_id, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        s, b = sv.http(BASE, "GET", "/batches/" + batch_id, token=token)
        assert s == 200, b
        if b["state"] == "done":
            return b
        time.sleep(0.1)
    raise AssertionError("still running")


def units(token, domains):
    return [sv.http(BASE, "GET", "/dossiers/" + d, token=token)[1]["spent_units"] for d in domains]


@served
@pytest.mark.parametrize("budget", [1, 2, 24, 25, 26, 27, 40, 79, 80, 81, 200])
@pytest.mark.parametrize("companies", [1, 2, 3])
def test_spending_stays_within_the_budget(budget, companies):
    token = fresh()
    s, b = start(token, DOMAINS[:companies], budget)
    assert s == 202 and b["budget_units"] == budget, b
    b = done(token, b["batch_id"])
    each = units(token, DOMAINS[:companies])
    assert billed() == b["spent_units"] == sum(each) <= budget
    assert all(u <= 80 for u in each)
    assert [d["state"] for d in b["dossiers"]] == ["ready"] * companies, b
    if budget >= 24:
        assert b["spent_units"] >= min(budget, 24)


@served
def test_two_batches_share_a_company_and_a_known_company_is_not_researched_again():
    token = fresh()
    sv.create(BASE, token, DOMAINS[0], "c")
    before = billed()
    s, first = start(token, DOMAINS[:2], 100, "a")
    s2, second = start(token, [DOMAINS[1].upper(), DOMAINS[2]], 100, "b")
    assert (s, s2) == (202, 202)
    assert second["dossiers"][0]["domain"] == DOMAINS[1]
    first, second = done(token, first["batch_id"]), done(token, second["batch_id"])
    sv.ready(BASE, token, DOMAINS[1])
    assert billed() == before + first["spent_units"] + second["spent_units"]
    assert first["spent_units"] <= 80 and second["spent_units"] <= 80
    s, none = start(token, DOMAINS, 100, "c")
    assert s == 202 and none["state"] == "done" and none["spent_units"] == 0


@served
def test_requests():
    token = fresh()
    ok = {"domains": DOMAINS[:1], "budget_units": 5}
    assert sv.http(BASE, "POST", "/batches", ok)[0] == 401
    assert sv.http(BASE, "POST", "/batches", ok, token)[0] == 400
    cases = [({}, 422), ({"budget_units": 5}, 422), ({"domains": None, "budget_units": 5}, 422),
             ({"domains": [], "budget_units": 5}, 422), ({"domains": "a.test", "budget_units": 5}, 400),
             ({"domains": [1], "budget_units": 5}, 400), ({"domains": ["nodot"], "budget_units": 5}, 422),
             ({"domains": ["a.test", "A.test"], "budget_units": 5}, 422),
             ({"domains": [f"c{i}.test" for i in range(51)], "budget_units": 5}, 422),
             ({"domains": ["a.test", "\ud800.test"], "budget_units": 5}, 422)]
    cases += [(dict(ok, budget_units=v), 422) for v in (None, 0, -1, 100001, True, "200", 1.5, 200.0, [5])]
    for body, want in cases:
        s, got = sv.http(BASE, "POST", "/batches", body, token, "same")
        assert s == want, (body, s, got)
    assert sv.http(BASE, "GET", "/dossiers", token=token)[1]["dossiers"] == [] and billed() == 0
    s, b = sv.http(BASE, "POST", "/batches", ok, token, "same")     # a refused request leaves the key free
    assert s == 202 and b["batch_id"] == "b_1"
    assert sv.http(BASE, "POST", "/batches", ok, token, "same") == (200, b)
    assert sv.http(BASE, "POST", "/batches", dict(ok, budget_units=6), token, "same")[0] == 409
    assert sv.http(BASE, "POST", "/batches", dict(ok, budget_units=5.0), token, "same")[0] == 409
    assert sv.http(BASE, "GET", "/batches/b_1")[0] == 401
    assert sv.http(BASE, "GET", "/batches/b_2", token=token)[0] == 404
    other = sv.http(BASE, "POST", "/auth/signup",
                    {"email": "o@example.com", "password": "another secret", "display_name": "O"})[1]["token"]
    assert sv.http(BASE, "GET", "/batches/b_1", token=other)[0] == 404
    done(token, "b_1")


@served
def test_the_same_request_thirty_times_at_once():
    token = fresh()
    with ThreadPoolExecutor(30) as pool:
        answers = list(pool.map(lambda _: start(token, DOMAINS, 60), range(30)))
    assert sorted(s for s, _ in answers) == [200] * 29 + [202]
    assert {b["batch_id"] for _, b in answers} == {"b_1"}
    b = done(token, "b_1")
    assert billed() == b["spent_units"] <= 60


def faults(methods, mode, **more):
    s, b = mock("POST", "/_mock/faults", {"provider": "nimble", "methods": methods, "mode": mode, **more})
    assert s == 204, b


ALL = ["search", "extract", "research"]


@served
@pytest.mark.parametrize("name,methods,mode,state", [
    ("research", ["research"], "error", "ready"), ("search", ["search"], "error", "ready"),
    ("extract", ["extract"], "error", "ready"), ("research 429", ["research"], "rate_limit", "ready"),
    ("all", ALL, "error", "failed"), ("all 429", ALL, "rate_limit", "ready"),     # the mock refuses three times at most
    ("throttle", ALL, "throttle", "ready")])
def test_a_provider_failing_ends_the_build_within_the_bound(name, methods, mode, state):
    token = fresh()
    faults(methods, mode)
    faults([m for m in ALL if m not in methods], "delay", seconds=1)
    began = time.time()
    s, b = start(token, DOMAINS[:2], 200)
    b = done(token, b["batch_id"])
    took = time.time() - began
    assert [d["state"] for d in b["dossiers"]] == [state] * 2, (name, b)
    assert billed() == b["spent_units"], name
    print(f"{name}: {took:.1f}s {b['spent_units']} units")
    assert took < (45 if "429" in name or name == "throttle" else 10), took
