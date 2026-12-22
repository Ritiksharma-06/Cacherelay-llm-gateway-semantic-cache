# CacheRelay

A distributed LLM gateway and semantic caching platform
focused on reliability, scalability, concurrency,
and inference cost optimization.

## Run the Phase 5 gateway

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
should be healthy. Alembic revision `0005` adds request and attempt accounting.
Revision `0006` enforces tenant ownership of historical keys. Allow up
to two extra database connections per replica for usage writes and reads.
See the [operations runbook](docs/Operations.md) for pricing, tracing, Grafana,
retention and failure handling. The default provider is deterministic and runs locally.
Existing and newly provisioned tenants default to caching off.

| Endpoint | Expected behavior |
| --- | --- |
| `GET /health/live` | HTTP 200 with `{"status":"alive"}` while the process responds |
| `GET /health/ready` | HTTP 200 with `{"status":"ready","checks":{"redis":"up","postgres":"up"}}` when both probes pass |
| `GET /v1/models` | Authorized and configured aliases for the bearer key |
| `POST /v1/chat/completions` | One non-streaming text completion |
| `POST /v1/cache/invalidate` | Rotate the authenticated admin's tenant or model generation |
| `GET /v1/usage` | Tenant-admin history, page totals and estimated costs |
| `GET /metrics` | Internal Prometheus scrape, loopback or separate bearer token |

At startup the gateway requires both services. During an outage readiness
returns HTTP 503 with `not_ready` and the failed check marked `down`. Both
checks run concurrently under a shared three-second default deadline.
Readiness checks Redis and read access to the PostgreSQL identity schema.
It recovers when the services respond again.

### Make a request

Provision one tenant and capture its member key privately. Each run creates
a **new** tenant. Save the key securely if you want to reuse the tenant.
The CLI prints it once. Keep it out of logs, shell history and Git.

In PowerShell, run

```powershell
$key = docker compose exec -T gateway python -m app.db.provision --name demo
$headers = @{Authorization = "Bearer $key"}
$base = "http://127.0.0.1:8000/v1"
Invoke-RestMethod "$base/models" -Headers $headers
$body = '{"model":"fake-chat","messages":[{"role":"user","content":"Hello"}]}'
Invoke-RestMethod "$base/chat/completions" -Method Post -Headers $headers -ContentType application/json -Body $body
```

In Bash, run

```sh
key=$(docker compose exec -T gateway python -m app.db.provision --name demo)
curl -fsS http://127.0.0.1:8000/v1/models -H "Authorization: Bearer $key"
curl -fsS http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer $key" -H 'Content-Type: application/json' \
  -d '{"model":"fake-chat","messages":[{"role":"user","content":"Hello"}]}'
```

