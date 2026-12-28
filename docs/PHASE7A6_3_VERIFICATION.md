# Phase 7A.6.3 reliability and release verification

28 December 2026 · Working tree over `93c11618131158c473af8fb6ebd42faff4403d38`.
The candidate includes existing uncommitted backend and console work.
No commit, push, merge, staging access, external deployment or paid inference.

**Local decision — go for the loopback fake-only demo. Hosted decision —
hold.** All functional regressions passed. The sustained performance
checks failed their acceptance thresholds. A real staging environment
was unavailable. [Checkpoint](HARDENING_CHECKPOINT.md)

## Redis coordination

**Fixed and verified — late replies.** All four new ready-result cases failed
before the change. A driver coroutine can resume with a result before asyncio
runs the cancellation callback. `ExactCache._command` now checks the same
monotonic end time before dispatch and after awaiting Redis. The end is
the earlier of the request or leader deadline and the 100 ms command budget.
Read-permit wait still consumes request time. This controls acceptance of
results. A stalled scheduler can still delay cancellation and HTTP completion.

The tests advance only the budget clock after real Redis execution. A late
lookup or SET NX reply enters bounded coordination recovery. A late write
raises cache unavailability even when Redis stored the entry or deleted
the lease. The four combinations of publication and release with lost
acknowledgements or no execution check Redis state, calls, blocked followers,
expiry and reuse. The existing four-read and six-operation assertions remain.
There is no new retry, lease extension, admission bypass or Lua change.

**Accepted limitation — duplicate work.** One failed send followed by
successful compare-delete lets a different request win. Each original
leader generated once. Successor generation is permitted by FR-06 and
the best-effort publication contract. When both sends fail, the live
15 s lease outlasts a 10 s request. Replaying an ambiguous write can
refresh TTL or cross an ownership change. Dropping another owner's lease
or passing an unvalidated response to local waiters would defeat fencing.
Prefer bounded failures here. Requiring single execution across failed
publication, crash and lost Redis state needs a product decision on
availability, a durable result or provider idempotency, and cost.

### Direct two-process experiment

The [starting campaign](PHASE7A6_3_BASELINE.jsonl) used the original harness.
33 bursts recorded 3,300 request rows and 37 calls. Publication blocked
once per worker produced 2, **3**, 2 calls. Round two blocked two different
leaders, recorded three MISS and committed three attempts. The final
harness uses an expiring cross-worker injection marker for this condition.
One [interrupted campaign](PHASE7A6_3_INTERRUPTED.jsonl) retained all ten
rows. Its release-after assertion detected two applied and two faulted
deletes despite one generation, two acquisitions and one failed lookup.
Cleanup also runs when an owner never generates. The harness now tracks
those cleanups separately and targets only the publisher's token.

The [final 42 bursts](PHASE7A6_3_BURSTS.jsonl) each passed explicit checks.
Each row below totals three independent 100-client barriers. Client p95 is
shown separately per run in ms, including failures. Calls are worker fake
counters, including the last counter sent by a dying process.

| Condition | HTTP 200 | Calls | p95 by round | State after responses |
|---|---:|---:|---|---|
| Startup | 300 | 3 | 1286 / 1175 / 1241 | Entry, no lease |
| Both gateways restarted | 300 | 3 | 1213 / 1544 / 1177 | Entry, no lease |
| Warm pool | 300 | 3 | 1208 / 1283 / 1392 | Entry, no lease |
| Disconnect idle sockets | 300 | 3 | 1192 / 1184 / 1355 | Entry, no lease |
| Hold 15 of 16 sockets each | 300 | 3 | 1313 / 1177 / 1112 | 826 saturated checkouts, entry, no lease |
| Capacity restored | 300 | 3 | 1183 / 1122 / 1084 | Entry, no lease |
| Block publication | 300 | 6 | 1978 / 2003 / 2041 | Replacement stored and released |
| Lose publication reply | 300 | 3 | 1190 / 1129 / 1383 | Entry, no lease |
| Block release | 300 | 3 | 1150 / 1091 / 1140 | Entry and live lease |
| Lose release reply | 300 | 3 | 1208 / 1157 / 1219 | Entry, no lease |
| Lose both replies | 300 | 3 | 1175 / 1167 / 1171 | Entry, no lease |
| Block both sends | 3 | 3 | 10183 / 10170 / 10135 | Empty, live lease, 297 HTTP 504 |
| Redis TCP cut | 300 | 3 | 1098 / 1214 / 1080 | Entry, no lease |
| Publisher process exit | 0 | 3 | 10090 / 10135 / 10137 | Empty, live lease, 150 disconnected and 150 HTTP 504 |

