# Stage 4 plan and requirement ledger

Specs: `challenges/dossier/spec/stage-4.md` on top of `stage-1.md` to `stage-3.md` (kickoff kit). This is the last stage.
Start: `ee80386`, a verbatim copy of `stage-3-final`. Work only in `stage-4/`.

Status values: `open`, `built` (handed off), `accepted` (reviewer verdict on a SHA), `gap` (see BLOCKERS.md).
Evidence is filled in from reviewer verdicts only.

## Decisions (coordinator)

- D1 Decisions of stages 2 and 3 stay, except D9's units (D9 below). Nimble only.
- D2 Each lineage header counts by its first valid line. A `Canonical` value is valid when it is an http or https URL whose host is a valid
  domain after normalisation. Two URLs are the same page's when scheme, normalised host, path and query match; a fragment is ignored.
- D3 Originals are fetched for pages that hold a candidate, as soon as such a page is read, so chains run beside the searches and do not add
  steps at the end. An original already held is not fetched again. A fetched original is a gathered page like any other.
- D4 An original that cannot be had (no page, refused after the retries, or no units left) gives way to its URL's host.
- D5 A candidate's origin is fixed by the build that gathered it and stored with it.
- D6 `corroborated_since` is worked out from the list of ready builds in build order, never from clock times, which can repeat or go back.
  For the two list fields it is the time of the latest, in build order, of the builds at which each current member reached two standing origins.
- D7 A batch has one shared pool, on top of each build's own 80. Every call reserves from both before it is made. Calls are made while they
  fit. A call that does not fit while other calls hold reservations waits for them, since a refused call gives its units back.
- D8 Batch research: with `budget_units` / (number of new dossiers) of 45 or more, builds run as usual. Below that, a build searches and reads
  first and starts its research run last, if the pool still affords it. 25 units for claims would otherwise starve the pages.
- D9 Units in flight are stored before a call is sent and turned into spent units, or cleared, when it is answered. A start after a stop counts
  what was in flight as spent. A call waiting for its turn or waiting to repeat is not in flight.
- D10 A build cut off by a stop still ends `failed` at the next start, with no further call. The spec allows it, and it cannot pass 80 or the batch budget.
- D11 A batch build that made no call at all because the pool was empty ends `ready` with every field `unknown`. One that made calls, none of
  which succeeded, ends `failed`.
- D12 `domains` that is not an array, or an entry that is not a string: 400 `malformed_request` (stage 1 section 5). `null` counts as missing: 422.
  `budget_units` of any wrong type is 422, `200.0` included.
- D13 `POST /batches` answers 202 also when no build is started; its `state` is then `done`. A batch waits only for builds it started itself.
- D14 The export holds batches. One taken while a batch runs holds it as `done`, without the spending of builds still running, as their dossiers do.
- D15 B2 stays a known gap. A batch of 50 must still finish well with quick answers from the mock, and its time is measured.

## Work items

- **W1 Lineage, own pages, origins, corroboration, investors**: R1-R39.
- **W2 Batches, provider failure, spending across restarts**: R40-R69.
- **W3 Upgrades, export, screens, RUN.md**: R70-R82.
- **W4 Stage audit**: reviewer runs the whole stage on one SHA; fixes go to the implementer.

## Ledger

### Lineage and kinds (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R1 | `Registrant`, `Canonical` host and `First-Published-By` are normalised as domains | implementer | open | |
| R2 | No valid `Registrant`: the page's own host, normalised | implementer | open | |
| R3 | Kind `own` only when the registrant is the company's domain, also when the page states no kind | implementer | open | |
| R4 | Any other page stating `Kind: own` ranks and reports as `aggregator` | implementer | open | |
| R5 | Lookalike: states `Kind: own`, registrant is not its own host | implementer | open | |
| R6 | Origin rule 1: `First-Published-By` | implementer | open | |
| R7 | Rule 2: `Canonical` to another URL gives the original's origin, by the same rules | implementer | open | |
| R8 | Rule 3: a lookalike's origin is the company's domain; rule 4: the registrant | implementer | open | |
| R9 | Each original rule 2 needs is obtained from a provider | implementer | open | |
| R10 | At most three `Canonical` URLs in a row; a fourth, or a URL with no page, gives its host; cycles end | implementer | open | |
| R11 | Candidates carry `origin` | implementer | open | |

### Corroboration (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R12 | `origins`: distinct origins of the candidates with the selected value, ascending; `[]` when `unknown` | implementer | open | |
| R13 | `corroborated`: two or more `origins` | implementer | open | |
| R14 | `corroborated_since`: time of the earliest ready build after which the selected value has had two standing origins, or null | implementer | open | |
| R15 | Standing origins build up over ready builds since the value was last selected and are not lost when a later build misses them | implementer | open | |
| R16 | A new selected value starts with none, also when it returns after another | implementer | open | |
| R17 | List fields: `origins` over all members; `corroborated` when every member has two; false when `unknown` | implementer | open | |
| R18 | List fields: `corroborated_since` by member, each counted from the build that last made it a member | implementer | open | |
| R19 | The three keys follow the field's other keys on all eight fields, in `as_of` answers as of that build | implementer | open | |

