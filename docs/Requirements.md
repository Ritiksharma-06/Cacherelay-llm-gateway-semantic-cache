# Requirements — LLM Gateway & Semantic Caching Platform

Original V1 contract retained. Acceptance status reconciled 28 December 2026 through Phase 7A.6.3. See [Development Status](DEVELOPMENT_STATUS.md) for measurements, verification history and release gates.

## 1. Functional requirements and acceptance

| ID | Requirement | Acceptance criteria | Phase |
|---|---|---|---|
| FR-01 | OpenAI-style text API subset | POST /v1/chat/completions accepts validated model alias, ordered text messages, supported generation settings; returns documented compatible response/error envelope. Unsupported tools, vision, unknown settings or streaming in core v1 return a clear 400. Verify with official SDK integration test. | 1 |
| FR-02 | Auth and tenant isolation | API keys hashed at rest, identity resolved server-side; revoked/missing/invalid keys rejected. Scope cache, locks, rate limiting, usage, invalidation and policy by authenticated identity. Two tenants querying identical prompts cannot reuse one another's data. | 1 |
| FR-03 | Distributed admission rate limits | Atomic Redis token bucket for tenant and key; both checked/admitted as one operation, all admitted requests including hits count. Test concurrent calls (two replicas), refill, burst, 429 with Retry-After, Redis outage => 503. | 1 |
| FR-04 | Exact cache | Opt-in; canonical SHA-256 identity includes output-relevant request/context, route/model, authorization/cache scope, policy versions and cache generations. Hit skips embedding and generation; changed context/params do not collide. Never cache incomplete/errors or private requests by default. | 2 |
| FR-05 | TTL and invalidation | Bound TTL by trusted policy; explicit scoped invalidation rotates generation. Expired/stale entries cannot be reused; a concurrent writer using old generation cannot repopulate active namespace. TTL jitter must not exceed policy freshness. Test expiration and invalidation races. | 2 |
| FR-06 | Request coalescing | Exact cache-eligible misses coordinate using token-owned leases across workers; leader rechecks cache, followers wait with bound and jitter; crash/lease loss/cancellation recover without deleting successor's lease. Demonstrate 100 simultaneous equivalent requests across two replicas produce one generation in healthy test, not a universal guarantee. | 2 |
| FR-07 | Semantic cache | Only explicitly enabled, single-turn text FAQ requests with stable shared context and allowed deterministic settings. On exact miss, embed query and filter vector candidates by tenant/scope, route/provider/model, settings, prompt/workload, embedding and generation versions; revalidate metadata/TTL, threshold, safety guard; otherwise miss. Reuse response only when eligibility and quality gate pass. | 3 |
| FR-08 | Similarity evaluation | Use labeled paraphrases and hard negatives (negation, counts, units, names, version, permissions, different objectives), disjoint tuning/test groups, real embedding model, report sweep, precision/recall and mistakes. Semantic disabled until tested policy passes NFR-04. | 3 |
| FR-09 | Provider abstraction | Typed async interface; deterministic fake with configurable failures/latency, one real provider initially, second in Phase 4 (choose Ollama/OpenAI/Anthropic by existing availability); normalize usage, errors and responses; client provider URLs not accepted. | 1/4 |
| FR-10 | Routing/failover | Resolve alias to configured primary and capability-compatible explicitly approved alternatives; bounded deadline, retry budget, 429/5xx/connection failure classification and per-provider circuit breaker. Do not fail over invalid/auth requests, ambiguous delivery or after streaming bytes. Document actual model/provider. Do not store fallback response under primary cache identity. | 4 |
| FR-11 | Usage/cost | Record one request summary and separately each actual provider/embedding attempt with tokens when available, status, pricing version and estimated cost; cache hits have no generation usage billed by gateway. Distinguish output token metadata from billable usage; unknown billing remains unknown. Tenant-scoped admin query available. | 5 |
| FR-12 | Observability | Request IDs, structured sanitized logs, Prometheus metrics, Grafana latency/cache/provider/limit dashboard and OpenTelemetry spans. No prompts, credentials or tenant IDs in metrics labels. | 1–5 |
| FR-13 | Load/failure testing | Repeatable k6 workloads and fault injection, compare identical baselines, record environment, settings, distributions, resource usage and quality. Include two replicas; publish raw results and interpretation. | 6 |
| FR-14 | Streaming (optional) | SSE chat completion subset; no caching partial/canceled output, no fallback after first emitted byte. Initially bypass semantic and cache streaming; add exact replay with valid chunks only after independent tests. | 7 |

