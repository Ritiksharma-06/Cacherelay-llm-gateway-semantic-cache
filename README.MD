![CacheRelay — tenant-scoped LLM response caching, coordination and routing](docs/assets/portfolio/banner.svg)

[![CI workflow status](https://github.com/Ritiksharma-06/Cacherelay-llm-gateway-semantic-cache/actions/workflows/ci.yml/badge.svg)](https://github.com/Ritiksharma-06/Cacherelay-llm-gateway-semantic-cache/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB)
![FastAPI](https://img.shields.io/badge/API-FastAPI-009688)
![Redis 8](https://img.shields.io/badge/Redis-8-DC382D)
![PostgreSQL 17](https://img.shields.io/badge/PostgreSQL-17-4169E1)
![React 19](https://img.shields.io/badge/React-19-149ECA)

**CacheRelay is a multi-tenant LLM gateway that avoids repeated provider calls while keeping cache reuse behind authentication, quota and workload policy.** It exposes an OpenAI-style text chat API and a React console for inspecting request outcomes.

[See it work](#see-it-work) · [Quick start](#quick-start) · [Measurements](#performance-evidence) · [Engineering case study](docs/ENGINEERING_CASE_STUDY.md) · [Diagrams](docs/ARCHITECTURE_GUIDE.md)

## TL;DR

| Engineering result | Verified scope |
| --- | --- |
| **100 concurrent cold requests → 1 provider generation** | Three healthy local HTTPS bursts across two replicas, with 100 committed request records each. [Burst artifacts](docs/PHASE7A6_3_TLS_BURSTS.jsonl) |
| **38–39% fewer provider calls on a mixed workload** | Warm, 100 requests at 20/s on one worker. The FAQ path reduced fake calls from 100 to 61–62, while median run p95 rose from 60 to 131.1 ms. [Mixed workload](docs/BENCHMARKS.md#current-mixed-workloads) |
| **30,000 warm exact hits in two of three direct trials** | Two workers delivered 100 RPS with 27 and 28 ms hit p95. The remaining direct trial and all final HTTPS trials missed the capacity gate. [Sustained evidence](#performance-evidence) |

## See it work

[![Chrome capture of the Architecture Explorer system map](docs/assets/portfolio/architecture.png)](docs/assets/portfolio/architecture.gif)

**Architecture Explorer.** The screenshot opens a GIF of the actual frontend stepping through the conceptual request lifecycle. The static showcase has passed local verification. Public hosting and edge verification are pending. Run the [credential-free local preview](#explore-without-docker). [Deployment status](docs/DEPLOYMENT_STATUS.md)

[![Chrome capture of the connected Request Inspector comparing an exact miss and hit](docs/assets/portfolio/inspector.png)](docs/assets/portfolio/exact-replay.gif)

**Live exact replay.** The screenshot opens a GIF of a disposable local tenant's Playground and Request Inspector. The gateway generates once on `MISS` and records zero generation attempts on `EXACT_HIT`. The response text comes from the deterministic fake provider. [Run the same demo](#run-the-gateway-and-inspect-a-hit)

## Why CacheRelay exists

Repeated requests for stable answers waste provider capacity. When the cache is cold, many callers can ask the same question before the first answer arrives. Reusing an answer also creates correctness risks when credentials, model configuration or the meaning of a prompt change. CacheRelay puts those decisions in one request path and measures the work that still reaches the provider.

## Architecture

```mermaid
flowchart LR
    Client["SDK / connected console"] --> Gateway["FastAPI · asyncio replicas"]
    Gateway -->|"Identity, policy, usage"| PG[("PostgreSQL")]
    Gateway -->|"Quota, generations, cache, leases"| Redis[("Redis 8 + Search")]
    Gateway -->|"Approved FAQ embedding"| Encoder["Optional local MiniLM"]
    Gateway -->|"Miss or bypass"| Router["Bounded router"]
    Router --> Provider["Fake / Ollama / OpenAI"]
    Prom["Private Prometheus"] --> Gateway
    Grafana --> Prom
    Gateway -->|"Optional traces"| OTLP["OTLP collector"]
```

1. **Authorize and admit.** Validate bounded text input, look up the bearer key and fresh tenant policy in PostgreSQL, resolve allowed routes, then debit tenant and key quotas atomically in Redis. Hits consume quota.
2. **Reuse explicitly.** For deterministic opt-in requests, check exact identity first. Semantic reuse is restricted to the approved FAQ catalog. MiniLM plus filtered Redis FLAT search proposes a candidate, then the gateway validates its current exact record, scope and expiry.
3. **Coalesce cold misses.** A Redis lease elects an owner across replicas. The owner rechecks the cache before dispatch. Followers wait within their deadlines for a valid publication or bounded takeover. Lua checks the owner token and cache generations before writes. Crash or lease loss can still duplicate generation.
4. **Route within budget.** Per-worker breakers and concurrency limits protect configured providers. Safe connection or rate-limit failures can advance to eligible routes. Ambiguous delivery stops automatic retries. Only eligible primary responses can populate the cache.
5. **Record the work.** Return fresh request metadata and `X-Cache-Status`. A bounded queue persists request summaries and actual attempts in PostgreSQL. Prometheus, Grafana and optional OTLP cover operator telemetry. Usage is best effort and pricing is estimated.

Tenant, key, role, policy, provider route, request parameters and invalidation generations scope reuse. An admin can rotate a tenant or model generation. Revoked keys are rejected on subsequent authentication, and requests that already validated a response may finish. [Architecture and source map](docs/ARCHITECTURE_GUIDE.md) · [Full design](docs/Architecture.md)

## Performance evidence

The latest sustained tests use k6 1.2.3, ten prewarmed exact anchors, 32 fixed VUs, 100 offered requests/s for 300 s, and a 50 ms fake configured for misses. The direct runs used Windows Uvicorn processes and Docker Desktop stores on a shared Ryzen 5 5500U laptop. The TLS runs used Linux k6 through local Nginx to two containers with 5% trace sampling. Latency below is **client exact-hit p50 / p95 / p99 in ms**, in trial order. Issued requests include HTTP errors. Scheduling drops are counted separately.

| Protocol | Issued requests | Delivered RPS | Hit p50 / p95 / p99 | Drops | HTTP errors |
| --- | --- | --- | --- | --- | --- |
| Direct, 1 worker | 29,795 / 29,703 / 29,934 | 99.313 / 99.010 / 99.774 | 14/181/383 · 14/258/405 · 13/123/262 | 206 / 297 / 67 | 0 / 0 / 0 |
| Direct, 2 workers | 29,763 / 30,000 / 30,000 | 99.208 / 100 / 100 | 15/68/296.49 · 12/27/34 · 12/28/36 | 237 / 0 / 0 | 11 / 0 / 0 |
| Initial TLS, 2 workers | 29,842 / 29,221 / 29,659 | 99.481 / 97.426 / 98.879 | 8/41/256.59 · 9/133/729.82 · 10/125/447 | 159 / 780 / 342 | 0 / 2 / 2 |
| Final TLS, 2 workers | 29,857 / 28,879 / 29,477 | 99.534 / 96.252 / 98.259 | 10/61/145 · 12/299/817.23 · 12/191/530 | 143 / 1,121 / 524 | 0 / 1 / 0 |

- **Cache outcomes and resources.** Direct runs recorded 179,184 exact hits and 11 bypass errors. Final TLS recorded 88,212 exact hits and one bypass error. All 267,408 direct and final TLS request rows reconciled, with zero timed provider attempts or lost bundles. Sampled direct two-worker peak aggregate working set was about 197–202 MiB, with 285–340 gateway CPU seconds per trial. [Direct CSV](benchmarks/results/phase7a63/runs.csv) · [Initial TLS](docs/PHASE7A6_3_TLS_INITIAL.jsonl) · [Final TLS](docs/PHASE7A6_3_TLS_FINAL.jsonl)
- **Work avoided.** The historical warm mixed runs measured 25 exact hits with exact reuse, and 25 exact plus 13–14 semantic hits with FAQ reuse. Historical cold bursts at 100 VUs across two workers with a 500 ms fake saw 100 baseline calls versus one call and 99 coalesced followers with coordination. [Historical workload and burst methods](docs/BENCHMARKS.md#current-mixed-workloads)
- **Semantic quality.** At cosine threshold 0.94, the held-out FAQ set yielded 43/43 observed precision and 43/192 recall (22.40%), with zero false accepts among 368 hard negatives. All 149 misses were eligible paraphrases that did not get reused. Serial CPU embedding p95 was 27.38 ms. The small accepted sample limits confidence in precision beyond this catalog. [Evaluation protocol](docs/SEMANTIC_EVALUATION.md)
- **Failure and recovery.** Initial TLS had four proxy closures. A shorter upstream idle timeout removed observed closures in the repeat, while tails and scheduling loss persisted. Injected publication and release failures produced 297 HTTP 504s across three bursts. Owner exits disconnected 150 clients and left 150 more with 504s. All 48 follow-up requests after fault removal and lease expiry succeeded. Later full local integration runs still showed intermittent coordination failures, even though targeted reruns passed. [Fault evidence](docs/PHASE7A6_3_VERIFICATION.md#redis-coordination) · [Release checkpoint](docs/DEPLOYMENT_STATUS.md)

The repeatable **100 RPS and ≤30 ms hit p95** gate remains open. These local workloads use fake generation and cannot establish hosted capacity, vendor savings or a production SLO.

## Quick start

Clone the repository and enter it.

```sh
git clone https://github.com/Ritiksharma-06/Cacherelay-llm-gateway-semantic-cache.git CacheRelay
cd CacheRelay
```

### Explore without Docker

With Node.js 24.15+ on the 24.x line, build and open the offline showcase at [localhost /architecture](http://127.0.0.1:4173/architecture). Keep this shell running.

```sh
cd frontend
npm ci
npm run build:public
npm run preview -- --port 4173 --strictPort
```

### Run the gateway and inspect a hit

From the repository root, with Docker in Linux container mode, start the gateway, migration and stores. Defaults use loopback and fake generation. Copy [the environment template](.env.example) for host tools or custom ports. See the [PowerShell commands and setup details](docs/LOCAL_DEVELOPMENT.md).

```sh
docker compose up --build -d --wait --wait-timeout 120
curl -fsS http://127.0.0.1:8000/health/ready
key=$(docker compose exec -T gateway python -m app.db.provision --name portfolio-demo --exact-ttl-seconds 600)
```

Provisioning creates a fresh tenant and prints the member credential once. Capture it privately and keep it out of files, screenshots and logs. Send the same body twice and look for `MISS` then `EXACT_HIT` in the response headers.

```sh
base=http://127.0.0.1:8000/v1
curl -fsS "$base/models" -H "Authorization: Bearer $key"
for run in 1 2; do
  curl -fsSi "$base/chat/completions" -H "Authorization: Bearer $key" \
    -H 'Content-Type: application/json' -H 'X-Cache-Mode: exact' \
    -d '{"model":"fake-chat","messages":[{"role":"user","content":"How does exact caching work?"}],"temperature":0}'
done
```

For the connected console, run `npm ci` and `npm run dev` from `frontend/`, then open `http://127.0.0.1:5173/playground`. Connect privately, choose **Exact miss and repeat**, then open **Request Inspector**. Use a separately provisioned `--admin` demo key for both requests and accounting if you want to compare committed attempts. Use `npm.cmd` in PowerShell where required. [Invalidation, controlled bursts, optional Grafana and provider setup](docs/LOCAL_DEVELOPMENT.md)

## Real, simulated and historical

| Experience | Data and execution |
| --- | --- |
| Connected console and API | Real gateway auth, quotas, Redis cache and leases, PostgreSQL accounting and telemetry. Default fake generation returns a digest and synthetic token counts. Configurable OpenAI and Ollama adapters exist and await live qualification. |
| Public Overview, Architecture Explorer and Demo Lab | Offline frontend and conceptual simulations. The public build disables credential entry and gateway calls. |
| Benchmark Explorer | Historical allowlisted evidence from 96 hardened checkpoints. The later direct and TLS runs are linked above as separate artifacts. [Explorer screenshot](docs/assets/portfolio/benchmarks.png) |

## Testing and release

Use the Python 3.12 [test setup](docs/LOCAL_DEVELOPMENT.md#local-development) for `python -m pytest -q` and `python -m pytest -m integration -q` with local stores. The frontend uses Vitest and Playwright. [CI](.github/workflows/ci.yml) defines lint, type checks, dependency audits, browser tests, real Redis/PostgreSQL integration, recovery drills and a private TLS smoke. [Manual k6 workflow](.github/workflows/benchmark.yml) · [Benchmark reproduction](benchmarks/README.md) · [Tag-based image workflow](.github/workflows/release.yml)

| Path | Contents |
| --- | --- |
| [app/](app/) | HTTP boundary, request orchestration, cache, coordination, routing and persistence |
| [frontend/](frontend/) | Offline showcase, connected console, asset projection and browser tests |
| [migrations/](migrations/) and [docker/](docker/) | Alembic schema, local deployment overlays and observability |
| [tests/](tests/) and [benchmarks/](benchmarks/) | Unit, integration and HTTP fixtures, reproducible workloads and checkpoints |
| [docs/](docs/INDEX.md) | Design, case study, operations, evidence, and release readiness |

## Decisions, limits and next work

- **Prefer a false miss to a wrong reuse.** Exact identity isolates keys and model context at the cost of cross-key reuse. FAQ-only semantic caching adds CPU latency and deliberately gives up recall.
- **Keep coordination bounded.** A single shared Redis makes lease operations and generation fences atomic. Crash, expiry and transient state loss limit deduplication and reset quotas. Redis and PostgreSQL are single points of failure in the verified topology.
- **Keep accounting off the response path.** Committed events are durable. Queue overflow and abrupt process loss can lose pending events. This is unsuitable for billing.
- **Qualify separately.** Publish the static site only after approval and edge verification. Before a live release, capture the intermittent coordination and tail stalls under reserved resources, qualify hosted CI and trusted staging, and exercise rollback. The optional encoder stays outside published images pending dependency qualification. Streaming remains deferred.

[Trade-offs and investigations](docs/ENGINEERING_CASE_STUDY.md) · [Requirements and current acceptance](docs/Requirements.md) · [Release gates](docs/RELEASE_CHECKLIST.md)
