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

## Pending

- 7A.1 — Live overview, session and scoped API integration
- 7A.2 — Playground, inspector, architecture and API documentation
- 7A.3 — Analytics, providers, cost, benchmarks and isolated lab
- 7A.4 — Responsive refinement, accessibility and UX review
- 7A.5 — Security, integration tests, documentation and release review