The V1 surface covers chat completions, model list, liveness/readiness, internal metrics, tenant-admin invalidation and tenant-admin usage. No management UI is required for V1. Protected calls have a gateway request ID and chat has a cache outcome. An omitted cache mode is always off. Reuse requires explicit caller opt-in and trusted policy approval. See [the API and access contracts](Architecture.md#3-api-contracts).

### Phase 2 acceptance fixtures

| Requirement | Executable evidence |
| --- | --- |
| FR-04, FR-02, FR-03 | `tests/unit/test_cache_identity.py` fixes the v1 digest and distinguishes history, text, parameters and trust boundaries. `tests/e2e/test_gateway_e2e.py` verifies policy opt-in, fresh envelopes, independent keys and tenants, revocation and admission on hits. |
| FR-05 | `tests/integration/test_exact.py` exercises real expiry, malformed values, generation loss, invalidation during lookup and stale writers. The gateway suite verifies independent model rotations, tenant rotation, denial, malformed provider responses and unavailable Redis. |
| FR-06 | `test_burst_100` repeats three times at the default cache timeout. `tests/e2e/compose_smoke.py` compares counters across two processes. Tests cover lost acquisition replies, owner replacement, orphan takeover, HTTP disconnect, cancellation, deadlines, concurrent read timeouts and persistent outages. |

See [Development Status](DEVELOPMENT_STATUS.md) for the observed results.
These functional tests do not measure sustained throughput or latency percentiles.

## 2. Non-functional requirements (acceptance, not reported results)

| ID | Requirement | Target / method |
|---|---|---|
| NFR-01 | Correctness & security | Zero tenant leaks, stale-generation reuse and cache-served mandatory hard negatives in automated fixtures; no secrets/raw prompts in logs/traces; payload bounds, least privilege, rate limits and auth checked even on hit. |
| NFR-02 | Availability & failure isolation | Provider/embedding/cache operations bounded by one request deadline; healthy cache may serve positive hits if provider unavailable, subject to admission/auth; semantic failure bypasses semantic; cache-only bypass requires healthy auth/limiter and a local concurrency cap, unresolved repeated coordination timeouts fail safely with 503; rate-limiter/auth store failure returns 503. Test timeout, crash, Redis unavailable and primary outage. |
| NFR-03 | Latency | Initial local mock workload goal warm exact-hit p95 <= 30 ms at 100 RPS across two replicas; report p50/p95/p99 and conditions. Separate Redis, embeddings, gateway overhead and provider time. Real-provider latency not controlled; report rather than assert. Any future target revision requires an explicit decision supported by baseline evidence. |
| NFR-04 | Semantic quality | Initial goal precision >= 99% on held-out eligible hits with representative dataset (target >= 1,000 labeled pairs including >= 100 hard negatives; report counts, confidence/sample limits, hard negative false acceptance and recall). Mandatory unacceptable negatives must produce zero served hits. If threshold cannot satisfy this, restrict scope or leave semantic disabled. A finite eval does not guarantee production correctness. |
| NFR-05 | Concurrency & resources | Bounded upstream/embedding concurrency, request/stream size, cache TTL and memory, finite pools and waiter counts. No unbounded tasks/queues. Two instances share rate decisions and single-flight state. |
| NFR-06 | Scaling | 1 vs 2 replicas at same trace and resources documented; target sustain 100 RPS for 5 min with <1% unexpected errors under healthy mock workload, predefined limits high enough for workload. Record actual capacity/bottleneck and expected vs unexpected errors. Do not promise linear scaling. |
| NFR-07 | Testability | Unit tests for hashing, eligibility, scores, rate math, routing, error mapping and cost; integration tests against real Redis/Postgres; end-to-end tests with fake and optional real provider; deterministic concurrency/failure tests, CI lint/type/test. No required paid provider calls in CI. |
| NFR-08 | Durability | Usage and identities persist in PostgreSQL. Unique event IDs protect duplicate accounting writes. For healthy nominal benchmark runs, require zero drops and match authenticated request and attempt counts to committed rows after drain. Best-effort usage delivery under DB outage must have bounded retry, metric and disclosed loss risk; no exactly-once billing promise or hard monetary budget in core. |
| NFR-09 | Operability | One documented local startup, no live secrets in repo, health/ready checks, migrations, pinned images, test data and repeatable report. Trace sampling and bounded labels. |

## 3. Benchmark and resume proof protocol

Use a fixed seed and versioned trace mixing 25% exact repeats / 35% eligible paraphrases / 40% unique or hard negatives as one candidate demo workload, plus separate exact-heavy and unique-heavy traces. Label intended duplicates and expected correct answer equivalence; reset cache between cold runs; prewarm and disclose for warm runs. Identical trace, payload lengths, model, seed/latency distribution, concurrency, replica count, load and duration per variant.

Variants: all caching off; exact only; exact + single-flight; exact + semantic + single-flight. Isolate the effect of coalescing with a cold burst. Compare 1 and 2 gateway replicas, use mock provider for reproducible load and a small separate real-provider validation and real-embedding evaluation. Try FLAT first; only compare HNSW when search latency/memory demands it. Never compare mock RPS to vendor production numbers.

Metrics:
- Cache lookup outcomes, hit rate = (exact hits + semantic hits) / eligible requests; also report fraction of all requests saved and coalesced followers separately (avoid double-counting).
- Provider attempts and actual successful generations; reduction % = (baseline provider calls - observed calls) / baseline calls * 100.
- p50/p95/p99 end-to-end and gateway-path latency; throughput, expected 429 vs unexpected errors, upstream concurrency, CPU/memory/Redis index size.
- Semantic precision = correct semantic hits / all semantic hits; recall = correctly reused eligible equivalents / all ground-truth eligible equivalents under a defined seeded cache. Report hard-negative false acceptances, threshold and label methodology.
- Estimated model cost: sum known per-attempt input/output tokens * versioned prices; estimate embedding usage independently; compare baseline minus observed model + embedding cost consistently. Include gateway/Redis/DB/embedding compute separately or explicitly omit them. Unknown real provider billing is not zero. No claim of full cost saving based solely on hit rate.

Example initial target, not a guarantee: reduce model calls at least 50% on the predefined duplicate-heavy trace if semantic quality passes and repeats occur after initial population; report misses/incorrect candidates honestly. Run at least three repetitions and publish scripts, CSV/raw summaries, charts, commands, machine specs, versions, dataset and caveats.

## 4. Explicit exclusions

No arbitrary client provider URLs or secrets forwarding, raw private prompt logging, global cross-tenant cache, uncontrolled semantic reuse for changing facts/tools/agent state, generic multi-modal/tool compatibility, payment-grade exact billing, multi-region durability, Kubernetes/Kafka/microservices or UI in v1. Provider prompt-prefix caching is a separate optimization from gateway response caching.

## 5. Current acceptance status

**Met** means verified within the stated scope. **Partially met** identifies
limited coverage or a subset of the original acceptance criteria. **Unmet**
marks a verified shortfall or missing implementation. **Not verified** marks
missing evidence for the stated environment. A local pass establishes only
the tested conditions.

| ID | Status | Evidence and remaining condition |
| --- | --- | --- |
| FR-01 | Met | Typed chat and model discovery, OpenAI SDK, stable errors, payload bounds and rejected unsupported options tested locally. |
| FR-02 | Met | Fresh PostgreSQL identity and policy, bearer digest verification, role and alias checks, cross-key and cross-tenant isolation, revocation and protected routes verified locally. |
| FR-03 | Met | Atomic tenant plus key quota via Redis Lua, refill/burst, concurrent admission, 429 and fail-closed outage fixtures. Quota state is transient on restart. |
| FR-04 | Met | Canonical digest fixtures, actual Redis exact replay and opt-in/authorization tests. Exact hits have no embedding or provider generation. |
| FR-05 | Met | TTL/expiry, malformed/stale data, tenant and model invalidation, Redis restart and in-flight generation fences tested. Already validated responses may finish. |
| FR-06 | Met | Healthy direct and local TLS two-worker bursts each showed a single provider dispatch. Crash, paired writes and ambiguous delivery can cause bounded failures or duplicate generation. Cause of the historical intermittent burst remains open. |
| FR-07 | Met for the approved catalog | Exact-first FAQ path, pinned local MiniLM, FLAT filtering and fresh candidate/response validation. Broader semantic reuse remains unapproved. |
| FR-08 | Met for the catalog protocol | Topic-disjoint labeled tuning/holdout, hard negatives, selected threshold 0.94, mistakes documented and 560 held-out decisions replayed against Redis. |
| FR-09 | Partially met | Typed fake/OpenAI/Ollama adapters and controlled transport tests exist. Actual live-provider qualification is unverified. |
| FR-10 | Met in local fixtures | Bounded attempts, classified delivery errors, capability-matched routing, per-worker breakers and cache isolation from fallbacks. Uncertain dispatch stops retries/failover. |
| FR-11 | Met with best-effort delivery | Durable committed request and attempt rows, paginated admin query, nullable costs and versioned estimates. Overflow and hard crash can lose queued bundles. |
| FR-12 | Met locally | Sanitized logs, generated IDs, private metrics, provisioned dashboard and sampled OTLP collection verified. Collector storage and hosted access are unverified. |
| FR-13 | Met for repeatable testing | Fixed k6 traces, one/two-worker runs, fault campaigns, raw checkpoints and reconciliation exist. Capacity acceptance is tracked separately. |
| FR-14 | Unmet, deferred | Optional SSE and completed-response replay remain outside the current release. |
| NFR-01 | Met in tested fixtures | Isolation, stale entry/lease fencing, mandatory negative tests and sensitive-marker checks passed. Hosted security has separate gates. |
| NFR-02 | Met with limits | Cache/provider failures, Redis and PostgreSQL interruption, cancellation, overdue replies and bounded failures tested. The original 7A.5 burst trigger remains unresolved. |
| NFR-03 | Unmet | Exact-hit p95 ≤30 ms at 100 RPS. Two of three direct two-worker runs met it (68/27/28 ms). Final TLS p95 was 61/299/191 ms. All p99s and conditions are in development status. |
| NFR-04 | Partially met | 1,120 labeled pairs total, with 560 held out. Observed holdout precision 43/43 and recall 43/192, with 0/368 hard and 0/112 mandatory false accepts. The approved FAQ gate passes; broader representativeness and a 99% population lower bound remain unverified. |
| NFR-05 | Met locally | Bounded payload, request/provider and embedding permits, pools, queues and wait counts verified. Additional replicas add shared-store pressure and local permits. |
| NFR-06 | Unmet | Full 100 RPS for 300 s is not repeatable. Two direct two-worker trials delivered 30,000 each. All final TLS trials had scheduling losses. All latest runs met the <1% issued-request error ceiling. |
| NFR-07 | Partially met | Unit, integration and E2E plus local checks passed. Hosted evidence for this revision and live adapters remains outstanding. CI needs no paid calls. |
| NFR-08 | Met within scope | Direct and final TLS warm work reconciled with zero loss. DB recovery and graceful shutdown passed. Tests also documented deliberate overflow and process-loss cases. Billing-grade durability was excluded. |
| NFR-09 | Partially met | Local startup, migrations, pinned runtime/image definitions, health and telemetry verified. Optional encoder distribution remains blocked and hosted operations remain unverified. |

### Post-V1 console and deployment

| ID | Acceptance criterion | Status |
| --- | --- | --- |
| UI-01 | Signed-out education, architecture, engineering deep dive, conceptual timelines, historical benchmarks and examples work with a closed gateway target, without automatic live calls. | Met locally. Production bundle and deep links exercised. |
| UI-02 | Member chat and session inspector, tenant-admin dashboard and scoped analytics, with explicit credential entry and user-initiated mutations. | Met locally. Recent usage is a bounded sample. Live circuit state, complete telemetry and stage trace lookup are outside the current browser contract. |
| UI-03 | Responsive layout, focus/keyboard behavior, reduced motion, two themes and automated accessibility scans. | Met in the Chrome/axe test matrix. Comprehensive assistive technology and cross-browser coverage remain unverified. |
| UI-04 | Historical measurements are field-allowlisted and distinguished from simulations and live data. | Met. The public projection verifies original protocol and content for 96 hardened checkpoints. It does not include the later direct or TLS campaigns. |
| DEP-01 | Reproduce migrations, health, private metrics, dashboard and restart behavior locally. | Met in Docker and local CI-equivalent checks. |
| DEP-02 | Verify two gateways behind TLS and a same-origin path allowlist, isolated tenant histories, protected operator routes, private traces and graceful drain. | Met on the loopback fixture. Its capacity gate failed. |
| DEP-03 | Public educational hosting serves all deep links over trusted HTTPS without exposing live demo credentials or operator endpoints. | Not verified on a hosted target. Local standalone build and closed-target evidence pass. |
| DEP-04 | Hosted checks for the exact release revision, authorized staging with trusted TLS and private services, repeatable capacity, migration and rollback rehearsal. | Not verified on staging. Local sustained capacity failed. |
| DEP-05 | Distributable optional encoder dependencies must clear advisory review and full catalog correctness replay. | Unmet for the tested pins. Torch 2.10.0 and Transformers 4.57.6 had recorded advisories. Default gateway image excludes the encoder. |

The illustrative ≥50% reduction was observed on the historical duplicate-heavy
exact trace (90%). The warm mixed workload saved 38–39% of calls with the FAQ
path and missed that illustrative value. Compare like workloads and include
embedding expense and quality limits when discussing savings.
[Benchmark evidence](BENCHMARKS.md) · [Semantic evidence](SEMANTIC_EVALUATION.md) ·
[Hardening verification](PHASE7A6_3_VERIFICATION.md)
