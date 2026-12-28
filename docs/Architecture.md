# CacheRelay architecture

Reconciled 28 December 2026 through Phase 7A.6.3. This document describes
the current modular monolith and the local topologies exercised in
verification. The [master context](MASTER_CONTEX.md) owns scope and decisions,
[requirements](Requirements.md) own acceptance targets and
[development status](DEVELOPMENT_STATUS.md) owns evidence and release gates.

For an illustrated source tour, see the [architecture guide](ARCHITECTURE_GUIDE.md).

## 1. High-level architecture

```text
              OpenAI-style client or k6 on the host
                       /                   \
           FastAPI process A         FastAPI process B
                       \                   /
                     Shared infrastructure
             PostgreSQL                  Redis 8
        identities, policies       quotas, epochs, leases
        requests, attempts        exact entries, FLAT index

  Inside each process
    auth -> route/policy -> quota -> exact -> eligible FAQ lookup -> election
                       |       local MiniLM              |
                       +------- validated hit            v
                                             router -> Fake / OpenAI / Ollama
    bounded usage queue -> PostgreSQL
    metrics <- Prometheus <- Grafana       spans -> optional OTLP endpoint
```

The diagram shows the two-process benchmark topology and possible
observability connections. The default Compose service runs one gateway.
k6 alternates ports directly. The measured runs used the fake generation
adapter, with local MiniLM enabled only for D. Prometheus and Grafana
run in the separate observability smoke. The gateway owns the Redis
search following inference. All processes share authoritative identity
and coordination state. High availability and regional failover remain
outside V1.

## 2. Request path (non-streaming core)

1. Receive request, validate size/typed schema, establish request ID and monotonic overall deadline. Authenticate API key and load trusted tenant/user/policy; authorize alias and workload. No cache access before auth.
2. Resolve the configured primary and approved alternatives, check reuse policy, then atomically admit against tenant and key buckets. A local capacity gate bounds the protected request path. Uncacheable traffic proceeds to the provider pipeline after admission.
3. Compute scope/epoch and exact request fingerprint. Check exact entry: require valid schema/version, current generations, matching scope/identity and unexpired TTL; return a freshly wrapped completion (new ID/timestamp and explicit cache outcome), no embedding/model generation.
4. On exact miss and eligible semantic mode: get embedding within sub-deadline; query Redis Search with mandatory filters, inspect candidate(s) and require semantic score threshold and conservative guards. Fetch/check authoritative candidate data and current generations/expiration; return safe hit. Do not index semantic hits as new evidence (prevents cascading similarity).
5. On cacheable miss, acquire single-flight lease by exact fingerprint. Leader rechecks exact cache before generation. Followers jitter-poll for valid exact output or lease expiry, then make bounded acquisition attempt; fail with mapped timeout if deadline reached. Semantic lookup before lease can duplicate embeddings; measure before optimizing. Non-cacheable requests are not coalesced (no unexpected reuse).
6. Router invokes primary using reusable async HTTP client and bounded concurrency. Only policy-approved failover under classified failures and remaining deadline. A cacheable successful primary response may be stored; failures, fallback, truncation or canceled/incomplete results are not cached. Followers may need another attempt on non-publishable leader result; bound attempts; distinguish from healthy deduplication.
7. Publish exact entry only while lease ownership and request generation are valid (atomic ownership check/write; stale generation keys never active). After exact publication succeeds, attempt a best-effort semantic evidence write while the exact entry, owner token and generations still validate; no vector entry for fallback or a semantic replay. Release lease only if owner token matches; always cleanup in finally. Recheck Redis state on subsequent reads.
8. Normalize completion, account for each actual attempt, record summary, emit metrics/logs/traces and response headers; no sensitive raw content in telemetry. Cache-only write errors should not fail a successful generation. Provider usage unavailable => unknown, not assumed zero.

The request deadline defaults to 30 s. Embedding, Redis cache and provider
operations use at most 1 s, 100 ms and 25 s respectively, bounded by the
remaining budget. The default 64 in-flight requests per process also
bound the follower population. Leases expire after the request budget
plus five seconds. Cancelling a local task cannot prove that a remote
provider stopped processing or billing.

## 3. API contracts

