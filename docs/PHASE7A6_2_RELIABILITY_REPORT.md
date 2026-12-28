# Phase 7A.6.2 — Distributed coordination tail reliability

28 December 2026 · [Trial data](PHASE7A6_2_BURSTS.jsonl) · [Harness](../benchmarks/coordination_tail.py) · [Prior investigation](PHASE7A6_1_RELIABILITY_REPORT.md)

## Decision

Keep the Phase 7A.6.1 gateway implementation. The six unforced startup
and warm-pool trials served **600/600 requests with six provider calls**.
The Phase 7A.5 incident with 96 deadlines and three busy responses did
not recur without injection. The small sample and shared host leave its
original cause unresolved. Hosted readiness remains on hold.

The 33 bursts submitted 3,300 requests. PostgreSQL recorded all 3,300
request rows and 36 generation attempts, matching both workers' fake
provider counters in every trial. There were 3,003 HTTP successes, 297
deadlines, zero busy responses, zero other HTTP errors and zero transport
errors. All deadlines occurred with both writes blocked before dispatch.
Failed publication by itself accounted for the three extra generations.

## What changed under load

Each row covers three 100-client bursts. Latency is the median of the three
client p95 values, rounded to milliseconds. The first two conditions used
ordinary startup and healthy traffic. Later conditions deliberately changed
the available sockets or write behavior, except for the recovery check.

| Condition | HTTP successes | Calls | p95 ms | Observation |
| --- | ---: | ---: | ---: | --- |
| Simultaneous startup | 300 | 3 | 1182 | First traffic after both workers started. Each worker took 231–399 ms to start after the common signal. |
| Warm pool | 300 | 3 | 1188 | No new Redis connections during the burst. Checkout p95 was 0.10–0.17 ms. |
| Reconnect | 300 | 3 | 1354 | Each pair needed 28–31 disconnected-socket checks. Checkout p95 rose to 63–74 ms. |
| Contention | 300 | 3 | 1327 | One free socket per worker. Checkout p95 reached 242–439 ms. All 19 failed cache commands recovered. |
| Capacity restored | 300 | 3 | 1142 | Same workers, all sockets available, checkout p95 0.09–0.12 ms and zero command errors. |
| Publication blocked | 300 | 6 | 2174 | Release succeeded. A new leader generated and published. Each burst had two MISS and 98 COALESCED responses. |
| Publication reply lost | 300 | 3 | 1370 | Redis confirmed storage. Followers reused the entry. |
| Release blocked | 300 | 3 | 1312 | Entry present with a live lease, 13.79–13.97 s of lease TTL left at measurement. |
| Release reply lost | 300 | 3 | 1750 | Redis confirmed token-checked deletion. Lease absent at measurement. |
| Both replies lost | 300 | 3 | 1225 | Both writes applied. Redis held a valid entry and no lease. |
| Both writes blocked | 3 | 3 | 10214 | Every leader succeeded. Each burst returned 99 deadlines with no entry and 4.86–4.96 s left on the lease. |

### Interpretation

- **Checkout pressure was measurable.** Holding 15 of 16 sockets per
  worker produced 859 initially saturated checkouts. The 19 failed
  checkouts coincided with four failed snapshots and 15 failed lookups.
  These counts overlap. EVAL p99 stayed within 264–528 µs in those
  bursts. Read semaphore p95 ranged from 134 to 200 ms. The semaphore
  consumes the request deadline before the cache command timer starts.
  The shared pool also serves quota admission with its own timeout.
- **Reconnection had a scheduling tail.** Round one reached 345 ms
  maximum connection setup, 239 ms peak loop lag and 1,825 ms HTTP
  p95. The other two reconnect maxima were 77 and 88 ms. No cache
  command failed in any reconnect trial. Aggregate checkout includes
  admission. The longest connection cannot be attributed to a particular
  operation from these summaries.
- **Observed elapsed time can exceed an asyncio timeout.** Round three
  of release reply loss had 301 ms peak loop lag, a 319 ms lookup
  without a lookup error and 319 ms maximum send/reply. Its largest
  occupied Redis EVAL bucket was 2,113 µs. The 100 ms cancellation timer
  depends on the event loop running its callback. A ready operation can
  complete first. The same trial had the widest client start spread
  (157 ms). Round two of that condition reached 371 ms peak lag, only
  13 ms after checkout started. The higher HTTP p95 cannot be assigned
  solely to a lost release reply. These summaries do not establish a
  per-command causal link or isolate OS scheduling, transport and VM time.
- **Redis state determined recovery.** A missed acknowledgement was safe
  in these trials because the script had executed. When both sends failed,
  the 15 s live lease outlasted the 10 s request budget. Follower wait
  p95 reached 9.85–9.91 s. The second and third paired pre-dispatch
  trials also recorded 11 and nine failed lookups during the long wait.
  Cancellation at the request deadline can also count as a failed stage.
  The 7A.5 counters alone cannot establish whether either script executed.
