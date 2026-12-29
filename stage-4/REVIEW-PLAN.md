# Stage 3 review plan (reviewer-2)

Written from stage-1.md, stage-2.md and stage-3.md. I had not opened any stage-3 code or PLAN.md.
Two things I had seen: the coordinator's list of likely mistakes, and the W1 work item for the
implementer, which was pushed to me while I was reading the spec. Expected results come from my own
model, not from either.

Scripts: `checks/s3/`. Gate: `run_s3.sh <full-sha> [api|ops|ui|all]`, from a clean worktree, each lane with its own containers.

## How expected results are made

- `model.py` replays builds and computes every answer from the corpus: fields, candidates, history, feed,
  `as_of`, `/values`. It shares no code with the service. It agrees with the sample key's stage 3 answers (94 of 94).
- `cases.py` holds 11 companies over 6 epochs with answers worked out by hand. The model agrees with them (104 of 104).
- `gen3.py SEED` makes random small companies whose pages change, vanish, lose their facts or move their dates.
  They are small enough that 80 units cover every page, so any difference is a defect.

## Checks

| # | Area | What is compared |
|---|---|---|
| 1 | Two times | `true_from` from `Effective`, else the UTC date of `Published`, else null; invalid dates (2025-02-30, 2025-1-5, 2025-13-01). `learned_at` of a candidate is its first build; of a field, the build that selected it, also after A, B, A |
| 2 | Executives | Always the seventh field; members in cfo, coo, cto order; rank, `selected`, status and citations per title; field `true_from` latest, or null if any is null; research still asks for six fields |
| 3 | History | initial, change, correction; first value after an unknown start; disappearing value; same value with moved dates adds nothing; executives typed per title, including appearing, disappearing and undated members |
| 4 | Feed | Same entries as history without `initial`; exact order; `from`, `to`; `seq` growing; `since` and `limit` edges, paging, bad values |
| 5 | `as_of` | At, just before and just after every build; other offsets for the same instant; two builds at one instant; failed builds in between; `spent_units`; 422 and 404 cases; `+` sent raw and encoded |
| 6 | `/values` | Every distinct date, the day before and after, at every `as_of`; later-earlier, equal, null and empty versions, three deep; a page no longer served keeps its last version; executives; 422 and 404 cases |
| 7 | Concurrency | 20 refreshes at once, many companies at once, readers during builds: every read is a state between builds, each change once |
| 8 | Round trip | Stage 3 export and import, then every answer is identical; the next build continues from it; export during a build |
| 9 | Restart | `docker kill` then `docker start`: right after signup, login, create, refresh, clock, reset and import are answered; every answer is identical; a killed build leaves nothing stuck, half-written or doubled; `seq` keeps growing |
| 10 | Upgrades | From the stage 1 image, the stage 2 image, and 1 to 2 to 3: `initial` entries, dates, `as_of`, `/values`, empty feed, executives unknown even when the kept page text names them, first build after import, replays, tokens |
| 11 | Screens | Stage 2 browser checks still pass; wherever a screen shows executives it uses none of the listed test ids (the spec requires no screen to show them; W3 puts them on the dossier screen); `/contested` ignores them |
| 12 | Regression | All stage 2 lanes, `c2_cut.sh`, and load no worse than stage 2: 50 builds at once end in about 4 s with an instant provider; 25 s with 0.9 s calls (B2) |
| 13 | Shipped | pytest `stage-3/tests`; harness host and isolated, one at a time |

## Readings of the spec I rely on

- The earlier value's `true_from`, for typing a change, is the one the field had just before the build, even if it moved without an entry.
- A build still running is not counted in an `as_of` answer's `spent_units`; I do not fail either reading.
- After an import the clock may read earlier than imported builds. The spec does not settle `as_of` there, so I note it and do not fail it.
- A stop during a build: the spec promises nothing about that build, only that the service works. I require that the dossier reaches `ready` or `failed` and that a new refresh works.

## Not grounds for rejection

B1, B2, B3 (`BLOCKERS.md`). I confirmed B3 from stage-2/app.py: `h_export` writes only `fields` and `evidence`, and
`run_build` replaces both on every ready build, so earlier stage 2 builds are not in the export.
