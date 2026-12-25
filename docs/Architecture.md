# Architecture — LLM Gateway & Semantic Caching Platform

Design revision 3 | 25 December 2026 | See phase boundaries for verified implementation.
Follow MASTER_CONTEX.md decisions and Requirements.md acceptance criteria.

## Phase 6 measurement boundary

The [benchmark harness](../benchmarks/README.md) hosts one or two independent
Uvicorn processes. k6 alternates destinations by trace position. Each process
has its own pools, provider semaphore, breaker, usage queue and optional
MiniLM worker. All replicas use the same PostgreSQL test database and Redis.
This measures horizontal replication without a reverse proxy. Adding a
replica adds local capacity and potential pressure on both shared stores.

ADR-13 isolates the exact-only control in the harness. B performs generation
on every eligible miss and competes for a lease only to publish. A missing
lease or obsolete generation prevents storage. The public API cannot select
this strategy. C and D use the normal election and recheck sequence.
Admission, identity checks, payload validation, cache namespaces and routing
apply to all four variants. D additionally requires reviewed semantic evidence.

Each run gets a new tenant and key. Collect process counters before and after
load and reconcile them with tenant-scoped PostgreSQL aggregates after the
writer drains. A gateway can complete requests while dropping accounting.
The [report](BENCHMARKS.md) separates these outcomes and distinguishes k6
scheduling loss from HTTP errors.

### Final V1 database path

Each authentication uses one fresh joined identity and policy SELECT on
a pre-pinged autocommit connection. PostgreSQL takes one statement snapshot.
No cached grants or shared sessions survive a request. This engine serves
only gateway authentication and readiness. Provisioning, migrations,
benchmark setup and the separate usage pool retain normal transactions.

One consumer per replica drains up to 32 already queued bundles. The
1,024-event default and two-connection accounting pool are unchanged.
There is no fill timer. Within a transaction, keep the first bundle per
request UUID and insert parents with ON CONFLICT DO NOTHING RETURNING.
Only returned UUIDs contribute child rows. A failed statement rolls the
transaction back. On a batch integrity error retry individually so one
broken foreign key cannot discard the whole group. Other transient errors
retry the same batch. This amortizes checkout and commit without parallel
writers competing with the history reader. A larger pool would increase
PostgreSQL demand on every replica.

Key revocation rejects future authentications. Physical deletion clears
the actor on committed rows. If it wins a race with a queued insert,
recover only an authenticated, unchanged tenant/key pair after verifying
the key UUID no longer exists globally. Store a null actor and the
original tenant, attempts and timestamps. A live key of another tenant
continues to violate the composite FK. Tenant deletion and unrecoverable
write failures remain outside this guarantee.

## Phase 5 implementation boundary

The [operations runbook](Operations.md) covers configuration, query semantics,
failure handling, metric denominators, secrets and retention. Earlier phase
boundaries below describe the state at their respective milestones.

- The API assigns a request UUID and UTC start time before validation.
  A request-local recorder follows child tasks via a context variable.
  Only a verified identity can set tenant and key IDs. Authentication
  failures and early validation failures contribute to operational metrics
  only. Authenticated denials and cancellations remain visible in usage.
- The router records actual adapter calls, including retries and fallback
  destinations. It does not infer delivery or payment from a timeout.
  Breaker and local capacity denials make no attempt. Each semantic
  embedding dispatch is independent. A cache replay may have embedding
  attempts but never inherits generation charges from the cached result.
  Cost uses decimal component rates per million tokens and keeps missing
  usage and unmatched prices unknown. One event holds at most two
  embeddings across snapshots and five generation calls.
- The API finishes the event after response selection or cancellation.
  The writer snapshots the attempt list and identity on enqueue.
  It owns the database transaction. It inserts the
  request with conflict suppression and only inserts attempts for a new
  parent. A failed child rolls back the parent. Concurrent replay or an
  uncertain commit uses the same IDs. No transaction spans provider I/O.
  A durable outbox would require a synchronous durable write before
  acknowledgement. This design accepts loss to isolate request latency.
