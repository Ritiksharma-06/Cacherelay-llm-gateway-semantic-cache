# CacheRelay local performance report

## Final V1 hardening campaign

24-25 December 2026. Compare the [original working tree](../benchmarks/results/prehardening/runs.csv),
[diagnostic](../benchmarks/results/instrumented/runs.csv) and
[hardened runs](../benchmarks/results/hardened/runs.csv). The initial
Phase 6 campaign below and [independent reruns](PHASE6_REVIEW.md) remain
historical evidence. Do not pool their timings.

### Acceptance and measurement

For healthy authenticated traffic require **zero dropped bundles** with
HTTP, per-process Prometheus request and acknowledged event counts equal
to the PostgreSQL request count after drain. Match generation dispatches,
successes and successful embeddings to their committed attempts. Warm
exact hits should have no attempts. This gate detects loss even when
HTTP succeeds. Scheduling misses never reached admission. Check k6
drops, errors, cache outcomes and latency separately. A missing record
makes aggregate token or cost claims unreliable. A crash can still lose
uncommitted events and counters.

Same laptop, Docker VM and lock files as the initial campaign below.
Only the isolated Redis and PostgreSQL containers ran during sustained
load. Redis used tmpfs, automatic snapshots off and AOF off. PostgreSQL
used a project-specific named volume. The k6 client and Uvicorn workers
ran on the Windows host. No separate proxy, CPU pinning, live model API
or tracing backend. Host applications and review tooling shared resources.
Fresh tenants isolate logical state. Tables and connection histories vary
as the campaign progresses. A single new baseline, three alternating
one/two-worker pairs and the earlier independent runs cannot establish
causal speedup or a production capacity guarantee.

