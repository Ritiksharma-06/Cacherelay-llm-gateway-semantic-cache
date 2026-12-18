# Development Status

Updated: 18 December 2026 | Design revision 2

## Current phase

Phase 2 — Exact Cache & Distributed Coordination completed locally on
18 December 2026. Exact caching requires both tenant approval and request
opt-in. Phase 3 has not started.

Starting point on `feat/project-foundation` at `9a786f8` was a tracked README and .gitignore, with AGENTS.md and docs untracked. The Python 3.12.10 environment contained only pip 26.3.1. Both app/ and tests/ were empty. No manifest, routes, migrations, container configuration or workflows existed.

## Completed

- [x] Project goal, positioning and initial requirements defined.
- [x] Initial architecture defined; revised based on gateway industry references.
- [x] Design choices, functional requirements, evaluation targets, phase gates and benchmark protocol documented.

- [x] Verify repository, environment, Git status and missing implementation against Master Context.

## Milestone checklist and exit gates

### Phase 0 — Foundation
- [x] Inspect repo and preserve working structure; initialize only if missing.
- [x] Target Python 3.12 and lock runtime and development dependencies.
- [x] Add typed configuration, environment example and application development commands.
- [x] Compose with gateway, Search-capable Redis and PostgreSQL; health/readiness, migrations skeleton, startup/shutdown.
- [x] CI lint/type/unit/integration scaffold; run startup smoke tests.
Exit: documented clean startup and health, green tests, no credentials required.

### Phase 1 — Baseline & admission
- [x] Typed OpenAI-style API, generated request IDs, stable errors, deadlines and bounds.
- [x] PostgreSQL tenants, revocable keys, versioned policies and scoped authorization.
- [x] Atomic Redis tenant and key buckets, cross-process limits and dependency failures.
- [x] Async provider contract, deterministic configurable fake and OpenAI adapter tested with mock HTTP.
- [x] Baseline request counts, latency histograms, provider calls, rate rejections and inflight metrics.
- [x] SDK, integration, end-to-end and Compose HTTP validation with caching off.

The local exit gate passed. See the verification record below for limits of the tests.

### Phase 2 — Exact cache & distributed coordination
- [x] Versioned canonical key from full request and trusted scope/policy/route.
- [x] Exact hit/miss, TTL, scoped generation invalidation, eligibility controls.
- [x] Redis lease single-flight with owner token, double-check, conditional write/release and bounded follower polling.
- [x] Test 100-request cold burst with two replicas; lost lease/canceled owner/race, Redis timeout, invalidation and cross-tenant isolation.
- [x] Harden acquisition recovery, concurrent Redis failures, disconnects, owner checks and response validation. Repeat cold bursts with the default 100 ms command timeout.
Exit: one healthy burst generation and verified correctness; record actual measurements and failures.

### Phase 3 — Semantic cache & quality gate
- [ ] Embedding adapter, fixed model/version/dimension and bounded inference; choose Redis FLAT vectors.
- [ ] Filtered metadata search, fresh record validation, conservative guards and skip policy.
- [ ] Build versioned labeled paraphrase + hard-negative dataset, split by intent/template to avoid leakage.
- [ ] Sweep thresholds on tuning set; held-out precision, recall, hard-negative false acceptance, cost/latency.
- [ ] Enable only if Requirements.md quality criteria pass; otherwise narrow scope or disable.
Exit: reproducible eval and exact-first semantic pipeline with measured quality.

### Phase 4 — Routing & reliability
- [ ] Add second real provider adapter, aliases, explicit capability-approved fallback.
- [ ] Classify errors, bound retry/deadline, per-route circuit breaker.
- [ ] Simulate 429, 5xx, timeout, invalid auth/request, provider outage; verify no fallback cache pollution and safe ambiguous-delivery behavior.
Exit: failure test matrix and actual provider metadata verified.

