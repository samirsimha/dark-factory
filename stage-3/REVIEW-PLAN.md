# Stage 2 review plan (reviewer-2)

Written from `stage-1.md` and `stage-2.md` before reading any stage-2 code. The stage-1 code is frozen and was read for its export format.
Scripts: `/Users/samir/Projects/dark-factory/checks/s2/`. The gate for one commit:

    checks/s2/run_s2.sh <full-sha>          # clean worktree, own containers, independent lanes at once
    python -m harness run --track dossier --repo <worktree> --stage 2 [--mode isolated] --out <dir>   # alone, one at a time
    pytest stage-2/tests                    # the shipped tests

## Oracle
`oracle.py` implements Appendix A, page headers, page kind and the selection rule on its own, and never imports service code.
Validation: 41/41 stage-1 edge cases, 125/125 comparisons with the sample key, 0 differences from the accepted stage-1 engine over 16,212 sentence/company pairs.

## Corpus
The sample corpus has no page without a kind, no tie-break, and no browser-only page away from the company's own host. `corpus-rv/` (9 companies) adds:
tie-breaks on offsets, code points, numbers and fractions of a second; missing, unlisted and invalid header values; browser-only text on own, news, filing and
aggregator pages; hidden pages cited by research with supported, unsupported and stale claims; several sentences for one value; markup in page text; 41 pages for one company.

## Checks
| Area | Ledger | How | Blocks |
|---|---|---|---|
| Candidates equal the evidence: nothing invented, right kind, time and page | R1-R6, R15-R23 | oracle against API and mock log, both corpora | always |
| Candidates complete | R15, R16 | same | where 80 units allow it; the 41-page company is a note |
| Rank, selected, value, citations, status | R24-R31 | oracle on every body returned | always |
| Spend equals log, at most 80, one bare-domain search | R7-R9, R13 | mock log, also under 429s, errors and delays | always |
| 429: same fields as without; no repeat inside a second; four attempts | R10, R11 | throttle, permanent rate_limit, weather | always |
| 10 s bound; slow providers still give a result | R12, R79 | baseline time; 3 s delays | always |
| Refresh replaces, failed refresh keeps, old fields stay while building | R22, R82 | epoch 1, faults | always |
| Stage-1 export into stage 2 | R32-R38 | real stage-1-final image | except the inherited gap B1 |
| Stage-2 export: round trip, mid-build, broken candidates | R39-R41 | API | always |
| HTML or JSON on the shared route | R42-R44 | Accept variants | always |
| Every test id, attribute and presence rule | R45-R57, R59, R60 | browser against API bodies | always |
| Lost answers before and after commit, same key and body, one build | R65, R66 | request interception | always |
| Late reads, idle and while building; competing refresh; polling | R58, R62-R64, R67 | request interception | always |
| Browser signed in across the stage-1 upgrade, lost request recovered | R68 | UI routed to stage 1, then stage 2 | always |
| 375, 768 and 1280 px, contrast, labels, focus, no outside request | R69-R75, R83 | measured, plus reading the screenshots | layout, labels, focus, contrast |
| Load, start with only PORT | R78, R81 | 50 in flight; bare container | always |

## Verdicts
One exact SHA each. A finding needs a spec clause and a reproduction. Three reject rounds per item, then BLOCKERS.md.
Inherited gap B1 (stage-1 exports hold no losing values) is recorded, not a reason to reject.
Live Nimble is untested: no key.

The kit's shared test helpers mention later stages. Nothing from them is used here or passed on.