The repeat uses variant C, 100 offered requests/s for 300 s, 32 fixed VUs,
ten prewarmed exact anchors, default cache deadlines and a deterministic
50 ms fake on miss. Each worker has 128 admission and generation permits.
Protocol SHA-256 over the measured runtime, locks and harness is
`384c473a0c951ec85f50e807732959cbb7f52995dbe28a7abab66b51022c505d`.
All warm exact runs use trace
`57e0d2547a7335cdb01418306725f31f715ea634e19fcebb8d7705a91cc55b42`.
See the [verification commands](../benchmarks/README.md#verifying-the-final-hardening-measurements)
and the per-configuration filenames. Repetition number is part of the
configuration. No failed repetition is replaced.

### Why accounting saturated

The unchanged single-worker code delivered 28,638/28,638 exact hits at
95.41 RPS, 443 ms p95, with 1,362 dropped iterations and no HTTP errors.
Only 10,386 events reached PostgreSQL. The queue filled to 1,024 and
18,252 bundles dropped without a write failure. The previous two severe
runs lost 13,697/27,965 and 19,658/23,715.

A separate 30 s instrumented singleton run lost 1,006/2,885. For the
1,879 dequeued bundles the mean queue wait was 15.715 s, checkout including
pre-ping 8.74 ms and inserts through commit 11.49 ms. The serial database
path alone averaged more than twice the 10 ms offered interval. Estimates
include drain. Authentication averaged 92.05 ms including 63.38 ms for
checkout. Mean event-loop sampling delay was about 1 ms. A separate [15 s profile](../benchmarks/results/exact-C-9b89e780effa.json)
at the same rate highlighted authentication, usage writes and transaction
cleanup. [Selected cProfile counters](../benchmarks/results/profile-prehardening.csv)
omit machine paths and binary state. Redis commands, JSON decoding and logging showed
smaller cumulative time. Coroutine timings overlap and profiler overhead
changes throughput. The diagnostic includes intermediate hardening changes
and cannot isolate their effect.

Keep one writer to reserve a connection for reporting. Drain up to 32
available events per transaction with no fill timer. Keep the queue size,
separate pools, FK checks, retries and unique IDs. Use statement autocommit
only for the read-only gateway identity pool, retaining pre-ping and a
fresh joined policy check for every request. Keep quota and live cache
validation on the critical path. Queue and database timings are aggregate
histogram sums divided by counts across replicas. Sampled peaks can miss
short spikes.

### Sustained results

Client exact-hit quantiles in milliseconds, rounded. The order was
1/2/1/2/1/2 processes. k6 can schedule an extra iteration near the end of
the arrival interval. Use its actual counts. One worker in repetition 2
has 30,001 issued plus dropped iterations.

| Workers | Rep | Completed | RPS | Scheduled drops | Unexpected | Hit p50 / p95 / p99 | Gateway p95 | Queue peak | Lost |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 29,345 | 97.815 | 655 | 0 | 16 / 250 / 561 | 221 | 13 | 0 |
| 2 | 1 | 29,928 | 99.757 | 72 | 2 | 13 / 32 / 102 | 28 | 9 | 0 |
| 1 | 2 | 29,863 | 99.539 | 138 | 0 | 16 / 128 / 283 | 112 | 10 | 0 |
| 2 | 2 | 29,949 | 99.823 | 51 | 0 | 18 / 53 / 246 | 45 | 11 | 0 |
| 1 | 3 | 29,863 | 99.537 | 137 | 0 | 21 / 226 / 370 | 199 | 10 | 0 |
| 2 | 3 | 30,000 | 99.998 | 0 | 0 | 16 / 36 / 75 | 32 | 9 | 0 |

HTTP, Prometheus and PostgreSQL agreed on **178,948 requests**, with
178,946 exact hits and no timed provider attempts. Warmups are excluded.
The two exceptions were 503 with BYPASS in the isolated database. The
worker recorded seven snapshot errors and two lookup errors during that
run. Aggregate counters cannot attribute the 503s conclusively. No
accounting write failures occurred. Client errors stayed below 1%, yet
only one run served all scheduled arrivals and none met 30 ms hit p95.
Two workers had median 99.823 RPS and 36 ms hit p95. Neither sustained
100 RPS nor the latency target is a repeatable achievement here.

| Workers | Rep | Mean batch | Queue ms | Writer checkout ms | Write ms | Auth checkout ms | Auth total ms | Loop delay ms |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 | 1.719 | 14.95 | 6.92 | 9.40 | 5.84 | 15.08 | 1.24 |
| 2 | 1 | 1.065 | 4.47 | 5.49 | 9.89 | 2.75 | 6.64 | 0.21 |
| 1 | 2 | 1.613 | 11.04 | 6.35 | 8.78 | 4.89 | 11.56 | 0.65 |
| 2 | 2 | 1.096 | 5.85 | 7.15 | 10.05 | 3.71 | 9.37 | 0.36 |
| 1 | 3 | 2.181 | 15.24 | 8.60 | 11.58 | 7.07 | 16.59 | 1.08 |
| 2 | 3 | 1.115 | 6.89 | 6.54 | 11.16 | 2.81 | 7.13 | 0.08 |

Queue wait is measured at dequeue. The one-worker mean fell from seconds
in the diagnostic to 11-16 ms. Two workers needed fewer events per batch.
With two processes Redis snapshot and lookup each averaged 2.1-3.3 ms,
combined gateway CPU was 309-373 seconds per five minutes and peak sampled
aggregate working set was 202-206 MiB. A single worker used 248-272 CPU
seconds and about 102 MiB. CPU, SQL and cache I/O all consume headroom.
Averages cannot identify the cause of each tail stall. No authentication,
admission or cache checks were skipped to improve these figures.

### Current mixed workloads

Each mode received the same seeded mix of 100 timed requests at 20/s with
a 50 ms fake provider. See [all cold and warm distributions](../benchmarks/results/hardened/summary.md).
For one worker the warm trace made 100 generation calls in each A run,
75 in each B and C run and 61, 62 and 61 in D. Median client p95 was 60,
66, 68.05 and 131.1 ms respectively. D had 25 exact hits in each run
and 14, 13 and 14 semantic hits. The middle run recorded one busy
embedding dispatch. The others encoded all 35 paraphrases. Warmup work
is excluded. The **38-39%** reduction measures fake generation attempts
relative to A. It omits local embedding expense and corresponds to
0.000373-0.000385 simulated generation USD per 100 requests, with
higher observed tail latency. Cold D made 61-64 calls on one worker.

Two processes ran D, C, B, A after the single-process A, B, C, D suite.
Each two-worker warm comparison had 100, 75, 75 and 61 calls respectively
in A through D, with median p95 of 77, 88, 90 and 110 ms. Cold D was
less stable. Repetition 3 reached 870.9 ms p95 and 65 calls, with six
busy embedding admissions, cache errors and a semantic search timeout.
The negative trace returned no semantic hits on 100 seeded cases.
The [fresh offline quality report](../benchmarks/results/quality-hardened.json)
retains the pinned decision fields and timing, omitting per-pair text.
It passed the release gate. The
quota check admitted two of twelve and returned ten expected 429s.

With 100 cold VUs split between two processes and a 500 ms fake, A and
B each generated 100 times per burst. C and D each generated once and
coalesced 99 followers in all three repetitions. D still saw 90-96 busy
embedding admissions per burst. The experiment measures duplicate
generation suppression under these conditions. It cannot guarantee
exactly-once execution during lease loss or partitions.

The five-second 400/s unique stress run completed 907 requests at 171.90
RPS with 648.4 ms p95, 1,094 dropped iterations, 907 committed generations
and zero HTTP errors. It saturated the 96-VU load configuration. Do not
infer sustainable capacity from the stress run.

Across [96 hardened checkpoints](../benchmarks/results/hardened/),
188,667 timed HTTP requests matched 188,667 acknowledged and committed
rows, 7,458 simulated generation calls matched committed generations and
772 successful embedding dispatches matched committed embeddings.
The 292 busy embedding admissions consumed no inference attempt. There
were two unexpected 503s, ten expected 429s and 2,147 dropped iterations
including the stress run. No write failures or dropped bundles were
observed. Regenerate the CSV and verify the release tree as described in
the [runbook](../benchmarks/README.md). The queue plot shows the first
sustained pair only. It has a fixed full-capacity axis.

## Initial Phase 6 campaign

23 December 2026 · baseline `ede3d7a` · [reproduction guide](../benchmarks/README.md)
· [per-run data](../benchmarks/results/v1/runs.csv)
· [sanitized checkpoints](../benchmarks/results/v1/)
· [mixed workload chart](../benchmarks/results/v1/summary.md)
· [V1 audit and separately timed reruns](PHASE6_REVIEW.md)

## Scope and reproducibility

This report describes the initial campaign. The [release review](PHASE6_REVIEW.md)
adds publication checks, the corrected hit denominator and a subsequent
[single-worker replay](PHASE6_REVIEW.md#sustained-single-worker-replay).
That run achieved 79.03 RPS with 19,658 dropped usage events. Its changed
single-flight recovery path and separate timing warrant distinct results.

Windows 11 Home Insider Preview, AMD Ryzen 5 5500U, 12 logical processors,
7,706,104 KiB visible RAM. Docker Desktop 4.74.0 with Linux engine 29.4.3
reported 12 CPUs and 3,759,362,048 bytes of RAM. Compose 5.1.3 ran
PostgreSQL 17.12 and Redis 8.12.2 with Search. The Redis container has
a 384 MiB limit, 128 MiB maxmemory and noeviction. PostgreSQL shares the
Docker VM budget. See [image digests](../compose.yaml). The existing
development stack remained separate. No dedicated CPU pinning, memory
reservation or quiet-host guarantee. The Windows desktop, editor, tooling,
load client, databases and servers shared the laptop.

Windows Python 3.12.10 ran one Uvicorn process per replica on different
loopback ports. k6 1.2.3 alternated them by global iteration number.
FastAPI 0.168.3, Uvicorn 0.58.0, Pydantic 2.14.4, SQLAlchemy 2.1.10,
asyncpg 0.32.0 and redis-py 8.2.1 are in the [runtime lock](../requirements.lock).
psutil 7.1.3 sampled process CPU and working set. The model used the
[optional CPU lock](../requirements-semantic.lock). No remote generation,
collector or dashboard scrapes ran in the timed path. Application metrics,
structured logging to a null stream and asynchronous accounting stayed on.

Each worker allowed 128 admitted requests and 128 fake attempts at a time,
16 Redis connections, four concurrent cache reads, five authentication
connections plus two overflow, two separate accounting connections and a
1,024-event writer queue. The larger admission and fake caps allow the
cold burst to reach generation on the uncached control. Quota still applies
at both tenant and key scopes. The benchmark changes no production defaults.

| Mode | Behavior |
|---|---|
| A | Caching off. Same body, tenant grants, authentication and Redis admission |
| B | Exact lookup. Misses generate independently. Only a fenced owner may publish |
| C | Exact cache with distributed single-flight and leader recheck |
| D | C with real local MiniLM and Redis FLAT for approved FAQ requests |

The [trace generator](../benchmarks/trace.py) uses seed 61223. Main comparisons
offer 100 requests at 20/s with 32 VUs over five seconds, repeated three
times per configuration. Cold scopes are new and warm scopes receive serial
seeds before counters start. The mix is 25% repeats, 35% catalog paraphrases
and 40% first-seen queries. The fake returns a one-token synthetic digest
and requests a 50 ms sleep, or 500 ms in bursts. Windows timer resolution
and scheduling make the measured provider interval variable, including
shorter sleeps. Seeds and HTTP bodies are identical across modes for a given
scenario. This is a small, synthetic, closed-set workload.

## Mixed traffic and estimated generation cost

Three repetitions per cell, 100 issued requests per repetition. Medians of
per-run measurements below. The [full table and chart](../benchmarks/results/v1/summary.md)
include both replica counts and p95 ranges. No mixed run had a dropped
arrival or HTTP error. Each two-process run split 50/50.

| Two processes | RPS | Client p50 / p95 / p99 ms | Exact / semantic hits | Calls | Reduction | Generation USD |
|---|---:|---|---|---:|---:|---:|
| Cold A | 19.85 | 75 / 91 / 96 | 0 / 0 | 100 | baseline | 0.000892 |
| Cold B | 19.86 | 77.5 / 97 / 99.1 | 25 / 0 | 75 | 25% | 0.000668 |
| Cold C | 19.87 | 83 / 98 / 108 | 25 / 0 | 75 | 25% | 0.000668 |
| Cold D | 19.84 | 84 / 123 / 226.5 | 25 / 14 | 61 | 39% | 0.000507 |
| Warm A | 19.88 | 75.5 / 85 / 91.1 | 0 / 0 | 100 | baseline | 0.000857 |
| Warm B | 19.85 | 82 / 95.2 / 102 | 25 / 0 | 75 | 25% | 0.000633 |
| Warm C | 19.81 | 86 / 104 / 111 | 25 / 0 | 75 | 25% | 0.000633 |
| Warm D | 19.84 | 82.5 / 111 / 122.1 | 25 / 14 | 61 | 39% | 0.000472 |

On one process, warm A/B/C/D also made 100/75/75/61 calls. Cold D made
62, 62 and 61 calls. Two cold runs each had two embedding capacity refusals.
With two processes, one cold run had two refusals and still produced 14
semantic hits. Each warm D run dispatched 35 embeddings. The two-worker
warm p95 ranged from 108 to 116 ms for D and 84 to 106.1 ms for A.
The extra lookup and inference work costs time even when fewer requests
reach the upstream. Single-flight offers little benefit when repeats arrive
after publication. A second process also adds no throughput opportunity
at a fixed offered rate that one process can already serve.

The [sim-v1 price table](../benchmarks/server.py) assigns fictional USD 1
per million input tokens and USD 3 per million output tokens. Only actual
attempts count. For example, warm A used 557 whitespace input tokens and
100 outputs versus 289 and 61 for D. The difference was USD 0.000385
per 100 timed requests. Cached response metadata adds no billable tokens.
The CSV lists embedding dispatches, successful inferences, token counts,
capacity refusals and unknown estimates separately. No local embedding
price was configured. Hardware, database, storage, electricity, preload
and warm-up costs are excluded. These figures cannot establish total cost
savings. Run order was grouped by mode, not randomized. Desktop load,
model residency and timing noise limit causal interpretation.

## Sustained exact hits and scaling

C, ten prewarmed questions, 32 VUs, 100 offered requests/s for 300 seconds
each. Single runs, two replicas first. Client wall time in ms includes
connection setup. The hit-only p95 is separate from the overall p95.

| Replicas | Completed by worker | RPS | p50 / p95 / p99 | Hit p95 | Exact / bypass | k6 dropped | HTTP errors | Persisted / lost |
|---:|---|---:|---|---:|---|---:|---:|---|
| 1 | 27,965 | 93.21 | 24 / 445 / 967 | 444 | 27,954 / 11 | 2,035 | 0 | 14,268 / 13,697 |
| 2 | 14,988 + 14,988 | 99.91 | 21 / 54 / 142.25 | 54 | 29,976 / 0 | 25 | 0 | 29,976 / 0 |

**NFR-03 missed.** The two-worker exact-hit p95 exceeded 30 ms.
**NFR-06 throughput target missed.** Unexpected errors were below 1% for issued
requests. Both runs exhausted the VU budget at least once. k6 counted one
boundary iteration beyond 30,000 slots on the two-worker run. Neither run
demonstrated all 30,000 completions. A closed-loop retry or counting
unissued requests as successes would hide overload.

![Measured accounting queue samples](../benchmarks/results/v1/queue.svg)

| Replicas | Gateway CPU seconds / peak summed MiB | Mean snapshot / lookup ms | Redis CPU seconds / end MiB | Peak checked out per auth pool | Peak PG sessions | Peak queue per worker |
|---:|---|---|---|---:|---:|---:|
| 1 | 256.22 / 102.63 | 4.83 / 5.07 | 25.45 / 2.45 | 7 | 9 | 1,024 |
| 2 | 371.69 / 204.51 | 2.31 / 2.46 | 26.71 / 2.45 | 5 | 16 | 218 |

The second process increased CPU and memory use and added another
independent writer. It reduced queue pressure. It did not establish linear
scaling. The single-process run reached its auth pool ceiling and logged
20 snapshot and 12 lookup errors. Eleven degraded bypasses led to eleven
successful fake generations, only two with persisted attempt rows.
No write failures were counted. Queue overflow accounts for the missing
bundles. The second run had one lookup error, no bypasses and no calls.
No PostgreSQL lock waits appeared in the sampled activity. Redis memory
stayed far below its cap. These observations suggest contention in the
gateway and database path. They cannot isolate server CPU from local
scheduling or network effects.

## Diagnostic traces and contention

Two replicas, 100 requests per row. Values in A / B / C / D order. These
individual diagnostics describe the offered mix, not capacity limits.

| Trace | Generation attempts | Client p95 ms | Generation USD in D |
|---|---|---|---:|
| Cold exact-heavy | 100 / 10 / 10 / 10 | 85.1 / 82.25 / 83.15 / 111 | 0.000089 |
| Cold unique | 100 / 100 / 100 / 100 | 88.05 / 91.05 / 104.15 / 95 | 0.000600 |
| Warm paraphrase-heavy | 100 / 100 / 100 / 71 | 82 / 91 / 105.15 / 114.1 | 0.000664 |
| Warm mandatory negatives | 100 / 100 / 100 / 100 | 91.2 / 96.05 / 110.05 / 164.4 | 0.000993 |

The duplicate-heavy example exceeded the conditional 50% call-reduction
goal with 90 exact hits. Mixed traffic did not. On one process D had
27 semantic hits on the paraphrase trace, versus 29 with two. Across the
two-replica negative trace D embedded all 100 questions with zero semantic
hits. Warm two-worker mixed D used 402 embedding tokens per run. Embedding
p95 ranged from 22.39 to 32.49 ms and mean semantic search from 6.11 to
7.09 ms. This small catalog provides little evidence for changing FLAT.

### Cold 100-VU bursts

Every VU sent one identical request. Both workers received 50 requests.
The rows show all three repetitions, with a new scope each time.

| Mode | Calls | Coalesced | Client p95 ms | Unexpected errors |
|---|---|---|---|---|
| A | 100, 99, 100 | 0, 0, 0 | 935, 814, 853.05 | 0, 1, 0 |
| B | 100, 100, 100 | 0, 0, 0 | 992.05, 1041.25, 983 | 0, 0, 0 |
| C | 1, 1, 1 | 99, 99, 99 | 810.05, 855, 767 | 0, 0, 0 |
| D | 1, 1, 1 | 99, 99, 99 | 873, 839, 912 | 0, 0, 0 |

The second A run had one authenticated 503 before generation, confirmed
in PostgreSQL. The precise cause remains unresolved. Only runs 1 and 3
support the paired 99% reduction versus A. Five [diagnostic repetitions](../benchmarks/results/diagnostic/runs.csv)
with response parsing enabled recorded 500 successful calls without a
recurrence. The B/C result isolates the
effect of coordinating concurrent misses. It is a healthy-case observation,
not an exactly-once promise. D also refused 98, 90 and 89 busy embedding
submissions. Its 2, 10 and 11 actual inferences illustrate that election
occurs after semantic lookup. The separate 12-VU quota case admitted two
requests across processes, one leader and one follower. Ten received
429 with Retry-After and no provider attempt. A [post-diagnostic recheck](../benchmarks/results/recheck/runs.csv)
reproduced this admission split.

### Controlled saturation

C, two workers, 96 VUs and 400 offered unique requests/s for five seconds.
k6 reported 1,188 dropped iterations including the boundary effect. The
workers completed 407 and 406 requests, 153.42 RPS through drain of HTTP
work, zero HTTP errors. Client p50/p95/p99 was 596/834/1,014.36 ms.
All 813 generated and persisted at USD 0.004878 simulated generation cost.
Peak observed generation overlap was 30, below even one worker's cap.
Provider p95 was 61.67 ms. Mean snapshot and lookup increased to 13.36
and 12.46 ms. Peak sampled writer depth reached 363. This is a saturated
client and gateway path, not a measurement of maximum sustainable RPS.

## Profiling and candidate optimization

A separate [cProfile pass](../benchmarks/results/exact-C-88f9596765cb.json)
offered 35/s for eight seconds to one warm C
worker. 280 requests completed at 35.00 RPS, zero unexpected errors. The
profile included ten seeds, startup and shutdown. Cumulative samples
attributed 4.00 s to authentication and 2.28 s to usage persistence, with
0.086 s in log emission and 0.029 s decoding JSON. Async tasks and greenlet
switches overlap, so these are diagnostic timings and cannot be added.
Each ordinary exact hit uses one fresh auth query, quota, generation
snapshot, validated lookup and one queued accounting transaction. Combining
Redis reads would require changing how the fingerprint binds live epochs.
Dropping auth checks, suppressing usage or raising timeouts would invalidate
the comparison.

The [experimental patch](../benchmarks/results/projection.patch) selected
only required auth columns and reused a bound statement. It retained a fresh
read for each request. Three sequential 15-second runs per version offered
100/s with 32 VUs on one warm C process. Values are in repetition order.

| Code | RPS | p95 ms | Peak writer depths | Dropped arrivals |
|---|---|---|---|---|
| [Original](../benchmarks/results/before/runs.csv) | 99.81, 99.95, 99.95 | 229.3, 124, 192 | 755, 642, 731 | 0, 0, 0 |
| [Projection](../benchmarks/results/after/runs.csv) | 99.94, 98.73, 99.39 | 194.05, 312.85, 99 | 746, 689, 594 | 0, 18, 0 |

Median p95 moved from 192 to 194.05 ms. All issued requests succeeded
and their accounting drained. The results do not justify retaining the
change. The production query is unchanged. To repeat in a disposable
checkout, use the sustained command with one replica, 15 seconds and
`--repeat 3`, first on the original, then after
`git apply benchmarks/results/projection.patch` in a separate output
directory. For further work instrument pool wait, transaction service time
and event-loop lag first. Batching writes changes the isolation and retry
unit and needs a separate design review.

## Semantic quality

The [Phase 3 evaluation](SEMANTIC_EVALUATION.md) was [repeated offline](../benchmarks/results/evaluation.json)
using all-MiniLM-L6-v2 revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`,
384 dimensions, one CPU inference worker per replica. The digest matched
the reviewed decisions. On 1,120 synthetic pairs with disjoint tuning
and held-out areas, the selected cosine threshold remained 0.94.
The 560 held-out pairs yielded 43/43 precision, 43/192 recall (22.40%),
0/368 false accepts and 0/112 mandatory false accepts. No unlabelled
accepts were found. Across 704 distinct strings offline embedding
p50/p95/p99 was 14.82/28.56/38.44 ms. The real Redis replay tests the
one-seed protocol. The small correlated sample meets NFR-04 only for the
reviewed catalog. A digest response cannot evaluate answer quality.

## Fault experiments

The [Docker probes](../benchmarks/faults.py) use only a disposable Redis.
The first launch reached the published port before startup completed. A
bounded PING readiness check fixed the harness race. All three probes then
passed. The remaining cases ran in the full suite using real isolated
PostgreSQL and Redis, deterministic failures and controlled HTTP transports.

| Experiment | Observed behavior and executable evidence |
|---|---|
| Primary connect outage | [Gateway tests](../tests/e2e/test_gateway_e2e.py) · `routing_outage_and_cache` observed two approved Ollama fallbacks via stub transport, no fallback publication, 503 without grants and a primary warm hit during the outage |
| Provider 429, deadlines and circuit recovery | [Router tests](../tests/unit/test_routing.py) · Retry-After and total budgets bounded attempts. Unsafe delivery stopped routing. One half-open probe was admitted and cancellation released capacity |
| Redis unavailable | Docker pause caused a bounded admission 503. Unpause restored admission. The gateway dependency test also verified no generation on admission failure |
| Noeviction pressure | Temporary maxmemory below resident data rejected both a write and fenced publication. Admission returned 503. Restoring the cap allowed admission and the previous cached value remained readable |
| PostgreSQL auth | A rejected database login and a closed loopback port returned 503 without generation. Restoring the authenticator returned 200 |
| Accounting failure | `accounting_database_failure_after_auth` kept the 200, recorded three failed writes and one exhausted drop, then persisted the next request. A row lock did not consume the auth pool |
| Embedding and search failures | [Semantic tests](../tests/integration/test_semantic.py) · timeout, invalid dimensions, version, quality gate and missing index degraded safely. Publication races and competing seeds were exercised |
| Leader process exit | A child exited inside generation with a shortened two-second lease. Six followers produced one replacement generation after expiry |
| Stale owner and invalidation | [Exact tests](../tests/integration/test_exact.py) · lease replacement, tenant and model rotation fenced late writers. The B control generated twice across a barrier and neither invalidated result became active |
| Isolation and security | Cross-key, tenant, role, revoked credential, history, cache, log, metric and trace tests passed. The quota test verified admission across independent processes |

The outage probes measure controlled failure behavior. Live vendor outages,
multi-region recovery and adversarial production workloads remain untested.

## Reading the evidence

[CSV](../benchmarks/results/v1/runs.csv) rows link by filename to per-run
JSON with k6 summaries, Prometheus deltas, sampled process and PostgreSQL
activity, Redis INFO boundaries and persisted request/attempt aggregates.
RPS uses k6 elapsed time through completion. Client latency uses millisecond
wall time around the POST. The HTTP series uses k6 request duration.
Gateway and attempt percentiles are from persisted records and can be biased
when the writer loses data. Cache means divide operation timer sums by counts
and include rechecks. Peak generation overlap uses persisted start times and
durations where available. Resource peaks are samples about one second apart
and can miss short excursions. Redis CPU covers the measurement through drain.

Hit rate divides exact plus semantic hits by successful opt-in requests,
including eligible requests that degraded to bypass. Thus the single-worker
sustained result is 27,954 / 27,965 (99.96%). A has no eligible denominator.
Coalesced followers are counted separately and included once in all-request
reuse. Attempts come from live provider counters. Delivered fake generations
are successful MISS plus BYPASS responses. Reduction equals one minus attempts
divided by matched A attempts. A lost iteration, error, negative acceptance
or unequal sample invalidates the savings comparison. Incomplete accounting
also suppresses the comparison, token totals and estimated spend. A blank cost means
insufficient evidence. Values include no real charges. One early five-second
pilot recorded 500 exact hits after ten seeds but failed to export due to an
ambiguous SQL status column. The corrected query qualifies the attempt status.
The incomplete pilot is excluded from comparisons.