For the [OpenAI Python SDK](https://github.com/openai/openai-python), pass
the gateway key as `api_key`, set `base_url="http://127.0.0.1:8000/v1"`
and set `max_retries=0` when testing rejection or timeout behavior.
See `/docs` for the generated schema.

### Request contract and limits

- Send JSON up to 64 KiB. Use a listed alias and 1–64 ordered messages
  with role `system`, `user` or `assistant` and 1–16,384 characters of text.
- Optional fields are `temperature` (0–2, default 1), `top_p` (above 0
  through 1, default 1), `max_tokens` (1–4096, default 256) and
  `stream` (false only). Omit `X-Cache-Mode` or set it to `off` for fresh output.
  See below for `exact` and `semantic`. Duplicate and unknown modes return 400.
  Unsupported fields, tools, multimodal content and query settings return 400.
- The response includes `id`, `object`, `created`, the actual `model`,
  one assistant choice and `usage` (null if unknown). Successful chat
  responses include `X-Model-Alias` and `X-Provider`. All v1 routes return
  a generated `X-Request-ID`, `X-Cache-Status` and `Cache-Control: no-store`.
- Errors use `{"error":{"message":"...","type":"...","code":"...","param":null}}`.
  Missing, invalid or revoked keys return 401. Tenant policy denial returns
  403. Quota exhaustion returns 429 with integer `Retry-After` seconds.
  Authentication store, rate limiter, capacity and upstream availability
  failures return 503. A cache-only outage after admission permits a bounded
  provider call. Deadline expiry returns 504. Gateway failures return a generic 500.
- All v1 routes share tenant and key quotas, including hits. A new tenant starts at
  600 requests/minute with burst 100, each key at 120/minute with burst 20.
  Change the policy and increment its version together. New versions start
  with full buckets. Revocation takes effect on the next authentication.
- Each process accepts up to 64 API requests and 8 concurrent calls per
  provider by default. Saturated routes are skipped without queuing. A provider slot
  rejection after Redis admission still consumes quota. The 30-second
  request deadline includes body parsing, authentication and admission.
  Each provider gets at most 25 seconds within that deadline.

### Try exact caching and invalidation

Only approve tenants dedicated to stable, non-sensitive requests. The gateway
cannot infer whether text is private or time-sensitive. A tenant policy permits
reuse for its authorized models, isolated by API key and role. The caller must
also send `X-Cache-Mode: exact` and set `temperature` to zero. An unauthorized
opt-in returns 403. Other temperatures bypass caching, including the default 1.

For a local demo in Bash, provision a new admin with a ten-minute TTL ceiling.
Use member credentials for ordinary callers. Omit `--admin` for members.

```sh
key=$(docker compose exec -T gateway python -m app.db.provision --name faq --exact-ttl-seconds 600 --admin)
base=http://127.0.0.1:8000/v1
for i in 1 2; do
  curl -isS "$base/chat/completions" -H "Authorization: Bearer $key" \
    -H 'Content-Type: application/json' -H 'X-Cache-Mode: exact' \
    -d '{"model":"fake-chat","messages":[{"role":"user","content":"Hello"}],"temperature":0}'
done
curl -isS "$base/cache/invalidate" -H "Authorization: Bearer $key" \
  -H 'Content-Type: application/json' -d '{"model":"fake-chat"}'
```

Expect `MISS`, then `EXACT_HIT`, then 204. Repeat the chat to see a new miss.
Send `{"scope":"tenant"}` to invalidate all aliases and keys of the admin's
tenant. A model must be configured and authorized. There is no client-supplied
tenant selector. Invalidation returns 503 if Redis cannot confirm the update.
Old entries expire naturally. Requests already in progress can finish.

| X-Cache-Status | Meaning |
| --- | --- |
| BYPASS | Caching off, ineligible, rejected before lookup, or cache coordination unavailable |
| MISS | Lookup missed and no result was reused. Generation or storage may fail |
| EXACT_HIT | Reused a validated result on the initial lookup |
| SEMANTIC_HIT | Reused a validated primary result for an approved FAQ paraphrase |
| COALESCED | Reused another request's result after waiting or rechecking |

Each hit has fresh IDs and a new timestamp. Usage describes the original
generation. Cache values contain model output, which may echo input.
Keep Redis private. Set `tenant_policies.exact_ttl_seconds` to 0 to disable
or 1–86400 to allow caching. Increment the policy version for policy or
workload changes. Entries live for 90–100% of the ceiling, without renewal.
Defaults are `CACHE_MAX_ENTRY_BYTES=131072`, `CACHE_TIMEOUT_SECONDS=0.1` per
Redis operation and `CACHE_ROUTE_VERSION=1`. Increment the route version across
replicas for upstream configuration changes that can affect answers.

Rate limiting fails closed if Redis is unavailable. After admission, a slow
cache read or lease acquisition allows one fresh election. After a miss and
another coordination timeout, one last read can recover a published result.
A confirmed active owner with no result at that point returns 503.
Before each extra generation attempt the leader rechecks ownership and
generations. Losing that check stops the request with 503. Persistent cache
failure permits one concurrent uncached generation per matching request
scope on each replica. Overlapping duplicates on that replica receive 503
(`coordination_busy`). A failed cache write never retries the provider.

### Optional static FAQ reuse

The default Compose image keeps local inference disabled. The host checks
the reviewed `benchmarks/faq_v1.json` at process startup. Missing or failed
evidence disables semantic reuse. Restart after a release change. For a host demo
use the [evaluation setup](docs/SEMANTIC_EVALUATION.md) to install the
optional lock and obtain the pinned model. Set the database and Redis URLs
as in `.env.example`, migrate the host's target database, and run in PowerShell.

```powershell
$env:SEMANTIC_MODEL_DIR = $env:FAQ_EVAL_MODEL
python -m alembic upgrade head
$key = python -m app.db.provision --name faq --exact-ttl-seconds 600 --approve-faq
python -m uvicorn app.main:app --port 8001 --no-access-log
```

Use the issued key privately with the chat endpoint on port 8001. Send
`X-Cache-Mode: semantic`, `model=fake-chat`, `temperature=0`, default
`top_p=1` and a single user message. Try “How do I start a backup?” twice,
then “How can I begin a backup?”. With healthy dependencies expect `MISS`,
`EXACT_HIT`, then `SEMANTIC_HIT`. The synthetic provider returns a digest.

Only the [approved questions](app/cache/faq_v1.txt) can reach the model.
The server enforces `workspace-faq-v1`, a positive exact TTL, and the
[evaluated release](docs/SEMANTIC_EVALUATION.md). Unauthorized semantic
opt-in returns 403. Approved callers also opt into ordinary exact caching
for other deterministic requests. Use `off` for anything sensitive or dynamic.
Redis stores approved question text, vectors and outputs until expiry.
Increment the policy version when changing approval. Removing approval
blocks new semantic requests after authentication.

Embedding saturation, timeouts or Search errors fall back to exact
coordination. Startup failures leave the adapter disabled until restart.
Inspect `cacherelay_cache_errors_total` for `semantic_startup`, `embedding`
and `semantic_search`. The embedding timeout defaults to one second.

### Providers and metrics

`fake-chat` returns a deterministic one-word digest and synthetic
whitespace-token counts. Set `FAKE_LATENCY_MS` (0–60000) or `FAKE_FAILURE`
(`none`, `connect`, `rate_limit`, `auth`, `rejected`, `server`, `timeout`,
`ambiguous`, `unavailable`) to exercise failure handling.

To enable the optional [OpenAI Chat Completions adapter](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create),
set `CACHERELAY_OPENAI_API_KEY` privately and select a compatible
`OPENAI_MODEL` (default `gpt-4o-mini`). Recreate the gateway with
`docker compose up -d --wait gateway`. Add `--allow-openai` to the provisioning
command to grant the new tenant access to `openai-chat`. Requests to that
alias send text to OpenAI and can incur charges.

For [Ollama chat](https://docs.ollama.com/api/chat), run a trusted local
server with a compatible text model already installed. Set `OLLAMA_MODEL`
to its exact tag and provision with `--allow-ollama` for `ollama-chat`.
Host mode uses `127.0.0.1:11434`. Compose uses `host.docker.internal:11434`
and requires the host service to be reachable from the container. Keep
the unauthenticated HTTP service private. Use only approved local models.
Both adapters disable redirects and cookie persistence and cap responses at 512 KiB.
The returned model must match the configured model. OpenAI can also return
the configured alias with a valid `-YYYY-MM-DD` snapshot suffix.
The text adapters reject upstream errors, refusals, tool calls and non-text
attachments even on HTTP 200. These failures return 503 without retry,
failover or cache publication. The stricter response checks give OpenAI
and Ollama a fresh cache namespace. Upgrade all replicas together and
expect initial misses for those providers. Old records expire by TTL.

### Configure routing

Direct aliases have no fallback by default. With both adapters enabled,
this optional environment setting defines a new alias with one alternative.

```dotenv
MODEL_ROUTES='{"support":{"primary":"openai-chat","fallbacks":["ollama-chat"],"max_tokens":512,"system_messages":false}}'
```

Restart the gateway and provision with `--allow-openai --allow-ollama
--allow-alias support`. The tenant must have access to the alias and its
primary. Only authorized fallback destinations may receive the prompt.
Omit `--allow-ollama` to exclude that alternative for a new tenant.
Duplicate JSON fields are rejected at startup. Targets must be configured
direct aliases. A direct alias can set limits
or fallbacks by naming itself as primary. Rules can restrict `max_tokens`,
`system_messages` and `multi_turn` (false allows a single message).
Increment `CACHE_ROUTE_VERSION` when changing generation behavior or replacing
a model behind an unchanged tag. Apply consistent settings across replicas.

`PROVIDER_MAX_ATTEMPTS` defaults to 2 across all routes (range 1–5).
Known outages before dispatch, connection failures before delivery and explicit
429s permit failover to the next approved route. Retries on the final route
after connection failures or 429s use jittered exponential
backoff and respect Retry-After. Other upstream errors stop the request,
including 5xx, invalid requests, authentication failures and read timeouts.
Cancellation cannot guarantee that provider processing or billing stopped.
The process-local breaker opens after `BREAKER_THRESHOLD` failures (default
5) and admits one probe after `BREAKER_COOLDOWN_SECONDS` (default 15).
Healthy cache hits remain available. Fallback output is never stored.
See the [failure policy](docs/Architecture.md#6-reliability-and-routing).

### Inspect metrics

The [observability profile](docs/Operations.md#run-locally) provisions
Prometheus and Grafana with a separate scrape token and dashboard password.
The default Compose setup continues to work without either secret.


Check `cacherelay_provider_failures_total`, `cacherelay_provider_retries_total`,
`cacherelay_failovers_total` by outcome, `cacherelay_selections_total`,
`cacherelay_circuit_state`, `cacherelay_circuit_transitions_total`,
`cacherelay_circuit_rejected_total` and `cacherelay_deadline_exhausted_total`.
Model labels use configured tags. The completion body carries the returned model.

By default, scrape metrics inside the gateway container with
`docker compose exec -T gateway python -c "import httpx; print(httpx.get('http://127.0.0.1:8000/metrics').text)"`.
For an external scraper, set a separate random `METRICS_TOKEN` (16–512
printable non-space ASCII characters) and send it as a bearer token.
Keep this path private, especially behind a loopback reverse proxy.
Use the rate of `cacherelay_requests_total` for throughput, the
`cacherelay_request_duration_seconds` and `cacherelay_provider_duration_seconds`
histograms for latency, and `cacherelay_provider_calls_total` for attempts.
Group requests by `cache` for outcomes. Check `cacherelay_cache_duration_seconds`,
`cacherelay_cache_errors_total`, `cacherelay_cache_events_total`,
`cacherelay_singleflight_total` and `cacherelay_singleflight_wait_seconds`
for operation latency, failures, write results, contention and follower waits.
For unexpected FAQ misses, check `cacherelay_cache_events_total` for
`semantic_stored`, `semantic_store_skipped`, `semantic_write_failed`,
`embedding_timeout`, `semantic_search_timeout`, `semantic_no_candidate`
and `semantic_candidate_miss`. A guard or similarity rejection also
increments `semantic_rejected`.
The `lookup_hit` and `lookup_miss` cache events count the first valid lookup
per request. A follower can record a lookup miss and finish as `COALESCED`.
`cacherelay_cache_read_queue_seconds` measures local waiting separately
from the Redis operation.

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
Integration and end-to-end tests use the dedicated test database, temporary
Redis keys, two independent ASGI applications and the official SDK. The
OpenAI upstream is mocked. To test the running container over HTTP with
default settings, run the following in Bash on an idle stack. The smoke test
creates and removes its own temporary tenant in the local application database
and compares aggregate provider counters across two processes. Run
`python -m pytest -m integration -k burst_100 -q -s` for the synchronized
100-request test with two independent ASGI apps and a slow fake provider.

```sh
docker compose exec -T gateway python -m alembic check
docker compose exec -T gateway python - < tests/e2e/compose_smoke.py
```

PowerShell users can pipe `Get-Content -Raw tests/e2e/compose_smoke.py`
to `docker compose exec -T gateway python -`.
Regenerate locks using the commands in their headers, runtime first.

To run the gateway on the host instead, start the data services with
`docker compose up -d --wait postgres redis`. Copy `.env.example` to
`.env` if you do not already have one. Environment variables take priority
over the file on the host. Compose supplies its own internal service URLs
and forwards only settings listed in `compose.yaml` from the environment.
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
