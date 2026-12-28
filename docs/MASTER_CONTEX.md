# CacheRelay master context

Documentation audit · 28 December 2026

## Purpose and current phase

CacheRelay is a production-oriented LLM gateway and semantic response caching
platform, built as a backend engineering and system design portfolio project.
LLMs provide the workload for studying distributed admission, cache
correctness, concurrency, failure isolation, accounting and measurable
performance. The V1 API is an OpenAI-style subset for non-streaming text.

Phase 7A.6.3 local functional hardening is verified. Its sustained capacity
and optional encoder distribution gates are open. Phase 8.1 CI/CD and release
engineering is on hold under the existing checkpoint. The loopback fake-provider
demo is ready. Public educational publishing is a separate static release with
local evidence and hosting checks still due. Hosted live backend deployment
remains blocked. The audited checkout was clean at
`feat/deplloyment-release`, `264e5c4104403577f1ef52c88f35d4f38a21977b`,
with the same tracked tree as hardening commit `6736981`. The hardening
reports describe the earlier working candidate and its disposable environment.

Use this file for project scope and decisions, [Requirements.md](Requirements.md)
for acceptance criteria, [Architecture.md](Architecture.md) for the running
design and [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) for verification and
release gates. Resolve factual conflicts against the implementation and
applicable evidence. Separate historical measurements, current verification
and proposed work.

## Stack and topology

- Python 3.12, FastAPI, Pydantic, asyncio, HTTPX, async redis-py and SQLAlchemy
  with Alembic. PostgreSQL 17 holds identities, policies, requests and attempts.
  Redis 8 Search provides transient quotas, generations, leases, exact
  responses and optional FLAT cosine search.
- Docker Compose starts migrations, one gateway and the stores on loopback.
  Prometheus and Grafana run in an optional profile. OpenTelemetry exports
  sampled spans to an optional private OTLP endpoint. A separate disposable
  overlay has two gateways, Nginx TLS, production frontend assets and a
  private collector. Its results establish local hosted-style functionality.
- The React 19 SPA uses strict TypeScript, Vite, Tailwind, React Router,
  TanStack Query and Lucide. Vitest, Testing Library and Playwright cover
  the browser. Backend validation uses pytest, Ruff, mypy, GitHub Actions
  workflow definitions, Docker smokes and k6. Hosted checks for the exact
  release revision are unverified.

## Running behavior and trust boundaries

Each protected call resolves a generated, hashed bearer key, active tenant,
policy, model grants and role from PostgreSQL. Chat resolves an approved route
then passes one atomic Redis tenant/key admission decision before cache access.
Identity and quota outages fail closed. Public liveness is process-only.
Readiness checks Redis and PostgreSQL independently of provider and writer
health. Requests, upstream reads, pools, inference, retries and shutdown
have bounded budgets.

Cache mode defaults off. Exact reuse requires explicit opt-in, an enabled
policy and deterministic settings. The canonical digest includes validated
messages and settings, tenant, key, role, policy, provider/model, route
version and effective generations. Valid exact hits skip embedding and
generation. Tenant/model epoch rotation and a Redis process fence prevent
stale writes from entering the active namespace. In-flight validated
responses can finish across invalidation.

Semantic reuse is disabled by default and limited to the approved static
FAQ catalog. Pinned local MiniLM generates normalized 384-dimensional vectors.
A filtered FLAT lookup requires score and guard checks, current epochs,
matching evidence and an intact unexpired exact response. An encoder failure
falls back to exact behavior. General chat similarity reuse is outside the
approved scope.

A fenced Redis lease reduces duplicate exact-miss generation across workers.
The leader rechecks before sending and followers wait within their budgets.
Ownership and current generations govern publication and compare-delete
protects release. Expiry, process death or uncertain Redis writes can still
produce duplicate work or bounded failures. Redis restart can reset quota.
Use cold replacement with a single trusted Redis and transient storage.

Fake, OpenAI and Ollama adapters implement a typed async generation interface.
Routes and alternatives are operator-configured, with per-worker breakers,
permits and a shared attempt budget. Ambiguous delivery stops retry and
failover. Fallback output cannot fill a primary cache identity. Live vendor
qualification remains open. PostgreSQL stores versioned estimates per attempt
and tenant-admin paginated history. Best-effort asynchronous writes protect
completion latency and can lose queued work on overflow or crash.

