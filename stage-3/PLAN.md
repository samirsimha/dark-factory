# Stage 2 plan and requirement ledger

Specs: `challenges/dossier/spec/stage-2.md` on top of `stage-1.md` (kickoff kit). Stage 3 and 4 specs are not opened until this folder is final.
Start: `31ec290`, a verbatim copy of `stage-1-final`. Work only in `stage-2/`.

Status values: `open`, `built` (handed off), `accepted` (reviewer verdict on a SHA), `gap` (see BLOCKERS.md).
Evidence is filled in from reviewer verdicts only.

## Decisions (coordinator)

- D1 Nimble only. Browser text comes from Nimble's rendered extract. No Kernel, Browserbase or Tavily.
- D2 Rendering every page does not fit in 80 units (a sample company has up to 22 pages: 22 x 3 + 25 > 80). So:
  pages on the company's own host are always rendered (3); other pages are extracted raw (1) and extracted again
  with render when the raw text shows signs of script-filled content; units left over render more pages, highest authority first.
  A page that was rendered is read from its rendered text only.
  Simulated on the sample corpus: 47-68 units with 9 searches.
- D3 Queries other than the bare-domain one contain the domain, because a query naming the domain ranks that company's pages first.
  Searching stops when further queries stop finding new pages, or at a fixed cap.
- D4 One candidate per (field, value, page URL).
- D5 Each dossier keeps the served page texts and research claims of its last `ready` build, and exports them.
  Reason: this spec asks an upgrade to rebuild candidates from served text, which a stage 1 export does not hold.
- D6 UI: static HTML, CSS and JavaScript served by the same process, no build step, no external asset. Token in `localStorage`.
- D7 The dossier route answers with `Vary: Accept` and `Cache-Control: no-store`, since HTML and JSON share a URL.

## Work items

- **W1 Evidence and candidates** (API only): R1-R41, R76-R82.
- **W1b Reading cutoff** (split from W1 after its third reject; one attempt, then BLOCKERS.md): R11, R12, R15 when calls are slow or refused. Check: `checks/s2/c2_cut.sh`.
- **W2 Screens**: R42-R75, R83-R84.
- **W3 Stage audit**: reviewer runs the whole stage on one SHA; fixes go to the implementer.

## Ledger

### Page kind, time and text (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R1 | `Kind:` own, filing, news, aggregator sets the page kind | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R2 | No or unlisted `Kind`: `own` when the URL host, normalised, is the company domain; else `aggregator` | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R3 | `Published:` sets the publication time; absent or not RFC 3339 means none | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R4 | Page text is what a browser shows after load, with no clicks; evidence is read from that text | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R5 | A citation's excerpt appears in the page's browser text | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R6 | `provider` is the provider that served the text the excerpt was copied from | implementer | accepted | STAGE 2 PASS @ 8829242 |

### Web access, cost and rate limits (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R7 | Rendered extract uses `provider_options={"render": True}` and costs 3 per URL, page or not | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R8 | A build never exceeds 80 units; `spent_units` equals the real cost | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R9 | A 429 costs nothing | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R10 | The same call is not repeated within 1 s of its 429 | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R11 | Up to three 429s in a row are survived: a fourth attempt is made for every call type | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R12 | A build under 10 s when calls answer within 1 s, not counting time waiting after a 429 | implementer | gap | holds for up to 10 builds at once; BLOCKERS.md B2 |
| R13 | Exactly one answered search per build has the bare domain as its query, under 429s too | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R14 | Service runs with the four new browser-vendor variables set or unset | implementer | accepted | STAGE 2 PASS @ 8829242 |

### Candidates (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R15 | Every value an evidence page supports is a candidate, once per page | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R16 | The page each research claim cites is evidence, whether or not the claim is supported, and is read like any other page | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R17 | An unsupported research claim is not a candidate | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R18 | Each field has `candidates` with value, url, excerpt, provider, kind, published_at, retrieved_at, selected | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R19 | `published_at` is RFC 3339 with offset, or null | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R20 | `retrieved_at` is the build's time | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R21 | `selected` is true on exactly one candidate, the first | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R22 | `candidates` are those of the last `ready` build, in rank order; none gives `[]` and `unknown` | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R23 | Values are equal as JSON values; strings compared exactly after trimming | implementer | accepted | STAGE 2 PASS @ 8829242 |

