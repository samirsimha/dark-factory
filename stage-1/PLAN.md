# Stage 1 plan

Spec: `sf-buildathon-2026/challenges/dossier/spec/stage-1.md` (pasted in full into the room handoffs).
Repo: `/Users/samir/Projects/dark-factory/result`, service folder `stage-1/`.

## Decisions (coordinator)

- Language: Python 3.12. Provider access only through `web_router` (`webrouter[search,extract,research]>=0.12.0`), called in-process.
- HTTP: an asyncio server (Starlette+uvicorn or aiohttp, implementer's choice), one process, in-memory state.
- State: a single in-memory store guarded by one lock; every mutating operation is atomic under it (spec §11).
- Builds: background asyncio tasks. Every build carries the store "generation"; reset/import bump it, and a build whose generation is stale never writes (spec §3.3).
- Passwords: stdlib `hashlib.scrypt`, run off the event loop (thread) so 50 concurrent logins stay under 5 s.
- Credentials: read from environment only. Nothing secret committed.
- Commits: each seat commits as itself: `git commit --author="<handle> <<handle>@dark-factory.local>"`.

## Work items (in order)

### W1 — API core with a stub build
Owns: `stage-1/` server, `Dockerfile`, `RUN.md`, `requirements.txt`, store, auth, idempotency, endpoints, export/import.
Build step is a pluggable function; in W1 it may complete `ready` with all six fields `unknown` and spend 0.
Acceptance (runnable):
1. `docker build -t dossier-s1 stage-1 && docker run -e PORT=8000 -p 8000:8000 dossier-s1` → `GET /health` 200 `{"status":"ok"}` within 60 s.
2. Reset/clock/auth/errors/domain-normalisation/idempotency/list/export/import behave per spec §3–§8, §10, §11 (curl or pytest probes against the running container).
3. Concurrency: 50 parallel `POST /dossiers` for one domain with different keys → exactly one 202, one dossier; parallel identical requests with one key → one normal response, rest 200 same body.
4. No 5xx anywhere in the probes.

### W2 — Support engine (Appendix A)
Owns: `stage-1/` support module (pure functions, no I/O) + unit tests.
Splits a page text into header/prose, prose into sentences (A.1), and for a company domain finds every
(field, normalised value, excerpt) that a sentence supports (A.2–A.5). Also verifies a given excerpt
(e.g. a research citation) against a field/value.
Acceptance: `pytest stage-1/tests` passes, covering every example in the spec (A.2 table, §4 examples, the
legal-form suffix sentence rule, amounts/scales, headcount ranges incl. stated ranges, ceo name rules,
hq_city run rule, negations, whole-word matching, non-Latin capitalised words).

### W3 — Research pipeline and budget
Owns: build implementation through `web_router`, cost accounting, citation selection, timing.
- Exactly one successful search whose query is exactly the normalised domain; other searches use other queries.
- Gather full page text (search depth or extract), one `nimble` research run asking for all six fields
  (field names as output-schema property names, domain in the query); research claims kept only if the
  citation excerpt is supported per W2.
- Hard cap: never start a call that would take the build past 80 units (§9 cost table, incl. timeouts).
- `failed` only when no provider call succeeded; provider errors never produce 5xx.
- Timing: mock (calls < 1 s) build ends < 10 s; live Nimble: no call abandoned before 30 s, ends < 300 s.
- Tavily optional; absence must not break research.
Acceptance: harness host run claims stage 1; mock call log shows ≤ 80 units per build and exactly one
domain-query search; every returned citation is a verbatim (whitespace-collapsed) prose excerpt of served text.

### W4 — Stage audit and isolated check
Reviewer re-reads the full spec for requirements the shipped tests do not cover, files gaps, and runs:
`python -m harness run --track dossier --repo /Users/samir/Projects/dark-factory/result --stage 1 --mode isolated`
from the kickoff root with `.venv` active. Stage is final when it prints `claimed stage: 1` and all items are accepted.