Across 4,200 submissions, 3,603 returned 200, 447 timed out with 504 and
150 lost the gateway connection. All 4,050 HTTP responses reconciled
with PostgreSQL. Three killed workers lost their 150 in-flight requests
and three completed attempts before enqueue. The other 42 of 45 attempts
committed. Each of 24 follow-up pairs used the original tenant and prompt
after fault removal and natural lease expiry. All 48 succeeded, including
six replacement calls followed by exact hits. Recovery DB counts in each
row include that burst. No timing series includes the recovery pair.

**Blocked — original trigger.** The Phase 7A.5 pattern of 96 deadlines
and three busy responses did not recur without injection. Paired send
failure reproduced a similar tail with no busy responses. Neither the
older counters nor these trials establish what executed during the original
incident. Closing causality requires a captured unforced incident with
aligned VM scheduling, network, Redis and per-command timing.

Each round started a Uvicorn pair, ran startup traffic, stopped both,
then signalled two fresh gateways together against the same stores.
The independent Windows HTTPX process split 100 clients 50/50. Each burst
used a new tenant, 60 s exact policy, temperature zero, 150 burst quotas,
800 ms fake, 8 provider slots, 64 requests per worker and 5 s provider
limit. Faults delayed dispatch or delivery by 250 ms. For TCP loss Redis
suppressed one reply, a separate socket verified the entry and Redis
closed only the publishing socket by ID. This exercises a real disconnect
with known execution. The crash hook exited before sending publication.
JSON timing arrays are count, p50, p95, p99 and max. EVAL buckets are µs.

## Direct sustained workload

Windows, Ryzen 5 5500U, 12 logical CPUs, Python 3.12.10, Docker Desktop
Linux engine 29.4.3 with 3.50 GiB VM memory, PostgreSQL 17 and Redis 8
with 128 MiB noeviction. Shared host and Docker forwarding, no reserved
CPU, existing development services left alone. The first pair overlapped
light review activity including dependency and image checks. The later
pairs ran without competing verification jobs. There is no causal
attribution of the tail to a particular background activity.

[All six checkpoints, CSV and queue chart](../benchmarks/results/phase7a63/)
use the documented alternating C workload with k6 1.2.3, ten prewarmed
anchors, 50 ms synthetic misses, 32 fixed VUs, 100/s for 300 s. No
warmup is in the table. RPS rounds to three decimals. A boundary
iteration can add one scheduling opportunity.

| Workers | Rep | Completed | RPS | Hit p50 / p95 / p99 ms | Dropped iterations | HTTP errors |
|---:|---:|---:|---:|---|---:|---:|
| 1 | 1 | 29795 | 99.313 | 14 / 181 / 383 | 206 | 0 |
| 2 | 1 | 29763 | 99.208 | 15 / 68 / 296.49 | 237 | 11 |
| 1 | 2 | 29703 | 99.010 | 14 / 258 / 405 | 297 | 0 |
| 2 | 2 | 30000 | 100.000 | 12 / 27 / 34 | 0 | 0 |
| 1 | 3 | 29934 | 99.774 | 13 / 123 / 262 | 67 | 0 |
| 2 | 3 | 30000 | 100.000 | 12 / 28 / 36 | 0 | 0 |

**Blocked — repeatable direct-host capacity.** Two of three paired
two-worker trials met both targets. All six met the error threshold below
1%. Strict replay and accounting verification matched 179,195 HTTP and
committed requests, 179,184 exact hits, zero timed attempts and zero
lost bundles. k6 dropped 807 iterations. The database showed 11 HTTP 503
responses recorded as BYPASS between 03:24:05.486 and 03:24:08.408 UTC,
378–1,432 ms. The same run counted 81 snapshot and 25 lookup errors,
95 coordination events and one accounting write failure with recovery.
The counts are consistent with exhausted recovery. The standard trace
does not retain response codes beyond HTTP status in the database, so it
cannot uniquely identify the dependency for each 503. No errors occurred
in the four subsequent direct trials. Require repeatable full delivery
and ≤30 ms p95 on the intended host with time-aligned diagnostics before
claiming general capacity. Keep the one-worker shortfall visible.

## Local deployment simulation

**Fixed and verified locally — ingress and operator isolation.** The
[verification overlay and commands](../docker/verification/README.md)
run two Linux gateway containers behind Nginx 1.30.9 with TLS and a
production Vite build. Only 127.0.0.1 port 38443 was published. No
provider credentials or remote inference. The local certificate was
verified by HTTPX and k6. Chrome accepted the test certificate for
the loopback target. Vite development and public staging were separate
from this experiment.