### Selection rule and status (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R24 | Authority: own = filing > news > aggregator; null kind ranks as aggregator | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R25 | Later `published_at` first, compared as instants across offsets; none ranks last in its authority | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R26 | Then smaller URL by code point; then provider order nimble, tavily, kernel, browserbase | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R27 | Then smaller value: integers as numbers, strings by code point after trimming | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R28 | `value` is the selected value; `citations` are url, excerpt, provider of every candidate with it, in rank order | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R29 | Same candidates always give the same value | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R30 | `known`, `contested`, `unknown` follow the number of distinct values | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R31 | `GET /dossiers` is unchanged; `legal_name` and `q` use the selected value | implementer | accepted | STAGE 2 PASS @ 8829242 |

### Upgrade and state transfer (W1)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R32 | A stage 1 export is accepted; accounts, tokens and dossiers survive | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R33 | Each imported field gains one candidate per value per page that the served stage 1 text supports | implementer | gap | stage 1 export holds only the held value's citations; BLOCKERS.md B1 |
| R34 | Imported candidates: provider as served, kind and published_at null (stage 1 records neither), retrieved_at = researched_at | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R35 | Imported value, status and citations follow from the candidates | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R36 | A request whose response was lost before the export replays after import with the same key and body | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R37 | The next completed build replaces imported candidates | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R38 | Import makes no provider call | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R39 | A stage 2 export round-trips with candidates and evidence intact | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R40 | Invalid candidate data in an import is 422 and changes nothing | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R41 | An export during a build holds the pre-build candidates | implementer | accepted | STAGE 2 PASS @ 8829242 |

### Screens (W2)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R42 | `/`, `/dossiers/{domain}`, `/dossiers/{domain}/evidence`, `/contested`, `/signup`, `/login` open directly by URL | implementer | accepted | W2 ACCEPT @ e265832 |
| R43 | `Accept: text/html` gives the UI on the shared route; anything else gives JSON | implementer | accepted | W2 ACCEPT @ e265832 |
| R44 | The domain in a browser route is normalised | implementer | accepted | W2 ACCEPT @ e265832 |
| R45 | Every listed `data-testid` exists with its stated attributes and presence rule | implementer | accepted | W2 ACCEPT @ e265832 |
| R46 | Signup, login, logout; `auth-error` only when there is one; `current-user` on every signed-in screen | implementer | accepted | W2 ACCEPT @ e265832 |
| R47 | Research form: 202 or 200 opens the normalised domain; an existing dossier starts no build | implementer | accepted | W2 ACCEPT @ e265832 |
| R48 | `research-error` on refusal, including an invalid domain | implementer | accepted | W2 ACCEPT @ e265832 |
| R49 | `dossier-search` filters as `q`; list ordered by domain; every page of the API list is read | implementer | accepted | W2 ACCEPT @ e265832 |
| R50 | `dossier-item-{domain}` has `data-state`, the domain, the legal name when known, and the link | implementer | accepted | W2 ACCEPT @ e265832 |
| R51 | `empty-dossiers`, `empty-contested`, `evidence-empty-{field}` replace the empty content | implementer | accepted | W2 ACCEPT @ e265832 |
| R52 | `dossier-domain` and `dossier-state` have exact text; `dossier-spent` has `data-units` | implementer | accepted | W2 ACCEPT @ e265832 |
| R53 | `dossier-researched-at` absent when null | implementer | accepted | W2 ACCEPT @ e265832 |
| R54 | Six `field-{field}` in stage 1 order with `data-status`; `field-value` only with a value, `data-value` as API text | implementer | accepted | W2 ACCEPT @ e265832 |
| R55 | `field-contested` only when contested | implementer | accepted | W2 ACCEPT @ e265832 |
| R56 | `citation-{field}-{n}` in API order, excerpt, exact `href`, `data-provider` | implementer | accepted | W2 ACCEPT @ e265832 |
| R57 | `dossier-not-found` replaces the fields when there is no dossier | implementer | accepted | W2 ACCEPT @ e265832 |
| R58 | While `building`, reads at least every 2 s, then shows new fields with no reload | implementer | accepted | W2 ACCEPT @ e265832 |
| R59 | Evidence screen: six containers, candidates in API order with every `data-*` attribute | implementer | accepted | W2 ACCEPT @ e265832 |
| R60 | Contested screen: every contested field of every dossier, by domain then field order; every distinct value; link to evidence | implementer | accepted | W2 ACCEPT @ e265832 |
| R61 | After any successful action the page shows the new state with no manual reload | implementer | accepted | W2 ACCEPT @ e265832 |
| R62 | Latest read wins for reload and for reads while building, whatever order responses arrive in | implementer | accepted | W2 ACCEPT @ e265832 |
| R63 | A read started before a successful refresh does not overwrite the state after it | implementer | accepted | W2 ACCEPT @ e265832 |
| R64 | A refresh while another client's build runs is followed to its end | implementer | accepted | W2 ACCEPT @ e265832 |
| R65 | Lost response: `*-uncertain` shown, not `*-error`; the retry reuses key and body | implementer | accepted | W2 ACCEPT @ e265832 |
| R66 | A successful retry removes error and uncertainty, shows the dossier, starts at most one build | implementer | accepted | W2 ACCEPT @ e265832 |
| R67 | No polling except while `building` | implementer | accepted | W2 ACCEPT @ e265832 |
| R68 | Signed-in browser stays signed in across a stage 1 to stage 2 export and import; lost request recovers after it with no page reload | implementer | accepted | W2 ACCEPT @ e265832 |

