# Phase 8.1 deployment checkpoint

See [deployment commands](DEPLOYMENT.md) and the
[release checklist](RELEASE_CHECKLIST.md).

## Implementation

- Read-only CI on branch updates and pull requests, preserving the existing
  store fault drills, observability and integration checks. Added dependency
  audits, frontend tooling and browser tests, private hosted-style TLS
  smoke, a manual exact-cache benchmark and a tag-validated GHCR workflow.
- Pinned base images and pinned dependency resolution for both builds.
  The gateway runtime uses a non-root account and excludes the optional
  encoder. The edge uses the stock Nginx master/worker privilege model.
- Two fake-only gateways and a one-shot migration on shared private stores.
  Nginx TLS ingress permits only console-facing routes. Prometheus has no
  published port. Grafana binds to loopback.
- Static Pages build with an offline-only browser client, SPA fallback on
  Pages and a deny-network CSP. The TLS deployment serves the connected build.

## Local verification

| Check | Result |
| --- | --- |
| Backend | Clean Python 3.12.10 development lock install, `pip check`, Ruff lint and format, strict mypy on 86 sources, 261 unit tests, six exporter tests and the historical projection check passed. The runtime lock installed from wheels in the Linux gateway build. |
| Frontend | Clean Node 24.22.3 `npm ci`, ESLint, strict TypeScript, 41 Vitest tests, Prettier on LF files and both production builds passed. Chrome passed the public journey against the built artifact. The narrow asset scan found no credential-shaped strings, DB URLs or source maps. |
| Frontend regression browser suite | 25 passed and eight environment-dependent cases were skipped on the first development-server run. Four cases timed out during concurrent build and file refresh activity. All four passed on a serial rerun. Hosted live cases are tracked separately. |
| Advisories | `pip-audit` reported no known vulnerabilities in the runtime and development Python locks. `npm audit` reported zero vulnerabilities. Image OS package review remains a release gate. Python dependencies have exact version pins and the lock files do not contain wheel hashes. |
| Containers | Both images built. Docker reported 74.1 MB for the gateway image and 28.9 MB for the edge image. Hosted Compose validated and started PostgreSQL, Redis, the migration job, two gateways, Nginx, Prometheus and Grafana. Alembic reported no drift. The self-signed loopback certificate was verified by the smoke client. Nginx served a deep link, returned 401 for anonymous model access, and denied operator and unapproved API paths. Prometheus scraped both replicas. |
| Hosted browser and shutdown | Three Chrome cases passed for dashboard usage, member access restrictions, and the authenticated Playground with exact cache replay. The stopped replica completed application shutdown and exited 0. The first readiness call after stopping it received 504. A retry reached the surviving replica and returned ready. |
| Development integration | The first full local run passed 170, failed two and skipped one optional encoder case. `test_burst_100[2]` returned 80 timeouts and 20 coordination-busy errors. The lease-replacement test did not acquire the expected lease. The legacy Compose HTTP smoke served 93/100 and returned seven 503s on its first burst. These runs overlapped other local validation on the shared Windows/Docker host. The overlap does not establish their cause. In a sequential rerun, all four targeted integration cases passed and the Compose smoke served 100/100 with one generation and matching PostgreSQL accounting. |
| Serial integration rerun | 171 passed, one failed and one optional encoder case skipped. The initial two failures passed. `test_takeover_attempts_bounded` observed five acquisition calls where it expects three. That test passed on its own. The full integration suite is still a release gate. The retry budget and assertions were preserved. |
| Development recovery and monitoring | With each store stopped independently, liveness stayed 200 and readiness returned 503, then recovered to 200 after restart. Prometheus configuration and authenticated scrapes passed. Grafana validated 20 panels and 27 queries. The disposable projects use distinct names and retain their volumes. |

## Release decision

GitHub-hosted CI on the exact revision, GHCR publication, trusted staging TLS,
Cloudflare deployment, and rollout/rollback qualification are pending.
The [Phase 7A.6.3 evidence](PHASE7A6_3_VERIFICATION.md) remains historical.
It verified the previous topology's local TLS, store recovery, tenant
isolation and graceful drain. It showed incomplete and slow sustained traffic
at the existing capacity target. The new local failures show the burst and
coordination problem still matters for release qualification. The trigger
remains unresolved. The sustained performance benchmark was not rerun.
The [encoder advisory snapshot](PHASE7A6_3_DEPENDENCIES.json) still blocks
optional encoder distribution until its dependencies and replay are qualified.

## Resume

Use the commands in the runbook to verify an exact candidate. Authorize and
evaluate the educational site separately. Keep a public live backend release
on hold pending clean integration evidence, staging and capacity qualification.
Phase 8.2 has not started.