### Phase 5 — Accounting & ops hardening
- [ ] Durable PostgreSQL request/attempt events, pricing snapshots, usage query, idempotent event recording.
- [ ] Usage outage/drop handling and tests; separate actual/estimated and unknown costs.
- [ ] Prometheus metrics, Grafana dashboard, OTel spans; logs sanitized.
- [ ] Bound resource usage, rate limits/auth controls, admin endpoints, retention/secrets review.
Exit: operational demo incl. failures, metrics, tenant isolation and redaction tests.

### Phase 6 — Portfolio benchmark & release
- [ ] Run fixed trace no-cache / exact-only / exact+single-flight / exact+semantic+single-flight (cold/warm, unique-heavy/duplicate-heavy; 1 vs 2 replicas).
- [ ] Record p50/p95/p99, throughput, errors, provider invocations/cost, embeddings, precision/recall, resources; repeat runs and publish reproducible scripts/results.
- [ ] Fault-injection demo: primary outage, Redis failure, stale generation, leader crash.
- [ ] Finish README, architecture diagram, ADRs, setup guide, demo and limitations; fill resume bullets only using measured results.
Exit: another developer can clone, run, reproduce and discuss the trade-offs.

### Phase 7 — Optional enhancements (after core)
- [ ] Third provider, SSE streaming handling and independently tested completed exact replay.
- [ ] HNSW comparison if FLAT is measured bottleneck; optional token/budget quota only if justified by accounting guarantees.

## Current blockers / bugs

No known local Phase 2 blockers. The OpenAI adapter has no live vendor verification.
Hosted GitHub Actions has not run. Compose uses loopback ports and local-only
database credentials. Redis state loss resets request quotas. Provider concurrency
is bounded independently per process.

## Phase 2 correctness review and hardening — 18 December 2026

The hardening pass kept the v1 fingerprint, generation key layout, Redis
publication and release scripts, wire format, policy and timeouts. The
original verification record below predates these fixes.

| Review finding | Root cause and verified change |
| --- | --- |
| H1 · Ambiguous acquisition | Cleanup previously started only after Redis acknowledged SET NX. Cleanup now covers an unknown outcome and uses the original owner token. Up to 100 ms of the original deadline is reserved for release. Tests drop replies after success and rejection, cancel the caller, replace its token and exhaust the leader budget. |
| H2 · Concurrent Redis failure | Simultaneous polls and rechecks contended for connections. Immediate fallback multiplied upstream work. Limit concurrent cache reads, elect one local poller per fingerprint and wake waiters to validate in Redis. One bounded restart covers a read or acquisition timeout or changed generation. Persistent cache faults permit one concurrent bypass per scope per replica. Other overlapping bypass attempts return 503. Admission still fails closed. |
| M1 · HTTP disconnect | Uvicorn signaled a disconnect without cancelling the handler. Exact requests at temperature zero monitor the ASGI receive channel after body validation. Tests check real socket closure, external cancellation, watcher completion, release and recovery. |
| M2 · Ownership before generation | Lease TTL could belong to a successor. The double-check now compares the live token and positive TTL alongside the generations and entry. A displaced leader resumes bounded waiting without calling the provider. |
| M3 · Ambiguous responses | A JSON decoder could discard an earlier duplicate field and literal equality admitted false or 0.0 as index zero. Request, cache and upstream decoders now reject duplicate fields. Choice validation requires integer zero. Corrupt records miss and malformed upstream JSON returns 503. |
| L1 · Failure metrics | Errors discarded the lookup decision. Request-local state preserves MISS for failed generation and disconnect metrics. A follower that finds the winner after a retry is COALESCED. First valid lookup counters are separate from final request outcomes. |
| L2 · Default settings | A 1 s test override hid contention. Each suite run now exercises three 100-request bursts at 100 ms. The two-process smoke checks provider counter deltas and distinct completion IDs. |

The gateway tests also verify model-only invalidation across two authorized
aliases and tenant-wide invalidation of both. Upstream tests use a mock HTTP
transport. No dependencies, provider credentials or schema changes were
needed for hardening.

