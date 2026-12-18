# CacheRelay

A distributed LLM gateway and semantic caching platform
focused on reliability, scalability, concurrency,
and inference cost optimization.

## Run the Phase 0 foundation

Use Docker with Linux containers and a Compose plugin supporting
`--wait`. From the repository root, run

```sh
docker compose up --build -d --wait --wait-timeout 120
docker compose ps -a
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
```

The first build downloads the pinned images and Python dependencies.
Compose works without an `.env` file or provider credentials. The one-shot
`migrate` service should exit with code 0. The gateway, Redis and PostgreSQL
should be healthy. This phase provides health probes and an empty Alembic
baseline. Chat requests and caching are future work.

| Endpoint | Expected behavior |
| --- | --- |
| `GET /health/live` | HTTP 200 with `{"status":"alive"}` while the process responds |
| `GET /health/ready` | HTTP 200 with `{"status":"ready","checks":{"redis":"up","postgres":"up"}}` when both probes pass |

At startup the gateway requires both services. During an outage readiness
returns HTTP 503 with `not_ready` and the failed check marked `down`. Both
checks run concurrently under a shared three-second default deadline.
Readiness recovers when the services respond again.

## Local development

The Compose ports bind to loopback only. Reserve 8000 for the gateway,
15432 for PostgreSQL and 16379 for Redis. The example passwords and
unauthenticated Redis instance are for local development only. PostgreSQL
creates `cacherelay` and `cacherelay_test` on first initialization and
retains them in a named volume. Redis uses a 128 MiB memory limit with
`noeviction` and loads Search.

To use host tools, create a Python 3.12 virtual environment with
`python -m venv .venv` if needed. Activate it with
`.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate`
in Bash. Then run

```sh
python -m pip install -r requirements-dev.lock
python -m pip check
python -m ruff check .
python -m ruff format --check .
python -m mypy
python -m pytest -q
```

The default pytest run excludes integration tests. With Compose running,
use `python -m pytest -m integration -q` to exercise real dependencies.
Tests use the dedicated test database and a unique, temporary Redis index.
Regenerate locks using the commands in their headers, runtime first.

To run the gateway on the host instead, start the data services with
`docker compose up -d --wait postgres redis`. Copy `.env.example` to
`.env` if you do not already have one. Environment variables take priority
over the file on the host. Compose supplies its own internal service URLs
and forwards only the listed pool and timeout settings from the environment.
Percent-encode reserved characters in connection credentials, including
`@` in passwords. URL query options are rejected to keep limits explicit.
The container and the command below disable Uvicorn access logs because
they include query strings. Startup and shutdown logs remain enabled.

```sh
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --port 8001 --no-access-log
```

If startup fails, check `docker info`, port availability, and
`docker compose logs --tail 50 gateway migrate postgres redis`.
Stop the stack with `docker compose down` to keep the PostgreSQL volume.
