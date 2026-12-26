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

## Pending

- 7A.2 — Playground, inspector, architecture and API documentation
- 7A.3 — Analytics, providers, cost, benchmarks and isolated lab
- 7A.4 — Responsive refinement, accessibility and UX review
- 7A.5 — Security, integration tests, documentation and release review