- **No production change was justified.** A failed publication followed
  by successful release allows another request to lead under the documented
  best-effort contract. The original request performed one generation.
  Releasing on another owner's behalf, blindly retrying an ambiguous
  write or extending deadlines would introduce correctness or availability
  risks. Retained the 100 ms cache command setting, bounded recovery,
  generation fencing, token checks, atomic scripts and fail-closed admission.

## Protocol

Used the working-tree 7A.6.1 candidate including the concurrent startup
PINGs. Three rounds each spawned two fresh Uvicorn processes, bound to
separate ephemeral loopback ports. Both loaded before the parent signalled
startup. The parent was the independent HTTPX load generator. All 100
clients used real TCP HTTP, 50 per worker released from one barrier.
Client start spread was 17–157 ms. Startup timing excludes Python imports.
HTTP latency excludes gateway startup and includes connection establishment.

Windows shared host, Python 3.12.10, HTTPX 0.29.0, Uvicorn 0.58.0,
redis-py 8.2.1. A fresh Compose project on Docker Desktop Linux Engine
29.4.3 used PostgreSQL 17 on 25432 and Redis 8.12.2 on 26379.
Redis had a 128 MiB noeviction limit, one I/O thread and a 384 MiB
container cap. Docker shared 12 logical CPUs and 3.50 GiB VM memory.
Dedicated hardware and CPU reservations were unavailable. Processes
shared the laptop scheduler and Docker forwarding. The fixed condition
order and three repetitions limit inference about rare failures.

Each trial used a fresh synthetic tenant and key, 60 s exact policy,
temperature zero, key and tenant bursts of 150, 800 ms fake provider,
eight provider slots, 64 in-flight requests per worker, 5 s provider
timeout, and the original 10 s test request deadline. Each worker used a
16-connection Redis pool, four read permits and 2 s pool, connect and
socket limits. The gateway checked identity and quota on every request.

The warm burst followed startup traffic by one second. Reconnect closed
idle pool connections on both workers before the barrier. Contention
borrowed 15 connections per worker until responses completed. The next
fresh tenant verified recovery after returning those connections.
These tests exercised a controlled disconnect and capacity pressure.
A partition during an in-flight TCP exchange remains untested here.

Each write fault targeted the first matching command per worker. In the
recorded runs just one worker encountered each selected fault. Before
dispatch, a 250 ms sleep inside the command timeout prevented the send.
After execution, the wrapper obtained the actual Redis reply, counted
`stored` or a deletion of one key, then delayed delivery by 250 ms.
This simulates lost acknowledgements at the gateway boundary. The
connection had already returned to the pool. A real packet loss can
add socket teardown and reconnect costs. Redis PTTL was read on the
publishing worker after responses, followed by accounting drain and a
tenant-scoped count of committed requests and generation attempts.

## Per-trial record

Every row submitted 100. Busy is `coordination_busy`. Other includes
remaining HTTP and transport errors. HTTP percentiles include failures.
Timing columns use milliseconds except Redis EVAL, whose p99 bucket is
in microseconds. Lag is the maximum delay beyond a 20 ms timer. Queue,
checkout, disconnected-socket setup, send through parsed reply, publish
and release are p95 across the two workers. A dash means no samples.
Cache errors sum failed snapshot, lookup, acquire, publish and release
operations. Nested driver failures are counted separately in the data.

