# Run

Build and start (port 8000 shown; any port works):

```sh
docker build -t dossier-s3 stage-3 && docker run --rm -e PORT=8000 -p 8000:8000 dossier-s3
```

Optional provider variables: `NIMBLE_API_KEY`, `NIMBLE_BASE_URL`, `TAVILY_API_KEY`, `TAVILY_BASE_URL`.

State is kept in SQLite in `/app/data` inside the container (no volume; `DATA_DIR` changes the
directory), so it lasts as long as the container does. To try a restart, leave out `--rm`, which
deletes the container and its state:

```sh
docker run -d --name dossier -e PORT=8000 -p 8000:8000 dossier-s3
docker kill dossier && docker start dossier
docker rm -f dossier        # done
```

Check: `curl localhost:8000/health` -> `{"status":"ok"}`.

Tests need a running container and the mock web (`challenges/dossier/web` in the kit; its
README starts both on one network, admin token `local-admin`). Builds cannot finish without it.

`BASE_URL=http://localhost:8000 MOCK_URL=http://localhost:8080 python -m pytest stage-3/tests`

The two-epoch comparison of stage 3 (`tests/test_history_mock.py`) also needs
`CORPUS_DIR=<kit>/challenges/dossier/web/corpus/sample`.

Upgrades and restarts have their own tests. `tests/test_upgrade.py` also needs `S1_URL` and
`S2_URL` (containers built from `stage-1/` and `stage-2/`), `BASE2_URL` optionally (a second
stage 3 container), and all services using the one mock web. `tests/test_restart.py` needs
`RESTART_IMAGE` (the stage 3 image) and `RESTART_NETWORK` (the Docker network on which the mock
web is named `web`); it runs and removes its own container.
