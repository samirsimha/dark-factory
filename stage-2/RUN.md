# Run

Build and start (port 8000 shown; any port works):

```sh
docker build -t dossier-s2 stage-2 && docker run --rm -e PORT=8000 -p 8000:8000 dossier-s2
```

Optional provider variables: `NIMBLE_API_KEY`, `NIMBLE_BASE_URL`, `TAVILY_API_KEY`, `TAVILY_BASE_URL`.

Check: `curl localhost:8000/health` -> `{"status":"ok"}`.

Tests need a running container and the mock web (`challenges/dossier/web` in the kit; its
README starts both on one network, admin token `local-admin`). Builds cannot finish without it.

`BASE_URL=http://localhost:8000 MOCK_URL=http://localhost:8080 python -m pytest stage-2/tests`