| Round | Condition | OK / busy / deadline / other | Calls | HTTP p50 / p95 / p99 | Lag max | Queue | Checkout | Connect | Send | EVAL µs | Publish | Release | Cache errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | startup | 100 / 0 / 0 / 0 | 1 | 1108 / 1157 / 1164 | 22.93 | 71.74 | 0.11 | - | 12.02 | 1056 | 3.14 | 2.00 | 0 |
| 1 | warm | 100 / 0 / 0 / 0 | 1 | 1143 / 1238 / 1258 | 21.48 | 142.79 | 0.13 | - | 15.79 | 528 | 3.89 | 3.57 | 0 |
| 1 | reconnect | 100 / 0 / 0 / 0 | 1 | 1735 / 1825 / 1856 | 238.71 | 126.94 | 74.23 | 81.66 | 20.15 | 528 | 2.64 | 3.21 | 0 |
| 1 | contention | 100 / 0 / 0 / 0 | 1 | 1237 / 1358 / 1370 | 29.87 | 199.82 | 439.06 | 62.63 | 11.47 | 528 | 3.21 | 2.66 | 9 |
| 1 | recovered | 100 / 0 / 0 / 0 | 1 | 1086 / 1147 / 1154 | 17.71 | 98.79 | 0.10 | - | 11.90 | 528 | 3.76 | 2.38 | 0 |
| 1 | publish_before | 100 / 0 / 0 / 0 | 2 | 2118 / 2174 / 2186 | 53.35 | 85.76 | 0.15 | - | 19.10 | 528 | 80.28 | 3.55 | 1 |
| 1 | publish_after | 100 / 0 / 0 / 0 | 1 | 1352 / 1483 / 1510 | 33.74 | 149.74 | 0.37 | - | 38.95 | 1056 | 123.33 | 3.21 | 1 |
| 1 | release_before | 100 / 0 / 0 / 0 | 1 | 1179 / 1247 / 1256 | 44.28 | 80.83 | 0.11 | - | 15.31 | 264 | 3.88 | 87.98 | 1 |
| 1 | release_after | 100 / 0 / 0 / 0 | 1 | 1151 / 1275 / 1294 | 183.75 | 144.72 | 0.18 | - | 21.53 | 528 | 3.77 | 87.32 | 1 |
| 1 | both_after | 100 / 0 / 0 / 0 | 1 | 1300 / 1405 / 1416 | 24.29 | 117.50 | 0.16 | - | 17.26 | 528 | 93.08 | 90.28 | 2 |
| 1 | both_before | 1 / 0 / 99 / 0 | 1 | 10225 / 10249 / 10252 | 55.51 | 38.56 | 0.12 | - | 13.11 | 528 | 92.13 | 91.43 | 2 |
| 2 | startup | 100 / 0 / 0 / 0 | 1 | 1703 / 1800 / 1810 | 32.58 | 137.15 | 0.20 | - | 21.72 | 4227 | 4.98 | 4.61 | 0 |
| 2 | warm | 100 / 0 / 0 / 0 | 1 | 1118 / 1188 / 1207 | 20.63 | 95.54 | 0.17 | - | 21.07 | 1056 | 5.01 | 3.56 | 0 |
| 2 | reconnect | 100 / 0 / 0 / 0 | 1 | 1307 / 1354 / 1364 | 139.84 | 65.74 | 63.14 | 73.65 | 19.58 | 264 | 3.23 | 2.31 | 0 |
| 2 | contention | 100 / 0 / 0 / 0 | 1 | 1086 / 1253 / 1283 | 25.79 | 173.96 | 347.18 | 49.38 | 7.29 | 264 | 2.18 | 2.16 | 9 |
| 2 | recovered | 100 / 0 / 0 / 0 | 1 | 1075 / 1142 / 1147 | 18.34 | 54.43 | 0.12 | - | 16.52 | 264 | 2.58 | 2.34 | 0 |
| 2 | publish_before | 100 / 0 / 0 / 0 | 2 | 2139 / 2226 / 2235 | 20.07 | 120.39 | 0.14 | - | 15.44 | 528 | 92.61 | 3.32 | 1 |
| 2 | publish_after | 100 / 0 / 0 / 0 | 1 | 1197 / 1289 / 1316 | 17.8 | 94.56 | 0.23 | - | 22.70 | 528 | 92.37 | 2.72 | 1 |
| 2 | release_before | 100 / 0 / 0 / 0 | 1 | 1303 / 1426 / 1431 | 25.25 | 117.43 | 0.17 | - | 19.47 | 528 | 3.80 | 117.76 | 1 |
| 2 | release_after | 100 / 0 / 0 / 0 | 1 | 1794 / 1886 / 1895 | 370.77 | 97.35 | 0.20 | - | 25.46 | 528 | 4.06 | 115.99 | 1 |
| 2 | both_after | 100 / 0 / 0 / 0 | 1 | 998 / 1172 / 1180 | 21.01 | 55.15 | 0.11 | - | 26.60 | 528 | 91.54 | 94.64 | 2 |
| 2 | both_before | 1 / 0 / 99 / 0 | 1 | 10189 / 10214 / 10217 | 21.61 | 44.98 | 0.17 | 23.79 | 17.82 | 528 | 92.41 | 94.47 | 13 |
| 3 | startup | 100 / 0 / 0 / 0 | 1 | 1135 / 1182 / 1198 | 31.82 | 68.37 | 0.11 | - | 11.59 | 528 | 4.07 | 2.21 | 0 |
| 3 | warm | 100 / 0 / 0 / 0 | 1 | 1046 / 1105 / 1108 | 23.65 | 87.58 | 0.10 | - | 11.40 | 264 | 2.81 | 2.43 | 0 |
| 3 | reconnect | 100 / 0 / 0 / 0 | 1 | 1183 / 1262 / 1271 | 84.85 | 136.97 | 70.06 | 85.79 | 20.00 | 528 | 4.08 | 2.98 | 0 |
| 3 | contention | 100 / 0 / 0 / 0 | 1 | 1254 / 1327 / 1335 | 24.82 | 134.05 | 241.60 | 62.15 | 6.71 | 264 | 2.20 | 1.65 | 1 |
| 3 | recovered | 100 / 0 / 0 / 0 | 1 | 991 / 1084 / 1093 | 29.94 | 40.79 | 0.09 | - | 11.50 | 264 | 2.57 | 2.21 | 0 |
| 3 | publish_before | 100 / 0 / 0 / 0 | 2 | 2031 / 2118 / 2126 | 24.73 | 120.32 | 0.16 | - | 17.09 | 528 | 92.51 | 3.71 | 1 |
| 3 | publish_after | 100 / 0 / 0 / 0 | 1 | 1283 / 1370 / 1383 | 30.55 | 169.54 | 0.16 | - | 17.09 | 528 | 122.43 | 39.74 | 1 |
| 3 | release_before | 100 / 0 / 0 / 0 | 1 | 1209 / 1312 / 1327 | 22.71 | 103.02 | 0.16 | - | 25.74 | 528 | 3.65 | 119.70 | 1 |
| 3 | release_after | 100 / 0 / 0 / 0 | 1 | 1577 / 1750 / 1770 | 300.89 | 163.19 | 0.18 | - | 18.20 | 528 | 7.42 | 109.55 | 1 |
| 3 | both_after | 100 / 0 / 0 / 0 | 1 | 1087 / 1225 / 1235 | 24.02 | 41.23 | 0.12 | - | 14.15 | 264 | 92.42 | 93.16 | 2 |
| 3 | both_before | 1 / 0 / 99 / 0 | 1 | 10128 / 10137 / 10140 | 25.15 | 23.63 | 0.12 | 28.11 | 11.99 | 264 | 95.38 | 100.20 | 11 |

