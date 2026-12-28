# Deploy CacheRelay

Phase 8.1 provides a static public site and a single-host, fake-provider
reference deployment. See [deployment status](DEPLOYMENT_STATUS.md) for the
verification record and [release checklist](RELEASE_CHECKLIST.md) for the
approval gates. The hosted example still requires staging qualification.

## Choose a configuration

| Configuration | Purpose | Connection policy |
| --- | --- | --- |
| Root `compose.yaml` and Vite | Local development | Loopback listeners and development-only PostgreSQL passwords |
| `docker/hosted/compose.yaml` | Isolated fake-provider demo and staging rehearsal | Nginx TLS ingress with two underlying gateways and private stores |
| `npm run build:public` | Cloudflare Pages at a domain root | Offline educational UI with gateway transport and credential entry disabled |

Use Docker Compose v2.24+ or v5 with Linux containers and a dedicated host for
the hosted example. Both replicas and both stores share a failure domain.
PostgreSQL is persistent. Redis state is deliberately transient. Nginx
resolves replica addresses through Docker DNS and uses short idle upstream
connections. It does not replay a request against a second worker after a
proxy failure. A worker or release restart can interrupt requests.

## Configure the host

From the repository root in Bash, provision a private configuration directory.
Install a certificate from a trusted CA, with the full chain in `edge.crt` and
the private key in `edge.key`. Store the directory outside the build contexts.
Set the certificate name to match the deployed hostname and arrange renewal.

```bash
umask 077
cp docker/hosted/.env.example docker/hosted/.env.production
openssl rand -hex 32    # Run separately for each of the four secret values.
chmod 600 docker/hosted/.env.production
```

| Name | Hosted use |
| --- | --- |
| `POSTGRES_PASSWORD` | PostgreSQL bootstrap administrator password. Never used by gateway connections. |
| `APP_DB_PASSWORD` | Separate PostgreSQL application-role password. Use hex to satisfy URL encoding and keep the env-file value literal. The entrypoint initializes the role once on a fresh volume. |
| `METRICS_TOKEN` | Separate bearer secret for gateway metrics. Prometheus reads it from a Compose secret. |
| `GRAFANA_PASSWORD` | Separate Grafana bootstrap password when enabling observability. Rotate the persisted Grafana account explicitly. |
| `TLS_DIR` | Absolute host path containing the certificate chain and private key, mounted read-only at the edge. |
| `EDGE_BIND`, `HTTPS_PORT` | Default `127.0.0.1:38443`. Set a deliberate host bind and port 443 for authorized staging only. Permit TCP 443 in the host firewall and restrict staging access. |
| `GRAFANA_PORT` | Loopback-only Grafana port, default `3000`. Reach it with `ssh -L 3000:127.0.0.1:3000 operator@host`. Prometheus has no published port. |
| `GATEWAY_IMAGE`, `FRONTEND_IMAGE` | Optional immutable GHCR references, used with `--no-build`. Retain the release checkout containing the matching Compose configuration. |

The gateway receives `DATABASE_URL`, `REDIS_URL`, and the metrics token at
runtime. Docker administrators and processes with access to the Docker API can
inspect runtime environment variables or mounted secrets. Restrict host
access and keep env files, TLS keys, raw backup data, and provisioning output
private. Use `docker compose config --quiet` so the rendered secrets stay out
of terminal and CI logs. Changing the environment file does not rotate
credentials in an initialized database. Rotate roles in PostgreSQL first in
a maintenance window and restart both workers with the new configuration.

The hosted file does not configure provider credentials and gateway networks
are internal. The default route uses `fake-chat`. The local development
settings in [the root example](../.env.example) include optional
`CACHERELAY_OPENAI_API_KEY`, `OPENAI_MODEL`, and `MODEL_ROUTES`.
Real providers require a separate authorized configuration and qualification.
Never prefix provider keys with `VITE_` or set them in Cloudflare Pages.

## Start, migrate and smoke-test

