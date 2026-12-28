# CacheRelay

CacheRelay is a Python 3.12 gateway for OpenAI-style text completions.
Repeated prompts can consume upstream capacity even when the answer is
stable. Sharing answers introduces risks around authorization, stale data
and similar questions with different meanings. CacheRelay makes reuse
explicit and measures the provider work it avoids.

## Architecture and request lifecycle

```mermaid
flowchart LR
    Client -->|Bearer key| Gateway["FastAPI replicas · asyncio"]
    Gateway -->|Identity and policy| PG[(PostgreSQL)]
    Gateway -->|Quota, epochs, exact entries, leases| Redis[(Redis 8)]
    Gateway -->|Approved FAQ only| MiniLM[Local MiniLM]
    MiniLM -->|Filtered FLAT search| Redis
    Gateway -->|Miss or bypass| Routing[Deadline and circuit breakers]
    Routing --> Providers[Fake · Ollama · OpenAI]
    Gateway --> Writer[Bounded usage queue]
    Writer --> PG
    Prometheus -->|Private scrape| Gateway
    Grafana --> Prometheus
    Gateway -->|Optional spans| OTLP
```

1. FastAPI and Pydantic bound and validate the request. SQLAlchemy reads
   the current key, tenant and policy. Redis Lua admits both quota buckets
   atomically, even on hits.
2. On opt-in, look up the versioned exact request. Only the reviewed FAQ
   catalog can try semantic search on a miss. Validate the live record,
   generation and expiry before responding.
3. On eligible misses, one owner rechecks under a Redis lease. Followers
   wait within the request deadline. A process crash or lease expiry can
   duplicate work. The owner token and generations fence stale writes.
4. The router bounds upstream attempts and concurrency. Ambiguous delivery
   stops retries. A fallback response cannot populate a primary entry.
5. Return fresh IDs and a cache outcome. Persist requests and actual attempts
   asynchronously. PostgreSQL outages fail authentication closed. A stalled
   accounting writer can lose events and exposes drops through metrics.

The [design](docs/Architecture.md) and [decisions](docs/MASTER_CONTEX.md)
cover the modular monolith, policy boundaries and failure model.
Alembic owns the schema. The repository includes pytest, GitHub Actions,
k6, Prometheus, Grafana and OpenTelemetry workflows.

## Measured performance

