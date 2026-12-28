# Phase 7A.5 engineering review

27 December 2026 · Windows, Python 3.12.10, Node 24.22.3, Docker Desktop with Linux containers, installed Chrome. Reviewed the working tree on top of `93c1161`, including pending console changes. No release action was taken.

## Recommendation

**Conditional go for a public source release and a loopback demo. Hold a hosted, multi-tenant V1 service.** Include the complete reviewed tree, including new console files, when preparing the release. Repeat verification on that clean candidate. Publish the performance misses and limit the default demo to the deterministic fake provider. Keep the optional encoder off by default. A successful local run gives no availability, billing or exactly-once guarantee.

## Findings by severity

Severity reflects consequences for this gateway in the reviewed deployment. No critical application defect was confirmed.

| Severity | Finding and cause | Resolution or release boundary |
| --- | --- | --- |
| High | Burst availability was intermittent. Repeated Redis command timeouts consumed the bounded election and read recovery budget. One repetition also recorded publish and release errors. | **Open for hosting.** The safe result under uncertainty is a 503 or deadline error. The observed counters do not isolate host scheduling, network or Redis service time. Keep the 100 ms cache timeout, ownership checks and assertions. Reproduce with per-stage timing and host/VM scheduling data before changing recovery. |
| Medium | The optional CPU lock has upstream security advisories. Installing it expands the trusted local environment. | **Open.** Use only the pinned, verified local FAQ files in a separate environment. Requalify compatible patched dependencies with the full quality gate before broader distribution. No optional packages in the gateway image. |
| Medium | The public exporter allowed an arbitrary object or string in the k6 median field to pass through the field allowlist. The protocol hashes inputs, not every output value. | **Fixed** in `frontend/scripts/export_benchmarks.py`. Validate scalar metrics, scenario and configuration, normalize timestamps, reject failed reconciliation, negative hits and bad quota evidence, and require all 96 rows at publication. Regression fixtures use isolated modified copies. The shipped projection was already clean and remains byte-equivalent after line-ending normalization. |
| Medium | Strict mypy failed on duplicate module names for the Python exporter. Resolving the namespace exposed missing annotations. | **Fixed** with explicit package bases in `pyproject.toml`, a typed campaign and exporter test annotations. No module excluded or strict check removed. |
| Low | Analytics retained the selected request alias as a fallback option after accounting returned 403. The query snapshot cleared, but the selection lived separately in React state. | **Fixed** in `Analytics.tsx`. Clear the filter on denial. Regression covers denial followed by outage. No cross-tenant response was observed. |
| Low | Three-decimal formatting displayed one daily request as zero RPS. The chat decoder also accepted inconsistent token totals. | **Fixed** in `DashboardCharts.tsx` and `api/chat.ts`. Show a positive lower range, validate the completion budget and token sum. Tests distinguish missing, zero and small rates and reject a contradictory completion. |

