# Development Status

Reconciled 28 December 2026 · Phase 7A.6.3 evidence

## Current phase

Phase 8.1 adds release engineering for the public educational frontend and
the fake-provider reference stack. See [deployment status](DEPLOYMENT_STATUS.md)
for verified results, [deployment](DEPLOYMENT.md) for operator commands and
the [release checklist](RELEASE_CHECKLIST.md) for approval gates. Phase 7A.6.3
capacity and optional encoder distribution findings remain open. Both full
local integration runs had intermittent coordination failures. The targeted
reruns passed. Phase 8.2 prepared the public showcase for Cloudflare Pages
and passed local static build and browser verification. The public deployment
and edge verification are pending. See the
[Phase 8.2 checkpoint](DEPLOYMENT_STATUS.md#phase-82-public-frontend-deployment-readiness).

## Portfolio documentation checkpoint

The [README](../README.MD), [documentation index](INDEX.md),
[architecture guide](ARCHITECTURE_GUIDE.md), [case study](ENGINEERING_CASE_STUDY.md)
and [local guide](LOCAL_DEVELOPMENT.md) cover the current implementation and
release gates. The [presentation handoff](GITHUB_PRESENTATION.md) includes
the metadata, visual assets and draft release notes.

- Verified isolated Docker startup, readiness, Alembic schema, model discovery,
  exact miss and hit, and a new miss after model invalidation. Chrome recorded
  the connected replay with one and zero committed generation attempts.
- The public build passed. The public Chrome suite recorded four passes and
  one connected-only skip. Backend unit tests recorded 261 passes and 173
  integration deselections. Six benchmark exporter tests passed. The exporter
  reproduced all 96 historical checkpoints.
- Cross-checked all 12 sustained trial rows and three healthy TLS bursts.
  Scanned 911 benchmark files for credential and private-path patterns with
  zero matches. No benchmark runs were repeated.
- Verified local Markdown links and rendered six Mermaid diagrams in Chrome.
  The README preview used GitHub-flavored Markdown locally. Hosted GitHub
  rendering, the live CI badge, public Pages deployment and hosted capacity
  remain unverified.

## Historical Phase 7A.6.3 exit assessment

**Phase 7A.6.3 functional hardening verified locally. Phase 8.1 remains on
hold.** The loopback fake-provider demo is ready. The audit began with a
clean checkout on `feat/deplloyment-release` at `264e5c4` (merge PR #8).
Its tracked tree matches hardening commit `6736981`. The reports describe
a disposable verification candidate over `93c1161`. Hosted CI and staging
for the exact release remain unverified.
[Verification report](PHASE7A6_3_VERIFICATION.md) · [Historical checkpoint](HARDENING_CHECKPOINT.md)

| Readiness area | Classification | Evidence and limit |
| --- | --- | --- |
| Backend correctness | PASS | Local SDK, auth, tenant/key scoping, admission, cache and routing regressions passed. Live provider endpoints remain unverified. |
| Distributed coordination reliability | PASS WITH LIMITATIONS | 42 direct assertions, 24 recovery pairs and three HTTPS bursts passed their expected outcomes. The original unforced 7A.5 incident remains unexplained. Injected paired faults and owner exit demonstrate timeouts, disconnects and possible duplicated work. |
| Performance targets | FAIL | Warm hit p95 ≤30 ms and complete five-minute delivery at 100/s remain nonrepeatable. The issued-request error target of <1% passed in the latest direct and TLS trials. |
| Semantic cache correctness | PASS WITH LIMITATIONS | MiniLM/Redis agreed on 560 held-out decisions, 43/43 precision, 43/192 recall (22.40%), 0/368 hard-negative accepts including 0/112 mandatory. Scope is the approved FAQ catalog. Sustained semantic capacity and broader correctness are unverified. |
| Dependency security | FAIL | Recorded Torch 2.10.0 and Transformers 4.57.6 advisories block optional encoder distribution. The stock image excludes both. The historical advisory snapshot and npm audit apply to their tested pins and date. |
| Accounting limitations | PASS WITH LIMITATIONS | Nominal reconciliation and recovery passed. The deliberate four-slot overflow dropped 12 events. Abrupt worker loss can lose events before persistence. Usage remains best effort. |
| Frontend completeness | PASS WITH LIMITATIONS | All shipped pages passed local verification for their contracts. Metrics derive from recent tenant records, provider observations and historical evidence. No live breaker feed, trace lookup or enabled production Demo Lab runner. |
| Public access security | PASS WITH LIMITATIONS | Offline public routes and production-loopback auth, member denial, tenant isolation, approved proxy routes and operator denials passed. Public hosting configuration and hosted access controls remain unverified. |
| Docker verification | PASS | Local images, migrations, dependency drills, two-worker smoke and disposable TLS with private OTLP passed functional checks. |
| Deployment readiness | NOT VERIFIED | Actual staging, trusted hosted TLS, release-revision hosted CI and rollout/rollback are unverified. Local sustained-load failure blocks live release. |
| Documentation consistency | PASS | Current context, requirements, architecture, status and frontend docs use the same scope and gates. Historical source revisions, failed trials and proposed work are labeled. |

### Release decisions and exact next task

- **Phase 8.1 CI/CD and release engineering — hold.** Retain the Phase
  7A.6 exit decision. GitHub Actions definitions and local equivalents exist.
  Hosted checking of the exact candidate is a later release requirement.
- **Public educational frontend — conditional go for a static release.**
  Approve publication separately, then verify trusted HTTPS, deep links and
  the built assets on the chosen host without exposing private routes or
  provisioning live credentials. The signed-out experience works offline.
- **Hosted live backend — hold.** Establish repeatable direct and ingress
  capacity, exact-revision hosted CI, and real staging with trusted TLS,
  isolated stores and telemetry, rollback and restart headroom. Qualify
  live providers and the optional encoder separately if included.

**Next development task:** reserve resources and capture time-aligned
scheduler, pool, Redis and TCP data during the existing direct two-worker
k6 warm exact trace (100/s, 300 seconds, 32 fixed VUs). Preserve successes
and failures. Require repeatable full delivery, p95 ≤30 ms and <1%
unexpected errors, with durable reconciliation. Qualify ingress separately
using the same targets and its stricter zero-error runner. Keep dependency
qualification separate if encoder distribution is in scope.

### Latest measurements

The direct campaign used Windows, two Uvicorn worker processes for paired
trials, shared Docker Desktop stores, k6 1.2.3, ten warm anchors and a
50 ms fake configuration. The TLS campaign used Linux k6 through Nginx
to two containers, 5% trace sampling and 128 request/provider permits per
worker. Both used the same warm exact trace at 100/s for 300 seconds with
32 VUs. Results below follow repetition order within each protocol.

| Protocol | Delivered RPS | Exact-hit p50 / p95 / p99 ms | Scheduled drops | HTTP errors |
| --- | --- | --- | --- | --- |
| Direct, one worker | 99.313 / 99.010 / 99.774 | 14/181/383 · 14/258/405 · 13/123/262 | 206 / 297 / 67 | 0 / 0 / 0 |
| Direct, two workers | 99.208 / 100 / 100 | 15/68/296.49 · 12/27/34 · 12/28/36 | 237 / 0 / 0 | 11 / 0 / 0 |
| Initial TLS, two workers | 99.481 / 97.426 / 98.879 | 8/41/256.59 · 9/133/729.82 · 10/125/447 | 159 / 780 / 342 | 0 / 2 / 2 |
| Final TLS, two workers | 99.534 / 96.252 / 98.259 | 10/61/145 · 12/299/817.23 · 12/191/530 | 143 / 1,121 / 524 | 0 / 1 / 0 |

All 179,195 direct and 88,213 final TLS requests reconciled with
PostgreSQL, with zero timed provider attempts and zero lost bundles.
Initial TLS had four unaccounted upstream closures. After shortening
proxy upstream idle reuse, the final set had zero proxy errors and one
gateway `coordination_busy` 503. The underlying tail cause remains open.
[Direct CSV](../benchmarks/results/phase7a63/runs.csv) ·
[Initial TLS](PHASE7A6_3_TLS_INITIAL.jsonl) · [Final TLS](PHASE7A6_3_TLS_FINAL.jsonl)

Healthy direct 7A.6.3 bursts served 100/100 per repetition with one
generation through startup, restart, warm pool, disconnect and saturation
conditions. Three HTTPS bursts each served 100/100, one generation and
100 committed requests. Phase 7A.5 recorded one unforced burst with 96
deadlines and three busy responses despite one generation. The final
injected paired-send fault produced 297 HTTP 504s across three bursts.
Owner death dropped 150 connections and left 150 other callers with
HTTP 504; three completed attempts were lost before enqueue.
[Phase 7A.5 incident](PHASE7A5_REVIEW.md) · [Final direct bursts](PHASE7A6_3_BURSTS.jsonl) ·
[HTTPS bursts](PHASE7A6_3_TLS_BURSTS.jsonl)

The historical warm mixed 100-request, 20 RPS, single-worker trials used a
50 ms fake and real local embeddings in D. A/C/D made 100/75/61–62
generation calls per trial, with median run p95 of 60/68.05/131.1 ms.
D saved 38–39% against A, below the illustrative 50% on that mix. The
historical duplicate-heavy cold exact trace saved 90% (10 versus 100
calls). FAQ justifies separate assessment of the local encoder p95
27.38 ms and functional replay p95 54.80 ms without HTTP/admission.
[Historical measurements](BENCHMARKS.md) · [Evaluation](SEMANTIC_EVALUATION.md)

### Phase 7A.6.3 verification summary

- Enforced the existing cache deadline on ready Redis results. All 42
  final two-process trials across 14 conditions, 24 recovery pairs and
  three additional HTTPS bursts passed. No unforced Phase 7A.5 recurrence.
  Failed publication can still duplicate work across independent requests.
- Final regression passed 434/434 with offline MiniLM and 95% coverage,
  six exporter cases, Ruff, strict mypy and pip check. The production
  HTTPS frontend passed 32 Chrome cases. Separate fixtures covered the
  five remaining cases. All 41 Vitest cases passed.
- Local TLS, two gateways, private telemetry, tenant isolation, dependency
  interruption, queue saturation and graceful drain were verified. The
  shorter proxy idle timeout eliminated observed upstream resets in the
  repeat. Both disposable stacks stopped. No deployment.
- Two of three direct two-worker runs reached 30,000 hits with ≤30 ms
  p95. Final TLS runs reconciled 88,213 requests with one 503, zero
  accounting loss and 1,788 scheduling drops. Hit p95 was 61/299/191 ms.
  The capacity gate remains blocked along with actual staging, hosted CI
  and optional encoder release. Local fake-only demo approved.

### Phase 7A.6.2

**Phase 7A.6.2 — Distributed coordination tail verification complete.**
[Report and all outcomes](PHASE7A6_2_RELIABILITY_REPORT.md) and
[per-trial measurements](PHASE7A6_2_BURSTS.jsonl).

- Two independent Uvicorn processes and a separate HTTP generator ran
  33 bursts. All 3,300 requests and 36 fake calls reconciled with PostgreSQL.
  Startup and warm pools served 600/600 with one call per burst. The
  Phase 7A.5 failure did not recur without injection.
- Reconnect, saturation and recovery served 900/900. Holding 15 sockets
  per worker caused 19 recoverable cache errors. Blocking publication
  alone caused a second generation per burst. Blocking both writes before
  dispatch caused all 297 deadlines. Losing both replies after execution
  served 300/300 with three calls.
- Kept the 7A.6.1 production code. Added mixed lost-reply regressions.
  125 selected integration and 261 unit tests passed, plus nine repeated
  fault cases. Ruff and strict mypy passed. Hosted readiness remains on
  hold pending dedicated-resource and deployment verification.

### Phase 7A.6.1

**Phase 7A.6.1 — Distributed coordination reliability complete.**
[Investigation, verification and all trial outcomes](PHASE7A6_1_RELIABILITY_REPORT.md)
and [45 measured bursts](PHASE7A6_1_BURSTS.jsonl).

- Gateway startup now warms at most 16 Redis connections under the
  existing health deadline. Readiness keeps one PING. No change to the
  100 ms cache budget, quota, ownership or invalidation checks.
- Six matched default-pool covered host bursts per version succeeded
  600/600. Cache command failures fell from 34 to zero. Median run
  checkout p95 fell from 113.798 to 0.145 ms. HTTP p95 did not improve.
- All 39 bursts without injected write stalls completed 100/100,
  including six Docker smokes and six constrained-pool runs. Each of
  six forced publication and release stalls returned one success and
  99 deadlines. Every burst recorded one actual fake generation.
- Final offline model run passed 424/424 in 143.62 s with 95% coverage.
  An earlier run passed 423 and failed one follower read-count assertion.
  An extra lost snapshot reproduced that sequence. Three unmodified
  12-case repeats passed. Ruff, strict mypy and pip check passed.
- The Phase 7A.5 trigger remains uncertain. Limited pools still timed
  out, and a real Redis or host stall can exhaust bounded recovery.
  Keep hosted release on hold.

### Phase 7A.5 review

**Phase 7A.5 review complete.** [Findings, verification history and
completion matrix](PHASE7A5_REVIEW.md). Conditional go for a public
source release and local portfolio demo. Hold hosted service release.
No deployment, runtime architecture change or new load campaign.

- Final model-enabled run passed 418/418 in 178.33 s with 95% combined
  coverage. 256 unit, 118 integration and 44 end-to-end cases. Added
  deterministic coverage of queue saturation followed by recovery.
- Strict mypy now resolves the exporter consistently. Ruff lint, formatting,
  pip check, isolated development install, Alembic and Docker smokes passed.
  Both two-process bursts recorded one generation and 100 requests.
  The Redis crash, pressure, pause and snapshot recovery probes passed.
- Repeated host runs exposed intermittent burst and coordination timeouts.
  No timeout, retry limit or existing assertion was relaxed. Investigate
  host and Redis tail latency before claiming reliable delivery.
- [Console](FRONTEND_STATUS.md#phase-7a5-release-review) passed 41 Vitest,
  5 exporter and 37 distinct Chrome cases, static checks and production
  build. Fixed a retained alias on denial, sparse-rate display, completion
  token validation and unsafe benchmark field values.
- All 96 hardened runs reconciled and archived reports regenerated in
  temporary copies. The 30 ms and repeatable 100 RPS goals remain open.
  Optional encoder pins have advisories. Requalify before expanding use.

### Earlier milestones (historical scope)

**READY WITH DOCUMENTED LIMITATIONS** for a local V1 portfolio release.
Phase 6 hardening and the new measurement campaign are complete.
The [final checkpoint](#final-v1-hardening-checkpoint-2026-12-24)
records the validation history. All 96 hardened runs reconciled accounting.
The 30 ms latency and repeatable 100 RPS goals remain unmet. Caching and
fallback remain opt-in.
See the [release review](PHASE6_REVIEW.md), [report](BENCHMARKS.md)
and [reproduction guide](../benchmarks/README.md).

**Phase 7A console foundation complete** (26 December 2026). The optional
[frontend](FRONTEND_STATUS.md) runs separately from the V1 backend.
Verified clean npm install, strict type checking, lint, formatting,
production build, 10 frontend tests, 6 Chrome browser tests and 5 existing
backend health tests. The development server and built preview both
reached the live liveness and readiness endpoints. Nine tools were placeholders at foundation and received implementations later. No backend or Compose changes and no benchmark reruns.
Final 7A.0 verification passed using system Node.js v24.22.3 and npm
11.19.1. See the [frontend status](FRONTEND_STATUS.md) for the Windows
install workaround and live browser outage and recovery checks.

**Phase 7A.1 live overview complete.** Tenant-admin activity, capped
accounting metrics and charts use the existing usage API. Health uses
the public liveness and readiness contracts. Verified 18 frontend tests,
8 Chrome tests against the live gateway and fixtures, 1 separate Chrome
closed-port test, 13 backend unit tests and 3 backend integration tests. Lint, formatting, type
checking and the production build passed. The live fake-provider smoke
recorded a miss and an exact hit with one upstream call. See the
[frontend status](FRONTEND_STATUS.md#phase-7a1-live-overview) for source,
coverage and setup details.

**Phase 7A.2 console tools complete.** The playground, comparison,
inspector, architecture explorer and API documentation use the existing
gateway contracts. Strict type checking, lint, formatting, the production
build, 29 frontend tests and 12 Chrome checks across three configurations
passed. Live fake-provider checks verified bypass, exact hits, semantic
hits, coalescing, cancellation and request-ID correlation with accounting.
See [frontend status](FRONTEND_STATUS.md#phase-7a2-playground-inspector-and-architecture)
for setup, screenshots and limitations.

**Phase 7A.3 console analytics and lab verified.** The tenant analytics
pages use the existing accounting and model contracts. The benchmark
explorer projects all 96 verified hardened checkpoints. The local lab
verified exact reuse, semantic similarity, single-flight, cache bypass
and cancellation. Historical quota evidence and conceptual failover
are available in the browser. Strict type checking, lint, formatting,
the production build, 38 frontend tests, 16 Chrome checks across two
configurations, 48 unit checks and 4 selected gateway integration checks
passed. See [frontend status](FRONTEND_STATUS.md#phase-7a3-advanced-analytics-and-demonstrations)
for coverage limits, commands and screenshots.

**Phase 7A.4 console refinement complete.** All ten console routes passed
the six-width, two-theme responsive matrix. Chrome passed 32 distinct
browser tests across the matrix and fake-provider, local FAQ and closed-port
configurations. Axe reported zero violations across 40 scans. Strict
TypeScript, ESLint, Prettier, production build and 39 frontend tests passed.
The production Overview entry shrank from 422,389 to 329,114 uncompressed
JavaScript bytes. See [frontend status](FRONTEND_STATUS.md#phase-7a4-ui-refinement-and-accessibility)
for timings, screenshots and remaining verification limits.

**Phase 7A.4 public explorer extension verified.** The signed-out Overview
now offers a six-step introduction and direct access to the Architecture
Explorer. Its 19 nodes, eight simulated paths, seven timelines, six engineering
sections and the 96-checkpoint historical explorer work without a gateway.
Live data remains tenant-authorized. Strict TypeScript, lint, formatting,
production build, 39 Vitest cases, two exporter tests and 36 distinct Chrome
tests passed across configurations and targeted reruns. Axe found zero
violations across 64 final scans. Verified direct anonymous rejection,
member restrictions, local FAQ reuse and switching disposable tenants.
See [access, evidence and limitations](FRONTEND_STATUS.md#public-explorer-and-live-console).
That extension made no backend changes or new benchmark runs.

### Historical Phase 6 review checkpoints

- [x] **Final local validation passed 403/403** in 156.22 s, with
  249 unit, 112 integration and 42 end-to-end tests. No skips. Combined
  statement and branch coverage was 96%. Dependency consistency, Ruff
  lint and format, strict mypy, Alembic drift and Git whitespace checks
  passed. Regenerated outputs matched all seven campaign directories.
  [Commands and earlier failures](PHASE6_REVIEW.md#validation-history)
  include the corrected semantic-write fault injection.
- [x] Isolated migrations and schema check, disposable Redis probes, offline
  model evaluation and clean-copy Compose smoke with two HTTP burst passes.
- [x] Regenerated archived reports and collected [16 additional runs](../benchmarks/results/review/runs.csv).
  Each two-worker warm configuration ran three times. Each fresh C burst
  generated once. In one repetition, 33 requests reached an already-warm
  exact entry and 66 waited on the leader. Quota admitted 2 of 12.
- [x] First review run had 397 passes and one 503 during a 100-request
  burst. Two targeted repetitions passed 23/23 and 21/23. Two bursts
  in the latter issued duplicate calls after repeated Redis read errors.
  The final read was skipped when neither lookup had returned. Four
  deterministic reproductions failed before the fix and passed after it.
- [x] The next full run after the recovery change passed 401/402 with
  96% coverage. The FAQ test recorded `stored` and `semantic_write_failed`
  during seeding. The exact result survived. Added operation timings to
  assertion diagnostics and a stalled-write fixture. Two post-fix
  concurrency passes each passed 23/23 at the default Redis timeout.
- [x] Reran the two-worker k6 bursts on the changed gateway. All three
  completed 100 requests with one miss, no degraded bypass or unexpected
  error and 100 persisted requests. Followers and late hits totaled 99.
- [x] [Post-fix single-worker replay](PHASE6_REVIEW.md#sustained-single-worker-replay)
  completed 23,715 requests at 79.03 RPS. k6 dropped 6,285 arrivals.
  The queue reached 1,024 and the writer recorded six failed attempts
  and 19,658 lost bundles. Only 4,057 request records persisted.
  Measured performance worsened. The shared-host trials cannot establish
  the cause. Production release remains on hold.
- [x] Repeated all three disposable Redis probes after recovery changes.
  Clean-copy Compose run on the revised source passed two 100-request
  HTTP smokes, manual API checks, 20 Grafana panels, 27 queries and log
  marker checks. The temporary smoke project was stopped.

Starting point on `feat/project-foundation` at `9a786f8` was a tracked README and .gitignore, with AGENTS.md and docs untracked. The Python 3.12.10 environment contained only pip 26.3.1. Both app/ and tests/ were empty. No manifest, routes, migrations, container configuration or workflows existed.

## Historical implementation checklist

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
- [x] Versioned MiniLM, 384 dimensions, bounded CPU inference and Redis FLAT cosine.
- [x] Filtered metadata search, fresh record validation, conservative guards and skip policy.
- [x] Versioned labeled paraphrases and hard negatives split by documentation area.
- [x] Tuning-only threshold sweep, held-out accuracy, latency and resource assumptions.
- [x] NFR-04 point targets met for the catalog only. Explicit opt-in remains required.
Exit: reproducible eval and exact-first semantic pipeline with measured quality.

### Phase 4 — Routing & reliability
- [x] Add second real provider adapter, aliases, explicit capability-approved fallback.
- [x] Classify errors, bound retry/deadline, per-route circuit breaker.
- [x] Simulate 429, 5xx, timeout, invalid auth/request, provider outage and verify fallback isolation and safe ambiguous-delivery behavior.
Exit: failure test matrix and actual provider metadata verified.

### Phase 5 — Accounting & ops hardening
- [x] Durable PostgreSQL request/attempt events, pricing snapshots, usage query, idempotent event recording.
- [x] Usage outage/drop handling and tests; separate actual/estimated and unknown costs.
- [x] Prometheus metrics, Grafana dashboard, OTel spans; logs sanitized.
- [x] Bound resource usage, rate limits/auth controls, admin endpoints, retention/secrets review.
Exit: operational demo incl. failures, metrics, tenant isolation and redaction tests.

### Phase 6 — Portfolio benchmark & release
- [x] Run fixed trace no-cache / exact-only / exact+single-flight / exact+semantic+single-flight (cold/warm, unique-heavy/duplicate-heavy; 1 vs 2 replicas).
- [x] Record percentiles, throughput, errors, invocations, costs, embeddings, precision, recall and resources. Store scripts and results locally.
- [x] Exercise primary outage, Redis failure, stale generation and leader crash.
- [x] Finish README, architecture diagram, ADRs, setup guide, demo, limitations and [resume suggestions](RESUME.md).
Exit: another developer can clone, run, reproduce and discuss the trade-offs.

### Phase 7 — Optional enhancements (after core)
- [ ] Third provider, SSE streaming handling and independently tested completed exact replay.
- [ ] HNSW comparison if FLAT is measured bottleneck; optional token/budget quota only if justified by accounting guarantees.

## Earlier release notes

OpenAI and Ollama have controlled transport coverage only. Single-flight
can duplicate work under repeated Redis timeouts. Generalization beyond
the FAQ catalog is unverified.
The historical review had no hosted GitHub Actions result. Compose uses loopback ports and local-only
database credentials. Redis state loss resets request quotas. Provider concurrency
is bounded independently per process.

## Initial Phase 6 verification | 23 December 2026

The initial campaign started on `feat/benchmark-release` at `ede3d7a`.
It used dedicated `cacherelaybench6` services and test database. The
projection experiment was reverted. The review checkpoints above cover
subsequent changes. The ordinary local Compose project stayed separate.

| Area | Status | Evidence |
|---|---|---|
| Phases 0–5 regression | Passed locally | Restored the pinned local model, checked Alembic 0006 with no drift and exercised provider, policy, concurrency, accounting, trace and security cases |
| Fixed traces and checkpoints | Complete | [92 primary runs](../benchmarks/results/v1/runs.csv) including 48 mixed runs. Repeating both suite commands skipped completed cases |
| Call reduction and pricing | Measured | Each warm mixed D run made 61 calls versus 100 in A, with USD 0.000472 versus 0.000857 simulated generation cost. No infrastructure or local inference estimate |
| Quality | Catalog gate passed | Offline release digest verified. Real Redis replay matched all 560 held-out decisions, 43/43 precision, 43/192 recall and 0/368 false accepts |
| Replicas and load | Targets missed | 93.21 vs 99.91 RPS over five minutes. Two-worker warm hit p95 was 54 ms. A single process dropped 13,697 usage events. See NFR-03 and NFR-06 |
| Coordination and faults | Verified with one unresolved transient | Three C bursts each coalesced 99 of 100 requests. Shared quota admitted two of twelve. One uncached burst returned a single 503 before generation, absent in five follow-up runs. Leader crash, Redis pressure and pause probes passed |
| Profiling | Candidate rejected | Narrower auth projection did not improve median p95 in matched short runs. Retained experimental patch and measurements only |
| Local setup and observability | Passed with cached build layers | Clean temporary copy of tracked and new nonignored files, separate Compose project and fresh volumes. HTTP smoke saw one MISS, 99 EXACT_HIT, one provider call and 100 persisted requests. Prometheus config, scrape, 20 Grafana panels, 27 queries, numerical checks and log marker scan passed |
| External verification | Open | No live Ollama service on loopback. No paid provider calls, hosted CI, remote clone, cold image download or production collector verified |

### Commands and corrections

- `python -m pip check`, `python -m ruff check .`, `python -m ruff format --check .`
  and `python -m mypy` passed. 90 formatted files and 79 strictly checked.
- `python -m pytest -q -m "integration or not integration" --basetemp=$tmp -p no:cacheprovider --tb=short -ra --cov=app --cov-report=term`
  passed **391 tests** in 130.07 seconds, none skipped. 242 unit, 107
  integration, 42 end-to-end and 96% combined statement and branch coverage.
  A fresh temporary directory resolved 51 initial setup errors after
  Windows denied access to pytest's shared directory.
- The [runbook](../benchmarks/README.md) records the model, k6, profile,
  fault and reset commands. The pilot export needed a qualified SQL status
  column. The initial disposable Redis attempt needed a readiness wait.
  Both were corrected before collecting the reported results.
- [Compose runbook](Operations.md#run-locally) used ports 35432, 36379,
  38000 and 33000 with temporary secrets. The application build used
  cached layers. The smoke project was stopped after validation.

Next, isolate writer and pool wait time on a controlled host and rerun
the same sustained trace. Keep the targets unchanged. No commit, push,
deployment or published release was performed.

## Phase 5 correctness review | 22 December 2026

The review started with the uncommitted Phase 5 implementation on
`feat/phase5-accounting-observability`. Eleven of twelve initial targeted
checks failed before fixes. Further testing reproduced an authentication
503 while a usage insert was blocked on a row lock. A driver that
translated cancellation into a connection failure also stalled shutdown.

| Area | Resolution and verification |
| --- | --- |
| Tenant ownership | Migration 0006 replaces the independent key reference with a tenant/key foreign key. A direct mismatched insert now fails. Deleting a key retains the request and clears only the actor. No HTTP cross-tenant disclosure was observed. |
| Tenant admin reports | A joined, bounded parent page and its children share one statement snapshot. Tests cover a foreign cursor, role removal and revocation. |
| Accounting isolation | A dedicated pool permits one writer and one reader. The single-connection authentication regression now succeeds under a real row lock. Both engines are disposed once. |
| Durability | Snapshot queued IDs and attempts, reject invalid capacity, retry child cancellation, honor worker cancellation even after driver translation. Replaying a lost commit reply leaves one attempt. Invalid child insertion rolls back its parent. |
| Pricing | Decode JSON rates directly as decimals so underflow and excess precision cannot bypass validation. Tests cover unknown, partial, priced and unpriced attempts, including embedding-only semantic hits. |
| Metrics | Record semantic unavailability only after exact misses. Track successful chat attempts independently of accounting capture and use a paired denominator. The smoke now waits for committed burst data before deleting the test tenant. |
| Tracing and redaction | Remote trace IDs no longer control the sampling draw. Children inherit the local decision. Span activation failures leave application execution intact. Collector reason text is excluded from logs. Tests verify OTLP, actual outbound HTTP trace headers, retry, fallback, embedding, search, lease acquisition and persistence parentage. |

### Verification

Windows Python 3.12.10, the same offline MiniLM snapshot and local
PostgreSQL 17 and Redis Search as in the first verification. `$tempPath`
was a new directory name under the Windows temp directory. The full run
used `HF_HUB_OFFLINE=1`, `FAQ_EVAL_MODEL` and a temporary coverage file.

| Command or check | Observed result |
| --- | --- |
| `python -m pytest -q -m "integration or not integration" --cov=app --cov-report=term --tb=short -ra --basetemp=$tempPath -p no:cacheprovider` | 361 passed in 125.34 seconds, none skipped. 214 unit, 106 integration and 41 end-to-end. 95% combined statement and branch coverage |
| `python -m pytest -q tests/unit --tb=short` | 214 passed separately |
| `python -m pip check`, `python -m ruff check .`, `python -m ruff format --check .`, `python -m mypy` | All passed, 79 formatted files and 72 strictly checked |
| `python -m alembic upgrade head`, `current`, `check` | Test DB upgraded from 0005 to 0006 with no drift. Clean profile also migrated with no drift |
| Phase 0 through 4 regression | Three 100-request ASGI bursts passed. All 560 offline decisions matched, including 43 hits, 517 explicit rejections and zero false accepts |
| [Compose and dashboard smoke](Operations.md#run-locally) | Fresh isolated `cacherelayp5review` project. Each of two HTTP bursts recorded 100 request rows, one generation attempt, one MISS and 99 EXACT_HIT. Internal scraping, datasource, 20 panels and 27 queries verified. Gateway log marker scan clean |
| Numerical dashboard checks | Seven promtool assertions passed for errors, cache outcomes, coalescing, invocation reduction, negative reduction and idle traffic. Whole events per second avoided synthetic floating-point rounding and allowed strict comparison |
| Dependency recovery | Stopped Redis and PostgreSQL separately. Liveness stayed 200 and readiness returned 503. PostgreSQL loss returned 503 for usage auth. Both restarts restored readiness 200 and unknown-key denial 401. Repeated smokes passed before stopping the review stack |

Local checks support pull-request review. Allow two extra database
connections per replica and plan for migration validation against existing
history. Accounting remains best effort. Hosted CI, paid provider calls
and a production collector remain unverified. The earlier intermittent
semantic rejection shortfall did not recur during this isolated run.

## Phase 5 implementation and validation | 22 December 2026

The initial clean branch ended at Phase 2. Work started from the existing
Phase 4 merge at `origin/main` (`d7f2cd5`) on a separate local branch.
Before changes, 197 unit tests and four real foundation tests passed.
The original Compose application database was at revision 0002 and was
left untouched. Use the normal migration service before running this code.

- Alembic 0005 adds tenant-scoped request and attempt records. The
  asynchronous writer commits a complete bundle or rolls it back. Tests
  cover concurrent duplicate submission, partial and unknown usage,
  cache replays, retry, fallback, cancellation, a closed PostgreSQL port
  after authentication, subsequent recovery, overflow and shutdown.
- Admin reports have bounded time ranges, keyset pagination, decimal
  estimates and page totals. The API test exposed an unstable upper bound
  that could include the query itself on a later page. The default end
  now precedes the read and equals request start. Authenticated errors
  remain visible to the tenant. Usage delivery can lag.
- Request and attempt metrics have separate denominators. OpenTelemetry
  tests cover trace propagation, content redaction, failure isolation
  and a loopback HTTP OTLP receiver. CI now runs the dashboard smoke
  with temporary secrets. Hosted execution is pending.

### Local evidence

Windows Python 3.12.10, Docker Desktop, loopback PostgreSQL and Redis
Search, the pinned offline MiniLM snapshot described under Phase 3.
The tests use fake generation and controlled provider transports.

| Command or check | Result |
| --- | --- |
| `python -m pip check`, `python -m ruff check .`, `python -m ruff format --check .`, `python -m mypy` | Passed, 77 formatted files and 71 strictly checked |
| `python -m alembic current` and `python -m alembic check` | Test DB at 0005, no drift. Clean isolated Compose database also migrated and passed the drift check |
| `python -m pytest -q -m "integration or not integration" --cov=app --cov-report=term --tb=short -ra --basetemp=$tempPath -p no:cacheprovider` | 346 passed in 156.88 seconds, none skipped, 95% statement and branch coverage combined |
| Two-replica bursts in the suite | Three rounds of 100 requests. One generation attempt and 100 request summaries per round |
| Held-out CPU and Redis replay | 560 decisions, 43 hits, 517 explicit rejections, zero false accepts |
| `docker compose config --quiet` and observability profile startup with `--build -d --wait` | Default config valid. Isolated profile healthy, migration completed, promtool validated configuration |
| [Runbook smoke commands](Operations.md#run-locally) | Two-process HTTP smoke passed with one provider call in the burst. Authenticated scraping, persisted traffic, provisioned dashboard and 27 queries across 20 panels verified |

On the final build the 100-request HTTP burst produced one MISS, 98
EXACT_HIT and one COALESCED. The log scan found no smoke prompt or key
markers. Stopping PostgreSQL in `cacherelayphase5` left liveness at 200
and returned 503 for readiness and authentication. After restart,
readiness recovered to 200 and an unknown key returned 401. The isolated
stack was stopped without removing its volume.

Use a fresh GUID under the Windows temp directory for `$tempPath`.
The first combined run hit shared directory permissions and the pagination
failure above. A later run overlapping local Docker work matched all
semantic hits but counted 515 of 517 required explicit rejections.
The two missing rejections remain unexplained. The test now prints
diagnostic counters on failure. The final isolated run passed without
changing deadlines or relaxing assertions. Repeat in isolation if it
recurs and check embedding, search, publication and Redis errors.

No live paid generation, production trace collector, backup retention
job, performance benchmark or payment-grade delivery was verified.
Review the [runbook](Operations.md) before changing prices or exposing a
gateway behind a proxy.

## Phase 4 independent review follow-up — 20 December 2026

The independent review found two merge blockers and an early retry.
Before the fixes, 14 of 17 new targeted checks failed. The previous mock
stream test did not exercise cleanup in a real HTTP connection pool.

| Finding | Change and evidence |
| --- | --- |
| H1 · HTTP connection lost on cancellation | The shared adapter owns response close even at EOF, forwards cancellation once and joins cleanup before releasing capacity. A dedicated close task has a 100 ms limit. Request, leader and attempt deadlines are checked again before HTTP dispatch. Loopback tests use one pool connection and require two subsequent successful requests after cancellation during a success, a 503 or a partial body. Additional tests cover repeated cancellation and stalled cleanup. |
| H2 · Contradictory upstream success | Reject errors, refusals, calls and non-text output before normalization. Both adapters returned 503 for injected errors and tool calls without retry, fallback, lease residue, exact entry or vector. A valid response then populated both stores and served an exact hit. The `text-v2` route component isolates older OpenAI and Ollama responses without a Redis flush. |
| M1 · Premature retry | Interpret the legacy HTTP asctime format as UTC. All three HTTP-date formats now return 504 after one upstream 429 when the delay exceeds the request budget. |
| L1 · Intermittent FAQ miss | The original miss had insufficient diagnostics to establish its cause. The gateway test checks seed publication and reports cache counters on failure. Metrics distinguish no candidate, invalid or rejected candidate, stage timeout and skipped publication. The timeout, quality threshold and expected hits are unchanged. |

### Local verification

Windows Python 3.12.10, local Redis Search and PostgreSQL `cacherelay_test`,
offline pinned MiniLM snapshot as in the Phase 3 commands. Coverage data
went to a temporary file. No dependency or database migration changes.

- `python -m pytest -q tests/unit` passed 197 tests.
- `python -m pytest -q -s -m "integration or not integration" --cov=app --cov-report=term-missing`
  passed all 334 tests in 123.12 s with 96% combined statement and branch
  coverage. The 560 held-out decisions matched, with 43 hits and zero false
  accepts. Three two-replica bursts each returned one MISS and 99 COALESCED.
  One burst recovered a Redis lookup timeout.
- After adding explicit timeout and skipped-store counter assertions, three
  fresh pytest processes each passed all 133 selected tests. Each of the
  nine additional 100-request bursts returned one MISS and 99 COALESCED.
  Two bursts recovered a lookup timeout. The original FAQ miss did not
  recur in the full run or these repeats. Its cause remains unconfirmed.
- Three runs of the original router probe with a loopback HTTP server
  and a one-connection pool each recovered from cancellation. All three
  subsequent requests per run reached the primary, the breaker stayed
  closed and the backup received no calls.
- Dependency checks, Ruff lint and formatting (69 files), strict mypy
  (63 files), Compose configuration, Alembic current and check passed.
  The test database is at revision `0004` with no drift.

Repeat the targeted checks from the project root in the virtual environment.

```powershell
foreach ($round in 1..3) {
    python -m pytest -q -s -m "integration or not integration" -k "routing or providers or failed_generation or fallback or openai_alias or faq_policy_and_reuse or concurrent or retry_rechecks_leader or leader_race or cancellation or disconnect or test_deadlines or follower_recovers_after_two or recovery_does_not_bypass or burst_100 or enclosing_timer or semantic_cold_burst or contradictory or late_optional or publication_fenced or legacy_http or deadline" --tb=short
}
```

No live OpenAI or Ollama generation, image rebuild, deployment or hosted
CI run. Run hosted CI before merging and verify real providers in a
controlled environment before enabling them. Phase 5 has not started.

## Phase 4 correctness review — 20 December 2026

Reviewed the uncommitted routing branch based on `aef2be4` against the
agent instructions, master context, requirements and architecture. No
critical issue was confirmed. The following fixes have regression coverage.

| Severity and finding | Root cause, correction and evidence |
| --- | --- |
| High · Ambiguous delivery | HTTP connection exceptions were retryable even after headers. A controlled stream interrupted after partial JSON now closes and raises an ambiguous failure. No retry or failover is eligible. |
| High · Unapproved model | OpenAI accepted arbitrary returned names while cache validation only checked a date-shaped suffix. The adapter, exact reuse and logs now share a configured-name or valid dated snapshot check. Tests cover unrelated models, invalid dates and non-ASCII digits. |
| High · Cancellation before dispatch | Uncached chat lacked disconnect monitoring and immediate failover could run without yielding. Watch every validated chat, yield and check cancellation before another dispatch. Real HTTP disconnects in both cache modes and a cancelled fake rejection verify cleanup and zero fallback calls. |
| High · Stale owner retry | The lease and generations were checked only before the first attempt. A retry now inherits the leader work deadline and repeats the atomic read. Replacement, invalidation and Redis timeout stop the retry with 503. A valid owner retries once, stores and serves a hit. |
| High · Duplicate generation after lost replies | Exhausting one restart could bypass a winner. A follower with a known miss now has one final validated read without election. Tests recover a published result, reject stale data, preserve bounded bypass on outage and refuse duplicate generation under a confirmed lease. |
| Medium · Ambiguous routing policy | Settings decoded duplicate JSON fields with last-value precedence. Strict decoding rejects duplicate primary and fallback fields before building routes. |
| Medium · Raw transport logs | HTTPX logged upstream reason text before error mapping. HTTPcore debug output can include headers. Context-local filtering suppresses these library records during provider I/O and preserves unrelated traffic logs. |
| Medium · Late failure and timeout accounting | A ready error could beat the attempt timer. An enclosing request or leader timeout could look like cancellation. Check the monotonic deadline on errors and track actual enclosing timer expiry across tasks. Tests cover late 429, early timer firing and neutral caller cancellation. |

The review also verified semantic hits while the primary circuit is open
and HTTP response cleanup and client reuse after cancellation. No new
dependency, migration, increased timeout or relaxed burst assertion.

### Verification

Windows Python 3.12.10, local Compose Redis Search and PostgreSQL
`cacherelay_test`. The first targeted reproduction failed 14 of 50 checks.
All 50 passed after the initial changes. The first ten 93-test rounds then
had one failure in round 2. One replica published while the other recorded
timeouts and degraded bypass, with two calls in one burst. A deterministic
lost-reply test reproduced the bypass. The exact source of the Redis delays
is unknown. After the recovery change all ten 97-test rounds passed.
The next full coverage run passed 307 tests and failed timeout accounting.
A frozen performance clock reproduced the missed breaker failure. Tracking
timer expiry fixed it. The results below include the final full run.

| Check | Result |
| --- | --- |
| `python -m pip check`, `python -m ruff check .`, `python -m ruff format --check .`, `python -m mypy` | Passed, 69 formatted and 63 strictly checked files |
| `python -m pytest -q tests/unit --tb=short` | 174 passed |
| First loop below, after follower recovery | 10 × 97 passed, including 30 cold bursts of 100 requests across two ASGI replicas |
| Second loop, after timer correction | 10 × 36 passed with coverage enabled |
| Full suite below, offline pinned MiniLM snapshot | 309 passed in 119.15 s, none skipped, 96% combined statement and branch coverage. 174 unit, 106 integration and 29 end-to-end. All three bursts returned one MISS and 99 COALESCED. Redis replay matched all 560 decisions, 43 hits and zero false accepts |
| `docker compose config --quiet`, `python -m alembic current`, `python -m alembic check` | Valid Compose configuration, test database at 0004 without drift |

Use the Phase 3 snapshot path below for `FAQ_EVAL_MODEL` and set `HF_HUB_OFFLINE=1`
for the full run. Each repeat used a fresh pytest process.

```powershell
foreach ($round in 1..10) {
    python -m pytest -q -m "integration or not integration" -k "routing or providers or failed_generation or fallback or openai_alias or faq_policy_and_reuse or concurrent or retry_rechecks_leader or leader_race or cancellation or disconnect or test_deadlines or follower_recovers_after_two or recovery_does_not_bypass or burst_100" --tb=short
}
foreach ($round in 1..10) {
    python -m pytest -q -m "integration or not integration" -k "test_routing or deadline or enclosing_timer or cancellation or http_disconnect or retry_rechecks_leader" --cov=app --cov-report= --tb=short
}
python -m pytest -q -s -m "integration or not integration" --cov=app --cov-report=term-missing --tb=short
```

OpenAI and Ollama generation used controlled transports. No configured
OpenAI credential or reachable loopback Ollama service was found. Hosted
CI, a fresh image build and live generation remain pending. The breaker
is per process. Leases cannot guarantee exactly-once generation. The
tests are functional checks and make no sustained performance claim.
Recommend hosted CI before merge and a live smoke test before enabling
real traffic.

## Phase 4 implementation and verification — 20 December 2026

The clean local `feat/routing-reliability` branch started at Phase 2
(`ede7184`). With approval, fast-forwarded only that branch to Phase 3
(`aef2be4`). Before editing, `python -m pytest -q -m "integration or not integration" --tb=short -x`
passed 244 tests with the optional real embedding replay skipped.

### Implementation

- `app/routing` resolves grants and capabilities, limits retries and failover
  to a single deadline and attempt budget, and isolates circuit state per
  process and provider/model pair. Concurrent probe tests rejected 20
  other calls, ignored obsolete completions and recovered after cancellation.
- `app/providers` adds Ollama and shared bounded HTTPX handling. OpenAI and
  Ollama tests use controlled HTTP transports. The fake drives deterministic
  faults. `app/core`, `app/db/provision.py`, Compose and the environment
  example expose the [configuration](LOCAL_DEVELOPMENT.md#configure-routing).
- `app/gateway`, `app/api`, `app/cache/exact.py`, `app/coordination/singleflight.py`
  and `app/telemetry.py` preserve primary cache identity, exclude fallback
  publication and record sanitized route outcomes. The Redis test used four
  concurrent callers and identical primary and fallback model names. All
  returned misses with no exact entry, vector or remaining lease. A later
  primary generation restored semantic reuse.

### Local validation

Windows Python 3.12.10 from the project virtual environment, Compose Redis
Search and PostgreSQL `cacherelay_test`. For the final suite set
`HF_HUB_OFFLINE=1` and `FAQ_EVAL_MODEL` to the pinned local MiniLM snapshot
shown in the Phase 3 commands below.

| Command | Result |
| --- | --- |
| `python -m pip check`, `python -m ruff check .`, `python -m ruff format --check .`, `python -m mypy` | Passed, 69 formatted files and 63 strictly typed files |
| `docker compose config --quiet`, `python -m alembic current`, `python -m alembic check` | Valid config, test schema at head 0004 without drift |
| `python -m pytest -q tests/unit --tb=short` | 163 passed |
| `python -m pytest -q -s -m integration tests/e2e -k burst_100 --tb=short --cov=app --cov-report=` | Three isolated bursts passed |
| `python -m pytest -q -s -m "integration or not integration" --cov=app --cov-report=term-missing --tb=short` | Final run passed all 289 tests in 123.50 s with 96% combined statement and branch coverage. Real CPU and Redis replay matched all 560 decisions with 43 hits and no false accepts |
| `python -m pytest -q -m "integration or not integration" -k "routing or fallback or providers or concurrent_read_timeouts or failed_generation or cancellation or openai_alias" --tb=short` | 67 passed on repeat |

An earlier coverage run passed 278 and failed two cold bursts. Both
recorded snapshot and lookup timeouts and a second provider call. One also
returned a coordination_busy 503. The existing bounded retry was exhausted,
permitting degraded bypass as documented in Phase 3. The cause of the
Redis delays is unresolved. The three isolated bursts and three final suite
bursts each produced one MISS and 99 COALESCED responses across two ASGI
replicas. The 100 ms timeout, acquisition limits and assertions are unchanged.
These functional checks give no exactly-once or throughput guarantee.

No OpenAI credential or listening loopback Ollama service was available.
No live generation, paid call, new Compose build, hosted CI or sustained
benchmark was run. Recommend review and hosted CI before merge, followed by
a controlled live smoke test before enabling either real provider.

## Phase 3 correctness review — 19 December 2026

Reviewed the uncommitted Phase 3 tree on `feat/semantic-cache` at `ede7184`.
The application still authenticates the key, loads its tenant policy, authorizes
the alias and admits quota before cache lookup. The semantic family retains
the v1 scope, key, role, policy, TTL, provider, model, route version, settings
and both generations. The candidate read validates expiry and current epochs
in Lua, then checks the original request digest, response and guards. A hit
returns before lease election. Only the current owner after a successful
exact store can write evidence. No Phase 4 changes.

### Findings, fixes and regression evidence

| Finding and reproduced cause | Resolution and test |
| --- | --- |
| Wrong answer after partial restore. A vector and its vector-only checksum copied from an export record to an import record passed validation. | Bind the checksum to family and original exact fingerprint. Include the release in the family to isolate old entries. `test_cross_record_vector_swap` now misses. This detects accidental mixing, with Redis still trusted. |
| A failed report still allowed reuse. Approval previously hashed just catalog text, model, workload and threshold. | Pin the reviewed evaluation decisions, dataset digest and catalog guard signatures too. Check at process startup. `test_failed_quality_report_disables_reuse` covers missing, malformed, failed and inconsistent reports. |
| The evaluator accepted edits to labels, duplicated or missing pairs and split contamination. | Match the versioned source and validate disjoint areas, question sets, catalog and unordered pairs before tuning. `test_invalid_evaluation_input_is_rejected` covers all four mutations. |
| An existing L2 index passed the KNN probe. The syntax was compatible with cosine. | Check FT.INFO for HASH, prefix, metadata fields and FLAT FLOAT32 cosine dimension 384. `test_incompatible_existing_index` rejects L2. `test_nearest_with_competing_seeds` checks ranking and scores on either side of 0.94. |
| A late embedding or search response could beat the asyncio timeout callback. Only the shared budget was checked explicitly. | Check each monotonic stage deadline on return, including before candidate fetch. Both `test_late_optional_result_is_discarded` cases use a controlled clock. A cancelled embedding never reaches the provider in `test_semantic_cancellation_before_search`. |
| Search startup failure kept the worker and loaded encoder until gateway shutdown. | Close immediately on initialization failure or cancellation and clear the encoder reference. `test_failed_search_startup_releases_embedding` verifies one close before serving. An already running native job may finish. |

### Evaluation verification

The authored CSV and catalog were unchanged. Each split contains 16 areas,
352 distinct questions, 192 positives and 368 negatives including 112 mandatory
fixtures. No area or question overlaps. Shared sentence frames and assumed
synonyms limit independence. An independent local calculation using NumPy
float64 normalization and dot products on the same MiniLM vectors, with the
serving guard signatures, matched the 51 tuning points, 0.94 selection,
149 held-out misses and zero unlabelled accepts. The official rerun reported
43/43 precision, 43/192 recall, 0/368 false accepts and 0/112 mandatory hits.
The revised Redis replay checked that every seed was indexed and all 517
non-hits reached the rejection checks. Both full runs matched 560/560 decisions.
See [Evaluation v1](SEMANTIC_EVALUATION.md) for latency and confidence limits.

### Commands and outcomes

Executed on Windows with the project's Python 3.12.10 virtual environment.
The commands below use `python` for `.\.venv\Scripts\python.exe`. The model
was already cached. The Alembic commands used the loopback Compose URLs
from `tests/conftest.py` targeting `cacherelay_test` and Redis database zero.

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:FAQ_EVAL_MODEL = "$HOME\.cache\huggingface\hub\models--sentence-transformers--all-MiniLM-L6-v2\snapshots\1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
python -m benchmarks.evaluate "$env:FAQ_EVAL_MODEL"
python -m pip check
python -m alembic current
python -m alembic check
python -m ruff check .
python -m ruff format --check .
python -m mypy
python -m pytest -q
python -m pytest -q -s -m "integration or not integration" --cov=app --cov-report=term-missing --tb=short
python -m pytest -q -s -m integration tests/e2e -k burst_100 --tb=short
python -m pytest -q -s -m integration tests/e2e -k burst_100 --tb=short --cov=app --cov-report=
python -m pytest -q -m integration tests/integration/test_exact.py tests/integration/test_semantic.py -k "not real_held_out_replay" --tb=short
```

- Pip, lint, formatting and strict mypy passed. Alembic reported `0004` at
  head without drift. The unit run passed 122 tests. The repeated exact
  and semantic integration run passed 91 with the real replay deselected.
- The first full run overlapped other local checks. It passed 243 and failed
  two `test_burst_100` rounds. Both saw snapshot and lookup timeouts, three
  degraded attempts, one duplicate provider call and two `coordination_busy`
  503 responses. The metrics show exhausted retries. They cannot identify
  the source of the delay. This is a known limitation of bounded bypass.
- Repeated the three bursts alone with and without coverage. All six passed.
  The isolated full rerun passed **245 tests**, none skipped, in 112.73 s
  with 96% combined statement and branch coverage. Its three bursts each
  made one call, with 90, 99 and 75 coalesced responses respectively. Two
  rounds recovered from read timeouts. The default 100 ms timeout, retry
  limits, exact coordination and burst assertions are unchanged.
- A separate in-process ASGI smoke probe used the pinned CPU adapter, the
  test database, a temporary Redis index and a newly provisioned FAQ key.
  The README backup requests returned 200 MISS, 200 EXACT_HIT and 200
  SEMANTIC_HIT with one fake generation. The probe removed its temporary
  tenant and index. Git diff whitespace checks passed.
- Review recommendation is hosted CI before merge. Keep broader workloads
  disabled. Isolate Redis pool wait, server latency and event-loop delays
  under contention before making capacity claims. Hosted CI, paid provider
  calls, a fresh Compose build and a sustained benchmark were outside this
  local review.

## Phase 3 implementation and verification — 18 December 2026

Started clean on `feat/semantic-cache` at `ede7184`, the Phase 2 merge.
Reviewed H1–H2, M1–M3 and L1–L2 below against the code and regression
fixtures. Before editing, `python -m pytest -q -s -m "integration or not integration" --tb=short --maxfail=2`
passed 198 tests in 38.50 s. All three two-replica bursts made one fake call
each. No unresolved material prerequisite was found.

- `app/db`, Alembic `0004`, `app/api`, `app/core` and `app/gateway` add trusted
  FAQ approval, request opt-in, optional adapter startup and degradation.
  Existing tenant rows have no approval. The v1 exact fingerprint is unchanged.
- `app/embeddings`, `app/cache` and `app/coordination` implement one CPU job
  per process, exact-first lookup, filtered KNN, checked replay and fenced
  index writes. The semantic hash references the authoritative exact entry
  to avoid a second response copy. See [Architecture](Architecture.md).
- `benchmarks/` contains the synthetic source, CSV, evaluator, threshold sweep
  and error records. The runtime uses an unlabelled catalog. The separate
  `requirements-semantic.lock` keeps the base runtime and CI free of Torch.
  Tests exercise cancellation, capacity, policy, scope isolation, guards,
  expiry, missing or malformed metadata, dependency faults, stale owners,
  invalidation, concurrent cold requests and absence of replay publication.

### Commands and observed results

Windows 11, Python 3.12.10 in the project virtual environment. Local Compose
Redis with Search module version 81201 and PostgreSQL `cacherelay_test`.
For replay set `FAQ_EVAL_MODEL` to the cached snapshot directory and
`HF_HUB_OFFLINE=1`. The optional packages were installed with
`python -m pip install --only-binary=:all: --disable-pip-version-check torch==2.10.0 transformers==4.57.6`.

| Command | Observed result |
| --- | --- |
| `python -m pip check`, `python -m pip install --dry-run --no-index -r requirements-semantic.lock` | No broken requirements, optional pins satisfied |
| `python -m ruff check .`, `python -m ruff format --check .`, `python -m mypy` | Passed, 61 formatted files and 56 strictly typed files |
| `docker compose config --quiet`, `docker compose exec -T redis redis-cli MODULE LIST` | Configuration valid, Search loaded. Real FLAT queries passed |
| `python -m alembic current`, `python -m alembic check` against the test database | `0004` at head, no drift |
| `python -m pytest -q` | 117 passed, 116 integration tests deselected |
| `python -m benchmarks.dataset`, `python -m benchmarks.evaluate "$env:FAQ_EVAL_MODEL"` | 1,120 pairs, 704 strings. Threshold 0.94, held-out precision 43/43, recall 43/192, 0/368 false accepts and 0/112 mandatory hits. No unlabelled accepts |
| `python -m pytest -q -s -m integration tests/integration/test_semantic.py -k real_held_out --tb=short` | Real CPU + Redis matched 560/560 offline decisions. Query p50/p95/p99 33.81/49.89/65.03 ms |
| `python -m pytest -q -s -m "integration or not integration" --cov=app --cov-report=term-missing --tb=short` | 233 passed, none skipped, 101.05 s, 95% combined statement and branch coverage. Each of three 100-request bursts produced one MISS and 99 COALESCED |

An additional local ASGI probe used normal lifespan startup, the real snapshot,
a temporary index prefix and a newly provisioned approved test tenant. The
README backup questions returned HTTP 200 MISS, EXACT_HIT and SEMANTIC_HIT
with one fake call. The test tenant and index were removed. The development
gateway and application database were left unchanged.

The gate applies only to this synthetic catalog. The low recall, small sample
and correlated phrasing limit confidence. Busy workers skip embedding, and
cancelled native CPU work can continue occupying the sole slot. The ordinary
CI path skips the optional replay without model files. No hosted CI, fresh
Compose gateway build, paid provider validation or sustained load run was
performed in Phase 3. Next recommended task is review and hosted CI before
merge, with independent labeling before any workload expansion.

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

See the [Phase 6 measurements](BENCHMARKS.md) and the
[Phase 3 quality evaluation](SEMANTIC_EVALUATION.md).

## Working log template (append after each milestone)

- Date / phase / commit:
- Files changed and rationale:
- Verified implementation and test commands/results:
- Measurements (environment, workload and artifact path):
- Risks / limitations / regressions:
- Next smallest task:

## Final V1 hardening checkpoint (2026-12-24)

- Preserved the working Phase 6 evidence. Reproduced saturation with the original source in an isolated Compose project. See `benchmarks/results/prehardening` (300 s) and `instrumented` (30 s diagnostic).
- Implemented Redis process fencing, provider pool retirement, bounded accounting batches, pending-key deletion handling, uncertain election handling and single-statement auth transactions. Validation and fresh performance evidence follow below.

- Isolated Redis fault probe passed a real pre-invalidation RDB reload
  with both exact and vector records present. The initial second server
  could not read the vector index without Search. The probe now loads it.
- The first combined suite passed 409/410. A Windows closed port timed
  out, correctly selecting safe 503 instead of the immediate disconnect
  path. The new TCP fixture checks both decisions independently. Its
  rerun and all three concurrent burst rounds passed without deadline
  changes. The previous HTTP cleanup test also now waits for each new
  connection instead of consuming a prior disposal signal.
- Runtime protocol `384c473a0c951ec85f50e807732959cbb7f52995dbe28a7abab66b51022c505d`.
  Resume a partial run with the alternating loop in `benchmarks/README.md`
  and the same output path `benchmarks/results/hardened` only on this setup.

- The first 417-test pass had a second election attempt in
  `test_lost_nx_rejection_rechecks_competing_owner`. Its injected dispatcher
  nested the competing SET, rejected SET and publication inside one
  command deadline. The replacement performs all three real operations
  with their individual unchanged budgets and injects lost delivery
  after checking rejection and publication. Both 44-case regression
  reruns passed, including six more 100-request bursts. The disposable
  crash, out-of-memory, pause and stale RDB probes passed again.
- The six sustained runs finished with zero drops from the writer and
  178,948 committed requests. One two-worker run completed all scheduled
  arrivals. The 30 ms p95 goal was missed in every run.
- Offline MiniLM reevaluation passed the pinned release gate on 1,120
  labels. Held out, 43/192 equivalents and 0/368 negatives were accepted.
  The separately timed model pass reported embedding p50/p95/p99 of
  15.32/23.16/32.26 ms. The original approved report remains unchanged.
- Reconstructed both earlier protocols in disposable copies and checked
  their expected failing reconciliations and matching source and trace hashes.


### Validation completed 25 December 2026

- **417 passed** in 127.07 s, including 255 unit, 118 integration and
  44 end-to-end cases with the real offline semantic replay. Combined
  statement and branch coverage was 95%. No skips. Ran
  `python -m pytest -q -m "integration or not integration" -p no:cacheprovider --cov=app --cov-report=term`
  with a separate temporary base directory and coverage file. Ruff lint,
  format check, strict mypy, pip check and Alembic check passed.
- Verified all 96 hardened checkpoints against the measured source and
  ordered traces. Regenerated all ten campaign reports from 222 raw runs
  in temporary directories. Published CSV and charts matched.
  Earlier artifacts without source hashes retain their original limitations.
- Built and smoked the isolated Compose project. PostgreSQL and Redis
  used ports 25432 and 26379, gateway 38000 and Grafana 33000. Redis
  reported automatic saves disabled, AOF off and noeviction. Readiness,
  Swagger and OpenAPI returned 200. Provisioning, models and fake chat
  succeeded. The HTTP smoke persisted 100 requests and one generation.
  Prometheus configuration and scraping, dashboard ratios, 20 panels and
  27 queries passed. The temporary project was stopped with volumes retained.
- Current evidence supports local demonstrations. A production service
  would need a separate availability and durability design, real-provider
  validation and dedicated-host load tests. Hosted CI remains unverified.
  No release commit, push, merge, deployment or Phase 7 work.
