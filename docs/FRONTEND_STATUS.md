# Frontend status

## Phase 8.2 public showcase

The public Overview guides visitors through Architecture Explorer, Engineering
Deep Dive, Demo Lab and Benchmark Explorer. The same site includes the live
console setup guide and links to the GitHub source. Gateway routes show
connection guidance. The connected build serves the live dashboard from the
gateway's HTTPS origin.

Chrome exercised the public artifact with its CSP, six viewport widths and
both themes. The early theme script restores the saved preference on refresh.
The [deployment checkpoint](DEPLOYMENT_STATUS.md#phase-82-public-frontend-deployment-readiness)
records local validation and the pending Pages deployment.

## Phase 8.1 public build

`npm run build:public` produces the Cloudflare Pages artifact in `dist` with
gateway fetches and credential entry disabled. Its Pages response headers
also block outbound browser connections. Architecture Explorer, conceptual
simulations, Engineering Deep Dive and the historical benchmark explorer
remain available. The regular container build retains the same-origin live
console.

In a clean Node 24.22.3 install, ESLint, strict TypeScript, 41 Vitest cases,
both production builds and the Chrome public journey passed. Prettier passed
on a checkout-equivalent LF copy. Chrome verified deep links and refresh,
public content, disconnected Playground and no gateway requests. The
Cloudflare deployment itself is pending. See [deployment](DEPLOYMENT.md).

## Current verification through Phase 7A.6.3

All ten console routes ship. The [access matrix](#public-explorer-and-live-console)
describes the current offline and authorized views. Phase headings below
record historical delivery and verification. Current hosted status is
tracked in [development status](DEVELOPMENT_STATUS.md#current-phase).

- Clean install, historical npm audit with zero findings, TypeScript,
  ESLint, Prettier, production build, 41 Vitest cases and six exporter
  cases passed. The exporter pins the original measured protocol and
  checks checkpoint contents. The 96-run public projection matched.
- Chrome passed 32 production HTTPS cases. Closed-target and development
  FAQ fixture checks brought the total to 37 distinct passes. The
  historical responsive/axe checks exercised ten console routes at six
  widths in both themes and 64 public/console scans. Cross-browser and
  comprehensive screen reader coverage remain unverified.
- Local production ingress allowed explicit health, models, chat and
  the fixed latest usage query only. Anonymous protected requests,
  member restrictions, tenant histories and private operator paths were
  verified. Public pages and conceptual playback worked with a closed
  gateway. The live Demo Lab remains development-only.
- Static publishing is conditional on host-specific HTTPS and deep-link
  validation. Live hosted console release is held with the backend.
  The local TLS functional checks passed and its sustained-load gate
  failed. [Verification report](PHASE7A6_3_VERIFICATION.md)

## Phase 7A.5 release review

27 December 2026 · [Findings and full matrix](PHASE7A5_REVIEW.md).
The optional console passed local functional and layout verification.
Use the [access matrix](#public-explorer-and-live-console) for the current
routes. Earlier milestone descriptions below are historical.

| Check | Observed result |
| --- | --- |
| Install and build | Isolated `npm.cmd ci` installed 248 packages. npm audit reported zero vulnerabilities. Strict TypeScript, ESLint, Prettier and production build passed. Main JS 336.95 kB before gzip. |
| Regression tests | 41 Vitest cases in 11 files and 5 Python exporter tests passed. Analytics clears its alias filter on 403. Sparse positive daily rates stay distinct from zero. Chat rejects inconsistent token totals. The exporter rejects invalid k6 values before publication. |
| Browser | Installed Chrome, one worker. 36 tests passed with an isolated live target and 5 with a closed target. Four public cases overlap, giving 37 distinct passes. All six live test tenants were disabled afterward. |
| Public and responsive | The public journey guarded 12 views against gateway calls. Ten console routes at six widths in both themes passed. Axe reported no violations in 24 public and 40 console scans per complete matrix. Keyboard navigation, fit, zoom, reduced motion and credential rejection passed. |
| Production preview | With a closed gateway target, 12 public deep links loaded with no fetch, XHR or WebSocket requests. Playback worked. JSON requests for metrics, invalidation, a different usage limit and an extra models query returned 404 without a cross-origin grant. |
| Historical evidence | Strict verification reconciled 96 checkpoints. The projection check matched. Marker scans found no matching credentials, private key headers, connection URLs or sensitive JSON keys in the projection or production assets. |

To reproduce, use the [host gateway setup](#run-a-local-demonstration)
against disposable stores with the pinned FAQ model, fake delay 800 ms and
an empty model route override. For the pricing assertion set the fake-v1
generation price to USD 1 input and USD 2 output per million tokens with
version `demo`. Use six separate fresh fake-only tenants, each with a
600-second exact TTL. Supply keys privately in the test process environment.

- Set `CACHERELAY_SMOKE_ADMIN_KEY`, `CACHERELAY_LAB_ADMIN_KEY` and
  `CACHERELAY_PLAYGROUND_ADMIN_KEY` to distinct admin credentials.
- Use an ordinary member for `CACHERELAY_PLAYGROUND_MEMBER_KEY` and separate
  FAQ-approved admins for `CACHERELAY_PLAYGROUND_SEMANTIC_KEY` and
  `CACHERELAY_LAB_SEMANTIC_KEY`.
- In `frontend/` set `PLAYWRIGHT_CHANNEL=chrome`, the matching `GATEWAY_PORT`,
  `VITE_ENABLE_LOCAL_DEMOS=1` and `CACHERELAY_LAB_CHECK_PRICING=1`.
  Run `npm run test:e2e -- --workers=1 --grep-invert "closed gateway target"`.
  A single worker keeps the smoke tenant empty until the lab's isolation
  check finishes. Never put keys in Vite variables.
- In a separate shell without keys or the lab flag, set `GATEWAY_PORT` to
  a closed port, `CACHERELAY_SMOKE_OFFLINE=1` and the Chrome channel.
  Run `npm run test:e2e -- --workers=1 --grep "closed gateway target|public.spec.ts"`.

Chrome and automated accessibility checks leave other engines, real
devices and screen-reader behavior unverified. Static hosting requires
SPA fallback. Keep the development gateway and operator endpoints private.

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

## Phase 7A.4 UI refinement and accessibility

### Browser audit and changes

- The baseline rendered all ten routes and the unknown-route fallback at
  360, 390, 768, 1024, 1440 and 1920 CSS pixels in both themes. Chrome
  reported zero viewport overflows across those 132 checks. At 390 px, the
  full request ID occupied almost the entire visible activity table. IDs
  now wrap and the labeled table region supports horizontal scrolling.
  The benchmark table also used most of the page height and wrapped each
  run identifier across several lines. Its comparison region now scrolls
  within the card and keeps the column headers visible.
- The wrapped architecture path was hard to follow on narrow screens, and
  the full component button grid pushed component details down. The mobile
  diagram now reads from top to bottom. A component selector provides access
  to the full catalogue alongside the details.
- Missing token readings looked like low values because the chart drew an
  axis and gap marks even for an entirely unavailable series. The plot is
  omitted in that state and the data disclosure identifies unavailable
  intervals. Each chart now offers one keyboard disclosure for its data,
  with interval previews for pointer users. The Overview label specifies
  recorded generation attempts, and benchmarks label delivered throughput.
- The shell now lets Tab reach the skip link on initial load and moves focus
  into the destination on route changes. The native navigation dialog
  returns focus on Escape. Control outlines are stronger in both themes,
  touch targets are larger on coarse pointers, and health announcements
  focus on the current status and explanation.
- Overview and API Documentation guide users through local provisioning,
  the first request, exact reuse and single-flight. Links distinguish live
  inspection, conceptual architecture and historical benchmark evidence.
  The Playground places validation beside the request controls and gives
  next steps for model lookup, key rejection and failed requests.
- Overview now replaces its last accepted accounting snapshot on a
  401 or 403. A failed manual recheck cannot reveal the old snapshot.
  Manual refresh can recover access, while automatic polling pauses on denial.
  Routine transient failures still identify last-good readings as stale.

### Performance and privacy

- Vite now builds separate route chunks behind the shared console shell.
  Architecture data and the benchmark projection load on their routes.
  Request Inspector and Playground format JSON and commands when opened.
  The primary Overview remains available in the entry bundle.
- Production code uses the existing same-origin allowlist and credential
  redaction. The browser fixture checks storage after connecting, and
  the live session checks exercise member denial and tenant-scoped
  accounting. Request and provider response data are rendered as text.
  Bash and PowerShell exports use a bearer placeholder with shell-specific
  quoting. The only application setting stored across sessions is the theme.
- Query options retain the existing 15-second health and 30-second tenant
  accounting polling intervals. Analytics reuses its window computation when
  no alias filter is active. Explicit refresh continues to revalidate the
  enabled reads, and lab dispatch continues to verify the model alias afresh.
- The production bundle scan found zero strings matching gateway key,
  provider key and async PostgreSQL connection URL signatures. This check
  covered the emitted JavaScript for both builds. Axe is a pinned test-only
  dependency.

### Before and after measurements

Windows, Node 24.22.3, Vite 8.4.6 and Chrome 159.0.8154.113. Nine alternating
first visits per production build at 1440 × 950, using fresh browser
contexts, local Vite preview, mocked health and a one-record accounting
fixture. Paint and DOMContentLoaded timings are local observations.
The baseline FCP ranged from 228 to 864 ms and the final FCP from 212
to 344 ms. The final median FCP and DOMContentLoaded times were a few
milliseconds higher on this local run.

| Measurement | Before | After |
| --- | ---: | ---: |
| Initial JS, uncompressed | 422,389 B | 329,114 B |
| Initial JS, HTTP encoded payload | 121,969 B | 104,062 B |
| Total emitted JS, uncompressed | 422,389 B | 430,540 B |
| Median first contentful paint | 260 ms | 264 ms |
| Median DOMContentLoaded | 111.4 ms | 114.5 ms |
| Connected Overview DOM elements | 699 | 622 |
| Explicit main-content tab stops in that fixture | 31 | 1 |
| API reads through the first connected render | 3 | 3 |

Overview requests one JS resource in both builds. In the final build,
the first Architecture visit adds 3,395 encoded bytes and the first
Benchmark visit adds 8,198. Both were included in the original entry.
Cold font transfer was 48,368 bytes in both builds. The read sequence
was liveness, readiness and one tenant usage request. Raw timing and
asset observations are in the local
[performance artifact](../frontend/test-results/phase-7a4/performance.json).

### Verification and acceptance

| Gate | Verified result |
| --- | --- |
| Browser audit and visual refinement | Reviewed layout and data presentation across every console route, with desktop and mobile comparisons in both themes. |
| Responsive layouts | 120 route and viewport checks passed at 360, 390, 768, 1024, 1440 and 1920 CSS pixels in both themes. The shell suite also passed at 320 px and covered the unknown-route fallback. Twelve production preview checks covered representative routes with a 390 px touch viewport and an effective 720 CSS px at 2× scale. |
| Accessibility | Axe 4.14.1 reported zero WCAG A/AA violations in 40 scanned route and theme combinations at 390 and 1440 px. Chrome keyboard checks covered skip navigation, destination focus, drawer dismissal and focus return, chart disclosures, table scrolling, diagram selection, benchmark selection and form feedback. Calculated control border contrast ranged from 3.45:1 to 3.74:1 against the relevant theme surfaces. |
| Getting started and core workflows | The browser walked through connection, authentication, Overview, Playground, Inspector, Architecture, Cache Analytics, Provider Health, Usage & Cost, Benchmark Explorer and Demo Lab. Live fake-provider checks observed bypass, exact reuse, two coalesced followers, cancellation and tenant-admin accounting. The optional local model exercised approved FAQ reuse in both entry points. |
| Performance | Production entry JS decreased by 22.1% uncompressed and 14.7% over local HTTP. First visits made the same number of API reads. |
| Connection and privacy | Verified closed-port navigation, stale data, refresh recovery, revocation followed by an outage, rejected model discovery, member denial, separate tenant usage, credential placeholders and session clearing. |
| Project checks | ESLint and Prettier passed. Strict TypeScript and production build passed. Vitest passed 39 tests across 11 files. Chrome passed 15 refinement tests, 14 live and fixture smoke tests, 2 FAQ tests and 1 closed-port test in separate configurations. The four 390/1440 visual and accessibility cases passed again after the final benchmark header adjustment. |

The first optional FAQ run passed the Playground case. The Lab case
reported two gateway misses and failed its expected-sequence assertion.
Both tests passed on fresh tenants in the isolated rerun. The browser
evidence did not establish the cause of the first pair of misses.

### Local evidence and remaining limits

- Desktop [dark Overview](../frontend/test-results/phase-7a4/desktop-dark.png)
  and [light Architecture](../frontend/test-results/phase-7a4/desktop-light.png).
- Mobile [dark Playground](../frontend/test-results/phase-7a4/mobile-dark.png)
  and [light Benchmark Explorer](../frontend/test-results/phase-7a4/mobile-light.png).
- Route screenshots, live fake-provider screenshots and the offline
  screenshot are under `frontend/test-results/phase-7a4-visual-final/`,
  `phase-7a4-live-final/` and `phase-7a4-offline/`. These are local test artifacts.
- Browser coverage is Chrome. Hands-on screen-reader testing and coverage
  on other browser engines remain open. Accounting views still reflect
  the latest 100 best-effort records, provider availability and breaker
  state still require an operator data source, and historical benchmarks
  describe their recorded local configuration.

### File inventory

| Area | Files |
| --- | --- |
| Console shell, styles and access feedback | `frontend/src/app/App.tsx`, `app/session.tsx`, `api/client.ts`, `styles.css` |
| Overview and tenant analytics | `frontend/src/features/overview/Overview.tsx`, `DashboardUsage.tsx`, `DashboardCharts.tsx`, `GatewayHealth.tsx`, and `features/analytics/Analytics.tsx` |
| Playground and documentation | `frontend/src/features/playground/Playground.tsx`, `RunDetails.tsx`, `ApiDocs.tsx` |
| Architecture and benchmarks | `frontend/src/features/architecture/Architecture.tsx`, `frontend/src/features/benchmarks/BenchmarkExplorer.tsx` |
| Verification | New `frontend/e2e/refinement.spec.ts`. Updated `frontend/e2e/dashboard.spec.ts`, `frontend/src/app/App.test.tsx`, `frontend/src/features/analytics/analytics.test.tsx`, `frontend/playwright.config.ts`, `frontend/package.json` and `frontend/package-lock.json`. |
| Status | `docs/FRONTEND_STATUS.md` and `docs/DEVELOPMENT_STATUS.md` |

Phase 7A.4 is complete for the local console. Phase 7A.5 is the next
separately assigned release verification.

## Public explorer and live console

Phase 7A.4 extension · 26 December 2026. Start the frontend alone using
the [README](../README.MD#engineering-console-phase-7a-foundation). The
following matrix supersedes earlier descriptions of signed-out behavior.

| Route | Without a key | With gateway authorization |
| --- | --- | --- |
| `/`, `/?view=project` | Introduction, illustrated comparison, six getting-started steps and five use cases | Root shows the live dashboard. The project link retains access to the introduction. |
| `/?live=1` | Explicit health checks and connection form | Tenant admin usage and refresh |
| `/architecture` | Conceptual Simulation, component inspection, `?view=systems` and `?view=engineering` | Same content plus links to live tools |
| `/benchmarks`, `/docs` | Historical Benchmark Results, setup and API examples | Same public content |
| `/playground` | Editable example and copyable commands with a placeholder key | Authorized model discovery, explicit chat submission and sample runs |
| `/demo` | Seven timelines and historical quota evidence | Live lab requires a development build, `VITE_ENABLE_LOCAL_DEMOS=1`, a disposable key and an isolated fake-only gateway |
| `/inspector` | Metadata explanation and connection form | Verified session history. Only tenant admins can match server records. |
| `/cache`, `/usage` | Purpose and connection form | Tenant admin cache outcomes, attempt tokens and estimated costs |
| `/providers` | Purpose and connection form | Authorized aliases for members. Tenant admins also see recorded attempts. |

### Architecture and evidence

The 19 interactive nodes combine the compatible HTTP endpoint with FastAPI
and tenant isolation with identity resolution. Select a node for its
responsibility, technology, inputs and outputs, source paths, failure modes
and scaling constraints. The lazy-loaded map uses the existing React,
Lucide and SVG stack. It supports zoom, pan, fit, reset and a fullscreen
dialog. Playback supports pause, stepping, restart, four speeds and
reduced motion. Eight paths cover exact hits and misses, semantic hits and
rejection, bypass, a coalesced follower, quota rejection and failover.

- Checked validation and admission order against `app/api/gateway.py` and
  `app/gateway/service.py`. The registry chooses eligible routes before
  admission. Even bypass requests consume quota.
- Checked key scope and generation fencing against `app/cache/identity.py`
  and `app/cache/exact.py`. The model shows exact lookup, eligible FAQ
  checks, leader recheck, bounded follower wait and conditional publication
  from `app/coordination/singleflight.py`. A lost lease can allow duplicate
  execution. The router applies per-worker circuits and bounded attempts.
- Accounting and telemetry appear as side effects. The simulation presents
  selected paths through the code. It cannot measure stage latency or replay
  a request. Six engineering sections cover implementation choices, evidence
  and limits. All 35 distinct referenced repository paths resolved.
- The seven local timelines cover stampedes, semantic eligibility, failover,
  tenant boundaries, invalidation, replication and accounting. The two-worker
  benchmark used direct harness traffic. The later local overlay exercised
  Nginx balancing across two workers. Hosted balancing and redundant stores
  remain future deployment work. Failure injection stays outside the UI.

### Security and benchmark publication

FastAPI enforces key validity, allowed models, cache policy and tenant roles.
The browser retains the token in memory and scopes query keys by a random
session ID. Disconnect or a detected 401 aborts outstanding work and clears
private queries, drafts and runs. A 403 removes a denied accounting snapshot
while preserving member capabilities. Reload clears the session. Connecting
keeps the requested page and public Playground draft without sending chat.
Only the theme persists. No operator metrics or trace endpoint was added.

The historical public campaign comes from `benchmarks/results/hardened/`. The existing
`frontend/scripts/export_benchmarks.py` verifies the original protocol and checkpoint contents,
compares matched trials and exports approved fields to
`frontend/src/features/benchmarks/hardened.json`. The exporter check matched
all 96 reconciled checkpoints across seven workloads. Inspected the fields
and scanned for prompts, hostnames, tenant identifiers and credentials.
The production bundle scan found no matching gateway or provider keys,
private key headers or database connection strings. No campaign was rerun.
The coordinated 100-client bursts recorded one generation in this local
fake-provider campaign. Estimates and observed latencies depend on that
configuration. See [methodology and limitations](BENCHMARKS.md).

### Verification and local evidence

| Phase 7A.4 acceptance area | Verified result |
| --- | --- |
| Static checks and production | Strict TypeScript, ESLint, Prettier and Vite build passed. Main JS 336.78 kB, lazy architecture JS 35.30 kB and benchmark JS 60.60 kB before gzip. |
| Automated tests | 39 Vitest tests in 11 files and 2 Python exporter tests passed. No backend implementation changed. |
| Chrome | 36 distinct tests passed across configurations after targeted reruns. 17 shell, workflow and live gateway tests, 1 closed-port test, 3 public experience tests and 15 refinement tests. |
| Public access | 12 views at six widths with a closed gateway target and a request guard. Zero health, API or metrics calls. The production preview exercised all nodes, the timeline, benchmarks and public gates with zero fetch, XHR or WebSocket requests. |
| Layout and accessibility | Console fixtures covered ten routes × six widths × two themes. Public layouts covered 360, 390, 768, 1024, 1440 and 1920 px. Axe reported zero violations in 24 public and 40 console scans after correcting label mismatches. Keyboard, focus restoration and reduced motion passed. |
| Authentication and isolation | Direct anonymous models, usage and chat requests returned 401. Local admin, member, approved FAQ and same-browser tenant switch passed. Fixtures covered invalid and later rejected credentials, 403 followed by outage, no automatic chat and storage cleanup. Disposable test tenants were disabled. |

Inspected Chrome screenshots and changed the phone layout from five to
three columns, brought step text closer to playback and highlighted the
current connector. A live accounting assertion initially timed out. A
targeted retry after allowing for the read and correcting the tenant admin
field locator verified two coalesced responses and no first-tenant history
after switching. Local PNGs are in `frontend/test-results/explorer-evidence/`.
They include the public project, desktop and phone maps, animated miss,
semantic inspection, timeline, engineering sections, historical results
and an authenticated disposable tenant's aggregate cache view.

The map now measures its width before the first paint and uses layout zoom
for HTML nodes and SVG connectors. Reviewed regular and fullscreen Chrome
screenshots at 1.25 device pixel ratio. All three public browser tests passed
again, including zoom, fullscreen, playback and the responsive layout checks.

Follow-up Chrome testing with classic scrollbars reproduced two alternating
map sizes on first load. Initial rendering and Fit to view now use the same
width and height constraints. The map reserves scrollbar space during zoom.
The regression test checks that the initial map fits and holds one size
across 30 consecutive frames.

Verified that Vite serves `explorer.css` and applies it on Architecture and
Demo Lab. Moved the Inspector and Playground request metrics helpers into
`requestMetrics.ts` so their React modules can Fast Refresh. In Chrome an
Inspector hot update preserved the connection form input and the current
document with no Fast Refresh invalidation. All 39 frontend tests, lint,
formatting and the production build passed.

**Remaining limits.** The frontend still needs a static server with SPA
fallback for direct links. Gateway independence assumes the browser can
load those assets. Revocation is detected on the next protected response.
Chrome automation does not establish screen-reader or other engine coverage.
The latest 100 best-effort accounting records can lag. Live tests used
deterministic generation and local embeddings. No paid providers were called.

### Extension file inventory

- Added `features/overview/Introduction.tsx`, `features/architecture/{SystemMap.tsx,map.ts,Engineering.tsx,Stories.tsx,explorer.css}`
  under `frontend/src/` and `frontend/e2e/public.spec.ts`.
- Updated the shell and session, Overview and DashboardUsage, Architecture
  and its component definitions, Playground, DemoLab, Inspector, Analytics,
  BenchmarkExplorer and shared styles. Updated App, architecture and
  Inspector tests and the shell, dashboard, playground, analytics and
  refinement browser suites.
- Updated README, frontend plan, design, frontend status and development
  status. The extension required no new dependencies or backend changes.

Phase 7A.5 results are recorded [above](#phase-7a5-release-review).
