# Run

Build and start (port 8000 shown; any port works):

```sh
docker build -t dossier-s2 stage-2 && docker run --rm -e PORT=8000 -p 8000:8000 dossier-s2
```

Optional provider variables: `NIMBLE_API_KEY`, `NIMBLE_BASE_URL`, `TAVILY_API_KEY`, `TAVILY_BASE_URL`.

Check: `curl localhost:8000/health` -> `{"status":"ok"}`.

Tests (against a running container): `BASE_URL=http://localhost:8000 python -m pytest stage-2/tests`.