### Local checks after hardening

Windows Python 3.12.10 passed `pip check`, `ruff check .`, `ruff format --check .`
(52 files) and strict `mypy` (47 files). Separate pytest runs passed 111 unit,
67 integration and 20 end-to-end tests. All three 800 ms fake provider bursts
in that end-to-end run produced 1 MISS and 99 COALESCED responses each.
The combined rerun with
`python -m pytest -q -m "integration or not integration" --cov=app --cov-report=term-missing --tb=short`
passed all 198 tests in 53.70 s with 96% combined statement and branch
coverage. Both runs included the three cold bursts at the default
100 ms cache command timeout.

Four final runs of `tests/e2e/compose_smoke.py` used Linux Python 3.12.16,
the current code mounted read-only, the dedicated test database and one
Uvicorn process plus a separate ASGI process. Compose config passed.
Alembic reported revision `0003` at head with no schema drift. Every burst
had one provider counter increment and one MISS at the default cache timeout.

| Fake latency | Run 1 | Run 2 |
| --- | --- | --- |
| 0 ms | 99 EXACT_HIT | 99 EXACT_HIT |
| 500 ms | 99 COALESCED | 30 COALESCED and 69 EXACT_HIT |

An additional HTTP probe used three fresh pairs of Linux Uvicorn processes.
Each pair ran three cold bursts of 100 requests with 50 per replica, the
500 ms fake, a 100 ms Redis command timeout, a 30 s request deadline and
16 Redis connections per process. All nine bursts returned 100 HTTP 200s,
one provider counter increment, one MISS, 99 hits or coalesced responses,
100 distinct request IDs, 100 distinct completion IDs and one answer.
Two bursts each recorded a recovered Redis lookup error. All three pairs
cleared the lease without publishing after a client disconnect during
generation. The next call on the other process was a MISS.

An earlier HTTP probe observed one BYPASS alongside a MISS before
acquisition-timeout recovery was added. That run stopped before recording
the failing operation. The lost NX rejection test independently reproduced
duplicate generation when the competing owner had already published.
It now passes. Repeated functional runs cannot exclude all future bypasses
or establish exactly-once execution. Cleanup is best effort if Redis is
unreachable or the deadline expires. Lease TTL is the last recovery path.
An already dispatched publish or provider call cannot be recalled.

The local Phase 2 gate passed. The next step is review of the uncommitted
changes and hosted CI before merge. No Phase 3 work has started.

## Initial Phase 2 verification — 18 December 2026

The clean `feat/exact-cache-singleflight` branch started at Phase 0
(`e6aa3a9`). Verified local `main` and fast-forwarded to `2f8bdff` with
approval. All 102 Phase 1 tests passed before implementation. No dependency
changes were needed.

- `app/db`, `app/core`, Compose and Alembic `0003` add a zero-default tenant
  TTL ceiling, admin provisioning, bounded Redis pool waiting, cache settings
  and shared deadline checks. `app/providers` exposes the configured model.
- `app/cache` builds versioned identities and validates stored generations,
  route and response metadata, bytes and freshness. Redis scripts guard
  reads and publication against concurrent invalidation. `app/coordination`
  adds token leases, double-check, jitter, bounded retries and owner cleanup.
- `app/gateway`, `app/api` and `app/telemetry.py` apply policy and admission
  before reuse, return fresh completion envelopes, enforce tenant-admin
  invalidation and record outcomes, latency and coordination events.
- Tests cover unauthorized opt-in, rate rejection before lookup,
  admitted hits, key and tenant boundaries, TTL, corrupt entries, incomplete
  results, invalidation races, expired or replaced leases, cancellation,
  takeover, timeout, Redis command faults, outages and recovery. The smoke
  test runs through the existing CI step. README and design docs describe
  the API, controls and consistency limits.