```bash
export COMPOSE_FILE=docker/hosted/compose.yaml
export COMPOSE_PROJECT_NAME=cacherelay-hosted
export COMPOSE_PROFILES=observability  # Optional
export COMPOSE_ENV_FILES=docker/hosted/.env.production
docker compose config --quiet
docker compose build gateway edge                # For a local checkout build
# docker compose pull                            # For a digest-pinned registry deployment
docker compose up --no-build -d --wait --wait-timeout 120
docker compose exec -T gateway python -m alembic current
docker compose exec -T gateway python -m alembic check
```

The one-shot migration must succeed before either gateway starts. Back up and
verify the restore before changing the deployed schema. For an upgrade, use
a maintenance window. Stop edge and gateway traffic, apply the new migration
once, then start both gateways and the edge. Ensure the new service containers
are using the intended digests. For a registry-based maintenance rollout with
the approved image references already set, run the following.

```bash
docker compose stop edge gateway peer
docker compose pull migrate gateway peer edge
docker compose up --no-build -d --wait --wait-timeout 120 edge
docker compose exec -T gateway python -m alembic check
```

```bash
docker compose exec -T gateway python -m app.db.provision --name demo --exact-ttl-seconds 60
# Add --admin only for an operator-controlled tenant usage test.
curl -fsS https://YOUR_HOST/health/live
curl -fsS https://YOUR_HOST/health/ready
curl -sS -o /dev/null -w '%{http_code}\n' https://YOUR_HOST/v1/models  # Expect 401
```

Capture the issued gateway key privately once. Hand it only to its intended
tenant. Use the same HTTPS origin to open the console, enter the key, select
`fake-chat`, and submit an explicit request. Verify a member key receives 403
on `/v1/usage?limit=100`, an admin sees only its own tenant, and both replicas
are healthy. The edge publishes only GET liveness, readiness, models and the
fixed usage query, and POST chat. Metrics, OpenAPI, cache invalidation,
Grafana and Prometheus stay off the public ingress. The SPA owns `/docs`.

The browser uses relative URLs and sends no cookies. Use the same HTTPS
origin for the frontend and its gateway. No cross-origin access is configured
and FastAPI adds no CORS allowlist by default. Nginx strips forwarded identity
headers and Uvicorn accepts no forwarded IPs in the hosted profile. If adding
an external proxy later, configure an explicit trusted-hop boundary with
network ACLs and narrowly reviewed forwarding and origin rules. Avoid
wildcard proxy trust and wildcard credentialed CORS.

For a disposable local TLS run, use a fresh project name and the loopback
defaults. The helper creates an IP-SAN self-signed certificate and random
test secrets. Keep the test directory private and out of Git.

```bash
export COMPOSE_FILE=docker/hosted/compose.yaml
export COMPOSE_PROJECT_NAME=cacherelay-hosted-smoke
export COMPOSE_PROFILES=observability
work=$(mktemp -d)
export TLS_DIR="$work/tls"
export COMPOSE_ENV_FILES="$work/smoke.env"
GITHUB_ENV="$COMPOSE_ENV_FILES" bash docker/hosted/prepare-smoke.sh
docker compose config --quiet
docker compose build gateway edge
docker compose up --no-build -d --wait --wait-timeout 120
bash docker/hosted/smoke.sh
docker compose stop peer
curl -fsS --retry 5 --cacert "$TLS_DIR/edge.crt" https://127.0.0.1:38443/health/ready
docker compose down
```

## Run CI checks locally

