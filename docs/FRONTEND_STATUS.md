# Frontend status

## Phase 7A.0 foundation

26 December 2026 · See the [integration matrix and roadmap](FRONTEND_PLAN.md),
[design](FRONTEND_DESIGN.md) and [local startup guide](../README.MD#engineering-console-phase-7a-foundation).

### Implemented

- Optional React SPA in `frontend/` with strict TypeScript, Vite, Tailwind, local Inter, Lucide, React Router and TanStack Query. Local button, card and planned-state primitives keep the initial component surface small. Defer shadcn/ui tooling, Recharts and React Flow until needed.
- Ten routes with a health overview, nine explicit planned pages and an unknown-route fallback. Desktop rail, modal mobile drawer, keyboard controls, dark default and light theme. Only the theme is persisted.
- Two read-only public checks through a loopback Vite proxy. Configurable server-side port, fixed paths, runtime response validation, caller cancellation, five-second timeout and manual refresh. Valid 503 readiness retains individual dependency states. Failed checks cannot silently reuse an old success.
- npm lockfile, ESLint, Prettier, Vitest, Testing Library and Playwright. No FastAPI, Compose, database, telemetry or benchmark changes.

### Final verification | 26 December 2026

- **Ready.** Verified with system Node.js v24.22.3 and npm 11.19.1 from `C:\Program Files\nodejs`. The project uses the version range in `package.json` and the Node 24 line in `.nvmrc`.
- A running workspace Vite server held a native dependency open, so in-place `npm ci` stopped with a Windows file lock. Clean `npm ci` from an isolated copy of the frontend passed with zero reported vulnerabilities. Restored the workspace dependency files removed by the interrupted install from the verified dependency tree. Workspace `npm ls --depth=0`, dev startup and readiness passed afterward.
- `npm run typecheck`, `npm run lint`, `npm run format:check` and `npm run build` passed. `npm test` passed 10 tests. Playwright with Chrome passed 6 tests covering all routes, deep links, unknown-route fallback, theme persistence and keyboard navigation at 320, 390, 768, 1024 and 1440 px. The existing backend health suite passed 5 tests.
- Chrome received HTTP 200 from the real liveness and readiness probes through Vite in dev and preview. A separate dev instance pointed at a closed loopback port showed **Health unavailable** and three **Unknown** checks. Refresh restored **Ready** after connecting that instance to the real gateway through a local relay. Browser logging showed two expected health request errors during the outage and zero unexpected console or JavaScript errors. Reviewed desktop, tablet, phone and outage screenshots in `frontend/test-results/phase-7a0/`.
- Reviewed the loopback proxy, client storage, environment handling and npm lockfile. Cross-origin requests for `/metrics`, `/v1/models` and `/openapi.json` received 404 without CORS access. The lockfile matches the manifest and uses registry packages with integrity hashes or entries bundled inside those packages. Theme is the only browser-persisted setting.
- Reviewed the frontend plan and design against the implementation. The README describes startup using the system Node installation.

### Limitations

No blocker for local health checks. Readiness does not verify downstream providers, optional embedding or usage durability. The console has no authenticated flows yet. Operator metrics, sanitized spans and isolated demo execution need reviewed server support. Historical benchmark comparisons require an offline projection. Production hosting, CI and broader browser coverage are pending.

## Phase 7A.1 live overview

### Functionality and API contracts

- Public `GET /health/live` and `GET /health/ready` report gateway liveness and the individually probed Redis and PostgreSQL checks. A valid 503 readiness payload shows degraded readiness and preserves each dependency result. Failed transports or invalid payloads leave the affected checks unknown. Readiness covers connectivity and does not measure provider availability, embedding health or accounting durability.
- Tenant activity uses the existing admin-only `GET /v1/usage?limit=100` via the loopback Vite proxy. The browser supplies a bearer key in memory for the current overview session. The gateway authenticates and authorizes each read, resolves the tenant and uses the PostgreSQL accounting snapshot. The client validates the response and projects request/attempt metadata. Disconnecting aborts the active read and removes the session query. An authorization rejection hides previously loaded rows and stops usage polling. Prometheus and Grafana remain private.
- The response window ends at the server's request timestamp and defaults to one day. The overview selects the last 15 minutes, hour or day from that response without another fetch. It charts six equal intervals and shows up to 10 recent chat records. Keyboard users can focus intervals for tooltips or open their data lists. The activity table shows the request ID, request start time, model or alias, provider when populated, cache outcome, recorded latency and HTTP status.
- Health polls every 15 seconds and usage every 30 seconds in the foreground. Refresh also triggers the active reads. TanStack Query deduplicates in-flight reads, the client times out at five seconds and there are zero immediate retries. The view shows loading skeletons, empty and error states, successful refresh timestamps and stale-usage labels. A transient usage failure retains the last authorized result while showing its age.

### Metric definitions

All traffic figures cover recorded `chat` requests within the selected time range. The 100-record cap applies across routes before this filter. Use the page cursor to detect possible truncation. Summary cards describe the returned records even when capped. A capped range omits the window request rate and chart intervals at or before the oldest returned timestamp, because those intervals may be incomplete.

| Display | Calculation |
| --- | --- |
| Total, successful, failed | Count recorded chat rows. HTTP 2xx is success and any other status counts as failure. |
| Requests per second | Recorded chat rows divided by elapsed seconds in the selected server-anchored window, when the cap leaves the range covered. |
| Cache outcomes and hit rate | Count successful exact hits, semantic hits and misses. Hit rate is (exact + semantic) / (exact + semantic + miss), unavailable for a zero denominator. Coalesced responses are counted separately. Bypasses, coalesced responses and failed requests are excluded from the hit-rate denominator. |
| Provider calls | Count recorded generation attempts attached to those chat requests, including recorded retries, fallback and failures. |
| P50, P95, P99 | Nearest rank on recorded chat latencies in milliseconds, across all recorded statuses for the window or chart interval. Unavailable for zero observations. |
| Token usage | Sum reported input and output independently across generation and embedding attempts. Each direction is unavailable if there are no recorded attempts or if an attempt lacks its token count. |
| Rate-limited requests | Count recorded chat responses with HTTP 429. |
| Estimated cost savings | Unavailable. Usage pricing estimates costs for recorded attempts. Savings require a comparable baseline that the API does not provide. |

Chart intervals use the parent request's start timestamp. They show request counts, cache outcomes, latency percentiles, generation attempts and token usage. The charts use local React and CSS with the existing theme tokens and require no added package.

### Remaining work and limitations

Accounting is asynchronous and best effort. The dashboard cannot reconcile lost events, capture pre-authentication failures, or supply global gateway totals from tenant records. High traffic and usage reads can fill the page cap. Operator-wide views, complete high-volume tenant aggregates, upstream dependency probes and matched savings estimates would each need a suitable authorized data source. The Vite proxy is for local development and preview. The other console pages remain at their existing milestones.

### Local verification

Run `docker compose up -d gateway` from the project root. Provision a fresh local tenant admin key with `docker compose exec -T gateway python -m app.db.provision --name phase-7a1-demo --admin --exact-ttl-seconds 600`. From `frontend`, run `npm ci` and `npm run dev`, then enter that key in Overview. Use `npm.cmd` instead of `npm` if PowerShell restricts scripts.

For the live Chrome test on Windows, set `PLAYWRIGHT_CHANNEL=chrome` and pass the fresh admin key through the test process environment variable `CACHERELAY_SMOKE_ADMIN_KEY`. Run `npm run test:e2e -- --output=test-results/phase-7a1-live`. It submits two deterministic `fake-chat` requests with exact caching and checks the resulting metrics. For an offline run, set `CACHERELAY_SMOKE_OFFLINE=1` and `GATEWAY_PORT` to a closed loopback port, then run `npm run test:e2e -- --grep "closed gateway target" --output=test-results/phase-7a1-offline`.

### Verification results

- Clean offline `npm ci` installed 247 packages in an isolated directory. ESLint, strict type checking, Prettier and the Vite production build passed.
- Vitest passed 18 tests with zero failures, including runtime decoding, rate and percentile math, capped ranges, empty and loading states, polling, stale-data recovery, revocation and cancellation across key changes.
- Chrome passed 8 tests in the live run with the offline-only check skipped by configuration. A separate closed-port run passed that check. Zero browser failures. Populated layouts passed without page overflow at 320, 390, 768, 1024 and 1440 pixels. Theme switching and keyboard chart data access passed.
- Two real fake-provider requests produced one miss, one exact hit, a 50% hit rate and one recorded generation attempt through the unmocked browser-to-Vite-to-gateway path. The live browser check also retained the current metrics during an injected read failure and refreshed successfully afterward. The closed-port run left navigation usable with unavailable health and usage.
- Backend pytest passed 13 health and accounting unit tests (44 deselected) and 3 usage integration tests (41 deselected), with zero failures. Integration coverage included tenant isolation, admin authorization and foreign cursor cases. No backend code, schema, telemetry or dependency changes.
- Screenshots are in the ignored `frontend/test-results/phase-7a1-live/` and `frontend/test-results/phase-7a1-offline/` directories.

## Phase 7A.2 playground, inspector and architecture

- The playground uses the same console-session bearer key as Overview. It discovers authorized model aliases via `GET /v1/models` and sends text chat to `POST /v1/chat/completions` through the allowlisted loopback proxy. It supports ordered messages, max tokens, temperature, top P, all three cache modes, identical repeats, browser cancellation and credential-placeholder command exports.
- A console session keeps the latest 20 results in memory. Disconnecting clears results and cancels pending requests. The batch cap is three, with one active batch per tab. Exact and bypass demos use fresh fake-model prompts. The semantic demo uses two approved backup questions. No demo flushes cache entries or alters tenant policy.
- The Inspector filters browser results and admin accounting by request ID, model or provider, HTTP status and cache outcome. It joins records using the response request ID and accounting UUID. Comparison separates browser elapsed time from server processing and separates response token usage from recorded generation and embedding attempts. Accounting arrives asynchronously and may be incomplete. Historical accounting rows contain metadata only.
- The Architecture Explorer uses a keyboard-operable React and CSS diagram with seven conceptual scenarios. Nodes link responsibilities and data flow to implementation file paths. The existing API has no authorized stage trace feed, so the architecture diagram illustrates code paths and the inspector reports available request and attempt measurements.
- The browser retains only the theme across reloads. The same-origin API clients forward abort signals, reject redirects and use a response-header allowlist. The gateway continues to enforce tenant policies and permissions. There are no backend contract, schema or dependency changes.

### Run a local demonstration

From the repository root, in PowerShell:

```powershell
docker compose up -d gateway
$demoKey = docker compose exec -T gateway python -m app.db.provision --name phase-7a2-demo --admin --exact-ttl-seconds 600 --approve-faq
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open the Vite URL, paste the value of `$demoKey` privately into API Playground, and choose **Exact miss and repeat**. Open **Inspect and compare requests**, refresh server accounting, then visit Overview with the same console session. To compare cache bypass against a warm hit, run **Cache off and exact repeat** and choose **Cache off** and **Exact repeat** in the Inspector.

The default Compose image omits local inference. For a semantic hit, install the optional lock and pinned local model using the [semantic setup](../README.MD#optional-static-faq-reuse). Keep the local Redis and PostgreSQL services running and launch the alternate gateway from the repository root:

```powershell
$env:DATABASE_URL = 'postgresql+asyncpg://cacherelay:local-only@127.0.0.1:15432/cacherelay'
$env:REDIS_URL = 'redis://127.0.0.1:16379/0'
$env:SEMANTIC_MODEL_DIR = $env:FAQ_EVAL_MODEL
$env:FAKE_LATENCY_MS = '800'
python -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --no-access-log
```

Start the frontend in a separate PowerShell with `$env:GATEWAY_PORT = '8001'`. Use a fresh demo tenant key and choose **Approved FAQ pair**. The fake delay makes overlapping requests easier to observe in **Three identical requests**. Repeated FAQ pairs can reach the exact cache if previously populated.

### Verification results

- A clean offline install in an isolated directory restored workspace dependencies after an existing Windows process locked the native Lightning CSS file. Installed 247 packages from the existing lockfile. Strict TypeScript, ESLint, Prettier and the production build passed. Vitest passed 29 tests across 8 files.
- The final Compose and Chrome run passed 10 tests. The two configuration-specific cases passed in separate runs against the optional local embedding gateway and a closed loopback port. The live suite exercised layouts from 320 to 1440 px, keyboard navigation, both themes, rejected authentication and unsupported parameters.
- The fake provider returned `BYPASS` with caching off, then `MISS` and `EXACT_HIT` for a separate fresh exact request and its repeat. The inspector matched accounting by request ID and showed one recorded generation attempt for the miss and zero for the hit. All three outcomes appeared in Overview.
- With the pinned local embedding model and the delayed fake provider, the approved FAQ pair returned `MISS` and `SEMANTIC_HIT`. Three overlapping identical requests returned one `MISS` and two `COALESCED` responses. The browser displayed cancellation and the host gateway recorded HTTP 499.
- Screenshots are under `frontend/test-results/phase-7a2-live/`. The live test accepts a fresh admin key in `CACHERELAY_PLAYGROUND_ADMIN_KEY`. The optional embedding test accepts a separate fresh approved key in `CACHERELAY_PLAYGROUND_SEMANTIC_KEY` and uses the alternate `GATEWAY_PORT`.

### Remaining limitations

Accounting records may lag or fall outside the 100-record window. Request JSON, response JSON and response error categories are available only for requests captured by this tab. Client cancellation cannot retract a completed gateway response. Production proxy configuration, authorized stage tracing and the later analytics pages remain future work.

### Targeted correctness review

- The comparison keeps distinct requests on each side and swaps the selection when the opposite request is chosen. It shows the requested cache mode and recorded embedding attempts alongside generation attempts. The inspector keeps both browser and server start timestamps when available and uses the completion model when accounting has sanitized that value.
- Transient accounting failures label the last successful snapshot. An authorization denial discards the snapshot so a subsequent transport failure cannot reveal it. Model discovery can be retried after a failure and preserves the draft. A removed model must be replaced explicitly before submitting or repeating the request.
- The chat decoder drops credential-bearing response headers and unrecognized error fields. Cancellation remains available while viewing the inspector and an abort during decoding cannot publish a successful result.
- The conceptual diagram now places cache eligibility after authorized model routing and before rate limiting, matching the gateway. The failover example accounts for provider skips before dispatch. The inspector uses observed response and accounting data, with no stage-level trace available from the gateway.

Verification on 26 December 2026:

- ESLint, strict TypeScript, Prettier and the production build passed. Vitest passed 33 tests across eight files. Regression cases cover alias recovery, accounting denial followed by a transport failure, error/header projection, and cancellation during decoding.
- Chrome passed 11 Compose and fixture checks, with two configuration-specific skips. Both skipped checks passed separately against the alternate embedding gateway and a closed loopback port. The browser exercised both themes, keyboard navigation, and widths from 320 to 1440 pixels, including the populated comparison at 320 pixels.
- Live results included HTTP 401 for an invalid key, denial of semantic access and accounting for a non-admin key without FAQ approval, and successful uncached chat with that same key. The admin-key flow verified `BYPASS`, `MISS`, and `EXACT_HIT`, request-ID correlation, one generation attempt for the miss and zero for the hit, reversed comparison columns, and accounting recovery after a transient read failure. The Phase 7A.1 Overview tests passed.
- The optional local embedding gateway returned `MISS` then `SEMANTIC_HIT` for the approved FAQ pair, and one `MISS` plus two `COALESCED` responses for three concurrent requests. After browser cancellation, a real admin accounting read returned a chat record with HTTP 499.
- Review screenshots are under `frontend/test-results/phase-7a2-review-final/`. The member authorization check uses `CACHERELAY_PLAYGROUND_MEMBER_KEY` from a fresh tenant provisioned without `--admin` or `--approve-faq`. Review fixes were frontend-only.

## Phase 7A.3 advanced analytics and demonstrations

| Page | Data and definitions |
| --- | --- |
| Cache Analytics | Tenant-admin `GET /v1/usage` chat records. Counts use successful responses. Hit rate is (exact + semantic) / (exact + semantic + miss). Bypasses and coalesced requests are separate. Exact, semantic and coalesced successes measure responses delivered without a new generation. This reuse count is independent of a counterfactual provider-call estimate. |
| Provider Health | `GET /v1/models` lists aliases authorized for this key. Tenant accounting identifies observed provider/model pairs, attempts, outcomes, P95 attempt latency, retries, fallback dispatches, generation-attempt share and the last successful attempt's start time. Cancellations are counted separately. Live availability, worker-local breaker state and unobserved physical routes are unavailable. |
| Usage & Cost | Tokens sum recorded generation and embedding attempts independently of completion-body usage, so cached completions do not accrue new generation tokens. A missing token count makes the corresponding total unknown. Costs use the stored estimate and price version. The known subtotal, unknown-price attempt count and provider/model breakdown describe recorded estimates in USD. Actual billing and live cost avoidance are unavailable. |
| Benchmark Explorer | An allowlisted projection of the 96 hardened Phase 6 checkpoints. Filter by workload, workers and prewarm state. Inspect client percentiles, delivered rate, outcomes, expected quota rejections, errors, scheduler drops, cache lookup mean, generation calls and simulated cost. Savings appear only where the Phase 6 reporter finds a matched, reconciled A baseline. |
| Demo Lab | Opt-in Vite development tool using fixed fake-chat requests through the existing chat API. Exact reuse, approved FAQ similarity, single-flight and bypass comparison are live. Quota uses historical data. Failover is conceptual in the browser and covered by the existing integration fixture. |

Accounting reads are bounded to the latest 100 records across routes, with server-anchored 15-minute, one-hour and 24-hour views and a request-alias filter. The interface flags truncated ranges and omits compromised chart intervals even when the cutoff row belongs to another alias. Best-effort accounting can lag or lose events. A transient read failure labels the last good data stale. An authorization denial replaces that snapshot, and disconnect clears the session's data. No new backend endpoint, schema, permission, credential or dependency is required. Tenant cache diagnostics such as rejection reasons, invalidation, expiration and lookup latency remain unavailable in the live tenant API.

The [Phase 6 report](BENCHMARKS.md) describes the historical environment and workload. The explorer identifies the source file, timestamp, protocol and trace digests. Regenerate or check the static projection from the project root with:

```powershell
python -m benchmarks.verify benchmarks/results/hardened --strict-accounting
python -m frontend.scripts.export_benchmarks
python -m frontend.scripts.export_benchmarks --check
```

### Local demonstration

Use a local gateway configured solely with the deterministic fake provider and a disposable tenant. Start the gateway with the normal [local setup](../README.MD), an empty model-route override, and a fake delay of about 800 ms if testing overlap. For the optional semantic example, enable the pinned local encoder using the [Phase 7A.2 setup](#run-a-local-demonstration) and add `--approve-faq` when provisioning a fresh tenant.

```powershell
$demoKey = docker compose exec -T gateway python -m app.db.provision --name phase-7a3-demo --admin --exact-ttl-seconds 600
cd frontend
npm.cmd ci
$env:VITE_ENABLE_LOCAL_DEMOS = '1'
# Set GATEWAY_PORT to match the fake-only gateway if it is not using 8000.
npm.cmd run dev
```

Connect with the disposable key privately in Demo Lab. Select a scenario to run at most three requests within a 15-second browser budget. Use **Cancel active run** to abort in-flight browser requests. The Inspector includes the request IDs and recorded attempts after accounting drains. The latency comparison displays individual browser timings. Quota and failover have no browser dispatch, provider probe, fault trigger or tenant-policy control. Production builds display the guided explanations and historical evidence only.

### Verification

- ESLint, strict TypeScript, Prettier and the Vite production build passed. Vitest passed 38 tests across 10 files.
- Chrome passed 15 tests on the live and fixture run. The closed-port case was skipped by that configuration and passed separately. Screenshots are in `frontend/test-results/phase-7a3-final/` and `frontend/test-results/phase-7a3-offline/`.
- Benchmark verification matched all 96 hardened checkpoints to their protocol and replay traces, with zero incomplete accounting reconciliations. The checked-in projection matches regeneration. Tests cover empty and malformed artifact input.
- Pytest passed 48 projection, benchmark and accounting unit checks. Ruff lint and formatting checks passed for the projection scripts.
- Four targeted gateway integration checks passed for usage authorization and accounting, cross-tenant actor protection, approved FAQ reuse and fake-provider routing outage recovery.
- Local traffic used a fake-only Uvicorn process with an 800 ms artificial delay, pinned local embeddings, and disposable tenants on existing local Redis and PostgreSQL. The cache-off comparison produced BYPASS, MISS and EXACT_HIT. The FAQ pair produced MISS and SEMANTIC_HIT. The concurrency demo produced one MISS and two COALESCED responses. Cancellation stopped the serial run after its first dispatched request.
- The priced lab run recorded three priced generations totaling USD 0.000015 after the bypass and concurrency scenarios. Cached and coalesced responses added no generation cost. The tenant view retained data during a failed read and refreshed successfully afterward.

### Independent Phase 7A.3 review

The lab previously accepted any key whose authorized aliases included `fake-chat`. The route registry can still permit an authorized fallback for that alias. The lab now requires exactly one authorized alias, `fake-chat`, and repeats model discovery inside the cancellable batch before sending chat traffic. This is a browser guard for controlled tests. It depends on a disposable tenant and a dedicated fake-only gateway with stable configuration. Model discovery and chat are separate requests, and the browser does not enforce gateway routing.

The shared batch now distinguishes expiration of the total run budget from user cancellation. A timeout or cancellation stops the remaining serial work. Usage displays **Unavailable** for an attempted group with no priced records, and retains a genuine zero when an estimate is recorded at zero. The historical quota link now opens the explorer with its quota workload selected.

| Review area | Outcome | Remaining boundary |
| --- | --- | --- |
| Cache arithmetic | Compared successful live chat accounting to the displayed hit rate and separate coalesced count. Verified capped windows retain their original cutoff under alias filtering. | Latest-100 sample and asynchronous accounting. Cache diagnostics lack a tenant API. |
| Provider reliability | Checked the attempt fields against the router and exercised offline provider failure, fallback and breaker behavior in the existing gateway fixture. The tenant panel labels fallback dispatches separately and leaves availability and breaker state unavailable. | Worker-local gauges and unobserved routes remain outside the tenant contract. |
| Tokens and estimated cost | Compared fake generation records and the known subtotal. Cached and coalesced completions contributed no generation attempts. Tests distinguish missing, zero and precise decimal estimates. | Billing and counterfactual savings are unavailable. |
| Historical benchmark evidence | Verified all 96 hardened checkpoints against the protocol, replay traces and reconciliation checks. The browser projection matched regeneration. | Historical local campaign with synthetic generation prices. |
| Authorization and isolation | Queried live accounting with separate admin credentials and exercised member denial. The analytics regression covers removal of previously authorized data after a denial followed by an outage. | Only tenant-authorized samples are exposed. |
| Guided lab and cancellation | Verified exact and semantic reuse, bypass, coalescing, mixed-alias denial before dispatch, cancellation and the 15-second serial deadline. Quota remains historical and failover conceptual in the lab. | Three chat requests per batch, one active batch per console tab. Cross-tab traffic remains subject to gateway limits. |
| Freshness and earlier workflows | Exercised last-good stale data, recovery, closed-port navigation, Overview, Playground, Inspector and Architecture Explorer. | Refresh time measures receipt of the snapshot. It cannot certify that accounting has drained. |

- The live lab accounting contained six successful chats with one exact hit, two misses, two coalesced responses and one bypass. The browser displayed a 33.333% hit rate. The three successful fake generation attempts totaled USD 0.000015 in recorded estimates. A separate tenant admin key saw none of those chats.
- ESLint, Prettier, strict TypeScript and the production build passed. Vitest passed 39 tests across 11 files. Pytest passed 65 projection, benchmark, accounting and routing unit tests.
- The final full Chrome run passed 15 checks, with one failure and one configuration-specific skip. The live FAQ test received two gateway `MISS` outcomes, which the lab reported accurately. The same test on a fresh tenant passed separately with `MISS` followed by `SEMANTIC_HIT`. The reviewed browser data did not identify the reason for the failed semantic reuse. The skipped closed-port check passed separately. Evidence is in `frontend/test-results/phase-7a3-review-final/`, `phase-7a3-review-faq/` and `phase-7a3-review-offline/`.
- One initial 100-request gateway burst returned two `coordination_busy` responses with Redis lookup and snapshot timeouts. The recorded behavior matches the documented [Phase 6 recovery boundary](PHASE6_REVIEW.md#single-flight-recovery-checks). All nine selected backend integration cases, including three 100-request bursts, passed when rerun with the browser suite idle. This review left backend code and timing budgets unchanged.

## Pending

- 7A.4 — Responsive refinement, accessibility and UX review
- 7A.5 — Security, integration tests, documentation and release review
