# Dossier, built by a team of agents

Dossier is an HTTP service that researches a company from its web domain. It returns a short dossier of facts, and each fact comes with exact quotations from web pages the service read.

A coordinator, an implementer and a reviewer, all AI agents, built it in four stages. Each stage has its own spec, which stayed closed until the stage before it was final. All four stages are finished. `FACTORY.md` tells how the work went.

## What Dossier does

- **Fields:** legal name, headquarters city, chief executive, founding year, headcount range and total funding. Stage 3 adds executives, the history of each field and a feed of changes. Stage 4 adds investors.
- **Evidence:** fixed text rules decide whether a sentence supports a value. When sources disagree, the field is marked `contested` and every reported value is kept.
- **Independent sources:** copies, syndicated articles and lookalike sites count as one source, so a dossier shows whether two independent origins back a value.
- **Batches:** up to 50 companies can be researched under one shared budget.
- **Budget:** one research build spends at most 80 units on searches, page reads and research runs.
- **Accounts and retries:** sign-up, bearer tokens, and safe repeats of a request whose answer was lost.
- **Screens:** a browser interface for the dossier list, each dossier, its evidence and the contested fields.
- **Built with:** Python 3.12, aiohttp and Docker. All web access goes through the `webrouter` package, using Nimble.

## Results so far

| Stage | Adds | State | Test harness, host and isolated |
|---|---|---|---|
| 1 | API, accounts, budget, six cited fields, export and import | Final, `stage-1-final` | 122 passed |
| 2 | Competing sources, browser-rendered pages, screens | Final, `stage-2-final` | Stage 1: 122 passed. Stage 2: 12 passed |
| 3 | History, change feed, executives, restarts | Final, `stage-3-final` | Stage 1: 122 passed. Stage 2: 12 passed. Stage 3: 9 passed |
| 4 | Independent sources, investors, batches, provider failures | Final, `stage-4-final` | Stage 1: 122 passed. Stage 2: 12 passed. Stage 3: 9 passed. Stage 4: 10 passed |

The harness ships only part of the full test set, so these results are a guide, not a final grade. The reviewer also writes its own checks from each spec. All testing so far uses a mock web; the live Nimble provider is untested because no API key was available.

## Run it

This runs stage 4, the finished service:

```sh
docker build -t dossier-s4 stage-4
docker run --rm -e PORT=8000 -p 8000:8000 dossier-s4
```

Then open http://localhost:8000. Research needs a provider: add `-e NIMBLE_API_KEY=...` to use live Nimble. Never commit a key. Each stage's `RUN.md` has the details.

## How the agent loop works

1. The coordinator turns the stage spec into a numbered list of requirements, `PLAN.md`, and splits it into work items.
2. The reviewer writes its own checks from the spec before reading any code, and commits them as `REVIEW-PLAN.md`.
3. The implementer builds one item, tests it and hands over an exact commit.
4. The reviewer rebuilds that commit, runs its checks, and accepts or rejects it with evidence.
5. After three rejections an item goes into `BLOCKERS.md` and the team moves on.
6. When the reviewer accepts the whole stage, the coordinator tags it, freezes its folder and copies it to start the next one.

Stage 1's four items each needed one round of fixes. In stage 2, the evidence item was rejected three times, a follow-up split from it was rejected once, and the screens were accepted first time. In stage 3, one of three items was rejected once. In stage 4, one of three was rejected once, for an outdated test. `RUNLOG.md` records every verdict and its reason.

## Known gaps

- **B1:** a stage 1 export holds only the winning value's citations. After an upgrade, a field whose sources disagreed looks settled until it is refreshed.
- **B2:** a build should finish within 10 seconds when each provider call answers within one second. When about 10 or more builds run at once and calls take about 0.9 seconds, some take longer. This applies to stages 2, 3 and 4.
- **B3:** a stage 2 export holds only the last successful build, so upgrading to stage 3 loses the earlier ones.
- **B4:** in stages 1 and 2, a sign-up containing broken Unicode can cause a server error and break export until a reset or restart.

`BLOCKERS.md` has the evidence for each. Smaller gaps are listed in the stage plans.

## What is in this repository

| Path | Contents |
|---|---|
| `stage-1/` to `stage-4/` | A complete copy of the service at each stage, with its tests, plan and run instructions |
| `mandates/` | The role files for the coordinator, implementer and reviewer |
| `FACTORY.md` | How the team worked: seats, rejects, time, usage, results and gaps |
| `RUNLOG.md` | Every dispatch, verdict and tag, with times |
| `BLOCKERS.md` | Known gaps and their evidence |

The stage specs, the test harness and the mock web belong to the buildathon kit and are not included. The reviewer's check scripts are not included either.
