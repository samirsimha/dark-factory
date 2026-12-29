"""State survives `docker kill` and `docker start`.

RESTART_IMAGE=<stage 3 image> RESTART_NETWORK=<network where the mock web is `web`> \\
MOCK_URL=... python -m pytest stage-3/tests/test_restart.py
Starts and removes its own container, listening on RESTART_PORT (19005)."""
import os
import subprocess
import time

import pytest

import service as sv
from test_history_mock import MOCK, mock

IMAGE = os.environ.get("RESTART_IMAGE")
NETWORK = os.environ.get("RESTART_NETWORK")
PORT = os.environ.get("RESTART_PORT", "19005")
BASE = f"http://localhost:{PORT}"
NAME = "dossier-restart-test"
DOMAINS = ["tidemark-energy.test", "larkspur-health.test"]
pytestmark = pytest.mark.skipif(not (IMAGE and NETWORK and MOCK), reason="needs RESTART_IMAGE, RESTART_NETWORK, MOCK_URL")


def docker(*args):
    r = subprocess.run(["docker", *args], capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)


def up():
    end = time.time() + 30
    while time.time() < end:
        try:
            if sv.http(BASE, "GET", "/health")[0] == 200:
                return
        except OSError:
            time.sleep(0.05)
    raise AssertionError("not listening")


def restart():
    docker("kill", NAME)
    for attempt in range(5):    # Docker Desktop can take a moment to free the published port
        try:
            docker("start", NAME)
            break
        except AssertionError:
            if attempt == 4:
                raise
            time.sleep(1)
    up()


@pytest.fixture(scope="module", autouse=True)
def container():
    subprocess.run(["docker", "rm", "-f", NAME], capture_output=True)
    docker("run", "-d", "--name", NAME, "--network", NETWORK, "-p", f"127.0.0.1:{PORT}:8000", "-e", "PORT=8000",
           "-e", "NIMBLE_API_KEY=local", "-e", "NIMBLE_BASE_URL=http://web:8080/nimble", IMAGE)
    up()
    yield
    docker("rm", "-f", NAME)


def unchanged_by_restart(token):
    reads, state = sv.all_reads(BASE, token), sv.export(BASE)
    restart()
    assert sv.all_reads(BASE, token) == reads
    assert sv.export(BASE) == state
    return state


def test_kill_after_each_write():
    token = sv.reset(BASE)
    restart()                                   # after reset (and login)
    sv.log_in(BASE)
    s, signed = sv.http(BASE, "POST", "/auth/signup",
                        {"email": "s@example.com", "password": "another secret", "display_name": "S"})
    restart()                                   # after signup
    assert sv.http(BASE, "GET", "/dossiers", token=signed["token"])[0] == 200
    second = sv.http(BASE, "POST", "/auth/login", {"email": "s@example.com", "password": "another secret"})[1]["token"]
    restart()                                   # after login
    assert sv.http(BASE, "GET", "/dossiers", token=second)[0] == 200

    mock("POST", "/_mock/reset", {"epoch": 0})
    for d in DOMAINS:
        sv.create(BASE, token, d, "c-" + d)
    unchanged_by_restart(token)
    assert sv.http(BASE, "POST", "/_test/clock", {"now": sv.T2})[0] == 204
    restart()                                   # after clock
    s, b = sv.http(BASE, "POST", "/_test/clock", {"now": sv.T1})
    assert s == 422
    mock("POST", "/_mock/reset", {"epoch": 1})
    for d in DOMAINS:
        sv.refresh(BASE, token, d, "r-" + d)
    state = unchanged_by_restart(token)
    assert sv.http(BASE, "GET", f"/dossiers/{DOMAINS[0]}", token=token)[1]["researched_at"] == sv.T2
    last = state["state"]["feed"][-1]["seq"]

    sv.reset(BASE)
    restart()                                   # after reset
    assert sv.http(BASE, "GET", "/dossiers", token=token)[0] == 401
    assert sv.import_(BASE, state)[0] == 204
    restart()                                   # after import
    assert sv.export(BASE) == state
    # an entry added after a restart has a larger seq than every entry before it
    assert sv.http(BASE, "POST", "/_test/clock", {"now": sv.T3})[0] == 204
    mock("POST", "/_mock/reset", {"epoch": 0})
    for d in DOMAINS:
        sv.refresh(BASE, token, d, "back-" + d)
    feed = sv.http(BASE, "GET", "/changes?limit=200", token=token)[1]["changes"]
    assert feed[-1]["seq"] > last and [c["seq"] for c in feed] == sorted({c["seq"] for c in feed})