Public Overview, Architecture Explorer, Engineering Deep Dive, conceptual
timelines, benchmarks, API examples and Demo Lab education work offline.
Visitors explicitly connect for live health and provide a gateway key for
authorized operations. Playground, Request Inspector, Cache Analytics,
Provider Health and Usage & Cost show observed responses or scoped records.
The latest usage page is a bounded sample. Live breaker telemetry and server
trace lookup are unavailable. Keys stay in memory and disconnect or 401 clears
private session data. Keep operator routes, metrics, stores and collectors
private. Keep prompts, secrets and raw upstream errors out of telemetry.

## Decisions

| Record | Adopted decision |
| --- | --- |
| ADR-01 | Modular monolith with replaceable gateway replicas and shared stores. Pools, queues and breaker state are worker-local. |
| ADR-02–05 | Exact-first cache-aside, Redis FLAT, explicit scope and opt-in, label-gated conservative FAQ similarity. HNSW remains deferred. |
| ADR-06–08 | Redis token-owned single-flight, atomic dual-bucket admission and explicit capability-approved routes with bounded delivery attempts. |
| ADR-09–12 | Durable identities and committed usage in PostgreSQL, transient Redis, complete non-streaming responses, generation-based invalidation and bounded sanitized telemetry. |
| ADR-13–14 | Keep the exact-only benchmark control inside the harness. Compare matched offered traces and reconcile committed accounting independently. |

These embedded records preserve the original decision IDs. The current
[architecture](Architecture.md) gives the implementation and trade-offs.

## Verified performance and limits

The warm exact objective remains p95 ≤30 ms at 100 RPS across two replicas
for five minutes with full scheduled delivery and <1% unexpected errors.
In the latest local direct two-worker trials, exact-hit p95/p99 were
68/296.49, 27/34 and 28/36 ms. Two runs delivered all 30,000 requests.
The remaining run delivered 99.208 RPS with 237 drops and 11 HTTP 503s.
Through local TLS, final p95/p99 were 61/145, 299/817.23 and 191/530 ms at
99.534, 96.252 and 98.259 RPS. The TLS campaign dropped 1,788 scheduled
iterations, returned one coordination 503 and reconciled all 88,213 issued
requests with PostgreSQL. Each protocol used 32 VUs, a prewarmed trace
and a 50 ms fake configuration. Neither proves repeatable capacity.

Healthy two-worker 100-client tests returned one fake generation per burst,
including three HTTPS bursts. The original 7A.5 burst trigger did not recur
unforced in 7A.6.3 and remains unknown. In the historical warm mixed workload,
semantic reuse saved 38–39% of generations against no cache and raised median
run p95 from 68.05 ms for exact plus coalescing to 131.1 ms. At threshold
0.94 the FAQ replay measured 43/43 precision, 43/192 recall (22.40%) and
zero accepts among 368 negatives. The optional pinned encoder has recorded
advisories. Default gateway images exclude it. Review patched pins and requalify
quality before distribution. See [latest verification](PHASE7A6_3_VERIFICATION.md)
and [historical measurements](BENCHMARKS.md).

## Roadmap and development rules

1. Complete the current performance gate. On reserved resources, capture
   aligned scheduler, pool, Redis and TCP timing during the existing direct
   two-worker 100/s, 300 s warm exact trace. Keep unsuccessful trials. Apply
   the existing thresholds, then qualify ingress independently.
2. Reassess the hardening exit before Phase 8.1. The later release work needs
   hosted CI on the exact candidate and a separately authorized staging plan.
   Approve public educational hosting and optional encoder distribution
   separately from a live gateway release.
3. Defer streaming, a third provider, HNSW, token budgets and HA until
   justified. Live providers need separate authorized endpoint validation.

Start with `AGENTS.md` and `frontend/AGENTS.md` as applicable.
`app/api/`, `app/gateway/`, `app/cache/`, `app/coordination/`,
`app/routing/`, `app/providers/`, `app/usage/` and `migrations/`
own backend contracts. `frontend/src/` owns the console,
`benchmarks/` owns repeatable workload evidence and `docker/verification/`
owns the disposable ingress fixture. Follow [Operations.md](Operations.md)
for runbooks. Preserve pinned dependencies and user changes, reuse existing
patterns, test failure cases with disposable stores and deterministic providers,
record executed checks in development status, and obtain authorization before
committing, pushing, merging, deploying or changing architecture.