### Investors (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R20 | Eighth field, after `executives`, in every response that lists fields; numbered last in the feed | implementer | open | |
| R21 | Statement phrases; rules 1 to 4 of A.2, negations included | implementer | open | |
| R22 | Company name and statement phrases are taken out and separate the words around them | implementer | open | |
| R23 | Longest runs of two or more capitalised words ending in one of the seven last words are names | implementer | open | |
| R24 | With an amount in the excerpt, the run directly after `led by` or `backed by` is a name whatever its length and ending | implementer | open | |
| R25 | An excerpt supports each name it contains; names stay as written | implementer | open | |
| R26 | Never a candidate from a research claim; the research query and schema still name the six fields | implementer | open | |
| R27 | Member: one candidate of kind `own` or `filing`, or two distinct origins | implementer | open | |
| R28 | Value: members' names by code point, or null; `known` with a member, else `unknown`, never `contested` | implementer | open | |
| R29 | `selected` on every member's candidates; non-members stay listed, also when the field is `unknown` | implementer | open | |
| R30 | `candidates` in rank order; `citations` by member, then rank | implementer | open | |
| R31 | Member `true_from`: earliest non-null; field: latest of the members', null if any is null | implementer | open | |
| R32 | `/values` decides membership from the candidates at `true_at` | implementer | open | |
| R33 | Entry type by name: `correction` when every name in exactly one value was added on or before the earlier `true_from`, else `change` | implementer | open | |
| R34 | A removed name, a null date or an earlier null value makes it a `change` | implementer | open | |
| R35 | The searches find pages that name investors | implementer | open | |

### Carried rules (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R36 | A build still spends at most 80, originals included | implementer | open | |
| R37 | Builds still end within 10 s when calls answer within a second, chains of three originals included | implementer | open | |
| R38 | Selection, history, feed and `as_of` for the first seven fields change only through R3 and R4 | implementer | open | |
| R39 | All stage 1 to 3 checks still pass | implementer | open | |

### Batches (W2)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R40 | `POST /batches` needs a token and an `Idempotency-Key`; stage 1 section 7 applies in full | implementer | open | |
| R41 | 202 with `batch_id`, `state`, `budget_units`, `spent_units`, `dossiers` | implementer | open | |
| R42 | 422 for `domains` missing, empty, over 50, invalid or repeated after normalisation | implementer | open | |
| R43 | 422 for `budget_units` missing, not an integer of any JSON type, below 1 or above 100000 | implementer | open | |
| R44 | A refused request creates nothing and leaves its key free | implementer | open | |
| R45 | `dossiers` in the order given, normalised, each with its dossier's state | implementer | open | |
| R46 | A new domain gets a dossier and its first build; an existing one costs nothing and is not researched | implementer | open | |
| R47 | Overlapping requests create one dossier and one build per domain | implementer | open | |
| R48 | `spent_units` is the cost of the batch's calls, at most `budget_units` at every moment | implementer | open | |
| R49 | Each build at most 80; its cost also counts in its dossier | implementer | open | |
| R50 | When the budget is out, no more calls; the rest complete with what they hold | implementer | open | |
| R51 | `GET /batches/{id}`: same shape; `running` while one of its builds runs, then `done` | implementer | open | |
| R52 | Unknown id or another user's batch: 404 `not_found` | implementer | open | |
| R53 | Reset clears batches | implementer | open | |
| R54 | 50 companies in one batch complete; the service keeps answering meanwhile | implementer | open | |

### Provider failure (W2)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R55 | Other providers failing changes nothing while `nimble` answers | implementer | open | |
| R56 | All research runs failing: `ready`, with what search and extract support | implementer | open | |
| R57 | Every call failing: `failed` within 10 s, in a batch too; fields unchanged | implementer | open | |
| R58 | A refused call costs nothing | implementer | open | |
| R59 | Failures in passing (some 5xx or 429, then answers) do not lose evidence | implementer | open | |

### Restarts (W2)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R60 | Batches at rest answer as before the stop; ids are not reused | implementer | open | |
| R61 | With builds running at the stop, everything else still answers as before | implementer | open | |
| R62 | Each cut-off build ends `ready` or `failed` within 10 s of health; `failed` leaves the fields | implementer | open | |
| R63 | At most 80 per build and `budget_units` per batch across the stop | implementer | open | |
| R64 | Every billed unit is counted in the dossier, in-flight calls included | implementer | open | |
| R65 | And in the batch | implementer | open | |
| R66 | Only units in flight at the stop may be counted without a bill | implementer | open | |
| R67 | A refresh after the restart starts a new build | implementer | open | |
| R68 | A second stop changes no total | implementer | open | |
| R69 | The batch of a cut-off build ends `done` | implementer | open | |

### Upgrades and export (W3)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R70 | Exports of stages 1, 2 and 3 are accepted, with dossiers, candidates, history, feed and replies | implementer | open | |
| R71 | Kept stage 3 builds answer `as_of` and `/values` as stage 3 did, plus the new keys | implementer | open | |
| R72 | Imported candidates without an origin take their URL's host | implementer | open | |
| R73 | Imported candidates count as gathered at `researched_at`; those of a stage 3 build at its time | implementer | open | |
| R74 | `investors` is `unknown`, without candidates or history, in the state and in every kept build | implementer | open | |
| R75 | The first later value is a `change`, or `initial` on the dossier's first ready build | implementer | open | |
| R76 | A stage 4 export round-trips, batches included; damaged state is 422 and changes nothing | implementer | open | |
| R77 | An export during a batch holds the state before its running builds | implementer | open | |
| R78 | An import makes no provider call | implementer | open | |

### Screens and delivery (W3)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R79 | Investors are shown as executives are, with none of the stage 2 test ids, readable at 375 px | implementer | open | |
| R80 | `/contested` and the counts stay on the six fields | implementer | open | |
| R81 | All stage 2 and 3 screen requirements still hold | implementer | open | |
| R82 | RUN.md covers stage 4 | implementer | open | |