- Migration `0005` introduces `usage_requests` and `usage_attempts`.
  Tenant, time and UUID form the page index. Each attempt has a UUID and
  unique request ordinal. Timestamps are timezone-aware and estimates
  use NUMERIC(26,12). Revision `0006` binds tenant and actor with a
  composite foreign key. PostgreSQL clears just the actor on key deletion.
  A bounded parent subquery joins attempts in one statement. Both share
  a snapshot even during retention cleanup. Each tenant-admin read gets
  up to two seconds including semaphore wait inside the gateway deadline.
  Page totals avoid full-window scans.
- A separate accounting pool allows two connections per process with no
  overflow. One permit serializes history reads and leaves capacity for
  the single writer. This limits concurrent report throughput and protects
  authentication capacity from a blocked usage insert. All pools still
  depend on the same PostgreSQL instance. During shutdown, drain or cancel
  the writer before disposing its pool and stopping trace export.
- Tracing is opt-in per process. A sampled gateway span parents auth,
  admission, cache and lease operations, embedding, search, routing,
  backoff, provider attempts with retry/fallback flags, and asynchronous
  persistence. The queue retains only the parent span context and safe
  accounting fields. The internal Prometheus registry counts attempts
  separately from successful request outcomes.

## Phase 4 implementation boundary

