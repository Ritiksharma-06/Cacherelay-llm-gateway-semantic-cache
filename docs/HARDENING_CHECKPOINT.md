# Hardening checkpoint

This is the historical verification checkpoint. The branch, working-copy
instructions and disposable environment below describe that session. See
[current development status](DEVELOPMENT_STATUS.md#current-phase) for the
audited checkout and release decision.

The frontend release has its own
[Phase 8.2 checkpoint](DEPLOYMENT_STATUS.md#phase-82-public-frontend-deployment-readiness).

28 December 2026 · Phase 7A.6.3 · `feat/frontend-dashboard` over
`93c11618131158c473af8fb6ebd42faff4403d38`. Nothing staged. Preserve the
pending frontend, startup and test changes. No commit, push or deployment.

## Recovered and verified

- `app/cache/exact.py` rechecks the monotonic deadline after Redis replies.
  Retain the 100 ms budget, request limit, fail-closed quota, token-checked
  cleanup and generation fences. No automatic write replay.
- `tests/integration/test_exact.py` adds eight late and paired fault cases.
  `benchmarks/coordination_tail.py` checks restart, saturated pools, socket
  loss and owner death. See [report](PHASE7A6_3_VERIFICATION.md) and
  `docs/PHASE7A6_3_*.jsonl` for baseline, interrupted run and 42 final
  bursts, 24 recovery pairs and three additional TLS bursts. All final
  burst assertions passed. No unforced 7A.5 recurrence.
- [Direct performance](../benchmarks/results/phase7a63/) reconciled all six
  runs. Two-worker p95 68/27/28 ms. First trial had 11 clustered 503s,
  last two served 30,000 each. Keep all outliers. No rerun needed.
- `frontend/scripts/{export_benchmarks,test_export_benchmarks}.py` bind the
  historical projection to the verified original protocol and file contents.
  Clean install, 267 unit/exporter checks, strict mypy and Ruff passed.
  `docs/PHASE7A6_3_DEPENDENCIES.json` lists advisories on the optional pins.
- `docker/verification/`, `benchmarks/ingress{,_load}.py`,
  `frontend/playwright.config.ts` and `frontend/e2e/dashboard.spec.ts`
  exercise production HTTPS. 41 Vitest, all 37 distinct Chrome cases
  across TLS, closed port and offline FAQ fixtures passed. Authentication,
  tenant histories, protected routes, OTLP collection, PostgreSQL stop and
  restart, four-slot queue saturation and graceful peer drain passed.
- Full offline run had 432 passes and two simulated clock failures.
  `tests/integration/test_semantic.py` now synchronizes exact command starts
  with the existing fake clock. Approval review stopped at the credit limit
  before the rerun. Resumed selection passed 19/19, 100 deselected.
  Final model-enabled suite passed 434/434 in 164.82 s with 95% coverage.
  Six exporter tests, projection check, Ruff and pip check passed.
  JUnit is in the temporary verification root as `tests2.xml`.

## Final state

Both disposable projects are stopped. `cr7a63verify` used 25432/26379
and `cr63edge` used 38443. Their volumes were retained.
The clean copy is under `%TEMP%\cr63-k6-tools\candidate`.
Leave the user's `cacherelay` project alone. Use the local model offline.

Clean-copy strict mypy passed on all 86 sources after syncing the clock test.
Local CI passed migrations, Compose smoke (100 successes, one generation),
private Prometheus and Grafana (20 panels, 27 queries), both store drills.
All three initial TLS trials missed latency and delivery. See
`docs/PHASE7A6_3_TLS_INITIAL.jsonl`. Four upstream closures in trials
two and three preceded gateway accounting. Nginx now retires idle
sockets at 1 s, below Uvicorn's 5 s. Validation, reload and route checks
passed. [Final TLS trials](PHASE7A6_3_TLS_FINAL.jsonl) had zero proxy
errors. All 88,213 requests reconciled with one bounded coordination 503,
no timed generations and no lost bundles. Capacity acceptance failed all
three trials with 1,788 scheduled drops and hit p95 of 61/299/191 ms.

## Phase 7A.6 completion assessment

**NO-GO for Phase 8. GO for the loopback fake-provider demo.**

- **Passed.** Local hosted-style functional verification and public and
  authenticated frontend workflows.
- **Passed with documented limitations.** The intermittent 100-client
  failure did not recur in unforced trials. The original trigger remains
  unknown. Accounting recovery passed with documented overflow and
  process-loss behavior. The optional FAQ catalog passed its limited
  correctness gate and has local latency and generation measurements.
  Historical semantic p95 increased and call savings fell below the
  illustrative 50% goal.
- **Failed.** Repeatable warm exact-hit p95 and five-minute request delivery.
  The optional encoder dependency pins also failed the distribution gate.
- **Not verified.** Actual staging, hosted CI for an exact release revision,
  and broader semantic correctness and sustained capacity.

The [acceptance matrix](DEVELOPMENT_STATUS.md#current-phase) records evidence
for each classification. The assessment rechecked 42 burst assertions,
six direct performance checkpoints and final HTTPS totals. All 154
relevant files matched the prior clean copy. Functional suites remain
valid, so the assessment reused their results.

The next action is to capture time-aligned scheduler, pool, Redis and
TCP data on reserved resources during the documented two-worker
100/s trace. Repeat the workload until capacity is established with
the existing criteria. Qualify patched encoder pins separately if
distribution is in scope.
