# Blockers

## B1 Stage 1 export does not hold the served page text (stage 2, R33)

- Needed: `stage-2.md`, "Existing clients after an upgrade": each imported field gains a candidate for every value that text served to the last stage 1 build supports.
- Found: `stage-1/app.py` `h_export` writes only `fields`, whose citations cover the one held value (at most 10). `stage-1/research.py` `decide` drops the other supported values and the page texts when a build ends.
- Effect: after a stage 1 import, a field whose sources disagreed shows only the held value, as `known`, until its next refresh. Fields whose sources agreed are complete, up to that citation limit.
- Why it stays open: import may not call a provider, and `stage-1/` is frozen at `stage-1-final` by the dispatch and by the event rules.
- What stage 2 does: builds candidates from every citation the export holds. Its own exports keep the served texts, so later upgrades do not repeat this.

## B2 Builds can pass 10 s when many run at once against slow calls (stage 2, R12)

- Needed: `stage-1.md` section 8: a build whose provider calls each answer within one second ends within 10 seconds.
- Found by reviewer-2 at `60c6a05`, every provider call delayed 0.9 s, new domains requested at once:

  | At once | Last build ends | Builds over 10 s |
  |---|---|---|
  | 10 | 7.2 s | 0 |
  | 15 | 13.1 s | 4 |
  | 25 | 15.9 s | 14 |
  | 35 | 18.7 s | 19 |
  | 50 | 24.7 s | 37 |

  With an instant provider, 50 builds at once end in 4.2 s.
- Correction from reviewer-2, 2026-12-28: the 10-builds row was a single run. Over 14 runs each at 10 builds, at least one build passed 10 s in 4 runs of the stage 2 code and in 8 runs of stage 3 W1. That is too few to call W1 worse. The bound already breaks at about 10 builds at once. At 25 and 50, W1 is no worse than stage 2.
- Cause: a build stops reading extra search results after 6 s, unless one of its calls took over 1.2 s, which it reads as a slow provider. Under load the service itself makes some calls that slow. The coordinator's W1b ask set that "any slow call" rule.
- Tried: `574ad84` keeps the cutoff for every non-live provider. It holds 10 s up to 35 builds at once, but loses supported values at 3 s per call and after three 429s per call.
- Why it stays open: W1 used its 3 rounds and W1b its one attempt. Complete values were preferred to the time bound under heavy load.
- Untaken fix: `checks/s2/w1b-suggestion.diff` by reviewer-2 judges the provider by its fastest answers. It ended 25 builds at once in 8.1 s and still passed `c2_cut.sh`, but was never committed or gated.
- Reproduce: `DELAY=0.9 checks/s2/rv_load.sh <image> 15 25`.

## B3 Stage 2 export holds only the last ready build (stage 3, R63)

- Needed: `stage-3.md`, "Upgrades": a stage 2 import keeps every build the stage 2 service made, each with its time, outcome, spending, candidates and page versions.
- Found: `stage-2/app.py` `run_build` overwrites `fields` and `evidence` on every ready build and records nothing for a failed one. `h_export` writes that last ready build and one `spent_units` total.
- Effect: after a stage 2 import of a dossier that was refreshed there, `as_of` before the last ready build is 404, earlier page versions are missing from `/values`, `learned_at` starts at the last ready build, and all units count for that one build. A dossier built once and not refreshed is complete.
- Why it stays open: `stage-2/` was frozen as `stage-2-final` before the stage 3 spec could be opened, and import may not call a provider.
- What stage 3 does: rebuilds the last ready build in full, including `true_from` from its kept page texts. Its own list of builds is complete and exported.

B2 also applies to `stage-3/` and `stage-4/`, which start from the same gathering code. Its work item used up its rounds in stage 2, so it is carried, not reworked. reviewer-2 ran 10 builds at once, 7 times per version, side by side: one build passed 10 s in 6 of 7 runs of stage 3, 3 of 7 of stage 4 W2 and 5 of 7 of stage 4 W3. Stage 4 is not shown to be worse. A batch of 50 against a mock with quick answers ends in 6.1 s (implementer's measurement).

## B4 Broken Unicode in a request causes 500s in stages 1 and 2

- Needed: `stage-1.md`, Errors: requests must not produce 5xx responses.
- Found by reviewer-2 while gating stage 3 W2. Reproduced by coordinator-2 on fresh `stage-1/` and `stage-2/` images, with the same answers on both:

  | Sign-up with a lone surrogate (`\ud800`) in | Answer | `/_test/export` afterwards |
  |---|---|---|
  | email | 201 | 500 until a reset or restart |
  | display name | 500 | 500 until a reset or restart |
  | password | 500 | 200 |

- reviewer-2 also reports 500s from broken bytes in an `Idempotency-Key`, and from such text in a reset or an import.
- Effect: one unauthenticated request can break export. In stages 1 and 2 a restart clears it, because state is only in memory.
- Why it stays open: both folders are frozen, and the fault was missed in both stage reviews.
- Stages 3 and 4 are not affected: stage 3 W2 was rejected for this, and broken Unicode is refused with 422 since `d050f32`.