The JSON Lines file stores nearest-rank [count, p50, p95, p99, maximum]
arrays for HTTP and each stage, per-worker calls, HTTP and cache counts,
failed stages, Redis state, accounting counts and Redis histogram deltas.
Missing counters are zero. `eval_us` includes quota and cache EVALs.
Server execution excludes queueing and the network. The driver send
timer excludes the injected delays, while publication and release
include them. No stage exceeded the 4,096-sample bound.

## Regression and reproduction

The new real-Redis test loses the second follower lookup reply and the
restart snapshot reply after each read executes. It asserts the precise
six-operation sequence with one final read, a two-second outer bound,
zero follower provider calls and an intact expiring foreign lease. With a
publication it returns COALESCED. With a live owner and no entry it returns
503 coordination_busy. The original four-read test retains its assertion.

| Validation | Result |
| --- | --- |
| Exact coordination, limiter, foundation and gateway integration selection | 125 passed, 3 deselected in 60.33 s. Includes expiry, cancellation, ownership loss, invalidation, quota enforcement and unavailable admission. The three same-loop bursts were excluded from this selection. |
| Mixed faults and lost lookup and snapshot replies repeated | 9 passed, 65 deselected in 2.78 s |
| Unit suite | 261 passed in 11.58 s |
| Ruff lint and formatting, strict mypy | Passed, 104 formatted files and 84 typed sources |

From the development environment, use a fresh project and free isolated
ports. The integration fixtures migrate the test database. The harness
appends to `benchmarks/results/local/coordination_tail.jsonl`. Use the
last 33 completed rows for a fresh campaign and retain any interrupted rows.

```powershell
$env:POSTGRES_PORT = "25432"
$env:REDIS_PORT = "26379"
$env:CACHERELAY_TEST_ISOLATED = "1"
docker compose -p cr7a62tail up -d --wait postgres redis
python -m pytest -p no:cacheprovider -q --tb=short -m integration tests/integration/test_exact.py tests/integration/test_limiter.py tests/integration/test_foundation.py tests/e2e/test_gateway_e2e.py -k "not burst_100"
python -m benchmarks.coordination_tail
python -m pytest -p no:cacheprovider -q --tb=short -m integration tests/integration/test_exact.py -k "lost_follower_lookup_then_lost_restart_snapshot or follower_recovers_after_two_lost_replies or two_lost_snapshot_replies"
python -m pytest -p no:cacheprovider -q tests/unit
docker compose -p cr7a62tail stop postgres redis
```

## Hosted-readiness checks still open

- Repeat on reserved resources with the generator on a separate host.
  Capture time-aligned worker scheduling, VM, TCP and Redis queue data,
  especially at reconnect and when cancellation timers run late.
- Verify simultaneous restart connection headroom at deployment scale
  and recovery through actual network interruption and process loss.
- Requalify the sustained 100 RPS and warm exact-hit p95 ≤30 ms targets
  with accounting reconciliation. Cold bursts cannot establish those targets.
- Complete the clean release and hosted CI checks, ingress and private
  telemetry verification, live provider qualification and optional encoder
  dependency review identified in the [release review](PHASE7A5_REVIEW.md).