| Local validation on Windows Python 3.12.10 | Result |
| --- | --- |
| `python -m pip check`, `python -m ruff check .`, `python -m ruff format --check .`, `python -m mypy` | Passed, 51 files formatted and 46 type-checked |
| `python -m pytest -q` | 106 passed |
| `python -m pytest -q tests/integration -m integration` | 50 passed |
| `python -m pytest -s -q tests/e2e -m integration` | 12 passed |
| `python -m pytest -q -m "integration or not integration" --cov=app --cov-report=term-missing` | 168 passed, 96% combined statement and branch coverage |
| Compose config, gateway build, Alembic current and check | Passed in temporary Linux Python 3.12.16 container against `cacherelay_test`, head `0003`, no schema drift |

### Controlled cold bursts

All runs used 100 synchronized, identical, eligible requests from one key,
50 per replica, with burst capacity 150 per tenant and key. The two gateways
shared local PostgreSQL and Redis 8.12.2. All returned HTTP 200 with identical
answers and distinct request IDs.

| Fixture | Fake latency | Observations |
| --- | --- | --- |
| `tests/e2e/test_gateway_e2e.py::test_burst_100`, independent ASGI apps and pools, 1 s cache command timeout | 800 ms | 1 fake call, 1 MISS, 99 COALESCED, 100 distinct completion IDs |
| `tests/e2e/compose_smoke.py`, Uvicorn HTTP and a separate Python process, default 100 ms cache timeout | 500 ms | Provider counters increased by 1, 1 MISS, 99 COALESCED |
| Same two-process smoke with the default fake | 0 ms | Provider counters increased by 1, 1 MISS, 99 EXACT_HIT |

These are functional results. They establish no throughput, latency percentile
or exactly-once guarantee. A partition, an expired lease or a failed write
can cause duplicate calls. Redis rollback can undo an invalidation. Old
records expire by TTL and generations persist. Cancellation cannot undo a
Redis write already dispatched for a completed result. The temporary smoke
stack used the test database. The existing development gateway and its
application database were left on Phase 1.

Next recommended task after a separate assignment is the Phase 3 labeled
FAQ evaluation set and hard-negative fixtures.

## Phase 1 final review — 18 December 2026

Reviewed the implementation on `feat/baseline-gateway` against AGENTS.md,
the master context, architecture, requirements and this milestone checklist.
The local Phase 1 exit gate passed with caching disabled. The earlier
verification record below describes the initial implementation.

### Findings and fixes

- **Tenant isolation and provider integration (FR-02, FR-09).** A mock upstream
  set a cookie on the first tenant's response. The shared HTTP client sent it
  on a second authorized tenant's request. `app/providers/openai.py` now
  disables cookie storage while retaining connection pooling. The two-tenant
  test verifies that both upstream requests omit cookies.
- **Redis admission (FR-03).** A malformed timestamp could make expiry fail
  after a debit. Redis Lua prevents interleaving but does not roll back
  earlier writes on script errors. `app/coordination/limiter.py` now validates
  integer format, size and capacity before either write. Bad timestamps,
  fractional credits, missing fields and wrong types returned 503 with the
  original keys unchanged.
- **API contract (FR-01).** The JSON decoder previously accepted the last
  of two conflicting fields. `app/api/gateway.py` rejects duplicates at every
  level with a sanitized 400. Tests include conflicting stream flags and roles.
- **Deadline and concurrency (NFR-02, NFR-05).** Awaiting ready results could
  bypass an asyncio timeout callback. The API and `app/gateway/service.py`
  now check the remaining request and provider budgets explicitly.
  `app/telemetry.py` and the deadline checks use the high-resolution
  monotonic performance counter. A Windows probe with a one-microsecond
  budget returned 504 before generation. A test holding the only database
  connection timed out without touching Redis or the provider. The next
  request succeeded after release.

### Final validation

