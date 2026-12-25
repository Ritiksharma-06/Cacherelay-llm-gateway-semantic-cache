# CacheRelay V1 release review

## Final hardening disposition, 25 December 2026

**READY WITH DOCUMENTED LIMITATIONS** for local V1 use. The
[final validation](DEVELOPMENT_STATUS.md#validation-completed-25-december-2026)
passed 417 tests. Sustained latency and throughput goals remain open.

The earlier audit below is preserved with its original observations.
The [new campaign](BENCHMARKS.md) uses the final runtime and replaces
the earlier figures for current release claims.

| Finding | Disposition and evidence | Remaining boundary |
|---|---|---|
| H1 Redis rollback | Fixed for fresh processes. [Lua fencing](../app/cache/exact.py) and [real RDB reload](../benchmarks/faults.py) reject the old exact result and semantic candidate. | No live restoration, durable quotas or failover. |
| H2 HTTP retention | Fixed for gateway adapters. [Transport](../app/providers/http.py) retires failed pools. [Real TCP regressions](../tests/unit/test_providers.py) cover repeated stalls, cancellation, a surviving peer, collection and reuse. | Cleanup depends on cooperative I/O. Ambiguous delivery cannot authorize replay. |
| H3 Accounting | Fixed under measured load. [Bounded batches](../app/usage/store.py) replaced per-event transactions under backlog. 0/178,948 missing across six sustained trials. | A crash or prolonged outage can still lose events. Monitor drops and reconcile after drain. |
| M1 Coordination | Fixed for repeated lost snapshots and lookups. [Tests](../tests/integration/test_exact.py) cover live owner, publication and inconclusive recovery. Six C/D cold k6 bursts generated once each. | Best effort. The final observation of absence cannot prevent a later competing owner. |
| M2 Key deletion | Fixed for authenticated queued writes. [End-to-end test](../tests/e2e/test_gateway_e2e.py) deletes the key before insert and checks revocation, retained attempts and null actor. | Prefer revocation to retain attribution. Deleting a tenant removes its history. |
| M3 Capacity | Partially resolved. One-statement auth and batched accounting reduced observed contention. Two-worker warm hit p95 ranged from 32 to 53 ms. | No repeatable 100 RPS or 30 ms p95 claim. Repeat on a dedicated host before offering an SLO. |
| M4 Artifacts | Prepared for review. [Verifier](../benchmarks/verify.py) checks the measured source and traces. [Tests](../tests/unit/test_benchmarks.py) regenerate published outputs. | Include the untracked harness, reports, tests and results in a future approved commit. |
| L1 Repetitions | Three alternating one/two-worker pairs with distinct checkpoints. Reversed variant order in the second suite. | Shared desktop, grouped short repetitions and one fresh baseline limit causal claims. |

## Original Phase 6 review

23 December 2026 · Local working tree on `feat/benchmark-release`, base `ede3d7a`

This is a historical review. See the [hardening results](BENCHMARKS.md)
for the subsequent fixes and measurements.

**Original recommendation was to hold production release.** The local demo shows meaningful duplicate
suppression. The five-minute target and latency budget remain unmet.
A successful chat can outlive its usage record. The single-process run
lost nearly half its accounting events even with healthy dependencies.

## Findings and disposition

| Severity | Finding and root cause | Action and remaining risk |
|---|---|---|
| High | Initial Redis lookup replies could both time out before recording a miss. A caller with a key skipped the final read and could generate despite an active owner or valid publication. | Fixed in [single-flight](../app/coordination/singleflight.py). Recover with one validated read under the original deadline. No new election. Four [fault cases](../tests/integration/test_exact.py) failed before and passed after the fix. Persistent failures can still duplicate work. |
| High | At 100 offered RPS the single writer fell behind. The 1,024-event queue filled. 13,697 of 27,965 events dropped, including nine of eleven delivered generations. | Open. Preserve bounded, best-effort delivery. Exclude incomplete token and cost totals. Measure pool waits, commit latency and event-loop lag before proposing batching or a durable buffer. |
| High | A prewarm MISS and even a successful inference could precede a failed cache write. Original checkpoint names did not bind the measured code. | Fixed in [runner](../benchmarks/run.py) and [measurement](../benchmarks/measure.py). Check publication, indexing, attempts and persistence before timing. Bind new checkpoints to source, locks, trace and scenario. Replay verified below. Legacy runs retain weaker provenance. |
| Medium | A degraded BYPASS fell out of the eligible denominator. Missing counters could look like no provider work. A plausible 429 alone could hide the wrong admission split. | Fixed in [report](../benchmarks/report.py). Include 11 bypasses, reconcile live totals with HTTP and SQL, check quota counts, withhold unsupported savings and reject duplicate or mismatched runs. [Regression tests](../tests/unit/test_benchmarks.py) also regenerate the published tables. |
| Medium | Hit p95 exceeded target by 24 ms across two workers. Missed arrivals persisted even with zero HTTP failures. | Open. The matched SQL projection experiment did not improve median p95. No runtime optimization retained. |
| Medium | One uncached 100-VU burst had an authenticated 503 before generation. | Open. No corresponding cause in the original aggregate. Five diagnostic repetitions did not reproduce it. Exclude that pair from savings. |
| Medium | An end-to-end FAQ test stored its exact seed but the optional semantic write failed. The event counter does not identify the exception. | Intermittent. Added per-operation duration diagnostics and a [stalled publication fixture](../tests/integration/test_semantic.py). A failed optional write must preserve exact reuse without manufacturing a semantic hit. |
| Low | Grouped run order, shared desktop resources and sampled peaks limit attribution. | Keep campaigns separate. Repeat sustained runs with alternating order and a dedicated host before making capacity claims. |

No critical issue was confirmed by this review. Admission limits, lease
deadlines, eligibility rules and cost policy are unchanged. A confirmed
owner without a result still yields 503 after the recovery budget is spent.

## Updated comparison before the recovery fix

[Review data](../benchmarks/results/review/runs.csv) and [chart](../benchmarks/results/review/summary.md)
use two processes, a 50 ms deterministic fake, 32 VUs and 100 timed
requests at 20/s. Each row reports medians of three independent runs.
Times are client wall milliseconds. Prices are simulated generation USD
per 100 requests. All 12 mixed runs split 50/50.

| Warm mode | RPS | p50 / p95 / p99 | p95 range | Exact / semantic | Calls | Reduction vs A | USD |
|---|---:|---|---|---|---:|---:|---:|
| A off | 19.86 | 82 / 100 / 110.2 | 88–110 | 0 / 0 | 100 | baseline | 0.000857 |
| B exact | 19.86 | 87.5 / 121 / 132.1 | 94–411.4 | 25 / 0 | 75 | 25% | 0.000633 |
| C exact and single-flight | 19.88 | 84.5 / 101 / 106 | 98.1–116.1 | 25 / 0 | 75 | 25% | 0.000633 |
| D approved FAQ and C | 19.86 | 90.5 / 167.8 / 195.2 | 119–182.1 | 25 / 14 | 61 | 39% | 0.000472 |

All modes used the same seeded trace and 12 serial seeds. A stored none,
B and C each stored 12 exact entries, D stored 12 exact and 12 vector
entries. D saved 39 calls and USD 0.000385 of simulated generation.
Local inference and infrastructure costs remain unknown. The latency
spread, especially B's slowest repetition, precludes a speedup claim.

Three fresh cold C bursts each generated once. Coalesced / exact counts
were 99/0, 66/33 and 99/0. Late readers can see an already published
entry. The shared quota case admitted two of twelve and rejected ten.
Across 16 new checkpoints there were 1,512 HTTP requests, zero unexpected
errors, zero lost iterations and complete accounting. Reissuing the mixed
command skipped all 12 completed repetitions.

## Single-flight recovery checks

The original full run passed 397/398. In one burst an exhausted follower
found a live owner and returned `coordination_busy`. That 503 is consistent
with the recovery contract and fails the healthy-burst assertion. The
two focused repeats passed 23/23 and 21/23. The two failing bursts each
showed a degraded bypass, a stored result and two provider calls after
multiple Redis read errors. The aggregates cannot identify each caller's
exact interleaving.

Fault injection demonstrated that losing the first two lookup replies
could skip a valid publication or live owner. The new test covers both
outcomes plus invalidation and continuing outage. It passed 0/4 before
and 4/4 after the change. One final lookup can now reuse a validated
publication, or refuse to bypass an active owner. With neither valid key
nor usable Redis, single-flight remains best effort. Normal hits incur
no new Redis operation.

After the change both focused concurrency runs passed 23/23, including
six 100-request ASGI bursts. Three fresh two-process k6 bursts recorded
one generation and 100 persisted requests apiece. Coalesced / exact
counts were 89/10, 99/0 and 99/0. Client p95 was 984, 838.1 and
1,018.15 ms. These healthy bursts do not prove a latency improvement.

### Sustained single-worker replay

Both runs used warm C with 10 seeds, 32 VUs and 100 arrivals/s for five
minutes. Each row is a single trial. Only the replay verified all seed
stores and persisted counts before k6 started. The two campaigns ran
at different times on a shared host. Do not attribute the difference to
the recovery change or pair the new run with the older two-worker trial.

| Single worker | Completed / RPS | Client p50 / p95 / p99 ms | Exact / bypass | k6 dropped | HTTP errors | Persisted / lost | Write failures |
|---|---|---|---|---:|---:|---|---:|
| [Initial](../benchmarks/results/v1/exact-C-9495680c51cd.json) | 27,965 / 93.21 | 24 / 445 / 967 | 27,954 / 11 | 2,035 | 0 | 14,268 / 13,697 | 0 |
| [Recovery](../benchmarks/results/recovery/runs.csv) | 23,715 / 79.03 | 284 / 768 / 1,196.86 | 23,692 / 23 | 6,285 | 0 | 4,057 / 19,658 | 6 |

The replay lost **82.89%** of usage events. Only two of 23 provider
calls appeared in persisted attempts. Cost and savings remain unknown.
The queue was full at 231 of 275 samples, versus 202 of 289 originally.
The auth pool was full in nine samples versus two. Median sampled inflight
requests rose from 2 to 28. No sampled SQL lock waits or Redis evictions
appeared. Gateway CPU was 258.06 s and peak working set 100.64 MiB.
Redis CPU was 28.75 s. Mean snapshot / lookup took 12.26 / 12.80 ms,
with 66 / 58 errors. Hit-only p95 was 767 ms. The counters aggregate
drop reasons and the six write failures can include retries. They do
not identify the underlying database or scheduling fault.

## Evidence and limits

- The [original campaign](BENCHMARKS.md) contains 92 primary runs,
  67,566 HTTP requests, one unexpected failure, ten expected 429s and
  3,248 dropped iterations including k6 boundary effects. All 48 mixed
  comparisons used three repetitions per mode, temperature state and
  replica count. Legacy warm runs checked response status but lack the
  new per-seed aggregate publication evidence. Their timings remain
  historical observations. No raw JSON was backfilled.
- The deterministic trace uses seed 61223. k6 assigns iterations globally
  and alternates destination ports. New tenant and key scopes isolate
  each cold run. Background database rows and Redis allocations persist.
  A bypasses caching. B retains fenced publication but generates independently.
  B made 100 calls in each original cold burst. C made one. D adds real
  CPU inference and Redis FLAT to C. Warm exact requests skip inference.
- Achieved RPS uses HTTP count divided by actual k6 wall duration.
  Offered rate uses planned arrivals. Per-run k6 trends cover both
  destinations together. SQL uses percentile_cont over individual persisted
  records. No worker percentiles are averaged. Rate, percentile ordering,
  outcome totals, worker split and simulated pricing were checked against
  the checkpoints. k6 retained summaries, so reconstructing individual
  historical client samples is impossible. Lost usage biases SQL latency.
- Generation price is (input tokens + 3 × output tokens) / 1,000,000.
  Empty cost fields mean incomplete or unknown evidence. The price of a
  returned cached envelope never enters generation totals.
- The dev Compose stack ran separately on other volumes and ports. A
  review-time sample during regression testing showed 44% CPU for its
  gateway. There is no simultaneous per-container history to attribute
  specific tail events to it. Host process CPU and summed working sets
  exclude the database VM. PostgreSQL sessions and lock waits are sampled.
  Redis INFO deltas include drain work. One-second samples can miss peaks.
  No leak or single blocking event-loop operation was established.
- The [profiling experiment](BENCHMARKS.md#profiling-and-candidate-optimization)
  found auth and accounting more prominent than JSON decoding or logging.
  Each exact hit still checks identity, two quota scopes, epochs and a
  validated cache entry. Combining those reads needs a correctness review.
  Pool occupancy reached 7/7 with one worker and 5/7 with two. The SQL
  projection moved median p95 from 192 to 194.05 ms across three matched
  trials and dropped 18 arrivals in one trial. It remains excluded.

## Release criteria

PASS means the local criterion was exercised and met. FAIL means a
measured target was missed. PARTIAL means some criteria or coverage
remain open. NOT RUN identifies excluded checks. BLOCKED identifies
checks without the required local service or credentials.

| Requirement | Status | Evidence |
|---|---|---|
| NFR-01 correctness and security | PASS | Automated tenant, key, role, policy, revocation, epoch, input bounds, admission and redaction fixtures. No cross-scope or stale reuse observed. |
| NFR-02 failure isolation | PASS | Controlled outages, deadlines, cancellation, ambiguous delivery and fencing checks below. Some failures intentionally yield 503. |
| NFR-03 two-worker hit p95 ≤30 ms | FAIL | Five-minute warm C at 100 offered RPS recorded 21/54/142.25 ms client p50/p95/p99. All completions were exact hits. |
| NFR-04 precision ≥99%, zero mandatory false accepts | PASS | Approved FAQ catalog only. 43 correct accepts out of 43, no mandatory false positives. |
| NFR-05 bounded resources | PASS | Provider, inference, Redis and SQL pools, waiters, TTL, request size and writer queue are bounded. Reaching a limit can reject requests or lose usage. |
| NFR-06 100 RPS for 300 s | FAIL | Original runs reached 93.21 and 99.91 RPS. Two workers issued 29,976 of 30,000 planned requests. k6 reported 25 drops including a boundary iteration. |
| NFR-06 unexpected HTTP errors below 1% | PASS | Both original sustained runs recorded zero unexpected responses. Unissued arrivals are separate. |
| NFR-07 testability | PARTIAL | Local lint, typing, real stores and deterministic adapters exercised. Hosted CI and live generation remain unverified. |
| NFR-08 usage durability | PARTIAL | Idempotent transactions and bounded exhaustion verified. Observed loss rules out billing reliance at the tested load. |
| NFR-09 local operations | PASS | Fresh volumes, migrated schema, readiness, protected scrape and provisioned dashboard. Cached image layers. |
| Conditional duplicate-heavy reduction ≥50% | PASS | Original two-worker cold exact trace made ten calls versus 100, a 90% reduction. The mixed workload achieved 39%. |

The separate 400/s unique overload trial completed 813 requests at
153.42/s through drain, with p95 834 ms and 1,188 dropped iterations.
This point does not establish sustainable capacity.

## Semantic release evidence

The [dataset](SEMANTIC_EVALUATION.md) contains 1,120 labeled pairs and
704 distinct questions. The evaluator checks authored labels, disjoint
questions and disjoint topic groups (16 per half). It maximizes recall
on tuning data subject to the gate, using stricter thresholds for ties.
The selected 0.94 threshold and reviewed decision digest matched.
One-thread offline embedding p50/p95/p99 was 15.28/30.49/43.63 ms
in this review. Held-out precision was 43/43, recall 43/192 (22.40%),
false accepts 0/368 and mandatory false accepts 0/112. No unlabelled
accepts were found.

The real MiniLM and Redis replay checks all 560 held-out decisions with
one seed per fresh scope. The separate timed multi-seed negative trace
recorded zero semantic hits among 100 requests. The 14 semantic hits
in the mixed serving run measure reuse volume. They provide no independent
answer-quality estimate. Only reviewed local weights, a matching release,
tenant policy, caller opt-in and eligible catalog inputs enable reuse.
No threshold, guard or approval change was made. Small correlated samples
and synthetic labels limit generalization.

## Reliability and security

The [fault evidence](BENCHMARKS.md#fault-experiments) links each case
to the scripts or tests. All injected failures used dedicated loopback
services, disposable containers, controlled client transports or fixtures.

| Fault | Result | Observed boundary |
|---|---|---|
| Redis pause and recovery | PASS | Admission failed closed with bounded 503 and recovered after unpause. No upstream work on failed admission. |
| Redis memory pressure | PASS | Noeviction rejected a write and fenced publication. Admission recovered after restoring the cap and the previous entry survived. |
| PostgreSQL auth and writer outage | PASS | Rejected login and unavailable auth returned 503. Verified requests could complete while accounting retried three writes, dropped one bundle and recovered. |
| Primary outage and fallback | PASS | Controlled connect failure allowed approved fallback only. No fallback publication. Healthy cached primary responses remained usable after admission. |
| 429, provider timeout and circuit recovery | PASS | Bounded retry and deadline handling, one half-open probe and capacity recovery. Gateway quota returns 429 with Retry-After. |
| Embedding or index failure | PASS | Timeout, invalid dimensions, missing evidence and unavailable index preserved exact or provider paths. |
| Leader exit and ownership loss | PASS | Disposable worker exited during generation. Six followers produced one replacement after a shortened two-second lease. Replaced owners could neither publish nor remove a successor. |
| Concurrent invalidation | PASS | Tenant and model rotations fenced old publications. Recovery reads also reject invalidated entries. |
| Disconnect, cancellation and ambiguous delivery | PASS | Tasks released capacity, unsafe provider retries stopped and no retry obtained a new election budget. |
| Writer saturation | PARTIAL | Queue stayed bounded and losses were counted. Healthy-load loss remains a release risk. |

The automated suite covers credential revocation, tenant and key cache
isolation, admin-only usage and invalidation, logging markers, trace
redaction, metrics labels and the protected scrape. Audit logs for
invalidation include internal tenant and actor IDs. The review used
synthetic prompts. A working-tree marker scan supplements those fixtures.
It cannot establish that historical Git objects or all possible secrets
are clean.

## Phase completion

| Phase | Local result | Release limitation |
|---|---|---|
| 0 foundation | PASS | Clean-copy startup, health, migrations and dependency checks. No hosted build. |
| 1 baseline and admission | PASS | SDK contract, revocation, policy, tenant and key quota verified locally. |
| 2 exact cache and coordination | PARTIAL | TTL, invalidation, lease fencing and healthy coalescing verified. Repeat bursts exposed timeout-sensitive behavior. |
| 3 semantic cache | PASS | Closed FAQ workload only. General chat remains disabled. |
| 4 routing | PASS | Fake and controlled OpenAI/Ollama transports. Live adapters pending. |
| 5 accounting and observability | PARTIAL | Queries, idempotency, charts, local tracing and redaction verified. Loss at saturation remains open. |
| 6 benchmarks and release | PARTIAL | Local evidence and reproducibility checks available. V1 production targets remain open. |

**BLOCKED** — Live Ollama validation lacked a running service.
**NOT RUN** — Paid provider calls, hosted GitHub Actions, remote clone,
cold image downloads, production OTLP export and regional recovery.
No publication or Phase 7 work was performed.

## Validation history

- **PASS** for the final full suite. All 403 tests passed in 156.22 s,
  with no skips and 96% combined statement and branch coverage. JUnit
  reported 249 unit, 112 integration and 42 end-to-end cases, including
  the real 560-pair MiniLM and Redis replay. The final result does not
  erase the intermittent failures below.
- **PASS** for dependency consistency, Alembic upgrade and drift check,
  Ruff lint and format (92 files), and strict mypy (79 sources).
- **PASS** for `git diff --check`. A separate local check regenerated
  published CSV, Markdown and SVG files in temporary directories across
  seven campaigns. They matched the checked working-tree files. All
  124 run checkpoints passed rate, trend ordering and known generation
  price checks. New trace digests matched the generated inputs and
  recovery checkpoints matched the revised source digest. No credential
  marker, private request field in results or broken local file link was
  flagged in the working-tree scan.
- The initial 397/398 run and two failing focused bursts are recorded
  above. An intermediate 398/398 rerun crossed a source edit during
  execution and is excluded as release evidence.
- **FAIL** for the first post-fix suite, 401/402. The FAQ seed emitted
  `semantic_write_failed` even though exact storage succeeded. The next
  full run passed all 402 of those tests. Its new fault fixture intercepted
  the shared Redis dispatcher, so search could fail before reaching the
  intended write. The assertion caught the missing fault. Targeting
  `semantic_store` alone and asserting entry corrected the fixture.
  Two subsequent seven-case focused runs passed. No timeout or acceptance
  assertion was relaxed.
- **PASS** for the repeated Docker fault probes and the clean-copy smoke
  after the recovery change. Live and ready returned healthy. Both HTTP
  smokes saw one MISS, 99 EXACT_HIT and one generation across 100 stored
  requests. The manual probe observed MISS then EXACT_HIT, 204 for
  invalidation and three usage records. Promtool, the protected scrape,
  20 Grafana panels, 27 queries and log marker checks passed.

## Reproduction log

The [benchmark setup](../benchmarks/README.md) supplies dependency versions,
the model snapshot, database URLs and port assignments. The review used
project `cacherelayreview6`, PostgreSQL 25432, Redis 26379 and an offline
model. These commands ran in the Python 3.12 environment. Each pytest
invocation used a fresh temporary directory and coverage file.
The output directory under `$env:TEMP` already existed for this run.

```powershell
$env:CACHERELAY_TEST_ISOLATED = '1'
python -m alembic upgrade head
python -m alembic check
python -m pip check
python -m ruff check .
python -m ruff format --check .
python -m mypy
python -m benchmarks.evaluate "$env:FAQ_EVAL_MODEL" --output "$env:TEMP\cacheRelay6tools\review6.json"
python -m benchmarks.faults
$tmp = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
$env:COVERAGE_FILE = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
python -m pytest -q -m "integration or not integration" --basetemp=$tmp -p no:cacheprovider --tb=short -ra --cov=app --cov-report=term --junitxml="$env:TEMP\cacheRelay6tools\review6-verified.xml"
$tmp = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
python -m pytest -q -m integration -k "burst_100 or concurrent_two_replicas or leader_race or orphan_expiry or local_waiters or concurrent_read_timeouts or retry_rechecks_leader or http_disconnect or blocked_writer or recovery_does_not_bypass or follower_recovers_after_two" --basetemp=$tmp -p no:cacheprovider --tb=short --cov=app --cov-report=
$tmp = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
python -m pytest -q -m integration tests/integration/test_exact.py -k lost_initial_lookups --basetemp=$tmp -p no:cacheprovider --tb=short
$tmp = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
python -m pytest -q -m integration -k "faq_policy_and_reuse or semantic_store_timeout or failed_semantic_write or lost_initial_lookups" --basetemp=$tmp -p no:cacheprovider --tb=short --cov=app --cov-report=
```

Use fresh output directories to repeat the measured scenarios. The
retained pre-fix directory is `review`. Results for the revised
single-flight source use `recovery`. The original one-worker run is
the only primary cached case with degraded bypasses. The unchanged
healthy path supplies the historical mixed and scaling references.

```powershell
$out = 'benchmarks/results/local/review'
python -m benchmarks.run --output $out --workloads mixed --warm --replicas 2 --variants A B C D --repeat 3
python -m benchmarks.run --output $out --variants C --workloads quota --vus 12 --repeat 1
python -m benchmarks.run --output $out --variants C --workloads burst --vus 100 --latency 500 --repeat 3
python -m benchmarks.report $out
$out = 'benchmarks/results/local/recovery'
python -m benchmarks.run --output $out --variants C --workloads burst --vus 100 --latency 500 --repeat 3
python -m benchmarks.run --output $out --variants C --workloads exact --rate 100 --seconds 300 --warm --replicas 1 --repeat 1
python -m benchmarks.report $out
```

The [operations runbook](Operations.md#run-locally) supplies the
observability profile and ephemeral credentials. The smoke used clean
temporary copies from `git ls-files -co --exclude-standard`, no local
dotenv file, new project volumes and ports 35432, 36379, 38000 and 33000.
The checkout contains uncommitted files, so a clone of the base commit
alone would omit this work.

```powershell
docker compose config -q
docker compose up --build -d --wait --wait-timeout 180
docker compose exec -T gateway python -m alembic check
docker compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
Get-Content -Raw tests/e2e/compose_smoke.py | docker compose exec -T gateway python -
python tests/e2e/observability_smoke.py
docker compose stop
```

The first manual invalidation probe mistakenly included the chat-only
cache mode header and received 400. The corrected probe used admin
authorization alone. Exact requests, invalidation, usage and dashboard
checks completed in a fresh copy. Both clean-copy smoke passes exercised
provisioning, model access and a 100-request HTTP burst. The test checks
the response IDs, a single generation and committed usage for all 100.