- Anonymous models, usage and chat returned 401. Two synthetic admins each
  received MISS then EXACT_HIT on identical input. Each history matched
  exactly its own HTTP IDs and one generation. Member denial was checked
  in Chrome. Metrics, invalidation, alternate queries and operator paths
  were blocked at the proxy. Each direct unauthenticated metrics read
  returned 403. Two setup errors in the probe were corrected. It originally
  supplied a chat-only header to usage and compared hyphenated UUIDs with
  hex strings. The corrected check compares both sets as canonical UUIDs.
- [Three independent 100-client bursts](PHASE7A6_3_TLS_BURSTS.jsonl)
  used an 800 ms fake and split 53/47, 51/49 and 50/50 across workers.
  Each returned 100 successes, one generation and 100 committed requests.
  PostgreSQL interruption preserved liveness, changed readiness to 503
  and denied both chats with 503 auth_unavailable. Both recovered chats
  returned exact hits. No test marker or key pattern matched the log scan.
- A table lock held one writer busy. Four queued events filled the test
  queue. Twelve full-queue drops plus six commits reconciled all 18 hits,
  including the post-recovery hit. In a separate shutdown test the peer
  received a stop signal with an event pending. Releasing the lock after
  1.518 s allowed persistence and clean exit 0. The normal queue size
  was restored for capacity tests. **Accepted limitation** — a deliberate
  overflow or a hard crash can lose events. This is unsuitable for billing.
- The private OpenTelemetry Collector 0.167.0 received OTLP over HTTP.
  Its summary exporter counted 694 spans in 74 batches before the pressure
  tests and 8,935 in 901 batches during the final load window. This
  verifies collection, without claiming durable trace storage. The separate
  local CI observability profile passed authenticated scraping, promtool
  config and rule checks and 20 provisioned Grafana panels with 27 queries.

### Linux TLS performance

Same trace, prewarm, 32 VUs, 100/s, 300 s and 50 ms fake as direct C.
These runs use Linux k6 in a separate container, TLS, the proxy, 5%
trace sampling, and error classification with response parsing. Each
worker has 128 request and provider permits. Do not pool the two protocols.
The recorded protocol field covers the common benchmark sources. The
overlay and ingress runner are separate files. The runner enforces a
strict local gate including zero scheduling drops and zero HTTP errors.

| Campaign | Rep | k6 requests | RPS | Hit p50 / p95 / p99 ms | Scheduling drops | Errors | DB rows |
|---|---:|---:|---:|---|---:|---:|---:|
| [Initial](PHASE7A6_3_TLS_INITIAL.jsonl) | 1 | 29842 | 99.481 | 8 / 41 / 256.59 | 159 | 0 | 29842 |
| Initial | 2 | 29221 | 97.426 | 9 / 133 / 729.82 | 780 | 2 | 29219 |
| Initial | 3 | 29659 | 98.879 | 10 / 125 / 447 | 342 | 2 | 29657 |
| [Final](PHASE7A6_3_TLS_FINAL.jsonl) | 1 | 29857 | 99.534 | 10 / 61 / 145 | 143 | 0 | 29857 |
| Final | 2 | 28879 | 96.252 | 12 / 299 / 817.23 | 1121 | 1 | 28879 |
| Final | 3 | 29477 | 98.259 | 12 / 191 / 530 | 524 | 0 | 29477 |

**Fixed and verified in the simulation — upstream connection reuse.**
The four missing initial requests coincided with three upstream resets
and one premature close before response headers. Neither gateway recorded
these requests. The proxy retained idle upstream sockets longer than
Uvicorn's five-second keepalive. Nginx now retires them after one second.
No POST replay was enabled. Config validation and the protected route
suite passed after reload. No proxy errors recurred across the three
matched repeats. The observations support the mitigation but do not
prove the precise socket race.

**Blocked — sustained performance.** Both campaigns exited nonzero.
All six trials missed the latency and delivery goals. All were under
1% HTTP errors. The three final trials reconciled 88,213 HTTP requests
with both worker totals, acknowledged writes and PostgreSQL. There were
88,212 exact hits, no timed provider attempts and no lost accounting.
The only error was `coordination_busy` at 08:36:49.688 UTC, recorded as
503 BYPASS after 912 ms. The second trial recorded 20 snapshot and ten
lookup errors, aggregate loop lag of 16.55 and 19.53 seconds per worker,
four accounting write failures followed by recovery and 1,121 scheduling
drops. Redis reported zero evictions or rejected connections. Neither
gateway restarted or was OOM-killed. Bounded coordination exhaustion
explains the 503. The timing evidence cannot isolate the underlying
scheduling or transport stall. Increasing deadlines or allowing blind
generation would change the contract. No threshold or retry limit changed.