From the repository root in a clean Python 3.12 virtual environment, run
`python -m pip install -r requirements-dev.lock`, `python -m pip check`,
`python -m ruff check .`, `python -m ruff format --check .`,
`python -m mypy`, `python -m pytest -q`,
`python -m pytest -q frontend/scripts` and
`python -m frontend.scripts.export_benchmarks --check`. With the development
Compose stores running on the test ports, run `python -m pytest -m integration -q`.
Use the [isolated port setup](../benchmarks/README.md#start-isolated-dependencies)
when regular development services are in use. Run the two `pip-audit`
commands in [CI](../.github/workflows/ci.yml) from a separate audit venv.

From `frontend`, run `npm ci --no-audit --no-fund`, `npm audit --audit-level=low`,
`npm run lint`, `npm run typecheck`, `npm run format:check`, `npm test` and
`npm run build`. Install Chromium with `npx playwright install chromium` and
run `CACHERELAY_SMOKE_OFFLINE=1 GATEWAY_PORT=38181 npm run test:e2e -- --workers=1`
with port 38181 unused. The [CI workflow](../.github/workflows/ci.yml) shows
the disposable tenant setup and browser selectors for the TLS stack.

## Publish the educational site on Cloudflare Pages

From the approved release checkout with Node 24.22.3, build the public mode.

```bash
cd frontend
npm ci --no-audit --no-fund
npm run build:public
npx playwright install chromium
CACHERELAY_PUBLIC_TEST=1 npm run test:e2e -- public.spec.ts -g 'public journey'
```

After approval, upload `frontend/dist` to a Cloudflare Pages Direct Upload
project using the dashboard. If using an already authorized Git-integrated
project, set root directory `frontend`, `NODE_VERSION=24.22.3`,
`SKIP_DEPENDENCY_INSTALL=1`, build command
`npm ci --no-audit --no-fund && npm run build:public`, and output directory
`dist`. Control production branch deployments in the Pages settings.
Use a root-mounted origin. Publish `dist/_headers` with the build. Pages serves
SPA deep links when no top-level `404.html` is present. Keep Functions, workers,
gateway URLs, and secrets out of this site. Use the separate TLS origin if
users need authenticated live tools.
[Pages build image](https://developers.cloudflare.com/pages/configuration/build-image/)
· [Pages routing](https://developers.cloudflare.com/pages/configuration/serving-pages/)
· [Pages response headers](https://developers.cloudflare.com/pages/configuration/headers/)

On the uploaded site, check trusted HTTPS, headers including
`Content-Security-Policy`, assets, hard refresh of
`/architecture?view=engineering`, simulations in `/demo`, historical results
in `/benchmarks`, and the disconnected Playground. Confirm the browser issues
no gateway requests while navigating the public pages. Roll back a static
release to the previous verified Pages deployment if needed.

## Operate and roll back

- **Shutdown.** Stop `edge` first to drain ingress, then `gateway peer`, then
  stores and observability. Uvicorn attempts graceful shutdown before the
  20-second Compose stop limit. Check worker shutdown and usage metrics.
  `docker compose down` retains named volumes. Never add `--volumes` during
  routine shutdown.
- **Back up PostgreSQL.** Keep encrypted off-host copies of custom-format
  dumps made with `docker compose exec -T postgres pg_dump -U postgres -Fc
  cacherelay > backup.dump` in Bash. Preserve role/grant configuration and
  record the Alembic head. Rehearse `pg_restore` on a separate project, then
  check migrations, authentication and usage. Define and test RPO/RTO before
  serving tenants. Redis is transient. Restarting it clears cache and quota
  state, so plan for a cold cache and reset admission buckets.
- **Dependency incidents.** Liveness reports the worker process. Readiness
  returns 503 when Redis or PostgreSQL fails its bounded probe. Identity and
  admission fail closed on dependency loss. PostgreSQL usage writes use a
  separate bounded pool and queue. Overflow, exhausted retries, and hard
  termination can lose events. Committed rows persist. Usage is best-effort
  accounting. See [operations](Operations.md).
- **Saturation.** Monitor 429 versus 503/5xx, cache timeouts, provider
  admission and attempts, Redis memory and rejected writes, DB pool wait,
  usage queue drops, readiness and per-replica CPU/memory. Tune pools and
  request caps only with measured headroom. Both workers consume store
  connections independently.
- **Monitoring.** The optional local Prometheus and Grafana services persist
  on the same host. Check both gateway scrape targets and the dashboard.
  Configure alert delivery and test alerts for missing scrapes, sustained
  readiness or error failures and accounting loss before hosting tenants.
  Off-host telemetry, durable trace storage, managed backups and host
  redundancy need a separate operational decision.
- **Backend rollback.** Record both image digests, the Compose revision and
  database migration state before promotion. Stop ingress, then restore both
  prior image references and the matching configuration. Roll images back
  only if the previous code works with the current schema. Otherwise restore
  a rehearsed pre-release backup or apply a reviewed forward fix. A restore
  can lose writes committed after the backup. Verify both workers, tenant
  permissions, migrations and provider/usage behavior before reopening ingress.