| Local check on Python 3.12.10 | Result |
| --- | --- |
| `python -m pip check`, Ruff lint and formatting, strict mypy | Passed, 38 files type-checked |
| `python -m pytest tests/unit -q` | 86 passed |
| `python -m pytest tests/integration -q -m integration` | 9 passed with Redis and PostgreSQL |
| `python -m pytest tests/e2e -q -m integration` | 7 passed including OpenAI SDK compatibility |
| `python -m pytest -q -m 'integration or not integration' --cov=app --cov-report=term-missing` | 102 passed, 97% combined statement and branch coverage |
| Compose rebuild, health probes, Alembic current and check | Healthy, revision `0002` at head, no schema drift |
| Compose HTTP smoke, two processes and log checks | 2 admitted and 10 rate-limited under a burst of 2. No prompt marker or gateway key in logs |

The suite also verified revocation, disabled tenants, missing policy,
credential and alias rejection, shared quotas across keys, token refill,
Retry-After, overload, cancellation, dependency failures and recovery.
These are functional checks. A live paid provider call, hosted CI and
performance benchmarking remain unverified. No local Phase 1 blocker
remains. Phase 2 requires a separate assignment.

## Initial Phase 1 verification — 18 December 2026

- Rechecked Phase 0 before editing on `feat/baseline-gateway`. The tree was
  clean. Python 3.12.10 passed dependency checks, Ruff lint and formatting,
  strict mypy, 27 unit and 4 integration tests. Compose showed three healthy
  services and a successful migration. Liveness and readiness both returned 200.
- Added the API contract and error mapping in `app/api`, settings, lifespan
  and error types in `app/core`, and wired them in `app/main.py`. PostgreSQL
  models, one-time key provisioning and authentication live in `app/db`.
  Alembic revision `0002` creates the three tables. Readiness exercises the
  identity query with a zero-row limit.
- Added two-bucket admission in `app/coordination`, orchestration and
  concurrency limits in `app/gateway`, fake and OpenAI adapters in
  `app/providers` and sanitized metrics and logs in `app/telemetry.py`.
  Updated Compose settings, example environment, dependency locks, CI,
  the runbook and architecture notes. Existing dependency pins were preserved.
- Windows Python 3.12.10 passed `python -m pip check`, `python -m ruff check .`,
  `python -m ruff format --check .` and strict `python -m mypy` on 38 files.
  `python -m pytest -q` passed 81 tests. `python -m pytest -q -m integration`
  passed 13 more, including the official OpenAI Python SDK 2.54.0 client.
  The combined run with `-m 'integration or not integration' --cov=app --cov-report=term-missing`
  passed 94 tests and reported 97% statement and branch coverage combined.
- With real PostgreSQL and Redis, two independent ASGI instances admitted
  five of 32 concurrent requests under a tenant burst of five and per-key
  burst of three. The split was three and two. Verified refill, clock
  rollback, expiry horizons, policy version changes and denial without partial
  debit. Closed loopback ports simulated unavailable Redis and PostgreSQL.
  Both returned 503 with no provider call and recovered when clients were restored.
- Verified rejection of revoked keys, disabled tenants, missing policy,
  spoofed scope, unsupported settings, oversized bodies and streaming.
  Exercised stalled uploads, both deadline limits, capacity exhaustion,
  cancellation and permit recovery. The OpenAI transport tests covered
  authorization, request translation, actual model, unknown usage, invalid
  responses, redaction, timeouts, upstream 429 and server failures. No paid
  requests were made.
- Ran `docker compose config --quiet`, rebuilt with
  `docker compose up --build -d --wait --wait-timeout 120` and passed
  `docker compose exec -T gateway python -m alembic check`. The HTTP smoke
  in `tests/e2e/compose_smoke.py` provisioned and removed a temporary tenant,
  verified two fresh completions with identical content and distinct IDs,
  scraped metrics and checked error responses. The running Uvicorn process
  and a second Python process shared a burst of two across 12 concurrent
  requests, yielding two 200s and ten 429s. Gateway logs contained neither
  the test prompt marker nor a gateway credential.
