# LLM Gateway & Semantic Caching Platform — Master Context

Updated: 27 December 2026 | Design revision 3

## 1. Mission and positioning

Build an independent, production-oriented LLM gateway that reduces redundant model calls while preserving response correctness, tenant isolation and service reliability. This is a backend/distributed-systems portfolio project, not a chatbot, RAG application, proxy wrapper or foundation model training project.

**Resume audience:** product-company SDE-1/SDE-2 backend/infrastructure interviews. The strongest evidence will be working code, multi-instance concurrency tests, latency/cost benchmarks, semantic accuracy measurements, failure experiments and documented trade-offs. LLMs are a workload. Implement the cache, request orchestration, rate limiter, coordination and provider abstraction ourselves; use SDKs for provider HTTP calls, not an existing gateway as the core.

**Demo workload:** a versioned, non-sensitive product-documentation/FAQ corpus with exact duplicates, paraphrases and deceptively similar non-equivalent questions. The gateway is generic, but semantic reuse is restricted to explicitly approved workloads.

## 2. Source of truth and working agreement

- This file owns scope, decisions and current verified implementation state. Requirements.md owns acceptance criteria. Architecture.md expands the design. DEVELOPMENT_STATUS.md tracks tasks and evidence.
- If a conversation, scaffold, or other document conflicts with this file, identify the conflict; inspect the actual repository before coding and update these documents when a decision or status changes. Never invent existing modules or claim tests ran without evidence.
- Before changing code: inspect the repo/README/pyproject/tests; explain the smallest intended change, exact affected modules and why. Keep existing conventions where appropriate. Provide typed, idiomatic async Python, explicit dependencies, bounded I/O, tests and failure handling. Avoid rewriting working code or introducing tools without evidence.
- Record changes, trade-offs, remaining issues, validation commands/results and benchmark environment after each milestone. Targets here are not achievements.

## 3. Current state

### Phase 7A.5 release review

- [Independent review and completion matrix](PHASE7A5_REVIEW.md). Conditional
  go for publishing the reviewed source and demonstrating it on loopback.
  Hold hosted service release. No architecture or gateway runtime change.
- The full offline-model run passed 418 tests including 44 end-to-end.
  Two Docker smokes each committed 100 burst requests and one generation.
  Repeated host tests also exposed intermittent coordination failures at
  the existing deadlines. Keep the bounded recovery and ownership checks.
