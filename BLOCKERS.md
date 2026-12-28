# Blockers

## B1 Stage 1 export does not hold the served page text (stage 2, R33)

- Needed: `stage-2.md`, "Existing clients after an upgrade": each imported field gains a candidate for every value that text served to the last stage 1 build supports.
- Found: `stage-1/app.py` `h_export` writes only `fields`, whose citations cover the one held value (at most 10). `stage-1/research.py` `decide` drops the other supported values and the page texts when a build ends.
- Effect: after a stage 1 import, a field whose sources disagreed shows only the held value, as `known`, until its next refresh. Fields whose sources agreed are complete, up to that citation limit.
- Why it stays open: import may not call a provider, and `stage-1/` is frozen at `stage-1-final` by the dispatch and by the event rules.
- What stage 2 does: builds candidates from every citation the export holds. Its own exports keep the served texts, so later upgrades do not repeat this.