@pytest.mark.parametrize("which", ["create", "refresh"])
def test_kill_right_after_the_answer_and_during_the_build(which):
    token = sv.reset(BASE)
    mock("POST", "/_mock/reset", {"epoch": 0})
    domain = DOMAINS[0]
    before = None
    if which == "refresh":
        before = sv.create(BASE, token, domain, "c")
        history = sv.http(BASE, "GET", f"/dossiers/{domain}/history", token=token)[1]
        assert sv.http(BASE, "POST", "/_test/clock", {"now": sv.T2})[0] == 204
    mock("POST", "/_mock/reset", {"epoch": 0})
    mock("POST", "/_mock/faults", {"provider": "nimble", "mode": "delay", "seconds": 0.5,
                                   "methods": ["search", "extract", "research"]})
    path, body = ("/dossiers", {"domain": domain}) if which == "create" else (f"/dossiers/{domain}/refresh", None)
    answer = sv.http(BASE, "POST", path, body, token, "k")
    time.sleep(1.2)                             # calls have been paid for, the build still runs
    running = sv.http(BASE, "GET", "/dossiers/" + domain, token=token)[1]
    assert running["state"] == "building" and running["spent_units"] > (before or {}).get("spent_units", 0)
    restart()
    calls = len(mock("GET", "/_mock/log")["calls"])
    after = sv.http(BASE, "GET", "/dossiers/" + domain, token=token)[1]
    assert after["state"] == "failed"
    assert running["spent_units"] <= after["spent_units"] <= 80 + (before or {}).get("spent_units", 0)
    if before:
        assert after["fields"] == before["fields"] and after["researched_at"] == before["researched_at"]
        assert sv.http(BASE, "GET", f"/dossiers/{domain}/history", token=token)[1] == history
        at = sv.http(BASE, "GET", f"/dossiers/{domain}?as_of={sv.T2.replace('+', '%2B')}", token=token)[1]
        assert at["spent_units"] == after["spent_units"]
    replay = sv.http(BASE, "POST", path, body, token, "k")
    assert replay == (200, answer[1])
    time.sleep(1.5)
    assert len(mock("GET", "/_mock/log")["calls"]) == calls, "the build was not run again"
    restart()                                   # the failed build was recorded once
    assert sv.http(BASE, "GET", "/dossiers/" + domain, token=token)[1] == after


def test_kill_at_once_after_create_and_refresh():
    token = sv.reset(BASE)
    mock("POST", "/_mock/reset", {"epoch": 0})
    answer = sv.http(BASE, "POST", "/dossiers", {"domain": DOMAINS[0]}, token, "k")
    restart()
    assert sv.http(BASE, "POST", "/dossiers", {"domain": DOMAINS[0]}, token, "k") == (200, answer[1])
    answer = sv.http(BASE, "POST", f"/dossiers/{DOMAINS[0]}/refresh", None, token, "r")
    restart()
    assert sv.http(BASE, "POST", f"/dossiers/{DOMAINS[0]}/refresh", None, token, "r") == (200, answer[1])
    assert sv.ready(BASE, token, DOMAINS[0])["state"] == "failed"


def billed():
    return sum(c["cost"] for c in mock("GET", "/_mock/log")["calls"])


@pytest.mark.parametrize("after", [0.0, 0.3, 0.8, 1.2, 2.2, 3.5])
@pytest.mark.parametrize("batch", [False, True])
def test_kill_during_a_build_or_batch_counts_every_unit(after, batch):
    token = sv.reset(BASE)
    mock("POST", "/_mock/reset", {"epoch": 0})
    mock("POST", "/_mock/faults", {"provider": "nimble", "mode": "delay", "seconds": 0.5,
                                   "methods": ["search", "extract", "research"]})
    names = [*DOMAINS, "quillmate.test"] if batch else DOMAINS[:1]
    if batch:
        s, b = sv.http(BASE, "POST", "/batches", {"domains": names, "budget_units": 100}, token, "k")
    else:
        s, b = sv.http(BASE, "POST", "/dossiers", {"domain": names[0]}, token, "k")
    assert s == 202, b
    time.sleep(after)
    restart()
    time.sleep(1.0)                              # calls already out when it was killed are logged
    each = [sv.http(BASE, "GET", "/dossiers/" + d, token=token)[1] for d in names]
    assert all(d["state"] in ("ready", "failed") and d["spent_units"] <= 80 for d in each), each
    spent = sum(d["spent_units"] for d in each)
    assert billed() <= spent
    if batch:
        got = sv.http(BASE, "GET", "/batches/" + b["batch_id"], token=token)[1]
        assert got["state"] == "done" and billed() <= got["spent_units"] == spent <= 100
    restart()                                    # a second stop changes nothing
    assert [sv.http(BASE, "GET", "/dossiers/" + d, token=token)[1] for d in names] == each
    if batch:
        assert sv.http(BASE, "GET", "/batches/" + b["batch_id"], token=token)[1] == got
