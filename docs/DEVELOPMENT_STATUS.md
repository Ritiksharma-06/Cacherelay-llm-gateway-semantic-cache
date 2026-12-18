# Development Status

Updated: 18 December 2026 | Design revision 2

## Current phase

Phase 0 — Foundation completed locally on 18 December 2026. Phase 1 is pending.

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
- [ ] Typed OpenAI-style subset API, request ID/error mapping, deadline and bounds.
- [ ] PostgreSQL tenant/API-key/policy model and scoped authentication.
- [ ] Atomic Redis token bucket tenant + key; test cross-replica limits and dependency outage.
- [ ] Async provider contract, configurable fake and one working real provider (local Ollama or OpenAI).
- [ ] Baseline latency/throughput and provider-call metrics.
Exit: passing end-to-end request, rejection, timeout and fake-provider tests; runnable baseline with cache off.

### Phase 2 — Exact cache & distributed coordination
- [ ] Versioned canonical key from full request and trusted scope/policy/route.
- [ ] Exact hit/miss, TTL, scoped generation invalidation, eligibility controls.
- [ ] Redis lease single-flight with owner token, double-check, conditional write/release and bounded follower polling.
- [ ] Test 100-request cold burst with two replicas; lost lease/canceled owner/race, Redis timeout, invalidation and cross-tenant isolation.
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

No local Phase 0 blockers remain. Docker Desktop was started for verification. Hosted GitHub Actions has not run. Compose uses loopback ports and local-only credentials. No provider, admission or cache behavior has been implemented.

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
