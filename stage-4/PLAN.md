# Stage 3 plan and requirement ledger

Specs: `challenges/dossier/spec/stage-3.md` on top of `stage-1.md` and `stage-2.md` (kickoff kit). The stage 4 spec is not opened until this folder is final.
Start: `d0daf73`, a verbatim copy of `stage-2-final`. Work only in `stage-3/`.

Status values: `open`, `built` (handed off), `accepted` (reviewer verdict on a SHA), `gap` (see BLOCKERS.md).
Evidence is filled in from reviewer verdicts only.

## Decisions (coordinator)

- D1 Stage 2 decisions D1-D7 stay. Nimble only.
- D2 Each dossier keeps an append-only list of its completed builds, in build order: time, outcome, units and, for a ready build,
  its candidates, page versions (every page read, including those with no candidates), page texts and research claims.
  History, `as_of`, `/values` and `learned_at` are answered from it. The export holds all of it, so a later upgrade does not repeat B1 or B3.
- D3 "Latest" build at or before `as_of` means greatest instant, then last in build order. Page versions are taken in build order.
- D4 The running build is not in the list until it ends: `as_of` does not count its units.
- D5 A URL is a page version of a build only when that build was served its text. A failed or empty extract gathers nothing.
- D6 Several `Effective` lines: the first valid one counts. The date must be four, two and two ASCII digits and a real date.
- D7 A raw `+` in the `as_of` query value is a plus sign, as the spec's own example URL writes it.
- D8 Durable store: SQLite (standard library) in a directory of the container's filesystem, no volume. Each write request and each
  build end is one transaction, committed before the answer is sent. Reads are answered from memory.
- D9 A build cut off by a stop ends as `failed` at the next start, with its time and the units it had spent; fields stay as they were.
  It is not run again: that could pass 80 units and send a second bare-domain search for one build.
- D10 Imported units: a stage 1 or 2 export holds one total per dossier. It belongs to the one kept build. A dossier never built ready keeps
  the total as earlier spending that every later `as_of` includes.
- D11 `executives` in an import from stage 1 or 2 is `unknown` even when kept page texts state a title: the spec says so.
- D12 B2 (time under heavy load) is carried over as a gap. Its work item used its rounds in stage 2, and the dispatch says to move on.

## Work items

- **W1 Times, executives, history, feed, as_of, values** (API): R1-R56.
- **W2 Upgrades and restarts**: R57-R81.
- **W3 Executives on the screens**: R82-R85.
- **W4 Stage audit**: reviewer runs the whole stage on one SHA; fixes go to the implementer.

## Ledger

### Two times per value (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R1 | A page's `true_from` is its valid `Effective: YYYY-MM-DD` header date | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R2 | No valid `Effective`: the UTC date of `published_at`; neither: null | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R3 | Every candidate carries `true_from` and `learned_at`; `retrieved_at` keeps its stage 2 meaning | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R4 | Candidate `learned_at`: time of the first build that gathered the same field, value, URL and provider | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R5 | Each field carries the selected value's `true_from` (the selected candidate's) and `learned_at`; both null when `unknown` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R6 | Selected value's `learned_at`: time of the build that made it selected; a value that returns after another gets the later build's time | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R7 | In an `as_of` answer both describe the snapshot and use no later history | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R8 | The stage 2 selection rule is unchanged | implementer | accepted | W1 ACCEPT @ 00e3a96 |

### Executives (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R9 | `fields` has `executives` seventh, after the six, in every response that lists fields | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R10 | The research query and schema still name the six fields only; a research claim is never an `executives` candidate | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R11 | Value: array of `{title, name}` in the order cfo, coo, cto, for titles with a selected person; none: null and `unknown` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R12 | Statement phrases per title: the full title and its abbreviation; format, normalisation and the rest of Appendix A as for `ceo`, the title's phrases in place of the `ceo` ones | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R13 | A candidate carries `title` and `value` (the name) | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R14 | The selection rule runs per title; `selected` true on the top candidate of each title | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R15 | `candidates` by title order, then rank | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R16 | `citations`: per member in order, every candidate with that title and name, in rank order | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R17 | `status`: `contested` when some title has two or more names, `known` otherwise, `unknown` when null | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R18 | Candidate `learned_at` keyed by title, name, URL and provider | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R19 | Field `true_from`: latest of the members', null when any member's is null | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R20 | Pages that state only a title are gathered and rendered like pages that state one of the six | implementer | accepted | W1 ACCEPT @ 00e3a96 |

### Changes and corrections (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R21 | One history entry and one feed entry per field whose selected value differs after a ready build | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R22 | `correction`: both values not null and the new `true_from` on or before the earlier; every other difference is `change`, including any null `true_from` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R23 | First ready build of a dossier: `initial` in history, nothing in the feed | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R24 | A field `unknown` after the first ready build gets a `change` when a value first appears | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R25 | The same selected value adds nothing, even when candidates, citations or `true_from` differ | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R26 | A `failed` build adds nothing | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R27 | `executives` entries typed by title: `correction` only when every differing title has a member on both sides, both `true_from` not null, new on or before earlier | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R28 | Concurrent refreshes run one build and add each entry once | implementer | accepted | W1 ACCEPT @ 00e3a96 |

