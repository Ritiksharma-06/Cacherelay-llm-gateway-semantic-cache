# Phase 7A console delivery and remaining work

The optional post-V1 frontend is implemented through Phase 7A.5 and was
rechecked in the Phase 7A.6.3 local HTTPS fixture. The [route and status
matrix](FRONTEND_STATUS.md#public-explorer-and-live-console) defines what a
visitor can do and what was tested. The [design guide](FRONTEND_DESIGN.md)
covers presentation. Release readiness is tracked in
[development status](DEVELOPMENT_STATUS.md#current-phase).

## Delivered

| Milestone | Scope and verified boundary |
| --- | --- |
| 7A.0 | Responsive React shell, routing, theme, health client, development and built preview. |
| 7A.1 | Explicit live health and an authorized Overview with recent tenant activity from usage. |
| 7A.2 | Playground, comparison, request inspection, architecture and API documentation. Inspector uses observed response and accounting metadata. |
| 7A.3 | Cache Analytics, Provider Health, Usage & Cost, historical Benchmark Explorer and a bounded local Demo Lab. |
| 7A.4 | Responsive/accessibility refinement and a signed-out education path with the Architecture Explorer, Distributed Systems timelines and Engineering Deep Dive. |
| 7A.5 | Local integration, browser and release review, benchmark sanitization and negative access checks. |
| 7A.6.3 | Production build behind local Nginx TLS, public/authorized route checks, closed-target checks and historical checkpoint integrity verification. |

React Router owns URLs and the shell. TanStack Query manages cancellable
same-origin server state. Keep drafts, theme and educational playback local.
The central transport validates response data and uses fixed proxy paths.
The explorer uses native React controls, Lucide and SVG. Initial React Flow
and Recharts suggestions were superseded by the shipped local components.
Give graphs an accessible textual or tabular equivalent.

## Live contracts and public education

- Overview shows liveness, readiness and a capped recent accounting sample.
  Signed-out visitors see education until they explicitly open live checks.
- Playground discovers authorized aliases and sends explicit user submissions.
  Inspector combines bounded in-memory history with matching tenant-admin
  accounting when available. Do not infer missing stages.
- Cache Analytics shows observed cache outcomes from recent tenant records.
  Provider Health uses observed generation attempts and authorized aliases.
  Usage & Cost shows recorded token counts, stored estimates, unknown costs
  and pricing scope. A replay does not create a fresh upstream charge.
- Architecture, engineering notes, timelines, docs, historical benchmarks
  and the public Demo Lab work with the gateway offline. The benchmark page
  ships the vetted 96-checkpoint hardened campaign. Later direct and TLS
  experiments remain in the repository reports.
- The live lab is a development feature gated by the explicit opt-in flag
  and an isolated fake-only gateway with disposable tenants. There is no
  production fault API. Historical quota and conceptual failover provide
  evidence for behaviors unsafe to expose as public live controls.

FastAPI owns all roles, grants, cache policy and tenant scoping. Keep gateway
keys in memory, clear private state and cancel requests on session exit.
Usage remains tenant-admin only. Serve the static SPA and allowlisted
same-origin paths over TLS for a live deployment. Keep invalidation, metrics,
stores, dashboards and tracing off the public edge. Use Vite only for local
development and preview. Do not embed demo keys, provider secrets or private
prompts in production files.

## Deferred integration and release gates

Tenant-wide aggregates, semantic eligibility/rejection breakdowns, sanitized
trace lookup and operator breaker snapshots need reviewed server contracts.
The initial proposal to add these APIs remains deferred. A future controlled
live fault runner would require a synthetic-only isolated environment,
server-defined scenarios and hard concurrency, duration and cleanup limits.

Existing coverage includes Vitest and exporter tests, type checking, lint,
formatting, production build and Playwright Chrome coverage across live
fixture, closed target, mobile widths, both themes, keyboard and axe.
Preserve separate public/offline and authorized E2E paths. A static public
release still needs an approved host and trusted TLS/deep-link checks.
Hosted live console release depends on the backend capacity, CI and staging
gates. See [frontend status](FRONTEND_STATUS.md) and
[local HTTPS verification](PHASE7A6_3_VERIFICATION.md).