### Visual quality (W2)
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R69 | Value and status are the clearest things on the dossier, citations directly beside them | implementer | accepted | W2 ACCEPT @ e265832 |
| R70 | Known, unknown, contested, building, failed, loading, successful, refused and uncertain look distinct, not by colour alone | implementer | accepted | W2 ACCEPT @ e265832 |
| R71 | Money, years, ranges, times, provider and kind are written for people | implementer | accepted | W2 ACCEPT @ e265832 |
| R72 | No horizontal page scroll at 375 px or desktop, with long excerpts, URLs and domains | implementer | accepted | W2 ACCEPT @ e265832 |
| R73 | Visible labels, visible keyboard focus, sufficient contrast (WCAG AA) | implementer | accepted | W2 ACCEPT @ e265832 |
| R74 | Empty, loading and error states; the same navigation on every route | implementer | accepted | W2 ACCEPT @ e265832 |
| R75 | Excerpts are quoted text and link to their URL; page data is never inserted as HTML | implementer | accepted | W2 ACCEPT @ e265832 |

### Stage 1 rules that must still hold
| # | Requirement | Owner | Status | Evidence |
|---|---|---|---|---|
| R76 | Stage 1 suite and stage 1 unit tests pass | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R77 | Auth, idempotency, errors, clock and reset unchanged | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R78 | No 5xx under 50 requests in flight or provider errors | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R79 | Live timing: no call abandoned before 30 s, gathering not stopped before 120 s, end within 300 s | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R80 | Every provider request goes through `web_router` | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R81 | Starts with only `PORT`, healthy in 60 s at 2 vCPU and 3 GiB, no runtime outbound except providers | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R82 | `failed` only when no provider call succeeded; a failed build keeps fields and candidates | implementer | accepted | STAGE 2 PASS @ 8829242 |
| R83 | UI assets are inside the image | implementer | accepted | W2 ACCEPT @ e265832 |
| R84 | `RUN.md` builds and starts stage 2 with one command | implementer | accepted | W2 ACCEPT @ e265832 |

## Known gaps carried out of review

- G1 (R65, not blocking): if the session ends while a request's outcome is unknown, signing in again drops the saved key, so a retry uses a new one. Found by reviewer-2 by reading `ui/screen-auth.js`; not run.
- G2 (R4, R15): the largest companies cannot have every page rendered in 80 units, so some third-party pages are read from raw text only.
- G3: every query contains the domain, so a page that uses only the company's name can be missed.
- G4 (R15): stopping the search when seven queries find 10 or fewer pages lost one page at each of 2 of 36 random mid-size companies.