### `?as_of=` (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R29 | Fields, candidates and `researched_at` of the latest ready build at or before `as_of`; `state` is `ready` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R30 | `spent_units`: total of the builds, failed ones too, at or before `as_of` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R31 | Several ready builds at one instant: the last in build order, whatever the offsets | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R32 | No RFC 3339 timestamp with offset: 422 `validation_failed` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R33 | No ready build at or before `as_of`, or no dossier: 404 `not_found` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R34 | Without `as_of` the answer is unchanged apart from the new keys | implementer | accepted | W1 ACCEPT @ 00e3a96 |

### `/values` (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R35 | A version is one ready build's candidates and `true_from` for one URL; known versions are those of ready builds at or before `as_of`, in build order | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R36 | A later version replaces earlier ones of its URL whose `true_from` is on or after its own | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R37 | The latest earlier version not replaced stops holding on the later one's `true_from` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R38 | A null `true_from` holds on no date and replaces every earlier version of its URL | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R39 | A version with no candidates replaces and ends earlier ones the same way | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R40 | Values chosen by the stage 2 rule from the candidates holding at `true_at`; `true_from` of the chosen one; citations of all candidates at `true_at` with that value | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R41 | `executives` chosen per title from the candidates at `true_at` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R42 | No candidate: value null, `true_from` null, citations empty | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R43 | Body has `domain`, `true_at`, `as_of` and `fields`; `as_of` defaults to the service clock | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R44 | `true_at` missing or not a real `YYYY-MM-DD` date, or bad `as_of`: 422; no dossier or no ready build by `as_of`: 404 | implementer | accepted | W1 ACCEPT @ 00e3a96 |

### `/history` and `/changes` (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R45 | History holds all seven fields, each list oldest first; `[]` when none | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R46 | Entry: `type`, `value`, `true_from`, `learned_at`, `citations` of the value it records; null value: null `true_from`, no citations | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R47 | History of an unknown domain: 404 | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R48 | Feed holds every `change` and `correction` of every dossier, no `initial` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R49 | `seq` positive, unique, growing; one build's entries in the order of the six fields, then `executives` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R50 | Entry: `seq`, `domain`, `field`, `type`, `from`, `to`, the new value's `true_from`, `learned_at` of the build | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R51 | `since` integer 0 or more, default 0, exclusive; ascending `seq` | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R52 | `limit` 1 to 200, default 50; `has_more` when entries exist beyond the last one returned; bad values 422 | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R53 | Bearer token needed on all new routes, as on the others | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R54 | The new routes answer JSON whatever `Accept` says | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R55 | Reads during builds equal some one-at-a-time order | implementer | accepted | W1 ACCEPT @ 00e3a96 |
| R56 | Build budget, one bare-domain search, 429 handling and time rules of stages 1 and 2 still hold | implementer | accepted | W1 ACCEPT @ 00e3a96 |

### Upgrades (W2)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R57 | Stage 1 and stage 2 exports are accepted; tokens, dossiers and idempotent replies survive | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R58 | One `initial` entry per imported field with a value, `learned_at` = `researched_at`; feed empty | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R59 | Entry `true_from` null unless the export records the dates that give it | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R60 | First build after import is compared with the imported values | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R61 | Stage 1 import: one ready build at `researched_at`, one version per candidate URL, candidate `learned_at` = `retrieved_at` | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R62 | `as_of` before `researched_at`: 404; `researched_at` null: 404 until a build completes | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R63 | Stage 2 import: every build the stage 2 service made is kept, with time, outcome and spending | implementer | gap | only the last ready build can be kept; BLOCKERS.md B3 |
| R64 | Stage 2 import: each kept ready build has its candidates and one version per gathered URL, `true_from` from the kept page text | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R65 | Stage 2 state that was itself imported from stage 1 counts as one ready build at `researched_at` | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R66 | `executives` `unknown` in imported state and kept builds, no history; a later value is `change`, or `initial` on the dossier's first ready build | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R67 | Stage 3 export and import keep history, feed, `seq`, builds, `as_of` and `/values` unchanged | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R68 | Import makes no provider call, is atomic and rejects bad state with 422, unchanged; import and export leave the clock alone | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R69 | An export during a build holds the state before it | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |

### Restarts (W2)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R70 | State survives an abrupt stop and start of the container on its own filesystem | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R71 | Passwords and bearer tokens still work | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R72 | Every dossier read, `as_of`, `/values`, `/history` and `GET /dossiers` answer as before | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R73 | Feed identical; later entries get larger `seq` | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R74 | Idempotent replays answer as before | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R75 | The clock reads what it read, set or following the system | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R76 | Nothing answered with success is lost, however soon the stop follows | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R77 | Reset and import replace the stored state too: nothing older comes back after a restart | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R78 | A build cut off by the stop does not leave the dossier `building` | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R79 | Healthy within 60 s of the start, with stored state | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R80 | The image runs with only `-e PORT` and a port mapping | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |
| R81 | RUN.md covers stage 3 and where state lives | implementer | accepted | W2 ACCEPT, STAGE 3 PASS @ d050f32 |

### Screens (W3)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R82 | `executives` takes no stage 2 `data-testid`; the screens' counts and `/contested` stay on the six fields | implementer | accepted | W3 ACCEPT, STAGE 3 PASS @ d050f32 |
| R83 | The dossier screen shows the executives with other markup, readable at 375 px | implementer | accepted | W3 ACCEPT, STAGE 3 PASS @ d050f32 |
| R84 | All stage 2 screen requirements still hold | implementer | accepted | W3 ACCEPT, STAGE 3 PASS @ d050f32 |
| R85 | An imported dossier with `executives` unknown shows without error | implementer | accepted | W3 ACCEPT, STAGE 3 PASS @ d050f32 |
