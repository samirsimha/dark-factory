# Run

Build and start (port 8000 shown; any port works):

```sh
docker build -t dossier-s3 stage-3 && docker run --rm -e PORT=8000 -p 8000:8000 dossier-s3
```

Optional provider variables: `NIMBLE_API_KEY`, `NIMBLE_BASE_URL`, `TAVILY_API_KEY`, `TAVILY_BASE_URL`.

Check: `curl localhost:8000/health` -> `{"status":"ok"}`.

Tests need a running container and the mock web (`challenges/dossier/web` in the kit; its
README starts both on one network, admin token `local-admin`). Builds cannot finish without it.

`BASE_URL=http://localhost:8000 MOCK_URL=http://localhost:8080 python -m pytest stage-3/tests`

The two-epoch comparison of stage 3 (`tests/test_history_mock.py`) also needs
`CORPUS_DIR=<kit>/challenges/dossier/web/corpus/sample`.
