# Phase 7A.6.1 — Distributed coordination reliability

28 December 2026, local investigation on the existing working tree at `93c1161`.
See the [7A.5 failure history](PHASE7A5_REVIEW.md#failure-history-and-repeats)
and [per-burst measurements](PHASE7A6_1_BURSTS.jsonl).

## Decision

Keep the bounded gateway startup change. In the six covered, default-pool
host trials per variant, **34 cache command failures fell to zero**.
All 600 requests per variant succeeded, with one generation in each burst.
Median run HTTP p95 moved from 1,438 to 1,456 ms. These data support a
reduction in recovery work. They do not establish an HTTP speedup or a
change in the probability of a rare user-visible failure.

The specific cause of the earlier **96 deadlines and three busy responses**
remains open. No unforced run here returned either error. Blocking both
leader writes reproduced a similar cascade on demand. A controlled local
follow-up can proceed. Keep hosted readiness on hold.

Across **45 bursts**, 4,500 requests produced 3,906 HTTP successes,
594 deadline errors, zero busy responses, zero other errors and 45 fake
generation calls. All 594 deadlines came from the six forced stalls.

## Findings

1. **Cold checkout consumed the cache budget.** The original startup PING
   established one socket per replica. Concurrent admission and cache reads
   then grew both pools on the request path. In H01–03 and H07–09 there
   were 204 disconnected-socket validations, including reconnects. Median
   setup in H01–03 was 112, 126 and 157 ms. The probe recorded 23 failed
   connection setups inside 23 failed checkouts, with 11 failures in
   send/reply. The outer operations recorded 18 snapshot and 16 lookup
   failures. These are nested counts. Only four checkouts initially saw no
   available slot. H09 had five send/reply failures with send/reply itself
   taking at most 39.4 ms. A slow successful checkout can leave very little
   time to finish the command. The timer includes both.
2. **The client and Redis measure different intervals.** Across those runs
   Redis EVAL p99 bucket boundaries were 264–1,056 µs. The largest occupied
   EVAL bucket in any trial was 8,454 µs. The independent PING p95 ranged
   from 7.6 to 31.7 ms in the six baseline runs. Some individual PINGs
   exceeded 100 ms. Redis execution alone does not explain the observed
   checkout times. Server queueing, TCP, Docker forwarding, redis-py
   handshake round trips, the Python GIL and OS/VM scheduling still overlap.
   Neither EVAL timing nor subtracting two percentiles isolates network delay.
3. **Loop lag was real but poorly aligned with the worst checkout.**
   H07–09 had 150–260 ms maximum lag across the whole burst and only
   23–39 ms after checkouts began. H22 reached 436 ms overall and 15.5 ms
   after checkout started with zero command failures. H37 reached 648 ms
   before checkout and only 16 ms afterwards. Client and ASGI work on
   the same loop can distort the initial wave. No particular
   blocking call or host scheduling event was proven responsible.
4. **Queueing and polling have separate limits.** Read permits are acquired
   under the remaining request deadline before the 100 ms command timer.
   Default covered median run p95 queue time was 171 ms before and 162 ms
   after. Median run p95 auth checkout was 617 and 488 ms. Those stages
   still affect HTTP latency. With two connections the pool was initially
   full 219 and 215 times. H06 reached 95.3% host CPU, 407 MiB available,
   652 ms maximum checkout, 962 ms p95 permit wait and 11 command errors.
   Its three-second tail remains in the comparison. Host load confounds
   the apparent improvement under contention.
5. **No runaway follower polling observed.** The default covered candidate
   issued 600 snapshots, 1,247 lookups, 12 acquisition attempts and six
   publications and releases for 600 requests. Includes initial reads,
   leader checks, one local poller per fingerprint and revalidation after
   wakeup. The corresponding baseline totals were 634, 1,259, 12, six
   and six. Each admitted request also needs the two-bucket quota script.
   There is no evidence to justify skipping revalidation, increasing polling
   or sharing results in memory.
6. **Failed publication plus failed cleanup has a large blast radius.**
   H10–12 and H25–27 delayed only these two sends by 250 ms before dispatch
   inside the ordinary timer. Each leader returned its valid result. Redis
   retained a 15 s lease with no result and the 10 s request deadline
   expired first for 99 followers. Follower p95 medians were 9.52 and
   9.59 s. The tests deliberately failed their original HTTP assertions.
   This differs from losing an acknowledgement after a successful write.
   An already dispatched operation may commit. An expired or cancelled
   owner cannot safely delete a successor or unconditionally republish.
   No evidence of a leaked permit or orphaned local poller in recovery tests.

## Change and trade-offs

`app/core/lifespan.py` issues concurrent PINGs during gateway startup, capped
at the smallest of 16, configured Redis connections and in-flight request
capacity. Each probe and the database check share the existing absolute
health deadline. A task group joins all probes on cancellation. Any failed
probe fails startup through the existing sanitized health error. Readiness
and non-serving clients keep a single PING. This is eager establishment
of existing pool capacity. It adds startup traffic and idle sockets, and
a server with tight client limits can now refuse startup sooner. Budget
connections across simultaneously restarting replicas. No continuous
keepalive or guarantee against later reconnects was added.

The request path, Redis Lua, quota admission, TTL and generation validation,
ownership, compare-delete, cancellation and retry rules are unchanged.
A longer timeout would spend more of the same request deadline. More
connections would increase concurrent handshakes. Neither was needed.

## Environment and protocol

- Windows 11 Home Insider Preview, Ryzen 5 5500U, 12 logical CPUs, 7,706,104
  KiB visible RAM. Python 3.12.10, redis-py 8.2.1. Docker Desktop 4.74.0,
  Linux Engine 29.4.3 with 12 CPUs and 3.50 GiB VM RAM. Fresh Compose
  project `cr7a61test`, loopback PostgreSQL 17 on 25432 and Redis 8.12.2
  on 26379, pinned Compose images. Test database only. No paid calls.
- Redis single instance, 128 MiB noeviction, 384 MiB container limit,
  tmpfs, no AOF or scheduled snapshots, 10,000 max clients, one I/O
  thread, idle timeout off. No rejected connections or evictions observed.
  Per replica, one shared blocking Redis pool of 16, 2 s pool/connect/socket
  limits, zero redis-py retries. Four read permits. SQL identity pool 5+2,
  3 s checkout, separate accounting pool 2+0.
- Host uses the unchanged `test_burst_100`, two independent application
  lifespans in one process and event loop with HTTPX ASGI transport.
  A barrier releases 50 requests per replica. Fresh tenant and key per
  burst, exact opt-in, temperature zero, 60 s policy TTL, both burst
  limits 150, 64 requests and eight provider slots per replica. Fake
  delay 800 ms, provider timeout 5 s, request 10 s, outer test 15 s,
  cache 100 ms, leader reserve up to 100 ms, lease 15 s. One restart
  plus bounded read-only recovery. Polls jitter 40–100 ms with expiry
  adjustment. Actual calls counted at entry to FakeProvider.complete.
- Docker runs used a temporary instrumented launcher around the existing
  `tests/e2e/compose_smoke.py` with its assertions intact. One Linux
  container on the isolated network, Python 3.12.16, matching requirements
  lock, one Uvicorn worker and one separate ASGI process. Half the clients
  use HTTP over loopback. Same fake delay, request and provider settings,
  30 s TTL and the smoke's preliminary health, traffic and quota checks
  (2 of 12 admitted). Pooled timing samples from both processes, 100
  burst requests and one generation confirmed in PostgreSQL each time.
  Different warm state, OS, process topology, transport and coverage
  preclude attributing the host difference to Docker networking alone.
- Host groups ran baseline first then candidate. Docker order was BCCBBC.
  Idle means no deliberate contention. This was a shared laptop. Covered
  default-pool trials had mean host CPU by run of 21.6–59.8% baseline
  and 31.5–73.9% candidate, with minimum available RAM of 581 and
  671 MiB respectively. Sampled Redis peaks across these runs were
  15.65% CPU and 12.82 MiB, PostgreSQL 61.21% and 99.93 MiB.
  Windows system time deltas and available physical memory were sampled
  near 0.5 s intervals alongside streaming Docker stats. Docker values
  may repeat and lag short bursts. Container CPU uses 100% per core.
  Host CPU is machine-wide. Per-run resource summaries include only the
  two dependency containers and the host. Process CPU time is separate.
  Background work varied, including overlap with static checks around
  H28–30 (76–82% host CPU versus 25–45% in H13–15). No outliers removed.

## Matched results

Medians of per-burst p95, in ms. Errors count failed cache operations
including retries. Every trial made one upstream call.

| Group | Runs per variant | Successful HTTP B / C | Cache errors B / C | Checkout B / C | HTTP B / C |
|---|---:|---:|---:|---:|---:|
| Covered host, idle and review | 6 | 600 / 600 | 34 / 0 | 113.798 / 0.145 | 1438 / 1456 |
| Two connections and one read permit | 3 | 300 / 300 | 17 / 7 | 152.617 / 85.388 | 1748 / 1459 |
| Host without coverage | 3 | 300 / 300 | 7 / 0 | 71.091 / 0.218 | 1212 / 1419 |
| Forced write stalls | 3 | 3 / 3 | 62 / 45 | 42.305 / 0.188 | 10029 / 10066 |
| Docker smoke without coverage | 3 | 300 / 300 | 2 / 0 | 28.113 / 0.088 | 989 / 1006 |

## Every burst

B is baseline and C is candidate. The review group embeds the bursts in
the 34-case selection. Interrupted and full are supplemental suite runs.
Small uses two connections, bare omits coverage, stall injects the two
write delays. HTTP percentiles include errors, measured from POST through
response after each client leaves the barrier. Busy counts
`coordination_busy`, deadline counts `timeout`, other counts remaining
HTTP errors. Errors counts failed cache commands. Checkout, send/reply
and semaphore queue are p95 in ms. Full counts checkouts that initially
found the pool saturated. Lag is peak delay beyond a 20 ms timer. EVAL
is the Redis histogram bucket for p99 in microseconds.

| ID | Group | Sent | OK | Busy | Deadline | Other | Calls | HTTP p50 / p95 / p99 | Errors | Checkout | Full | Send | Queue | Lag max | EVAL p99 µs |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|
| H01 | B idle | 100 | 100 | 0 | 0 | 0 | 1 | 1316 / 1546 / 1597 | 4 | 104.498 | 1 | 34.976 | 152.959 | 331.358 | 1056 |
| H02 | B idle | 100 | 100 | 0 | 0 | 0 | 1 | 1636 / 1834 / 1868 | 7 | 121.547 | 0 | 35.896 | 298.005 | 217.261 | 264 |
| H03 | B idle | 100 | 100 | 0 | 0 | 0 | 1 | 1233 / 1410 / 1469 | 3 | 141.61 | 2 | 43.416 | 189.663 | 173.507 | 264 |
| H04 | B small | 100 | 100 | 0 | 0 | 0 | 1 | 1422 / 1662 / 1757 | 2 | 88.415 | 69 | 16.604 | 302.437 | 383.911 | 528 |
| H05 | B small | 100 | 100 | 0 | 0 | 0 | 1 | 1472 / 1748 / 1781 | 4 | 152.617 | 77 | 21.845 | 370.264 | 210.675 | 528 |
| H06 | B small | 100 | 100 | 0 | 0 | 0 | 1 | 2448 / 2997 / 3092 | 11 | 324.043 | 73 | 42.101 | 962.09 | 333.988 | 2113 |
| H07 | B review | 100 | 100 | 0 | 0 | 0 | 1 | 1350 / 1459 / 1502 | 8 | 106.05 | 0 | 33.368 | 189.277 | 209.788 | 528 |
| H08 | B review | 100 | 100 | 0 | 0 | 0 | 1 | 1230 / 1321 / 1343 | 7 | 125.681 | 1 | 42.736 | 128.03 | 150.164 | 264 |
| H09 | B review | 100 | 100 | 0 | 0 | 0 | 1 | 1290 / 1416 / 1430 | 5 | 96.272 | 0 | 27.68 | 151.893 | 259.944 | 264 |
| H10 | B stall | 100 | 1 | 0 | 99 | 0 | 1 | 10012 / 10030 / 10033 | 21 | 37.145 | 0 | 37.191 | 103.26 | 229.819 | 264 |
| H11 | B stall | 100 | 1 | 0 | 99 | 0 | 1 | 10012 / 10022 / 10028 | 24 | 46.41 | 0 | 25.114 | 88.183 | 149.725 | 264 |
| H12 | B stall | 100 | 1 | 0 | 99 | 0 | 1 | 10013 / 10029 / 10029 | 17 | 42.305 | 0 | 43.853 | 123.054 | 186.988 | 264 |
| H13 | B bare | 100 | 100 | 0 | 0 | 0 | 1 | 1087 / 1183 / 1194 | 0 | 71.091 | 0 | 19.446 | 61.274 | 123.806 | 264 |
| H14 | B bare | 100 | 100 | 0 | 0 | 0 | 1 | 1095 / 1212 / 1226 | 0 | 60.169 | 0 | 18.228 | 69.782 | 61.435 | 264 |
| H15 | B bare | 100 | 100 | 0 | 0 | 0 | 1 | 1124 / 1266 / 1278 | 7 | 95.047 | 0 | 26.722 | 162.616 | 138.84 | 264 |
| H16 | C idle | 100 | 100 | 0 | 0 | 0 | 1 | 1286 / 1441 / 1504 | 0 | 0.141 | 0 | 23.425 | 168.633 | 286.865 | 528 |
| H17 | C idle | 100 | 100 | 0 | 0 | 0 | 1 | 1322 / 1472 / 1484 | 0 | 0.148 | 0 | 28.942 | 124.249 | 184.162 | 264 |
| H18 | C idle | 100 | 100 | 0 | 0 | 0 | 1 | 1566 / 1742 / 1765 | 0 | 0.206 | 0 | 40.267 | 304.044 | 246.819 | 264 |
| H19 | C small | 100 | 100 | 0 | 0 | 0 | 1 | 1272 / 1469 / 1496 | 2 | 95.803 | 70 | 16.496 | 249.272 | 235.382 | 264 |
| H20 | C small | 100 | 100 | 0 | 0 | 0 | 1 | 1327 / 1459 / 1483 | 4 | 85.388 | 69 | 12.378 | 206.138 | 158.156 | 264 |
| H21 | C small | 100 | 100 | 0 | 0 | 0 | 1 | 1223 / 1383 / 1416 | 1 | 77.373 | 76 | 12.318 | 237.095 | 184.688 | 264 |
| H22 | C review | 100 | 100 | 0 | 0 | 0 | 1 | 1564 / 1723 / 1751 | 0 | 0.207 | 0 | 30.708 | 223.997 | 436.009 | 264 |
| H23 | C review | 100 | 100 | 0 | 0 | 0 | 1 | 1250 / 1353 / 1382 | 0 | 0.142 | 0 | 25.526 | 155.137 | 197.69 | 264 |
| H24 | C review | 100 | 100 | 0 | 0 | 0 | 1 | 1191 / 1286 / 1338 | 0 | 0.131 | 0 | 26.793 | 143.737 | 331.773 | 264 |
| H25 | C stall | 100 | 1 | 0 | 99 | 0 | 1 | 10002 / 10021 / 10033 | 15 | 0.188 | 0 | 21.278 | 66.529 | 242.862 | 264 |
| H26 | C stall | 100 | 1 | 0 | 99 | 0 | 1 | 10035 / 10066 / 10072 | 10 | 0.274 | 0 | 58.178 | 182.909 | 257.819 | 1056 |
| H27 | C stall | 100 | 1 | 0 | 99 | 0 | 1 | 10093 / 10111 / 10117 | 20 | 0.186 | 0 | 23.354 | 94.208 | 177.391 | 264 |
| H28 | C bare | 100 | 100 | 0 | 0 | 0 | 1 | 1283 / 1419 / 1430 | 0 | 0.241 | 0 | 45.96 | 121.006 | 174.338 | 4227 |
| H29 | C bare | 100 | 100 | 0 | 0 | 0 | 1 | 1308 / 1460 / 1480 | 0 | 0.136 | 0 | 28.876 | 77.641 | 232.965 | 528 |
| H30 | C bare | 100 | 100 | 0 | 0 | 0 | 1 | 1255 / 1381 / 1413 | 0 | 0.218 | 0 | 38.958 | 202.5 | 198.183 | 528 |
| H31 | C interrupted | 100 | 100 | 0 | 0 | 0 | 1 | 1467 / 1662 / 1686 | 0 | 0.22 | 0 | 42.339 | 189.658 | 396.96 | 264 |
| H32 | C interrupted | 100 | 100 | 0 | 0 | 0 | 1 | 1243 / 1441 / 1500 | 0 | 0.192 | 0 | 36.769 | 223.683 | 135.646 | 528 |
| H33 | C interrupted | 100 | 100 | 0 | 0 | 0 | 1 | 1170 / 1272 / 1301 | 0 | 0.13 | 0 | 21.467 | 130.815 | 251.965 | 264 |
| H34 | C full | 100 | 100 | 0 | 0 | 0 | 1 | 1323 / 1421 / 1458 | 0 | 0.151 | 0 | 29.056 | 117.362 | 183.496 | 264 |
| H35 | C full | 100 | 100 | 0 | 0 | 0 | 1 | 1220 / 1322 / 1343 | 0 | 0.174 | 0 | 34.849 | 128.752 | 137.228 | 264 |
| H36 | C full | 100 | 100 | 0 | 0 | 0 | 1 | 1468 / 1596 / 1620 | 0 | 0.213 | 0 | 45.624 | 175.423 | 234.345 | 264 |
| H37 | C full | 100 | 100 | 0 | 0 | 0 | 1 | 1332 / 1731 / 1804 | 0 | 0.164 | 0 | 27.76 | 223.364 | 647.58 | 264 |
| H38 | C full | 100 | 100 | 0 | 0 | 0 | 1 | 1256 / 1408 / 1428 | 0 | 0.159 | 0 | 30.827 | 238.332 | 145.518 | 264 |
| H39 | C full | 100 | 100 | 0 | 0 | 0 | 1 | 1241 / 1366 / 1378 | 0 | 0.143 | 0 | 23.934 | 102.784 | 147.66 | 264 |
| D1 | B docker | 100 | 100 | 0 | 0 | 0 | 1 | 938 / 1001 / 1012 | 1 | 32.481 | 0 | 13.947 | 35.248 | 74.398 | 1056 |
| D2 | C docker | 100 | 100 | 0 | 0 | 0 | 1 | 956 / 1037 / 1043 | 0 | 0.088 | 0 | 19.134 | 41.283 | 105.139 | 264 |
| D3 | C docker | 100 | 100 | 0 | 0 | 0 | 1 | 934 / 994 / 1009 | 0 | 0.088 | 0 | 15.109 | 36.932 | 55.898 | 264 |
| D4 | B docker | 100 | 100 | 0 | 0 | 0 | 1 | 930 / 985 / 996 | 0 | 0.114 | 0 | 11.735 | 41.882 | 66.864 | 264 |
| D5 | B docker | 100 | 100 | 0 | 0 | 0 | 1 | 929 / 989 / 1011 | 1 | 28.113 | 0 | 15.405 | 59.018 | 79.338 | 264 |
| D6 | C docker | 100 | 100 | 0 | 0 | 0 | 1 | 933 / 1006 / 1022 | 0 | 0.07 | 0 | 13.834 | 53.491 | 58.765 | 264 |

### Reading the measurements

The [JSON Lines file](PHASE7A6_1_BURSTS.jsonl) has one row per trial.
UTC start, pool size, fault flag and resource samples accompany counts.
Missing counters mean zero. Missing stages have no samples. Each `ms`
array is [count, p50, p95, p99, maximum], nearest rank. The generation
sample count is the actual invocation count. A successful leader response
does not imply a successful write. The `eval_us` map contains differences
of noncumulative bucket counts derived from Redis LATENCY HISTOGRAM.
It includes quota and other EVALs in the observation window, including
preliminary smoke checks on Docker. No slow-log command payloads were read.

The [opt-in probe](../benchmarks/coordination_probe.py) measures
`get_connection` (including validation or connection creation),
`ensure_connection` on connected and disconnected sockets separately,
and redis-py's send through parsed response. The latter includes local
scheduling and network time. Cancellations count as failures and propagate.
Operation times include checkout. `snapshot_total` includes the read queue.
Follower timing comes from the existing wait observation, including
rechecks and polls. One request can wait more than once. The 50 ms
independent PING sampler uses a separate thread and connection. It still
shares CPU and the GIL. Samples are capped at 4,096 per series, with no
overflow observed. No gateway telemetry or dependencies were added.
The probe uses redis-py 8.2.1 internals and records only fixed labels,
counts and timings.

H01–06 used an earlier probe revision. PING included fixture setup,
auth checkout included the history read and there was no separate
post-checkout-start lag series. Pool size and fault flags were added from
the run configuration. The startup probe count cap subsequently moved
inside the health check, with unchanged effective concurrency for all
tested configurations. Windows asyncio timer scheduling can run callbacks
early or late. The 100 ms configured timeout is unchanged. A measured
duration either side of 100 ms alone does not determine whether a command
failed.

## Reproduction

Use a fresh Compose project with available isolated ports. Run the
same commands in separate working copies with the probe present and
`app/core/lifespan.py` from `93c1161` or the candidate. Use the development
lock, no external provider or telemetry settings, and no concurrent tests
against those stores. Each pytest invocation below appends three rows to
`benchmarks/results/local/bursts.jsonl`. Record the variant and invocation
order alongside the rows.

```powershell
$env:POSTGRES_PORT = "25432"
$env:REDIS_PORT = "26379"
$env:CACHERELAY_TEST_ISOLATED = "1"
docker compose -p cr7a61test up -d --wait redis postgres
$probe = @("-p","no:cacheprovider","-p","benchmarks.coordination_probe","-m","integration","-q","--tb=short")
$coverage = @("--cov=app","--cov-report=")
$env:REDIS_MAX_CONNECTIONS = "16"
$env:BURST_STALL_WRITES = "0"
python -m pytest @probe @coverage tests/e2e -k burst_100
$env:REDIS_MAX_CONNECTIONS = "2"
python -m pytest @probe @coverage tests/e2e -k burst_100
$env:REDIS_MAX_CONNECTIONS = "16"
python -m pytest @probe @coverage -k "burst_100 or two_lost_snapshot_replies or concurrent_two_replicas or leader_race or orphan_expiry or local_waiters or concurrent_read_timeouts or retry_rechecks_leader or http_disconnect or blocked_writer or recovery_does_not_bypass or follower_recovers_after_two or faq_policy_and_reuse or semantic_store_timeout or failed_semantic_write or lost_initial_lookups"
# Deliberate negative control. Expect the HTTP success assertion to fail.
$env:BURST_STALL_WRITES = "1"
python -m pytest @probe @coverage tests/e2e -k burst_100
$env:BURST_STALL_WRITES = "0"
python -m pytest @probe tests/e2e -k burst_100
```

For the Docker control use the [two-process smoke](../tests/e2e/compose_smoke.py)
as in CI against disposable stores, with the settings above. The temporary
launcher used the cached 7A.5 runtime image with the current application
mounted read-only and selected the baseline or candidate lifespan module
per container. It attached the same timing wrappers in both processes,
started client timing only on exact POSTs and collected the worker samples
after 50 exact requests. The stock smoke reproduces the assertions and
counter deltas. The pytest plugin by itself covers the host topology.

## Validation and limits

- Initial baseline outside bursts, `tests/integration/test_exact.py` and
  `tests/e2e/test_gateway_e2e.py` with coverage, **113 passed, three
  deselected in 67.01 s**. Includes cancellation, disconnect, lost SET
  and NX replies, expiry, takeover, stale owners, invalidation, corruption,
  provider failures, bypass bounds, admission errors and cross-key isolation.
- Standalone covered host groups passed 3/3 in 14.21 s and 16.37 s
  (baseline idle and small), 12.09 s and 11.63 s (candidate). Review
  selections passed 34/34 in 25.09 and 25.37 s. Without coverage,
  3/3 in 7.62 and 10.78 s. Both injected stall groups failed 3/3
  as intended in 36.79 and 39.34 s. Docker passed 6/6.
- The four new bounded startup and partial-timeout checks failed on
  the baseline. The first candidate health run passed 9/9 in 0.61 s.
  Added gateway cancellation coverage and a two-connection Redis test
  that rejects new socket allocation, occupies both sockets, verifies
  a snapshot times out, then proves the pool and permit recover.
- H31–33 passed before the first full run was stopped during teardown
  of a simulated cache timeout. The probe had inadvertently extended
  the shared pytest monkeypatch fixture through cleanup. It now uses
  an independent patch context only around burst tests.
- H34–36 passed. That full run had **423 passed, one failed in 161.96 s**.
  `test_follower_recovers_after_two_lost_replies[unavailable]` returned
  the expected 503 with zero calls but observed three reads instead of
  four. One additional timeout could consume the shared restart earlier.
  No operation trace proves which command failed. Kept the assertion
  and added bounded failure counters to its output. The 81% coverage
  reading missed module initialization because pytest imported the probe
  early. Gateway imports now occur inside probe installation.
- H37–39 passed. Final model-enabled suite with coverage and the probe
  passed **424/424 in 143.62 s**, no skips, 95% combined coverage.
  JUnit counted 261 unit, 119 integration and 44 end-to-end tests.
  Ruff lint and format checks, strict mypy (83 files), pip check and
  scoped Git whitespace checks passed.
- A separate negative control delayed the **second snapshot reply**
  by 250 ms after real Redis execution in the unavailable follower case.
  It reproduced the three-read assertion failure in 1.14 s. Counters
  showed one snapshot failure, one follower, one read retry and one
  uncertain exit. The second election had spent its restart, so the
  third lookup was already the final read. This shows a sufficient
  condition for the failure. It does not identify the earlier timeout.
  Three subsequent unmodified selections covering follower recovery,
  lost snapshots, concurrent read timeouts and lost acquisition replies
  passed 12/12 each in 3.32, 4.03 and 3.42 s.

The full run used the pinned offline FAQ model described in
[Development Status](DEVELOPMENT_STATUS.md), isolated stores and
`python -m pytest -p no:cacheprovider -p benchmarks.coordination_probe -m "integration or not integration" --cov=app --cov-report=term -q`
with a fresh temporary directory and JUnit file.

**Phase 7A.6.2 can proceed locally when assigned.** Before hosting, repeat
on dedicated resources with independent workers and a separate load
generator. Correlate per-command client traces with VM scheduling and
transport timing, especially after socket recycling and during simultaneous
restarts. Pool warming does not prevent ambiguous writes, process loss,
late cancellation, lease expiry or duplicate execution. No live provider,
deployment, sustained throughput test or new production guarantee is
part of this phase.