- The optional [console](FRONTEND_STATUS.md#phase-7a5-release-review)
  runs separately from the V1 backend. Public architecture simulations and
  historical evidence work with the gateway offline. Live tenant actions
  require gateway authorization. The browser has no operator trace feed.
- All 96 Phase 6 hardened checkpoints reconciled. Performance targets remain
  open. Keep the optional FAQ environment isolated pending dependency review
  and requalification. No new benchmark campaign or paid calls.

### Final V1 hardening

- Redis is transient. A process identifier plus random tenant and model
  epochs fences exact entries and FAQ evidence on fresh-process recovery.
  No live restores, automatic failover or durable quota guarantee.
- Uncertain lease and snapshot replies have bounded read-only recovery.
  Unresolved coordination returns 503. Single-flight remains best effort.
- HTTP adapters retire failed pools without evicting active peers or
  authorizing a retry. The router continues to own the concurrency limit.
- Authentication still checks a fresh policy on every request. The identity
  pool uses autocommit for one joined SELECT. Accounting remains separate.
  One consumer batches up to 32 events without waiting. A confirmed
  deleted key can leave a null actor for its own authenticated usage.
- Keep the default queue at 1,024. A healthy nominal run requires zero lost
  events after drain, including reconciliation of actual attempts. This
  criterion is independent of client scheduling and latency targets.
  Six five-minute runs committed all 178,948 requests. Median two-worker
  throughput was 99.823 RPS with 36 ms hit p95. The 30 ms goal and
  repeatable delivery of all scheduled arrivals remain unmet.
  See [release measurements](BENCHMARKS.md) and [status](DEVELOPMENT_STATUS.md).

### Historical Phase 6 review

**Phase 6 local benchmark evidence is available.** See the
[performance report](BENCHMARKS.md), [execution instructions](../benchmarks/README.md)
and [status](DEVELOPMENT_STATUS.md). The two-process five-minute warm exact
test completed 29,976 requests at 99.91 RPS with p95 54 ms and zero HTTP
errors. The 30 ms target was missed. A single process lost 13,697 usage
events at the same offered load. Investigate accounting capacity before
claiming sustained service readiness. Keep caching and failover opt-in.

The [V1 review](PHASE6_REVIEW.md) reproduced the two-worker warm mix
with verified cache publication. Three runs per mode made 100, 75, 75
and 61 simulated provider calls per 100 requests. Production release
remains on hold. New checkpoints bind the benchmark code, application,
dependency locks and generated trace. Preserve the original campaign
separately. After two lost initial lookups, callers with a known key now
use the same final validated read as followers. A confirmed live owner
without a result still yields 503. Deadlines and semantic scope are unchanged.
A separate five-minute replay after that change reached 79.03 RPS on one
worker. It lost 19,658 of 23,715 usage events. No causal performance
claim is supported across those two shared-host runs.
Final local validation passed 403 tests with 96% coverage, including
the real held-out MiniLM and Redis replay. Earlier intermittent burst
and vector publication failures remain relevant to the release decision.

### Phase 5 baseline

Accounting and observability passed local correctness review on 22 December 2026.

- Alembic `0005` separates authenticated requests from generation and embedding attempts. Revision `0006` enforces tenant ownership of the recorded key. At this milestone the bounded writer used stable IDs and one short transaction per request. Crashes, saturation and outages can lose events. Versioned decimal costs are estimates and missing evidence remains unknown.
- Admin `GET /v1/usage` returns tenant history and page totals. The [operations guide](Operations.md) covers pricing, retention, private Prometheus scraping, Grafana provisioning and optional sampled OTLP export.
- Accounting uses a separate pool capped at two connections per process. History reads join the bounded request page and its attempts in a single PostgreSQL snapshot.
- The isolated review suite passed 361 tests with 95% combined statement and branch coverage. The Compose smoke verified two processes, PostgreSQL persistence, scraping, 27 queries in 20 panels and seven numerical checks with fixed counter series. A prior overlapping run had two unexplained missing semantic rejections. See [verification and limitations](DEVELOPMENT_STATUS.md). Hosted CI and live external generation remain unverified.

### Phase 4 baseline

**Phase 4 — Model Routing & Reliability passed local tests after independent review fixes on 20 December 2026.**

- The [alias registry](../README.MD#configure-routing) checks tenant grants, message capabilities and output limits. Optional OpenAI and Ollama adapters share bounded HTTP handling. The deterministic fake remains the default. No migration or dependency change was required.
- One router owns the request-wide attempt budget (default two), deadline-aware jitter and Retry-After. Only pre-delivery failures and explicit 429s can trigger another provider call. Treat all current 5xx as uncertain. Process-local provider/model circuits allow one recovery probe per replica.
- Both caches use the primary route before circuit admission. Skip publication for every fallback. Record sanitized attempts, decisions, actual provider metadata and breaker transitions. See [Architecture](Architecture.md#6-reliability-and-routing).
- Review tightened duplicate route configuration, returned model checks, provider log filtering, delivery classification and disconnect handling. Expired enclosing timers count toward the breaker. A cache leader must revalidate its lease and epochs before another attempt. After a miss and exhausted coordination recovery, a final read can recover a published answer or identify a live owner without restarting election.
- The HTTP adapter joins bounded response cleanup on cancellation and handles legacy HTTP dates. It rejects contradictory responses before cache publication. OpenAI and Ollama use a new response validation version in the cache identity to exclude older records.
- The local suite passed 334 tests with 96% combined statement and branch coverage. Three 133-test repeats passed, including nine additional two-replica bursts. One earlier FAQ miss remains unexplained and has additional diagnostics. A persistent Redis outage, lease loss or cancellation after dispatch can still duplicate work. Live generation and hosted CI remain unverified. See [Development Status](DEVELOPMENT_STATUS.md).

### Phase 3 baseline

Semantic Cache & Quality Evaluation passed local review on 19 December 2026 for the closed workspace FAQ demo.

- Alembic `0004` adds nullable workload approval. The gateway requires a positive exact TTL, trusted `workspace-faq-v1` approval, explicit semantic mode, one catalog question and deterministic settings. Only the optional host setup loads the pinned 384-dimensional MiniLM model. The ordinary Compose image retains the existing base dependencies and exact path.
- After an exact miss Redis Search FLAT proposes one filtered candidate. The gateway rechecks the authoritative exact payload and vector metadata against live generations and matching expiration. Only an owner with a successfully published exact result may index a vector. Replay never creates evidence. Admission, quota and exact coalescing remain in effect.
- [Evaluation v1](SEMANTIC_EVALUATION.md) contains 1,120 synthetic pairs in 32 disjoint topic groups. Tuning selected 0.94 cosine. Held out, 43 of 43 accepts were correct, recall was 43/192 (22.40%) and false accepts were 0/368 including 0/112 mandatory fixtures. The real model plus Redis reproduced all 560 decisions. The small correlated sample supports only the catalog demo. Broader traffic requires new labels and independent evaluation.
- Review hardened the release gate, dataset validation, Redis schema check, vector binding, startup cleanup and monotonic sub-deadlines. The host checks the reviewed evaluation report once per process. Missing or changed approval evidence disables reuse. Re-evaluate and restart for a new release. The release digest also isolates prior vector metadata.
- The isolated full run passed 245 tests with 96% combined statement and branch coverage. Nine isolated two-replica bursts each produced one call. Two earlier bursts with overlapping local checks exhausted the Redis timeout retry budget, causing duplicate work and two 503s each. Single-flight remains best effort during contention. See [Development Status](DEVELOPMENT_STATUS.md) for commands, resource limits and release caveats.

### Phase 2 baseline

- The authenticated chat, model-list and admin invalidation routes enforce PostgreSQL identity and versioned policy, shared Redis quotas, bounded concurrency and monotonic deadlines. Alembic revision `0003` adds the tenant TTL ceiling.
- Exact reuse requires a positive policy TTL, explicit caller opt-in and temperature zero. SHA-256 fingerprints isolate tenants, API keys, roles, routes, policies, request content and random tenant/model generations. Redis Lua checks generations on reads and checks generations plus lease ownership on publication.
- Hardening covers ambiguous acquisition replies, HTTP disconnects, lease ownership before generation, strict JSON and bounded local polling. A read or acquisition timeout and an epoch change share a single restart budget. Cache-only outages allow one concurrent bypass per request scope per replica after admission. Other overlapping attempts to bypass return 503.
- Local validation passed 198 tests (111 unit, 67 integration, 20 end-to-end) with 96% combined statement and branch coverage and four final two-process Compose smoke runs. Nine additional cold HTTP bursts across three pairs of Uvicorn processes each produced one upstream call for 100 requests with a 500 ms fake provider and the default 100 ms cache command timeout. Two lookup errors recovered during these runs. See [Development Status](DEVELOPMENT_STATUS.md) for evidence and limits. Lease expiry, connection failures or process loss can still duplicate work.
- The deterministic fake runs without external credentials. The OpenAI adapter uses the async HTTPX option in section 5 for bounded response reads and rejects upstream cookies on its shared connection pool. The official OpenAI SDK is the compatibility test client. Upstream tests use a controlled HTTP transport.
- The gateway emits Prometheus metrics for admission, provider calls, cache outcomes, Redis operations and coordination. A live OpenAI call and hosted GitHub Actions run remain unverified.

Repository inspection on `feat/project-foundation` confirmed an existing Python 3.12.10 virtual environment, empty `app/` and `tests/` directories, and no dependency manifest, Compose setup or CI at the start of Phase 0. See DEVELOPMENT_STATUS.md for verification results.
See [Development Status](DEVELOPMENT_STATUS.md) for executed checks and [README](../README.MD) for the runnable API.

## 4. Product contract and scope

Core v1:
- OpenAI-style text chat completions subset, non-streaming first; explicit model aliases and stable errors.
- API-key authentication, tenant scope, payload/output bounds, distributed per-tenant/per-key request rate limiter.
- Opt-in exact caching and opt-in semantic caching with versioned request identity, TTL, scoped invalidation, conservative eligibility and tested similarity accuracy.
- Exact-request single-flight across replicas, safe Redis lease handling, bounded waiters/deadlines.
- Provider interface, one working generation provider first (Ollama for local development or OpenAI via configuration); deterministic fake for tests; second real provider with explicit routing/failover. Anthropic remains supported roadmap scope.
- PostgreSQL-backed identity/config and usage accounting; Redis transient cache and coordination.
- Structured logs, metrics/dashboards, tracing, fault tests, Docker Compose, CI, reproducible load tests and benchmark report.

After core passes: third provider, SSE streaming with completed-response caching, HNSW comparison if justified, optional token/budget controls and richer routing. No microservices, Kafka, Kubernetes, separate vector database, agent framework, frontend dashboard or automatic LLM-based routing in v1. Prometheus/Grafana serve operational dashboards. No multi-region HA claim.

## 5. Chosen technology

Python 3.12 (or existing supported pinned Python version), FastAPI, Pydantic, asyncio, httpx or async provider SDKs, redis-py async, PostgreSQL, SQLAlchemy async + Alembic (unless repo already has a sound equivalent), pytest/pytest-asyncio, Docker Compose, GitHub Actions, Prometheus, Grafana, OpenTelemetry, k6 (one load testing tool). Pin dependencies and images; run services locally without paid credentials via fake provider and local embeddings in semantic evaluation.

Redis with Search/vector functionality: choose a pinned compatible Redis 8 release or Redis Stack if the existing environment requires it; confirm search capability in integration tests. Use one Redis instance locally with noeviction and explicit TTL/memory bounds; isolate cache and critical coordination into different Redis deployments for a larger deployment. PostgreSQL is durable storage, not the hot cache.

## 6. Decisions (planned architecture; revisit only with evidence)

| ID | Decision | Why / trade-off |
|---|---|---|
| ADR-01 | Modular monolith, stateless gateway replicas | Easy to test/deploy; shared Redis/DB enable cross-instance behavior. Split only on demonstrated scaling or isolation needs. |
| ADR-02 | Cache-aside: exact hash first, then semantic search on eligible misses | Exact hits avoid embedding/model calls; semantic adds latency, memory and correctness risk. |
| ADR-03 | Redis Search vectors + metadata, FLAT first; consider HNSW after benchmark | One data system, exhaustive baseline; HNSW trades memory and approximate recall for search speed. Avoid Qdrant/FAISS service by default. |
| ADR-04 | Explicit opt-in cache mode (off/exact/semantic); versioned scope and output parameters | Privacy and correctness over hit rate. Exact uses full validated request; semantic initially only approved single-turn, static FAQ workloads. |
| ADR-05 | Semantic cosine similarity threshold calibrated on labeled, held-out examples; disabled until quality gate passes | Scores are model/data dependent, not proof of equivalent meaning. Reject mismatched entities, numbers/units, negation and versions where detectable; use exact/off for ambiguous or high-risk tasks. |
| ADR-06 | Distributed best-effort single-flight via Redis tokenized lease, conditional publication/release, deadline and jittered rechecks | Reduces stampedes across processes. Lease expiry, Redis restart or partitions can still duplicate work; no exactly-once claims. |
| ADR-07 | Redis atomic token bucket for request limits, prior to caching, per tenant and API key | Supports bursts, shared state, predictable admission; limit service unavailable => reject safely (503), not unlimited traffic. |
| ADR-08 | Rule-based explicit provider route with capability allow-list, bounded timeout/retry/failover | Deterministic and defensible. Never switch to unapproved model; no retry of ambiguous provider delivery in v1. Do not cache fallback responses under primary route. |
| ADR-09 | PostgreSQL source for identities, policies and usage events; Redis transient state | Durable records without putting responses in DB; clearly report accounting uncertainty on crashes/outages. |
| ADR-10 | Non-streaming first; streaming milestone separate | SSE introduces partial output, disconnect and retry hazards. Cache only complete successful eligible responses; never splice provider streams. |
| ADR-11 | Cache invalidation by random-generation namespaces (tenant and model scopes) with TTL cleanup | No expensive wildcard deletion on request path; old-version writes are unreachable. Cache reads must validate current generations; in-flight requests may finish with their prior snapshot. |
| ADR-12 | Security and observability designed from first milestone | No secrets/prompts in telemetry, metrics labels bounded, bounded payloads/concurrency/deadline. |
| ADR-13 | Isolate the exact-only benchmark in the host harness | Generate independently on misses but acquire the ordinary owner lease for publication. Keeps production coordination and invalidation checks intact without exposing a new client mode. |
| ADR-14 | Compare matched offered traces and durable accounting separately | New scopes isolate repetitions. Reconcile per-worker counters with committed attempts and flag dropped arrivals, missing costs and lost events. An HTTP success can outlive its accounting record. |

For API contracts, Redis key layout, request flow, failure behavior and storage schema, see Architecture.md. For pass/fail criteria and performance targets, see Requirements.md.

## 7. Delivery order and exit gates

1. Phase 0: verify existing repo; pin tools; runnable Compose, health, CI, tests.
2. Phase 1: authenticated baseline gateway, typed contract, fake + one real provider, deadline and admission/rate limiting.
3. Phase 2: exact cache with invalidation + single-flight; two-replica concurrency and failure tests.
4. Phase 3: semantic cache on top of exact; labeled hard-negative evaluation and threshold gate.
5. Phase 4: explicit routing, second provider, failure taxonomy/retries, circuit breaker and failover tests.
6. Phase 5: durable usage records, observability, security and operational hardening.
7. Phase 6: benchmark and failure experiments, design docs, README, demo and resume proof.
8. Phase 7 (optional): streaming, third provider and justified optimizations.

Prefer a polished, measurable end-to-end vertical slice over adding ten incomplete features. Tests and observability are incremental, not deferred entirely to Phase 5.

## 8. Resume evidence and demo

Show no-cache vs exact-only vs exact+semantic vs coalescing-enabled runs under identical request traces. Include cold/warm, paraphrase-heavy and unique-heavy traffic; p50/p95/p99, throughput, errors, provider calls, costs/assumptions, false hits and resource usage. Demonstrate 100 simultaneous identical requests across two replicas leading to one upstream generation in healthy exact-cache conditions; test lost lease, cancellation and provider/Redis failure. Show isolated tenants and no false hits on mandatory safety fixtures. Document real-model cost separately from simulated load tests.

See [measured resume suggestions](RESUME.md). Always qualify synthetic
workloads and local tests. No production deployment or vendor savings claim.

## 9. Market validation and reading

- Debby Mckinney, “Best AI Gateways for Semantic Caching to Cut LLM Costs” (7 April 2026): https://medium.com/@hi.debmckinney/best-ai-gateways-for-semantic-caching-to-cut-llm-costs-7d31c880bef6 — motivates layered cache and control over caching policy, not a performance benchmark for this project.
- Bifrost semantic caching: https://docs.getbifrost.ai/features/semantic-caching — design reference for opt-in and model-aware caching, not code to copy.
- LiteLLM caching: https://docs.litellm.ai/docs/proxy/caching — exact/semantic support; do not understate competitors.
- Kong AI Semantic Cache: https://developer.konghq.com/plugins/ai-semantic-cache/ — enterprise semantic response caching exists, contrary to the article's mostly exact-only characterization.
- GPTCache configuration/evaluation: https://github.com/zilliztech/GPTCache/blob/main/docs/usage.md
- Redis vector search: https://redis.io/docs/latest/develop/ai/search-and-query/vectors/
- Redis locks and lease caveats: https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/

Use these for architectural reference only. Do not inherit vendor performance or cost claims. Semantic reuse carries quality risk and embedding/infra cost; exact hits avoid generation, not all system cost.