## Regression and release gates

| Item | Disposition and evidence |
|---|---|
| Baseline and regressions | **Fixed and verified.** Windows shared pytest temp permissions initially caused 57 fixture errors and the wrong isolated port selection caused 74 setup errors. Fresh per-run temp directories and the repository's fixed isolated ports yielded 261 unit and 74 exact tests before editing. The eight new cases passed after the production fix. All 82 exact cases passed. |
| Final offline suite | **Fixed and verified.** First covered run had 432 passes and two late semantic tests failing because the new command start used real time while the fixture advanced its deadline clock. Synchronizing the test clocks retained all assertions. Targeted rerun passed 19/19. Final run passed 434/434 in 164.82 s with 95% coverage, including the pinned local MiniLM replay and all original lost-reply and burst cases. |
| Static checks and local CI | **Fixed and verified.** Ruff lint and format, pip check, clean development lock install and strict non-incremental mypy over 86 clean-copy sources passed. A permissions error in an old ignored pytest folder blocked in-place recursive mypy. The check used an isolated copy of tracked plus untracked source with the last test change synced. Alembic drift check, image pip check, Compose HTTP smoke (100/100, one call), Redis and PostgreSQL liveness, readiness and recovery passed. No Git changes staged. |
| Historical projection | **Fixed and verified.** All five original exporter cases initially failed because the current runtime digest differs from the measured revision. A Git archive of the base commit independently verified all 96 original checkpoints and accounting. The exporter pins that protocol and checks the complete checkpoint content digest. All six cases, including altered numeric latency rejection, and the unchanged projection check passed. Current direct checkpoints separately passed strict verification. |
| Console | **Fixed and verified.** Clean npm install, audit with zero findings, ESLint, Prettier, TypeScript, production build and 41 Vitest cases passed. Chrome passed 32 over HTTPS with five environment-specific skips, five closed-target cases and four additional development or FAQ cases. All 37 distinct cases passed, including route accessibility and tenant permissions. |
| Optional encoder | **Blocked for distribution.** [PyPI metadata for 79 pins](PHASE7A6_3_DEPENDENCIES.json) contained two active entries on torch 2.10.0 and twelve on transformers 4.57.6, including overlaps. See [Torch scripting](https://github.com/advisories/GHSA-rrmf-rvhw-rf47) and [Transformers model loading](https://github.com/advisories/GHSA-29pf-2h5f-8g72). No other queried pins had entries. The offline fixture uses digest-checked local files and safetensors. Keep the optional stack out of the default image pending compatible patched pins, fresh advisory review and full quality replay. |
| Clean hosted CI | **Blocked.** The working tree includes unpublished files. A clean local copy cannot establish a hosted workflow result. Need the complete authorized release revision and successful hosted checks for that exact revision. |
| Phase 8 staging | **Blocked.** No staging endpoint, reserved capacity or hosted telemetry backend exists. Need real ingress and certificate validation, network isolation, access controls, durable telemetry, replica headroom under restart and matched load from an independent host with aligned diagnostics. Live provider qualification is outside the fake-only scope and requires an authorized endpoint, credentials and approval for any paid calls. |

### Reproduction

Use the [isolated benchmark setup](../benchmarks/README.md) on ports
25432 and 26379. Run `python -m benchmarks.coordination_tail` with
assertions enabled and the isolated flag set. For direct k6 use the
documented alternating warm exact C loop and a new output directory.
Verify this campaign with
`python -m benchmarks.verify benchmarks/results/phase7a63 --strict-accounting`.
For the backend use Python 3.12 with `HF_HUB_OFFLINE=1`, the pinned
`FAQ_EVAL_MODEL`, and a fresh pytest base directory.

```powershell
python -m pytest -p no:cacheprovider --basetemp="$env:TEMP\cr-$([guid]::NewGuid())" -m "integration or not integration" --cov=app -q
python -m pytest -p no:cacheprovider --basetemp="$env:TEMP\cr-$([guid]::NewGuid())" frontend/scripts -q
python -m frontend.scripts.export_benchmarks --check
python -m ruff check .
python -m ruff format --check .
python -m mypy --no-incremental
python -m pip check
```

Both disposable projects were stopped with volumes retained. The original
development services remained healthy. No Phase 8 deployment was started.