- `POST /v1/chat/completions` accepts a gateway bearer key and ordered
  text messages. See the [contract](LOCAL_DEVELOPMENT.md#request-contract-and-limits)
  for model aliases, generation parameters and bounds. Omitted
  `X-Cache-Mode` always means off. Both explicit caller opt-in and
  tenant approval are required. Responses include request ID, cache
  status, alias and provider headers. The response model reflects the
  actual provider result. Replayed usage metadata creates no new
  generation charge.
- GET /v1/models: authorized aliases only.
- GET /health/live: process only; GET /health/ready: critical auth/coordination dependencies; optional embedding/provider or cache-only faults degrade separately.
- GET /metrics: internal scrape only.
- POST /v1/cache/invalidate: tenant-admin authorization, tenant-wide or allowed alias/model scope; rotate generation, audit without prompt content. Acknowledge only successful mutation.
- GET /v1/usage: tenant admin; paginated time range, bounded query and summary; actual provider/embedding attempts and unknown billing status.
- Core error envelope consistent; 400 schema/unsupported feature; 401 bad key; 403 policy; 429 rate limit and Retry-After; 503 critical dependency/breaker/upstream unavailable; 504 deadline. Do not expose provider credentials or raw upstream errors.

## 4. Cache correctness, keys and schema

### Exact cache

The exact fingerprint covers the validated request with defaults,
including ordered messages, role, tenant, key, policy version, TTL,
primary provider, model, route version, format and generations. See
[identity](../app/cache/identity.py). Physical keys use these forms.

- `cache:exact:v1:<digest>` stores a validated generation and expiry metadata.
- `cache:semantic:v1:<digest>` stores FAQ evidence referencing that exact entry.
- `lease:v1:<digest>` stores the owner token with bounded expiry.
- `epoch:{tenant}:tenant` and `epoch:{tenant}:model:<alias>` hold random generations.
- `rl:{tenant}:v<version>:tenant` and `rl:{tenant}:v<version>:key:<key>` hold quota state.

Exact entries receive 90–100% of the policy TTL. Reads never refresh it.
Both caller opt-in and tenant approval are required. No shared tenant-wide
response cache exists.

### Semantic cache

The expiring Redis hash contains the family digest, approved question,
vector, checksum and expiration. The response stays in the authoritative
exact entry. A filtered FLAT search returns one candidate. Validate both
records atomically and check the question, cosine score and guards before
reuse. A stale or missing candidate is a miss.

Only approved static, single-turn FAQ requests qualify. The reviewed
MiniLM model runs on a bounded worker. Threshold selection uses tuning
pairs only. Held-out pairs determine release eligibility. The reviewed
threshold is 0.94 and the workload, model and approval digest are pinned.
Missing evidence disables semantic reuse. See the
[evaluation](SEMANTIC_EVALUATION.md).

### Invalidation and consistency

Rotate random 128-bit tenant or model epochs and initialize absent ones
with SET NX. Prefix the effective tenant epoch with the live Redis server
run_id returned by INFO server in Lua. The same script execution checks
the live process and both epoch values on exact and semantic reads and
publications. A restarted Redis has a new process ID even if an old RDB
contains the matching epochs, exact entry, vector and lease. Fresh requests
use a different fingerprint and family. Old callers cannot publish to them.
Already validated responses may finish during invalidation.

V1 supports a single trusted Redis process with transient storage and
cold replacement. No in-place restore, live rollback, replica promotion
or old primary rejoin is supported. Those cases require a durable external
authority fenced across all primaries. A PostgreSQL counter alone cannot
make a later Redis write atomic with a separate counter read. The process
boundary avoids that extra cross-store race for the supported topology.
Quota and leases are transient too. Losing them can reset budgets and
duplicate work. See the [recovery procedure](Operations.md#redis-recovery).

### Single-flight coordination

After a second snapshot timeout, attempt a bounded, read-only winner check.
If the last read validates a winner, use it. A live owner, another
invalidation or inconclusive recovery returns 503 within the deadline.
An immediate cache outage after admission or a conclusive final absence
of both result and lease permits bounded local bypass. Another replica
can still start work after this observation.

Single-flight: SET lease token NX PX (random unique token), bounded leader deadline, double-check after acquisition. Followers check valid exact cache then jittered short sleeps; check deadline and lease expiry, at most limited takeover attempts. Commit via Lua comparing token (and applicable current generation where colocated); release via compare-and-delete. Only active owner may write exact result. Never unconditional DEL. Generation key layout prevents old-invalidated results contaminating active namespace. Do not promise distributed exactly-once, lock survives partition or upstream cancellation. Redis restart, lease expiration/eviction, timeout, fallback or failed cache writes can duplicate generation; bounded retries, admission and metrics contain impact. No Redlock or distributed transaction required for best-effort duplicate suppression. Healthy acceptance test uses two replicas, synchronized cold identical cache-eligible requests and a slow fake provider; assert one invocation, distinct request IDs, same answer.

Token bucket: Redis Lua atomically compute tokens for tenant and key from Redis TIME and last update; cap at capacity, refill at configured rate, deduct both only if both permit. TTL at least refill horizon; clamp backwards clock. Key scopes server-derived, policy changes use versioned bucket semantics; report reset behavior. Return Retry-After bounded/rounded upward. This is distributed request quota; provider-specific concurrency semaphore process-local means global concurrency roughly number of replicas times limit; if needed later, implement shared admission rather than claim hard global concurrency. No hard spend budget initially. Lua keys can be placed in same tenant hash slot if moving to Redis Cluster; cluster not assumed/tested in core.

## 6. Reliability and routing

Each process uses one HTTPX pool per enabled real adapter and one generation
semaphore per provider. HTTP clients do not retry. The router counts actual
calls across all routes (default two, maximum five). Open circuits and busy
providers consume no attempts. After a safe rejection prefer the next
approved provider. Retry only the final eligible route with full jitter
from zero to 50 ms times 2^(attempts − 1). A larger Retry-After delay
(seconds or HTTP date, including legacy UTC asctime dates) is a floor for
the rejecting route. No slot is held during backoff. If the delay cannot
fit, return 504 without another call.

| Observation | Decision for this request |
| --- | --- |
| Connection establishment or pool timeout, connect failure, explicit 429 | Eligible for another attempt within the budget |
| Adapter reports a known outage before dispatch | Skip to an approved alternative only |
| Invalid input or provider 400/413/422 | Sanitized 400, no further attempts |
| Provider 401/403 | Sanitized 503, no further attempts |
| Read/write timeout, 408 or 504 | 504, delivery uncertain |
| Remaining 5xx, interrupted transport, malformed response, unknown availability | 503, no reliable evidence of non-delivery |
| Caller cancellation | Propagate, release capacity and any owned lease |

The breaker is keyed by configured provider and model. Synchronous changes
on one asyncio loop admit one half-open probe. A generation counter fences
late completions from previous states. Success resets failures, unhealthy
attempts count toward the threshold, and authentication, request rejection
and cancellation are neutral. A neutral probe releases its slot for the
next probe. A failed probe starts a new cooldown. Replicas may disagree
about health and each can probe. Restarts reset state. This avoids Redis
on the provider path and leaves no cluster-wide probe limit.

### Design constraints

Rule-based alias registry -> configured provider route with capability, model/version, timeout, priority and explicitly approved alternative list. Adapter interface maps provider request, response, usage and error taxonomy. No client-selected endpoint URLs, secrets, or arbitrary model fallback.
- Invalid request/unsupported capability or provider auth: do not retry or fallback; map sanitized error.
- Definitive pre-delivery connection errors and explicit 429: allow bounded retry/failover only with remaining deadline and configured policy; honor Retry-After if within budget. Some 5xx can follow actual processing: classify ambiguous outcomes conservatively, no retry automatically in v1.
- Read timeout/unknown delivery: return mapped timeout/unavailable; duplicate charges possible if deliberately retried later, so no automatic retry in v1.
- Circuit breaker per route, initially process-local (closed/open/half-open, bounded single probe, cooldown, count failures not client errors); explain inconsistent views across replicas. Consider Redis shared state only if measurements justify.
- Keep total attempts <= configurable max (initial 2) and deadline; jitter backoff; no synchronous SDK calls on event loop. Cache primary results only. In streaming later, fallback only before any bytes and only safe failures; never assemble partial text from two models.
- Separate failure counters, cache eligibility and readiness semantics. Cache hit can serve while primary breaker open. Embedding outage => skip semantic. DB unavailable for auth => fail closed, not cache bypass. Usage store outage after successful auth => bounded retry/queue with overflow/loss metrics; do not fail response solely for usage logging; document potential loss and no billing guarantee.

## 7. Storage and accounting

[SQLAlchemy models](../app/db/models.py) and [migrations](../migrations/)
define five application tables. Tenants own API keys and versioned
policies. API keys store a prefix and digest. Policies define grants,
rate and burst limits, exact TTL and optional semantic workload.
`usage_requests` stores request metadata with tenant and key ownership.
`usage_attempts` stores actual dispatches, ordinal, retry and fallback
flags, token counts, price version, component rates and estimated USD.
The writer uses idempotent IDs. Missing prices or token counts remain
unknown. Neither usage table stores prompts or responses. The
in-memory delivery queue can lose records during saturation, outages or
process exit. Invalidation rotates Redis generations.

A pre-pinged autocommit identity connection reads key, tenant and policy in
one joined statement on every protected call. PostgreSQL provides a single
statement snapshot. Revocation takes effect for subsequent authentications.
A request already admitted keeps its snapshot. A composite foreign key
enforces usage actor ownership. Physical key deletion clears the actor and
preserves verified same-tenant attribution. Tenant deletion cascades.

One consumer drains up to 32 immediately available bundles from each
1,024-slot default queue. A batch inserts requests and attempts in one
transaction. Only newly inserted request IDs get child rows, preserving
idempotency on an ambiguous commit. Bounded retries and per-event fallback
after integrity failure prevent one bad row from dropping the whole batch.
The accounting pool has two connections and no overflow. Warm HTTPS
reconciled 88,213 issued requests. A four-slot pressure test deliberately
dropped 12 of 18 events and committed six, including the recovery hit.
Hard process exit can lose queued and in-flight events. The report API
uses tenant-admin authorization, a time window up to 31 days, 1–100 page
rows and page-only totals. Committed usage may lag responses. See
[operations](Operations.md) for retry, shutdown and retention details.

## 8. Module boundaries

```text
app/
  main.py                  # lifespan, dependencies, middleware
  api/                     # routers, request/response schemas, error mapping
  core/                    # config, exceptions, auth context, deadlines
  gateway/                 # orchestration/service; no FastAPI internals
  cache/                   # canonical keys, eligibility, exact/semantic, epochs
  coordination/            # single-flight lease + token bucket
  providers/               # protocol, fake, real adapters, normalized errors
  routing/                 # alias policy, retries, circuit breaker
  embeddings/              # bounded local inference
  db/                      # models, identity and provisioning
  usage/                   # attempt/request accounting and price estimation
  telemetry.py             # metrics and structured logs
  tracing.py               # spans and exporter
migrations/                # Alembic schema history
tests/{unit,integration,e2e}/
benchmarks/                # k6, fixed traces, evaluation and raw summaries
docs/                      # ADRs, diagrams and benchmark report
```

The application lifespan owns asynchronous Redis, HTTP and database
resources per process. Authentication releases its identity session before generation. The usage writer uses a separate connection pool.

Startup opens the Redis and PostgreSQL clients and checks dependencies.
Gateway startup warms up to 16 Redis connections under the same health
budget. Readiness uses one Redis PING and a PostgreSQL schema/access probe.
The lifespan manages HTTP pools, loop lag sampling, the optional native
encoder and trace exporter. On shutdown the writer has a four-second drain
budget before cancellation and unfinished work is counted. The exact
cache checks its monotonic command deadline before and after each Redis
reply. Timeout is uncertainty about execution. A timed-out command may have
already applied and is not blindly replayed.

## 9. Observability & deployment

Metric families: request counter by route template/status/cache outcome; latency histograms (overall, exact, semantic, embedding, provider, wait); cache hit/miss/bypass/write-error counters; semantic rejection reasons; lease contention/takeover/expiry; rate limit rejects; provider attempt/error/failover and breaker state; current inflight; estimated usage totals and dropped accounting events. Bounded labels only (route templates, configured provider/model and enums), never tenant/request ID, raw exception, prompt or API key. Request correlation ID in structured logs with sanitized fields; OTel spans for auth, admission, exact, embed/search, wait, route, attempts, persistence. Grafana dashboard + example failure view. TLS at deployment edge, network-private Redis/DB/metrics, env/secret manager, no secrets in git, explicit opt-in retention. Health and startup fail clearly on missing critical dependencies.

Compose starts Redis and PostgreSQL, runs migrations and then starts
the gateway. The observability profile adds Prometheus and Grafana.
An optional OTLP endpoint is configured separately. See
[operations](Operations.md) and the [review](PHASE6_REVIEW.md).

### Verified local ingress

```mermaid
flowchart LR
    Browser -->|Loopback HTTPS| Edge[Nginx and built SPA]
    Edge -->|Allowlisted API| A[Gateway A]
    Edge -->|Allowlisted API| B[Gateway B]
    A --> Redis[(Redis 8 Search)]
    B --> Redis
    A --> Postgres[(PostgreSQL 17)]
    B --> Postgres
    A --> Collector[Private OTLP collector]
    B --> Collector
```

The disposable overlay forwards health, models, chat and the exact usage
query used by the SPA. It blocks other API queries and operator paths.
Nginx disables upstream retries and retires idle upstream sockets in one
second. HTTPX and k6 trust the fixture CRT. Chrome made a loopback-only
certificate exception. The private collector counts batches and discards
traces. Prometheus and Grafana passed a separate Compose smoke. The stock
gateway Dockerfile runs as an unprivileged user and excludes the optional
encoder. The backend GitHub Actions workflow defines lint, types, unit tests,
Compose integration and operational smokes. Hosted checks for the exact
release revision remain unverified.
[Ingress fixture](../docker/verification/README.md) · [Evidence](PHASE7A6_3_VERIFICATION.md)

The direct benchmark alternates requests across independent Uvicorn
endpoints. A disables reuse. B is a harness-only exact control with
independent generation and the ordinary publication lease. C uses exact
coordination. D adds FAQ similarity. Each repetition uses a fresh tenant.
Compare scheduling, HTTP results, worker counters and committed accounting
separately. Two of three direct two-worker warm trials met latency and
delivery. All final TLS trials missed both gates. Each replica adds local
capacity and pressure on the shared Redis and PostgreSQL instances.

### Frontend and access

React Router owns views, the central fetch client validates contract data,
and TanStack Query scopes cancellable reads by session. Signed-out education,
architecture, Engineering Deep Dive, concept timelines, API examples and
historical benchmarks work with the gateway offline. The static public build
disables credential entry and gateway requests. In the connected build,
visitors explicitly request live health. A gateway key grants model discovery and chat within
policy. Tenant-admin history drives sampled analytics and server-side
request correlation. Members can inspect their own session responses and
see authorized aliases. Provider Health shows observations from recorded
attempts. Live breaker state and stage trace lookup are unavailable. Keys
stay in memory. Sign-out and 401 cancel outstanding work and clear private
state. The live Demo Lab is development-only and uses an isolated fake
gateway. [Route matrix](FRONTEND_STATUS.md#public-explorer-and-live-console)

### Future hosted topology

Staging must establish trusted certificates, ingress behavior, private
data and operator networks, managed secrets, persistent telemetry,
migration/rollback and capacity under restarts. Release engineering must
qualify the exact candidate in hosted CI. A future HA store design must
address fencing, policy and quota continuity across failover. The current
single-Redis contract supports cold replacement. See [operations](Operations.md)
and the [current readiness gates](DEVELOPMENT_STATUS.md#current-phase).

## 10. Interview trade-offs to be able to explain

- Why dual-layer rather than only vectors or exact? When does embedding cost exceed savings?
- Why Redis vs PostgreSQL/pgvector or Qdrant? FLAT vs HNSW and recall/memory tradeoffs?
- Canonical hashing, tenant and provider isolation, expiration, invalidation generations, stale writes, cache poisoning and false positives.
- Why lease + token instead of local mutex? Lost lease, cancellation, stale owner, partitions and why not exactly-once?
- Token bucket vs fixed/sliding windows, transactional admission and fail-closed vs fail-open.
- Circuit breaker state, retry budget, idempotency, ambiguous delivery vs safe retries.
- PostgreSQL schema/transactions, duplicate accounting and non-durable event queue caveat.
- Scaling bottlenecks, tail latency, cost measurement, security and benchmark validity.