- These are functional tests. No throughput or latency benchmark was run.
  Next recommended task after approval is the Phase 2 exact-key contract and
  isolation tests.

## Final Phase 0 review — 18 December 2026

- Reproduced query string exposure in Uvicorn access logs with a harmless marker. Disabled access logs in the image and documented host command. Confirmed the marker was absent after rebuild and added a CI check. Compose now forwards only declared pool and timeout settings alongside internal URLs.
- Rejected malformed connection URLs that could reach the driver with an ambiguous host or port. Added validation cases and a real PostgreSQL pool exhaustion test. A timed-out readiness probe recovered after the sole connection was returned.
- Windows Python 3.12.10 passed `pip check`, Ruff lint and format checks, strict mypy, 27 unit tests and 4 integration tests. The combined pytest-cov run measured 100% of 121 statements and 8 branches under app/.
- Rebuilt with Compose and verified non-root gateway execution, migration exit 0, Alembic head 0001, PostgreSQL access, Redis Search and the 128 MiB noeviction policy. Repeated the two independent dependency outages. Liveness stayed at 200, readiness returned 503 for the affected service and recovered to 200 without a gateway restart.

## Milestones 0.2–0.7 — 18 December 2026

- Preserved the 0.1 locks. Added settings, FastAPI, health routes and per-process resources in app/. Startup checks both services. Concurrent readiness probes share a deadline. Cleanup runs on failure, cancellation and shutdown.
- Added digest-pinned Dockerfile and Compose services, a separate migration job, local database initialization and Alembic revision 0001 with no application tables. README.MD documents startup and host development.
- Added unit and integration tests, pytest selection, Pydantic type checking and GitHub Actions jobs for quality, integration and outage checks.
- Windows Python 3.12.10 passed pip check, Ruff lint and format checks, strict mypy and 25 tests (22 unit, 3 integration). The combined pytest-cov run measured 100% of the current app package including branches. Linux Python 3.12.16 passed development lock installation, pip check, 22 unit tests and strict mypy.
- Docker Engine 29.4.3 and Compose 5.1.3 passed clean and repeat startup using `docker compose up --build -d --wait --wait-timeout 120`. PostgreSQL 17.12 persisted revision 0001 and the separate test database accepted two upgrades. Redis 8.12.2 passed a temporary FLAT cosine nearest-neighbor query and cleanup. Gateway shutdown completed cleanly.
- Stopped Redis and PostgreSQL separately. Each outage kept /health/live at 200 and returned 503 from /health/ready with the correct failed dependency. Both recovered to 200 after restart without restarting the gateway.
- Next recommended task is the Phase 1 typed request and response contract after approval.

## Milestone 0.1 — 18 December 2026

Added pyproject.toml, requirements.lock and requirements-dev.lock. The development lock includes the runtime pins. Base Uvicorn avoids platform-specific optional dependencies. Tests in tests/unit/test_dependencies.py check direct dependency ranges, matching runtime versions and development tool separation.

On Windows with Python 3.12.10, a fresh virtual environment installed the runtime lock and then the development lock. Both stages passed pip check and runtime imports. Ruff lint and format checks passed, strict mypy passed on the one Python source file, and pytest passed both tests. No application, container or CI checks were run.

With a Python 3.12 virtual environment activated, run:

```sh
python -m pip install -r requirements-dev.lock
python -m pip check
python -m ruff check .
python -m ruff format --check .
python -m mypy
python -m pytest -q
```

After dependency changes, regenerate the runtime lock first, then the development lock using the pip-compile commands in their headers. With Compose healthy, run `python -m pytest -m integration -q`.

## Benchmark status

No runs performed; all targets in Requirements.md are initial goals. Never report them as achievements.

## Working log template (append after each milestone)

- Date / phase / commit:
- Files changed and rationale:
- Verified implementation and test commands/results:
- Measurements (environment, workload and artifact path):
- Risks / limitations / regressions:
- Next smallest task:
