# Stage 4 review plan (reviewer-2)

Written from the four stage specs, the mock's README and the sample corpus. I had not opened any stage-4 code,
its PLAN.md or any handoff. Scripts: `checks/s4/`. Gate: `run_s4.sh <full-sha> [api|ops|up|ui|all]`, clean worktree, own containers per lane.

## How expected results are made

- `model4.py` extends my stage 3 model with registrants, origins, corroboration and investors. It shares no code with the
  service. It is checked against the stage 4 values in the sample key and against companies worked out by hand.
- `cases4.py`: hand-worked companies. `gen4.py SEED`: random small companies with copies, syndication, lookalikes and backers.
- The mock's call log is the only source for spending. Every total is compared with it, never with the service's own sums.

## Checks

| # | Area | What is compared |
|---|---|---|
| 1 | Headers | `Registrant`, `Canonical`, `First-Published-By` normalised (case, `www.`, final dot); invalid lines ignored |
| 2 | Own pages | `Kind: own` with another registrant ranks and reports as aggregator, and loses to a filing or news page |
| 3 | Origins | Rule order; a copy of a copy; three hops allowed, a fourth uses the host; missing original; a page that names itself; cycles; original found by no search; original that is a lookalike; the build really fetches each original |
| 4 | Corroboration | Two URLs with one origin are one; `corroborated_since` when a second origin comes later, goes away again, or belonged to an earlier spell of the same value (A, B, A); per member for the two list fields; same keys in `as_of` |
| 5 | Investors | Names by last word and by `led by` / `backed by` with an amount; several per sentence; negated sentences; member by kind or by two origins; copies of one release do not make a member; order; `selected`, citations, dates; never `contested`; never from a research claim |
| 6 | History, feed, `/values` | Entries for investors: added on or before the earlier date, removed, undated; numbered last; membership decided from the versions holding at `true_at` |
| 7 | Batch requests | Every row of the 422 table, each odd JSON type for the budget; 401; 404 for another user and an unknown id; idempotent replay, key reuse, 30 identical requests at once |
| 8 | Batch budgets | Budgets 1, 2, 3, 24 to 27, 79 to 81, 100, 200, and 50 companies: log total equals `spent_units` and never exceeds the budget, polled while running; 80 per build; existing dossiers cost nothing; a batch overlapping another batch or a single request counts each build once; fields after a cut are what the gathered pages support |
| 9 | Provider failure | All research fails; all search fails; all extract fails; one method failing for a while; weather on; refusals cost nothing; everything fails ends `failed` within 10 s, for a batch too |
| 10 | Restart | Kill at many moments of a single build and of a batch: every build ends within 10 s of health; log total is at most `spent_units`; 80 and `budget_units` hold across the stop; everything else unchanged; a new refresh works; two kills in one build; batches at rest unchanged |
| 11 | Upgrades | From stage 1, 2 and 3 images and the chain; stage 3 history, feed, `as_of` and `/values` unchanged apart from the new keys; investors unknown; origin is the URL's host; stage 4 round trip including batches |
| 12 | Screens | Investors shown without any of the listed test ids, not counted on `/contested`; earlier browser checks pass |
| 13 | Regression | Stage 2 and 3 lanes adapted for an eighth field, broken Unicode, damaged imports, load no worse than stage 3 |
| 14 | Shipped | pytest `stage-4/tests`; harness host and isolated, one at a time |

## Readings of the spec I rely on

- A page fetched only as someone's original is a page the build gathered, so what it states becomes candidates.
- A page's origin is fixed when it is gathered. A later build that reads the original anew may give the page another origin; both count as standing.
- A running batch's `spent_units` may count a call the log does not show yet, but never the other way round once it is `done`.
- After a stop, units that no provider billed may be counted; units that one billed must be.
- A name enters the investors' standing count from the build that last made it a member, not from earlier builds where it was only a candidate.

## Not grounds for rejection

B1 to B4 (`BLOCKERS.md`). Live Nimble and power loss are not tested.