See [routing configuration](../README.MD#configure-routing) and section 6.
The registry uses PostgreSQL grants for the requested alias and its direct
primary. Apply both sets of limits before admission. Filter each ordered
fallback by its own grant and capabilities. Reject unknown targets, repeated
targets and redirection of built-in aliases at startup. Never recurse.

Exact and semantic lookup use the resolved primary even if its circuit is
open. Only generation checks capacity and breaker state. A fallback carries
an internal marker even when models have identical names. It bypasses both
stores and follows ordinary token-checked release. Each waiting request
can elect a new leader under the existing polling, acquisition and deadline
limits. No follower receives another caller's unvalidated fallback. This
can produce several independent generations during an outage.

The leader passes its reduced work deadline to the router. Before any
additional provider call it repeats the token, expiry, entry and generation
checks. A failed check ends the request without a new election or budget.
After a second coordination timeout, a caller with a key can perform a
final read even if neither initial lookup returned. Wait for a local poller
first if present. Redis must revalidate epochs and expiry. A published
winner counts as coalesced after an observed miss, otherwise as an exact
hit. A confirmed live owner without a result at that point returns 503.
This final read never acquires a lease or extends the deadline.

All chat requests watch for disconnect after body validation. The router
yields before another attempt so pending cancellation can stop dispatch.
Enclosing request and leader timers expose expiry to the provider task.
An expired timer counts as a timeout while actual caller cancellation is
neutral for the breaker. The HTTP adapters restrict model metadata to the
configured model or a dated OpenAI snapshot. Connection exceptions after
response headers are ambiguous. HTTPX and HTTPcore wire logs are filtered
only during provider I/O.

The HTTP exchange rechecks cancellation and the monotonic budgets before
dispatch. The request forwards cancellation and joins the exchange.
A watchdog interrupts a stalled implicit HTTPcore close after 100 ms.
The adapter reads the identity-encoded stream directly so that it owns
the close even at EOF. A separate close task has a 100 ms cleanup limit.
The provider permit stays occupied until cleanup finishes. Cancellation
can therefore take additional time to unwind. Cleanup never authorizes
another generation or extends the deadline for accepting a result.

HTTPcore can mark a stream closed before removing its pool request. An
interrupted close can therefore retain the request and its content despite
a second close. The adapter detaches a failed transport immediately. New
requests use a fresh pool under the same router semaphore. Active peers
finish on their original pool and the last user attempts disposal within
100 ms. The gateway drops the retired pool reference even if disposal
fails. It never edits HTTPcore internals. This bounds retention by active
users and cleanup, without guaranteeing immediate memory erasure.

Both adapters reject contradictory successes before normalization can
discard an error, refusal, tool call or non-text attachment. Harmless
provider metadata is allowed. The route component of the v1 fingerprint
includes `text-v2` for OpenAI and Ollama. This isolates exact entries,
leases and semantic families from older responses whose discarded fields
cannot be checked. The configured route version still applies.

## Phase 3 implementation boundary

Alembic `0004` adds nullable `semantic_workload`. Client mode `semantic`
requires tenant approval for `workspace-faq-v1` and exact permission.
The [quality report](SEMANTIC_EVALUATION.md) limits approval to a versioned
catalog of single user messages, temperature zero and top_p one. There is
no user-supplied context or prompt override for this workload. Exact-only
requests retain the v1 fingerprint and skip all embedding work.

- Each process checks the [reviewed report](../benchmarks/faq_v1.json)
  against the pinned release at import. Missing, failed or inconsistent
  evidence disables semantic reuse. Restart replicas after changing the
  release. The base Compose image omits both model and report.
- The optional host CPU adapter validates local model files, loads on a
  dedicated worker and admits one job with no queue. On timeout the worker
  retains capacity until native inference finishes. Startup gets 60 seconds.
  Requests give embedding and search together at most half their remaining
  budget, capped separately by the embedding and cache timeouts. Explicit
  monotonic checks reject late replies even before timeout callbacks run.
  A startup failure closes the worker and drops the model reference.
- On an initial exact miss per snapshot, query the Redis HASH index
  `cacherelay_faq_v1`, FLAT cosine over 384 float32 values. Filter on
  absolute expiry and a SHA-256 family derived from the v1 exact identity
  with only the eligible text replaced, plus workload, model version and
  threshold and release digest. This retains all scope, role, alias, model,
  route, generation settings, TTL, policy and epoch boundaries. Startup
  verifies the HASH prefix, field types and vector parameters via FT.INFO
  before probing KNN. Incompatible indexes remain untouched.
- Each `cache:semantic:v1:<exact digest>` stores the family, expiry, question,
  vector and checksum. The checksum binds the vector to the family and exact
  fingerprint to detect accidental mixing. Redis remains a trusted dependency.
  The exact record remains the sole response payload.
  This refines the proposed duplicate payload below and avoids divergent
  copies. Search returns only the nearest ID. One Lua read checks current
  generations, types, dimensions, sizes, matching positive expirations and
  family while fetching both records. Recompute cosine, apply guards,
  reconstruct the original exact digest and validate the complete record.
  A bad candidate costs a miss. No second candidate or sliding TTL.
- Only after a successful exact store, a second Lua script checks owner,
  generations and live absolute expiry before indexing. Loss of this write
  leaves exact reuse intact. Failures never trigger an additional provider
  call. A semantic hit exits before election and never creates evidence.
  Ordinary exact coalescing remains best effort. Concurrent misses can
  duplicate embeddings across replicas or produce an exact-only leader.

## Phase 2 implementation boundary

The [runbook](../README.MD) covers policy, headers, provisioning and
invalidation. Phase 2 extends the Phase 1 path below. Provider failover
and durable accounting remain future work.

- Alembic `0003` adds `tenant_policies.exact_ttl_seconds`. Zero denies
  opt-in. Positive values approve a tenant's stable workloads for reuse
  within one API key. Authentication loads the current role and policy for every request.
  Only explicit exact mode with temperature zero proceeds to caching.
  Quota admission precedes every lookup and rotation. A hit skips provider
  capacity acquisition and returns the stored generation in a new envelope.
- `app/cache/identity.py` hashes sorted, compact UTF-8 JSON with SHA-256.
  Format 1 covers all validated request fields with resolved defaults, tenant
  and key UUIDs, role, policy version and TTL, provider, configured model,
  route version and both random generations. System messages are part of
  the ordered request. Bump policy version when approved data or workload
  changes. Bump route version for changes to upstream settings or injected
  prompts. No client namespace or cross-key sharing exists.
- `app/cache/exact.py` initializes missing tenant and alias generations in
  one Lua script with independent random 128-bit values and SET NX. Their
  snapshot feeds both `cache:exact:v1:<digest>` and `lease:v1:<digest>`.
  Each read atomically checks the live generations, Redis TTL, type and
  byte size before fetching data. A positive hit takes effect at that read.
  The application validates the strict schema, digest, route, epochs, Redis
  timestamps, finish reason, content and usage. The actual model must match
  the configured model or an OpenAI dated snapshot of it. Invalid records
  count as misses. Request, provider and cache decoders reject duplicate
  JSON keys. Choice indexes must be integers. Writes use Redis time and
  90–100% TTL jitter.
- `app/coordination/singleflight.py` uses a fresh 256-bit owner token and a
  lease five seconds longer than the configured request timeout. Each leader
  rechecks ownership, lease expiry, generations and the entry in one Lua
  read before generation. Followers poll with 40–100 ms jitter, shortening
  waits near lease expiry. Both the original deadline and per-process request
  cap apply. Per snapshot there are at most 1,200 checks and three acquisition
  attempts. Generation changes, read timeouts and ambiguous acquisition
  timeouts share a budget of one fresh election. Only one
  local caller per fingerprint polls Redis after a miss. Others wait on
  its completion signal, then jitter and revalidate in Redis. No result
  is shared in process.
  A semaphore limits concurrent snapshots and lookups to half the pool,
  with a minimum of one and maximum of four. Queue time consumes the
  request budget. The cache command timeout applies after the permit.
- Publication checks both generations and ownership in the same Lua script
  as SET PX. Cleanup uses a separate token-checked deletion in a finally
  block, including when SET NX may have succeeded without delivering a reply.
  Leaders reserve the smaller of 100 ms and 20% of the remaining deadline
  for cleanup. For exact requests at temperature zero, an ASGI disconnect
  cancels the work and the handler joins its watcher. Cancellation before
  dispatch prevents publication. A Redis command
  already sent for a complete generation may commit even if its reply is
  lost. A crash or exhausted cleanup budget leaves expiry as recovery.
  Admission outage returns 503. After admission a cache-only failure can
  fall back to the bounded provider path. Each replica permits one such
  concurrent call per identity and request, independent of epochs.
  Overlapping bypass attempts return 503. A failed write never triggers
  another call by that request.
- Admin-only invalidation rotates either the caller's tenant generation or
  a configured, authorized alias generation. The audit log records internal
  actor and tenant UUIDs, alias and acknowledgement. Redis SET must confirm
  before HTTP 204. Timeout can leave the mutation outcome uncertain.
  Generation checks fence stale publishers without scanning keys. Old data
  remains until expiry. Non-expiring generation keys require cleanup when
  decommissioning tenants. The Lua scripts target one Redis instance.

## Phase 1 implementation boundary

The runnable [gateway contract and setup](../README.MD) cover admission and
one non-streaming generation attempt. The sections below also describe later
phases. Cache reads, cache writes, coalescing, embeddings, failover, usage
storage and admin endpoints are absent in Phase 1.

- `app/api/gateway.py` caps the body before deserialization, starts a monotonic
  timeout around the route, maps errors and generates fresh request IDs.
  `app/gateway/service.py` applies policy and rate checks before generation.
  Per-process semaphores reject overload without building a waiter queue.
  Across replicas the upstream concurrency ceiling scales with process count.
- `app/db/identity.py` loads the key, tenant and policy in one query per
  request. A public random prefix indexes a SHA-256 digest checked in constant
  time. The independent 256-bit private suffix comes exclusively from the
  gateway generator. This design avoids a shared pepper for the local stack
  and depends on uniformly random keys. Do not substitute user passwords.
  Members and admins have the same two inference endpoints in this phase.
  The SQL session closes before Redis and provider I/O.
- `app/coordination/limiter.py` runs one Lua script per admission. Both
  balances use Redis TIME and integer arithmetic. Each token is 60,000
  units and each millisecond adds the configured requests-per-minute value.
  Only successful admission debits both buckets. Denials leave balances
  unchanged and return the slower refill delay rounded up to 1–60 seconds.
  Keys share a tenant hash tag and include the policy version. Increment the
  version in the same transaction as policy changes. New versions start full,
  older buckets expire after their refill horizon plus a margin. An admitted
  request keeps its policy snapshot. Redis state loss can reset quotas.
- `app/providers` implements `fake-chat` and optional `openai-chat`.
  A lifespan-owned HTTPX client allows a 512 KiB limit while reading the
  provider response. Only a single validated assistant choice is returned.
  The actual model comes from the response. Unknown usage stays null.
  An upstream 429 maps to 503 so clients can distinguish provider rejection
  from gateway quota exhaustion. No automatic retries occur.
- `app/telemetry.py` uses a process-local Prometheus registry. The route,
  HTTP status, constant cache outcome, provider and attempt outcome are
  bounded labels. Request IDs appear only in logs and response headers.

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
    auth -> quota -> exact -> eligible FAQ lookup -> election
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
2. Atomically admit request against tenant + key token buckets; enforce bounded concurrency. Select configured primary route and policy versions before cache lookup. Uncacheable traffic goes straight to provider pipeline.
3. Compute scope/epoch and exact request fingerprint. Check exact entry: require valid schema/version, current generations, matching scope/identity and unexpired TTL; return a freshly wrapped completion (new ID/timestamp and explicit cache outcome), no embedding/model generation.
4. On exact miss and eligible semantic mode: get embedding within sub-deadline; query Redis Search with mandatory filters, inspect candidate(s) and require semantic score threshold and conservative guards. Fetch/check authoritative candidate data and current generations/expiration; return safe hit. Do not index semantic hits as new evidence (prevents cascading similarity).
5. On cacheable miss, acquire single-flight lease by exact fingerprint. Leader rechecks exact cache before generation. Followers jitter-poll for valid exact output or lease expiry, then make bounded acquisition attempt; fail with mapped timeout if deadline reached. Semantic lookup before lease can duplicate embeddings; measure before optimizing. Non-cacheable requests are not coalesced (no unexpected reuse).
6. Router invokes primary using reusable async HTTP client and bounded concurrency. Only policy-approved failover under classified failures and remaining deadline. A cacheable successful primary response may be stored; failures, fallback, truncation or canceled/incomplete results are not cached. Followers may need another attempt on non-publishable leader result; bound attempts; distinguish from healthy deduplication. 
7. Publish exact entry only while lease ownership and request generation are valid (atomic ownership check/write; stale generation keys never active). Semantic entry is best-effort independent after successful eligible primary completion and current epoch check; no vector entry for fallback or a semantic replay. Release lease only if owner token matches; always cleanup in finally. Recheck Redis state on subsequent reads. 
8. Normalize completion, account for each actual attempt, record summary, emit metrics/logs/traces and response headers; no sensitive raw content in telemetry. Cache-only write errors should not fail a successful generation. Provider usage unavailable => unknown, not assumed zero.

The request deadline defaults to 30 s. Embedding, Redis cache and provider
operations use at most 1 s, 100 ms and 25 s respectively, bounded by the
remaining budget. The default 64 in-flight requests per process also
bound the follower population. Leases expire after the request budget
plus five seconds. Cancelling a local task cannot prove that a remote
provider stopped processing or billing.

## 3. API contracts

- `POST /v1/chat/completions` accepts a gateway bearer key and ordered
  text messages. See the [contract](../README.MD#request-contract-and-limits)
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

After a second snapshot timeout, obtain epochs once more for a read only.
If the last read validates a winner, use it. A live owner, another
invalidation or inconclusive recovery returns 503 within the deadline.
An immediate cache outage after admission or a conclusive final absence
of both result and lease permits bounded local bypass. Another replica
can still start work after this observation.

Single-flight: SET lease token NX PX (random unique token), bounded leader deadline, double-check after acquisition. Followers check valid exact cache then jittered short sleeps; check deadline and lease expiry, at most limited takeover attempts. Commit via Lua comparing token (and applicable current generation where colocated); release via compare-and-delete. Only active owner may write exact result. Never unconditional DEL. Generation key layout prevents old-invalidated results contaminating active namespace. Do not promise distributed exactly-once, lock survives partition or upstream cancellation. Redis restart, lease expiration/eviction, timeout, fallback or failed cache writes can duplicate generation; bounded retries, admission and metrics contain impact. No Redlock or distributed transaction required for best-effort duplicate suppression. Healthy acceptance test uses two replicas, synchronized cold identical cache-eligible requests and a slow fake provider; assert one invocation, distinct request IDs, same answer.

Token bucket: Redis Lua atomically compute tokens for tenant and key from Redis TIME and last update; cap at capacity, refill at configured rate, deduct both only if both permit. TTL at least refill horizon; clamp backwards clock. Key scopes server-derived, policy changes use versioned bucket semantics; report reset behavior. Return Retry-After bounded/rounded upward. This is distributed request quota; provider-specific concurrency semaphore process-local means global concurrency roughly number of replicas times limit; if needed later, implement shared admission rather than claim hard global concurrency. No hard spend budget initially. Lua keys can be placed in same tenant hash slot if moving to Redis Cluster; cluster not assumed/tested in core.

## 6. Reliability and routing

Phase 4 uses one HTTPX pool per enabled real adapter and one generation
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
- Definitive pre-delivery connection errors and explicit 429 or eligible 5xx rejection: allow bounded retry/failover only with remaining deadline and configured policy; honor Retry-After if within budget. Some 5xx can follow actual processing: classify ambiguous outcomes conservatively, no retry automatically in v1.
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
resources per process. Authentication finishes its database transaction
before generation. The usage writer uses a separate connection pool.

## 9. Observability & deployment

Metric families: request counter by route alias/status/cache outcome; latency histograms (overall, exact, semantic, embedding, provider, wait); cache hit/miss/bypass/write-error counters; semantic rejection reasons; lease contention/takeover/expiry; rate limit rejects; provider attempt/error/failover and breaker state; current inflight; estimated usage totals and dropped accounting events. Bounded labels only (configured alias/provider, enums), never tenant/request ID, raw exception, prompt or API key. Request correlation ID in structured logs with sanitized fields; OTel spans for auth, admission, exact, embed/search, wait, route, attempts, persistence. Grafana dashboard + example failure view. TLS at deployment edge, network-private Redis/DB/metrics, env/secret manager, no secrets in git, explicit opt-in retention. Health and startup fail clearly on missing critical dependencies.

Compose starts Redis and PostgreSQL, runs migrations and then starts
the gateway. The observability profile adds Prometheus and Grafana.
An optional OTLP endpoint is configured separately. See
[operations](Operations.md) and the [review](PHASE6_REVIEW.md).

## 10. Interview trade-offs to be able to explain

- Why dual-layer rather than only vectors or exact? When does embedding cost exceed savings?
- Why Redis vs PostgreSQL/pgvector or Qdrant? FLAT vs HNSW and recall/memory tradeoffs?
- Canonical hashing, tenant and provider isolation, expiration, invalidation generations, stale writes, cache poisoning and false positives.
- Why lease + token instead of local mutex? Lost lease, cancellation, stale owner, partitions and why not exactly-once?
- Token bucket vs fixed/sliding windows, transactional admission and fail-closed vs fail-open.
- Circuit breaker state, retry budget, idempotency, ambiguous delivery vs safe retries.
- PostgreSQL schema/transactions, duplicate accounting and non-durable event queue caveat.
- Scaling bottlenecks, tail latency, cost measurement, security and benchmark validity.
