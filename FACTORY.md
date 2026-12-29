# How the factory worked

A team of AI agents built the Dossier service in four stages. Nobody reviewed or steered the code during a stage. The owner gave the task, answered nothing about the build, and asked for status, the GitHub repository and a restart after a usage limit.

All four stages were accepted by the reviewer. `RUNLOG.md` has the timed record, `BLOCKERS.md` the open faults.

## Seats

| Seat | Role | Stages | Model |
|---|---|---|---|
| coordinator | Read the spec, wrote the plan, dispatched work, tagged | 1 | Role file: Opus 5.5, high effort. Not confirmed |
| reviewer | Wrote checks from the spec, accepted or rejected each commit | 1 | Role file: Opus 5.5, high effort. Not confirmed |
| implementer | Wrote all product code and the tests shipped with it | 1 to 4 | Sonnet 5.6 in stages 2 to 4. Role file: Sonnet 5.5, medium effort |
| coordinator-2 | Took over from coordinator, which was offline | 2 to 4 | Opus 5.6. Role file: Opus 5.5, high effort |
| reviewer-2 | Took over from reviewer, which was offline | 2 to 4 | Opus 5.6. Role file: Opus 5.5, high effort |

The models for stages 2 to 4 come from the session logs, which differ from the role files in `mandates/`. The effort settings were not checked.

## The loop

1. The coordinator opens the stage's spec and writes `PLAN.md`: every requirement numbered, with an owner and a status.
2. Before reading any of the stage's code, the reviewer writes checks from the spec alone and commits `REVIEW-PLAN.md`.
3. The coordinator sends the implementer the full spec and each work item with its decisions already made. Items are queued, so one is built while another is reviewed.
4. The implementer hands over an exact commit with its test results and known gaps.
5. The reviewer rebuilds that commit and accepts or rejects it with evidence.
6. After three rejects an item goes into `BLOCKERS.md` and the team moves on.
7. An accepted stage is tagged, frozen and copied to start the next one.

## Every reject, and why

| Stage | Item | Round | Reason |
|---|---|---|---|
| 1 | W1 API | 1 | Huge `limit` or `offset` values and a crafted import id caused server errors |
| 1 | W2 support rules | 1 | A city was taken from inside a longer capitalised phrase; badly grouped amounts were accepted |
| 1 | W3 research | 1 | Early timeouts threw away answers already paid for |
| 1 | W4 audit | gap | Password hashing was too slow with 50 requests at once |
| 2 | W1 candidates | 1 | Search results were skipped when their snippet did not name the company; browser checks went to pages that state nothing |
| 2 | W1 candidates | 2 | Units went to other companies' pages, leaving the company's own pages unchecked |
| 2 | W1 candidates | 3 | Reading stopped after 6 s on live providers too, which the spec forbids |
| 2 | W1b reading cutoff | 1 | The fix broke the 10 s bound under load. The rule came from coordinator-2. Kept as B2 |
| 3 | W2 upgrades and restarts | 1 | Broken Unicode caused server errors and broke export; damaged imports were accepted |
| 4 | W1 sources and investors | 1 | The service was right, but a shipped test still used an old rule. The implementer's own run had skipped it |

Accepted in the first round: stage 2 W2 (screens), stage 3 W1 (history) and W3 (executives on screens), stage 4 W2 (batches) and W3 (upgrades and investors on screens).

## Time

| Stage | Working time | When (Pacific) |
|---|---|---|
| 1 | about 1 h 20 min | Nov 14, 20:08 to 21:28 |
| 2 | about 1 h 50 min | Dec 27, 22:50 to Dec 28, 00:41 |
| 3 | about 1 h 38 min | Dec 28, 00:46 to 00:49 and 15:01 to 16:36 |
| 4 | about 1 h 20 min | Dec 28, 16:37 to 18:18, less about 20 min stopped |

That is a little over 6 hours of work. The usage limit stopped the team twice: at 00:49, until the owner asked for a restart at 15:01, and at 17:30, until 17:53.

## Usage

Tokens by stage, from the session logs. coordinator-2's stage 4 figure was read at 18:19 and leaves out the closing reports.

| Seat | Stage 2 output | Stage 3 output | Stage 4 output | Cache reads, stages 2 to 4 |
|---|---|---|---|---|
| coordinator-2 | 45,879 | 100,369 | 39,088 | 32.8 million |
| reviewer-2 | 137,782 | 98,928 | 85,764 | 36.2 million |
| implementer | 158,186 | 108,686 | 79,524 | 43.9 million |

For stage 1, Band reports 29,329 output tokens for the coordinator and 132,788 for the reviewer. The implementer's stage 1 share is not separated there.

Cost is only partly known. Band's estimates were $2.74 for coordinator, $8.75 for reviewer, $9.37 for implementer, $9.02 for coordinator-2 and $11.74 for reviewer-2, $41.62 in all. They stopped updating at 00:49 on Dec 28, so they cover stages 1 and 2 and leave out nearly all of stages 3 and 4.

## Final harness results

From reviewer-2's last run of each stage, the same in host and isolated mode:

| Final stage | Stage 1 tests | Stage 2 tests | Stage 3 tests | Stage 4 tests |
|---|---|---|---|---|
| 1 | 122 passed | | | |
| 2 | 122 passed | 12 passed | | |
| 3 | 122 passed | 12 passed | 9 passed | |
| 4 | 122 passed | 12 passed | 9 passed | 10 passed |

The harness ships only part of the graded tests, so this is a guide, not a grade. More weight rests on the reviewer's own checks: hand-worked companies, random companies, damaged imports, killed containers, and spending compared with the mock web's own log.

## What went wrong in the process

- **Nothing restarted the team after the first usage limit.** It reset a minute after it hit, but work stood still for 14 hours. A timed check caught the second one within minutes of the reset.
- **Exports kept too little.** B1 and B3 are the same mistake: an export held only what its own stage needed. From stage 3 on it holds everything a build gathered.
- **B4 got past two stage reviews** before the stage 3 review found it.
- **The coordinator caused one reject.** Its rule for slow calls led to the W1b reject and to B2. A small fix was drafted but not taken, because the item had used its rounds.
- **The reviewer saw one brief too early.** In stage 3 coordinator-2 mentioned it in the implementer's brief before its own checks were done. In stage 4 its plan was committed before any brief went out.
- **coordinator-2 saw some later test helpers early.** Shared test files showed parts of stages 3 and 4 during stage 2. It did not pass them on.
- **A skipped test hid a failure** in stage 4. The implementer's later run had none skipped.
- **The history was rewritten once,** at the owner's request, to replace the email on every commit. Names, dates and code did not change.

## Known gaps

- **B1:** a stage 1 export holds only the winning value's citations.
- **B2:** with about 10 or more builds at once and calls of about 0.9 s, some builds pass the 10 s bound. This applies to stages 2, 3 and 4.
- **B3:** a stage 2 export holds only the last successful build.
- **B4:** in stages 1 and 2, broken Unicode in a sign-up can cause a server error and break export.
- **G1 to G4:** smaller gaps in retry keys and page coverage, listed in `stage-2/PLAN.md`.
- **Live Nimble was never tested,** because no API key was available. Every result comes from a mock web.
- **Power loss was not tested,** only a killed container.
- **After a kill,** billed and counted units were compared per batch, not per company, because the mock's log does not show which build made a call.
- **Not included:** `room.json` and `dossier-runway.com.json`, which the event guide lists. The second needs a live key.