Latest Phase 7A.6.3 results at 100 offered requests/s for five minutes
showed direct two-worker exact-hit p95/p99 of 68/296.49, 27/34 and
28/36 ms. Two direct trials delivered every scheduled request. The final
local two-worker HTTPS trials measured 61/145, 299/817.23 and 191/530 ms
and missed full delivery in all three trials. These were warm exact,
fake-only tests. See [current measurements and release gates](docs/DEVELOPMENT_STATUS.md#latest-measurements).

### Historical Phase 6 measurements

In three single-replica runs of a warm, fixed 100-request mix at 20 RPS,
the fake provider received 100 calls without caching, 75 with exact caching
and single-flight, and 61-62 with the approved FAQ pipeline. Median
per-run client p95 was 60, 68.05 and 131.1 ms respectively. For this short simulated provider delay,
embedding and lookup work increased tail latency even as calls fell.
Held-out FAQ decisions accepted 43 of 192 equivalents with zero false
accepts among 368 negatives. Precision is based on only 43 accepts.

Six five-minute runs at 100 offered RPS alternated one and two workers.
All 178,948 completed requests reached PostgreSQL, including two 503s.
The original single-worker code lost 18,252 of 28,638 usage events in
a matched baseline run. Accounting still uses an in-memory queue and
can lose events on process exit or prolonged database failure.

Two workers delivered 99.757-99.998 RPS and **32-53 ms exact-hit p95**
against a 30 ms goal. One of three runs completed all scheduled arrivals.
These measurements support a local V1 demo with documented limits.
They do not establish a production latency or throughput guarantee.

See the [benchmark report](docs/BENCHMARKS.md), [k6 commands](benchmarks/README.md),
[historical hardened results](benchmarks/results/hardened/), [original campaign](benchmarks/results/v1/)
and [quality evaluation](docs/SEMANTIC_EVALUATION.md).
These are local mock measurements. No vendor cost or production throughput
is implied.

## Local setup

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
For a browser demo open [Swagger UI](http://127.0.0.1:8000/docs)
or [readiness](http://127.0.0.1:8000/health/ready). The root path has no
chat page. After provisioning a demo key, click **Authorize**, paste the
key alone and confirm. Expand **GET /v1/models**, choose **Try it out**
and **Execute**. Then try **POST /v1/chat/completions** with the example
JSON body above. Keep keys private and log out when finished.
Stop this local project with `docker compose stop`.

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
Redis is transient. A new server process invalidates all previous exact
and semantic namespaces. See [supported recovery](docs/Operations.md#redis-recovery)
before replacing Redis. Quotas and leases can reset.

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
cache read or lease acquisition allows one fresh election. After another
coordination timeout, the gateway checks once for a published result.
If both snapshots timed out it recovers the key for this read only.
A confirmed owner without a result or unresolved uncertainty returns 503.
Before each extra generation attempt the leader rechecks ownership and
generations. Losing that check stops the request with 503. An immediate cache outage or
a final read showing no winner or lease permits one concurrent uncached generation per matching request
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
retains them in a named volume. Redis uses a 128 MiB maxmemory setting with
`noeviction`, a 384 MiB container limit and Search. Compose uses a
temporary data directory and disables automatic snapshots and AOF.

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

## Demo and observability

1. Run the [exact example](#try-exact-caching-and-invalidation) with a new
   admin key. After a miss and hit, use the same key to inspect usage.
   In Bash run `curl -fsS "$base/usage?limit=10" -H "Authorization: Bearer $key"`.
   Allow time for the writer. The hit should have no generation attempt.
2. Follow [the local observability runbook](docs/Operations.md#run-locally).
   It creates separate Grafana and scrape secrets, starts the profile,
   exercises two HTTP processes and validates the dashboard queries.
   Open Grafana on port 3000. Inspect request rate, cache outcomes, provider
   attempts and queue loss. Keep metrics and administrator credentials private.
3. With test dependencies running, demonstrate the quota and stampede controls.
   The Compose smoke checks a two-token burst across processes. The following
   tests exercise simultaneous requests and eligible failover via a controlled
   HTTP transport. The fallback case verifies cache isolation, attempt history
   and trace linkage without a paid request.

   ```sh
   python -m pytest -v -s -m integration tests/e2e/test_gateway_e2e.py -k "burst_100 or concurrent_two_replicas or routing_outage_and_cache"
   python -m pytest -v tests/unit/test_gateway.py -k "trace_propagation or otlp_batches"
   ```

4. The OTLP test starts a loopback receiver. For interactive tracing point
   `TRACE_ENDPOINT` at a trusted collector ending in `/v1/traces`, set
   `TRACE_SAMPLE_RATIO=1` for the demo and recreate the gateway. Inspect
   authentication, admission and cache spans on a hit and the provider
   attempt on a miss. Restore normal sampling afterward. Compose does
   not bundle a collector.
5. Use [the optional FAQ demo](#optional-static-faq-reuse) only with the
   reviewed weights and release. See [fault experiments](benchmarks/README.md#failure-and-profiling-commands)
   for crash recovery and Redis memory pressure.

## Engineering console (Phase 7A foundation)

Use system Node.js 24.15 or newer in the 24.x line and npm. The optional
console runs separately from Compose. You can explore the project without
Docker, an API key or a running gateway.
From the repository root run

```sh
cd frontend
npm ci
npm run dev
```

Open the printed loopback address (normally http://127.0.0.1:5173).
On Windows use `npm.cmd` if PowerShell blocks npm scripts.

1. Choose **Explore Architecture**. Play **Exact cache miss**, then
   **Exact cache hit**. Select Redis to see the decision and source files.
2. In **Distributed systems**, advance the single-flight timeline. See
   why healthy followers can share a result and what happens if a lease expires.
3. In **Benchmark Explorer**, choose **Single-flight bursts**. Compare
   the recorded provider calls for variants A and C at matching worker counts.

For live requests, follow [local setup](#local-setup) and open **API
Documentation** for development key instructions. **Connect to Gateway**
opens the health checks and tenant dashboard. A member can connect in
**API Playground**. The default member key has caching disabled. For an
exact-cache demo, provision a fresh tenant from the repository root.

```powershell
$demoKey = docker compose exec -T gateway python -m app.db.provision --name console-demo --exact-ttl-seconds 600
```

Enter the key privately and choose **Exact miss and repeat**. Compare
`MISS` and `EXACT_HIT` in **Request Inspector**. Add `--admin` when
provisioning a separate disposable tenant for server accounting. Each
provisioning creates a new tenant, so run the demonstration with that
admin key to inspect its own server records.

Vite proxies health, model discovery, chat and the latest tenant usage
page to the loopback gateway. If Compose uses a different host port, set
`GATEWAY_PORT` in `frontend/.env.local` and restart Vite. Keep secrets out of
frontend configuration. [Access rules and verification](docs/FRONTEND_STATUS.md#public-explorer-and-live-console)
cover local demos, benchmark provenance and limits.

From `frontend/` run `npm run lint`, `npm run format:check`, `npm test`
and `npm run build` (includes type checking). Use `npm run preview` for
local build verification. For browser tests run `npx playwright install chromium`
once and then `npm run test:e2e`. To use installed Chrome instead, set
`PLAYWRIGHT_CHANNEL=chrome` in the test environment. Tests use a dedicated
Vite port (5179). The public and fixture tests work without a backend.
Live suites require disposable keys and an isolated fake-provider gateway.

See the [frontend plan](docs/FRONTEND_PLAN.md), [design system](docs/FRONTEND_DESIGN.md)
and [verification status](docs/FRONTEND_STATUS.md).

## Limits and next work

Phase 7A.6.3 verified the local functional and HTTPS demo. Phase 8.1
remains on hold pending repeatable capacity. A static educational release
requires separate publication approval and hosting checks. A live backend
also needs exact-revision hosted CI and real staging evidence. The optional
encoder remains blocked for distribution by advisories in its tested pins.
[Current readiness](docs/DEVELOPMENT_STATUS.md#current-phase)

This is a local portfolio release candidate. Cache isolation trades away
cross-key reuse. Losing Redis resets quota state. One shared Redis and one
PostgreSQL instance are single points of failure. The accounting queue
protects the request path at the cost of possible loss. Profile tail stalls on a
dedicated host before raising load. Broader semantic
approval needs independent labels. Real-provider behavior, hosted CI and
HA deployment remain unverified. Streaming is outside this release.
