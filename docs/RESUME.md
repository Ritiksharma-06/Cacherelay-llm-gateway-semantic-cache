# CacheRelay resume suggestions

Use the bullets that match the role and keep the local test conditions.
The results come from a synthetic FAQ corpus and a deterministic fake
generation provider.

- Built an asynchronous FastAPI gateway with tenant-scoped Redis caching,
  token-owned leases, atomic tenant and key rate limits, and PostgreSQL
  request and attempt accounting.
- Reduced simulated generation calls **38-39%** across three warm
  single-replica k6 runs of 100 requests at 20 RPS using exact and
  approved FAQ reuse. Measured 61, 62 and 61 calls versus 100 uncached.
- Evaluated a MiniLM and Redis FLAT semantic cache on **1,120 labeled
  pairs**. Accepted 43 of 192 held-out equivalents with zero false
  acceptances across 368 held-out hard negatives.
- Introduced bounded PostgreSQL batching and reconciled **178,948
  requests with zero missing usage records** in six local five-minute
  warm-cache tests at 100 offered RPS across one and two workers.
  A matched single-worker baseline lost 18,252 of 28,638 events.
- Tested two Uvicorn workers across three five-minute warm exact runs.
  Measured median throughput of **99.823 RPS** and median per-run hit
  p95 of **36 ms**, with two HTTP errors across 89,877 requests.

## Interview context

The warm trace contained 25 repeats, 35 paraphrases and 40 unique queries.
The semantic path increased median run p95 from 60 to 131.1 ms relative to
caching off. Explain why call reduction may justify extra local latency
for an expensive upstream. No vendor bills were measured.

Two workers added independent writers and pools. k6 dropped 72, 51
and zero arrivals across those three runs. All missed the 30 ms goal.
Do not claim guaranteed throughput, linear scaling or payment-grade accounting.
The 43 correct semantic accepts are a small correlated sample.

See the [benchmark report](BENCHMARKS.md), [per-run CSV](../benchmarks/results/hardened/runs.csv)
and [semantic evaluation](SEMANTIC_EVALUATION.md).
