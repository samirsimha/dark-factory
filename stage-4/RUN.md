# Run

Build and start (port 8000 shown; any port works):

```sh
docker build -t dossier-s4 stage-4 && docker run --rm -e PORT=8000 -p 8000:8000 dossier-s4
```

Optional provider variables: `NIMBLE_API_KEY`, `NIMBLE_BASE_URL`, `TAVILY_API_KEY`, `TAVILY_BASE_URL`.

State is kept in SQLite in `/app/data` inside the container (no volume; `DATA_DIR` changes the
directory), so it lasts as long as the container does. To try a restart, leave out `--rm`, which
deletes the container and its state:

```sh
docker run -d --name dossier -e PORT=8000 -p 8000:8000 dossier-s4
docker kill dossier && docker start dossier
docker rm -f dossier        # done
```

Check: `curl localhost:8000/health` -> `{"status":"ok"}`.

Tests need a running container and the mock web (`challenges/dossier/web` in the kit; its
README starts both on one network, admin token `local-admin`). Builds cannot finish without it.

`BASE_URL=http://localhost:8000 MOCK_URL=http://localhost:8080 python -m pytest stage-4/tests`

The two-epoch comparison of stage 3 (`tests/test_history_mock.py`) also needs
`CORPUS_DIR=<kit>/challenges/dossier/web/corpus/sample`.

Upgrades and restarts have their own tests. `tests/test_upgrade.py` also needs `S1_URL`, `S2_URL`
and `S3_URL` (containers built from `stage-1/`, `stage-2/` and `stage-3/`), `BASE2_URL` optionally
(a second stage 4 container), and all services using the one mock web. `tests/test_restart.py`
needs `RESTART_IMAGE` (the stage 4 image) and `RESTART_NETWORK` (the Docker network on which the
mock web is named `web`); it runs and removes its own container.

## What stage 4 adds

- Every candidate names its `origin`; every field has `origins`, `corroborated` and
  `corroborated_since`. A page is kind `own` only when its registrant is the company.
- An eighth field, `investors`, also shown on the dossier screen.
- Batches under a shared budget, and spending that survives a stop (below).
- `/_test/import` takes exports of stages 1 to 4. A stage 3 export keeps its builds; no earlier
  export has `investors`, which stays `unknown` until a later build finds some. An export made
  during a batch holds that batch as `done`, without what its running builds had spent.

## Batches

`POST /batches {"domains": [...], "budget_units": N}` (1..50 companies, N from 1 to 100000, with an
`Idempotency-Key`) researches the companies that have no dossier yet under one shared budget, on
top of the 80 units each build may spend. `GET /batches/{id}` shows progress to its owner.

After a stop, no build stays `building`: what it had out is counted as spent, it ends `failed`
(it is not run again), and its batch reads `done`.
`tests/test_batches.py` checks the spending against the mock web's own call log.