The security check queried PyPI version metadata for all 79 unique pins across the three locks. 77 had no active advisory entries. [Torch 2.10.0](https://pypi.org/pypi/torch/2.10.0/json) had two and [Transformers 4.57.6](https://pypi.org/pypi/transformers/4.57.6/json) had twelve, including overlapping reports. Examples include [Torch scripting](https://github.com/advisories/GHSA-rrmf-rvhw-rf47), [Transformers model loading](https://github.com/advisories/GHSA-29pf-2h5f-8g72) and [Trainer state loading](https://github.com/advisories/GHSA-69w3-r845-3855). The serving path uses a fixed BertModel, checks three file digests, requires local safetensors and accepts no client model directory. No reachability from the chat API was established. npm audit reported zero vulnerabilities. These checks do not cover all image OS packages, transitive native code or future advisories.

## Completion matrix

| Backend area | Verified behavior and remaining scope |
| --- | --- |
| HTTP and identity | Request deadline and local capacity cover validation. Strict text schema, 64 KiB body, duplicate JSON and bearer rejection, fresh joined identity and policy read, model authorization, admin invalidation and admin history. Anonymous protected requests fail. No cache access before authorization and quota. |
| Exact cache and isolation | Fingerprint includes ordered validated input, alias, provider/model, route version, key, role, tenant, policy, TTL and generations. Redis time, TTL and record checks bound reuse. Invalidations rotate namespaces. Redis process identity fences restored data. Previously authorized in-flight reads may finish. No live rollback or Redis Cluster guarantee. |
| Semantic cache | Opt-in exact-first path for a closed single-turn catalog. One local encoder slot remains busy through native completion on cancellation. FLAT search proposes one candidate. Fetch checks generations, family, checksum and linked expiry. Recomputed cosine, threshold 0.94 and signature gate reuse. A miss or optional-stage failure preserves the exact path. |
| Coordination and admission | One Lua decision for both quota buckets, versioned keys and fail-closed admission. Redis loss can reset quota. Distributed SET NX PX leases, local wakeups, bounded retries, owner recheck before retry, conditional publication and compare-delete. Lost acquisition replies may require cleanup. Crash or expiry permits duplicate execution. |
| Routing and breakers | Explicit compatible destinations, per-worker permits and breaker epochs, single half-open probe. Authorized failover on classified safe failures. Ambiguous delivery and generation timeout stop attempts. Late completions cannot close a newer circuit. Fallback output never seeds a primary entry. Live paid providers untested. |
| Usage and shutdown | Separate identity and accounting pools, bounded queue, batches up to 32, parent and child transaction, conflict-safe replay, tenant/key FK, capped tenant history. Verified blocked writer, retry exhaustion, saturation, recovery and shutdown cancellation. In-memory events can be lost. Cancellation cannot undo provider delivery or a dispatched Redis write. |
| Operations | Startup and teardown, Alembic drift, request markers, private metrics, local trace fixtures, Prometheus rules and Grafana queries checked. Real collector and production ingress remain unverified. |

| Frontend routes | Verified behavior |
| --- | --- |
| Overview | Public introduction, explicit health checks, connection and admin usage. Counts, nearest-rank latency, request rates and capped intervals are scoped to the returned sample. |
| Architecture Explorer | 19 components, eight conceptual paths and seven timelines. Validation, policy, quota, exact-first lookup, optional FAQ, election and routing correspond to the implementation. Accounting and telemetry are side effects. No live stage traces. |
| Benchmark Explorer and API Documentation | Anonymous access, historical filters, checkpoints, provenance, local setup and credential placeholders. |
| Playground and Inspector | Only explicit chat submission. Authorized aliases, admin-only accounting correlation, cancellation and request comparison. Browser elapsed and server processing are separate. |
| Cache Analytics, Provider Health and Usage & Cost | Tenant-admin usage with capped intervals, observed attempts, separate generation and embedding totals, decimal costs and unknowns. Members can discover allowed aliases. No inferred circuit state, savings or fabricated stage times. |
| Demo Lab | Public conceptual and historical examples. Live local development mode uses a fake-only alias check and explicit bounded submissions. Use an isolated gateway. The client check cannot enforce server configuration. There is no privileged fault runner. |

The console uses same-origin requests, no automatic mutation retry, credentials omitted from cookie handling, in-memory keys, random session query scopes and cancellation on disconnect. Only the theme persists. Revocation becomes visible on a protected response. The Vite proxy allowlist excludes metrics, invalidation and arbitrary history queries. A production static host needs SPA fallback and a separate protected API ingress.

## Verification record

| Check | Observed outcome |
| --- | --- |
| Backend with pinned local model | Final run **418 passed**, no skips, in 178.33 s. JUnit recorded 256 unit, 118 integration and 44 end-to-end tests. Combined branch and statement coverage 95%. Before adding the queue recovery case, 417 passed in 189.82 s at 96%. Coverage varied with exercised branches. |
| Static and clean install | Ruff lint and format passed on 100 files. Strict mypy passed on 82 sources including a non-incremental check. pip check passed. Fresh development lock environment passed 256 unit and 5 exporter tests together in 11.13 s. |
| Docker | Isolated Compose build using cached layers, fresh PostgreSQL volume, migrations and Alembic drift check passed. Two independent HTTP smoke runs each admitted 2 of 12 under quota and then returned 1 MISS and 99 EXACT_HIT for a 100-client, two-process burst. PostgreSQL recorded 100 burst requests and one generation per run. No sensitive test markers detected in gateway logs. |
| Failure drills | Redis and PostgreSQL stops each preserved liveness and changed readiness to 503, then readiness recovered. A separate disposable Redis passed crash takeover with six followers and one replacement generation, noeviction pressure, pause and recovery, plus stale exact and semantic rejection on RDB reload. |
| Observability | Prometheus configuration and ratio rules passed. Private scrape and Grafana provisioning passed for 20 panels and 27 queries. |
| Console | TypeScript, ESLint, Prettier, Vite build, 41/41 Vitest and 5/5 exporter cases passed. Playwright passed 36 live/fixture tests and 5 closed-target tests with four overlapping cases. All 37 distinct cases passed. See [browser coverage](FRONTEND_STATUS.md#phase-7a5-release-review). |

### Failure history and repeats

- The first run without the local model had 414 passes, one skip and two failures. A burst returned one coordination error despite a single generation. The published case of `test_two_lost_snapshot_replies` exhausted recovery.
- The first two 34-case reliability passes returned 31/34 and 33/34. The former failed both concurrent lost-read cases and the published snapshot case. The latter failed one burst with 96 deadline errors and three busy responses. The leader recorded publication and release errors. One provider call was observed. This does not demonstrate duplicate execution or a stale write.
- After the final full run the next repetitions passed 33/34 and 34/34. One burst again returned a coordination error. Two further repeats with this review's browser, build and installation work idle passed 34/34 in 22.38 s and 34/34 in 22.71 s. These included six more 100-client bursts. The same 100 ms cache command budget and existing assertions were used throughout.
- The selection covered `burst_100`, `two_lost_snapshot_replies`, `concurrent_two_replicas`, `leader_race`, `orphan_expiry`, `local_waiters`, `concurrent_read_timeouts`, `retry_rechecks_leader`, `http_disconnect`, `blocked_writer`, `recovery_does_not_bypass`, `follower_recovers_after_two`, `faq_policy_and_reuse`, `semantic_store_timeout`, `failed_semantic_write` and `lost_initial_lookups` via pytest integration selection with coverage.
- The first sandbox Python install stalled and was stopped. A separate fresh venv installed the development lock using pip's target-interpreter option. An initial unit run there recorded 199 passes and 57 fixture errors including temporary directory permission failures. A new dedicated pytest base directory and disabled cache plugin resolved the errors. An offline npm attempt lacked axe-core. A clean registry-backed install succeeded.
- Before the fixes, three targeted Vitest checks and three exporter cases failed as expected. The new `tests/unit/test_usage.py` case blocks a one-slot queue, observes a single drop and proves later work drains in order without replaying the dropped event.

## Phase 6 evidence

Recomputed the release protocol (`384c473a0c951ec85f50e807732959cbb7f52995dbe28a7abab66b51022c505d`), ordered replay digests, checkpoint filenames, prewarms and HTTP totals. All 96 hardened runs reconciled with PostgreSQL and worker counters. Independently checked client percentile extraction, hit-rate denominators, matched reductions, generation attempt counts and lost records. Regenerated ten campaign directories from 222 checkpoints in temporary copies. All existing CSV, Markdown and SVG report outputs matched. Reconstructed both prehardening and instrumented source variants in temporary copies. Each matched its own digest and reported one incomplete reconciliation as expected.

| Local historical scenario | Result |
| --- | --- |
| Warm mixed, one worker, 20 offered RPS, 5 s, 32 VUs, 50 ms fake, three trials per mode | A sent 100 generation calls, B and C sent 75, D sent 61–62. Median run client p95 was 60, 66, 68.05 and 131.1 ms respectively. The 38–39% D reduction falls short of the example 50% goal. |
| Two workers, cold burst, 100 VUs, 500 ms fake | Each of three A and B trials sent 100 generation calls. Each of three C and D trials sent one. The separate quota test admitted 2 of 12. |
| Warm exact C, 100 offered RPS, 300 s, 32 VUs, alternating one and two workers | 178,948 completions accounted across six runs, two unexpected errors. Two workers delivered 99.757, 99.823 and 99.998 RPS with hit p95 of 32, 53 and 36 ms. Only one run delivered all 30,000. Both latency and repeatable delivery targets remain unmet. |
| Held-out approved FAQ | Real local MiniLM and Redis replay agreed with all 560 recorded decisions. 43/192 equivalent pairs accepted, zero false accepts among 368 negatives including 112 mandatory cases. Recall was 22.40%. The 43 accepts provide limited evidence about population precision. |

The [methodology](BENCHMARKS.md) uses direct local traffic to one or two workers, synthetic questions, deterministic generation and simulated prices. It omits real provider and CPU embedding costs. The historical denominator includes successful opted-in coalesced followers and degraded bypasses. The live UI divides successful exact and semantic hits by hits plus misses. Do not compare these percentages without aligning denominators. k6 can count a boundary iteration. Scheduler drops are separate from HTTP errors. These are summary checkpoints, so raw per-request percentiles cannot be reconstructed or independently authenticated. No new load run was needed or performed. See [reproduction](../benchmarks/README.md) and [evaluation](SEMANTIC_EVALUATION.md).

## Reproduction and remaining gates

Use the [local setup](../README.MD#local-setup) and [console guide](../README.MD#engineering-console-phase-7a-foundation). From a clean tree without provider credentials or route overrides, the default Compose gateway only needs Redis and PostgreSQL. A default member key has caching disabled. For the exact-cache demo use a new key with `--exact-ttl-seconds 600`. Add `--admin` only for tenant accounting or invalidation. Keep the one-time output private. Select **Exact miss and repeat** and verify MISS then EXACT_HIT in the inspector. A delay such as `FAKE_LATENCY_MS=800` makes followers easier to observe. The optional host FAQ setup also needs `--approve-faq`, the checked weights and the approved release evidence.

The review used a separate Compose project with PostgreSQL 25432, Redis 26379, gateway 28000 and Grafana 23000. Set `CACHERELAY_TEST_ISOLATED=1` for pytest against those stores and point `FAQ_EVAL_MODEL` at the pinned snapshot. For the observability profile set fresh private `METRICS_TOKEN` and `GRAFANA_PASSWORD` values in the process environment. The [CI workflow](../.github/workflows/ci.yml) documents smoke commands and recovery probes. Run interruption tests only on disposable services.

```powershell
python -m pip check
python -m ruff check .
python -m ruff format --check .
python -m mypy
python -m pytest -m "integration or not integration" --cov=app --cov-report=term -q
python -m pytest -q frontend/scripts
python -m benchmarks.faults
python -m benchmarks.verify benchmarks/results/hardened --strict-accounting
python -m frontend.scripts.export_benchmarks --check
```

Hosted CI has no browser job. A clean release checkout still needs the optional console and its untracked modules included, the [frontend verification](FRONTEND_STATUS.md#phase-7a5-release-review) and a repeat of the release checks. Do not expose the demo credentials, Vite, backend stores, metrics or operator dashboards publicly. Prioritize isolating the burst tail on a controlled host. Separately review the optional encoder dependency upgrade and rerun the quality evaluation before changing approved inference.
