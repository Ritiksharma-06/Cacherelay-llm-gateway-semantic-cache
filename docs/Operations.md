# Usage and observability runbook

## Run locally

Use the ordinary [Compose setup](LOCAL_DEVELOPMENT.md#local-setup) for the gateway. The
`observability` profile adds Prometheus and Grafana. Use recent Docker
Compose with environment-backed secrets. In PowerShell, generate separate
temporary secrets for a new stack and retain them in the current shell.

```powershell
$env:METRICS_TOKEN = [guid]::NewGuid().ToString("N")
$env:GRAFANA_PASSWORD = [guid]::NewGuid().ToString("N")
$env:COMPOSE_PROFILES = "observability"
docker compose up --build -d --wait --wait-timeout 120
docker compose exec -T gateway python -m alembic check
docker compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
Get-Content -Raw tests/e2e/compose_smoke.py | docker compose exec -T gateway python -
python tests/e2e/observability_smoke.py
```

Run the smokes on an idle fake-only stack with the development lock
installed on the host. The first creates a temporary tenant and checks
HTTP, admission, two-process reuse and the committed request and attempt
counts for the burst. The second checks unauthorized metrics access,
scrape health, actual traffic and each provisioned PromQL query via Grafana.
It invokes promtool in the same Compose project to evaluate dashboard
ratios against synthetic counter series, including retries and idle periods. CI uses the same profile.

Open [CacheRelay operations](http://127.0.0.1:3000/d/cacherelay) as
`admin` with the generated Grafana password. The password initializes
the Grafana database on first startup. Use Grafana's credential rotation
procedure for an existing database. Override `GRAFANA_PORT`, `GATEWAY_PORT`,
`POSTGRES_PORT` and `REDIS_PORT` for a second local project. The pytest
integration fixtures default to 15432 and 16379 on loopback. Set
`CACHERELAY_TEST_ISOLATED=1` for the dedicated [benchmark ports](../benchmarks/README.md).
Stop the local profile with `docker compose --profile observability stop`.

Prometheus has no host port. It reads the gateway's dedicated bearer
token from a Compose secret, scrapes every five seconds and retains up to
seven days with a 512 MB TSDB target. Grafana uses a file-provisioned
dashboard and internal data source. Some panels need two scrapes or
traffic in the corresponding series. Missing data can mean missing scrapes.

- Request rates and percentiles use completed requests and aggregated
  histogram buckets. The three cache fractions use successful non-bypass
  chats as the denominator. The [benchmark](BENCHMARKS.md#reading-the-evidence)
  knows which requests opted in and includes degraded bypasses in its
  eligible count. The dashboard cannot infer eligibility from BYPASS
  alone. Followers appear exactly once. Redis operation
  counters may count multiple lookups per request.
- Invocation reduction uses one hypothetical call per successful chat.
  The numerator counts **all** generation attempts belonging to those
  successes, including retries and fallbacks. The two counters
  `cacherelay_successful_chat_attempts_total` and
  `cacherelay_successful_chats_total` update on completion even if usage
  capture fails. The reduction can be negative.
  Failed chats are excluded from both sides. See provider calls and errors
  for total upstream load. A retry on a backup is both a retry and a
  fallback attempt. Never sum those panels to count calls.
- Check `up`, 5xx, latency, quota rejections, circuit state by instance,
  lease failures, embedding outcomes and rejection reasons together.
  Alert on accounting drops, sustained failures or rising queue depth.
  Verify DB availability, pool contention and migration head before tuning
  queue capacity. Check `cacherelay_unknown_cost_total` alongside estimates.
  Live counters include observations lost before durable persistence.

## Tenant history and pricing

Provision an admin key as in the [cache example](LOCAL_DEVELOPMENT.md#try-exact-caching-and-invalidation).
In Bash, query with the admin key in `key`.

```sh
curl -fsS -G http://127.0.0.1:8000/v1/usage \
  -H "Authorization: Bearer $key" --data-urlencode 'limit=25'
```

`GET /v1/usage` accepts timezone-aware `start` (inclusive) and `end`
(exclusive), defaults to the previous 24 hours and permits at most 31 days.
The default end is the start of the query, so the query cannot add itself
to a subsequent page. Pass the returned start and end unchanged and
URL-encode `next_cursor` as `cursor` until null. Use `limit` from 1 to
100, default 50. Results sort newest first by timestamp then request UUID.
The cursor grants no access. Every query repeats authentication, admin
authorization and quota admission. Unknown or repeated parameters fail.

Totals cover **only the returned page**. Requests include authenticated
administrative and model-list operations. Cache counts cover chat only.
Each request has an ordered list of attempts. Counts for a kind with
no attempts are zero. An unknown component makes its token total null.
`estimated_usd` is null if any attempt lacks a complete estimate.
`known_estimated_usd` sums only complete estimates and must be read with
`unknown_costs`. Money is returned as decimal strings. Reports are
eventually consistent. A late write may be absent during traversal.
Re-query settled windows and deduplicate by request ID for exports.

Set `USAGE_PRICES` to a JSON object keyed by `kind/provider/model`.
An exact match uses the validated returned model, including its dated
snapshot, or the configured target if the attempt failed without metadata.
Rates are USD per million tokens with up to six fractional digits.
These are fictional examples for deterministic testing.

```json
{
  "generation/fake/fake-v1": {"version":"demo","input":"2.50","output":"5"},
  "embedding/local/sentence-transformers/all-MiniLM-L6-v2@1110a243fdf4706b3f48f1d95db1a4f5529b4d41:mean-l2-f32-384:v1": {"version":"demo","input":"0.25","output":"0"}
}
```

Two fake input tokens and one output token cost an estimated USD 0.000010
at those rates. The fake counts whitespace tokens. Local embeddings count
tokenizer IDs including special tokens and have zero output text tokens.
Local compute pricing is an operator assumption. Missing rates default to
unknown. Retain immutable versions externally, change versions when rates
change and restart all workers. Historical attempts retain the version
and calculated component costs. Cache replay usage in a completion describes
the original generation. The gateway never prices that metadata again.
Neither an estimate nor an ambiguous failure confirms an upstream invoice.

## Redis recovery

Compose disables automatic snapshots and AOF and mounts /data as tmpfs.
Use one private, non-evicting Redis with Search. Permit INFO server in
the cache Lua scripts. Verify the effective settings with
`docker compose exec -T redis redis-cli CONFIG GET save appendonly maxmemory-policy`.
Use a fresh Redis process and empty storage when replacing the instance.
Keep traffic out until readiness recovers. A new run ID makes historical
exact and semantic records unusable even after loading an old disk image.
A restored image can still contain private data and old quota state.
Never restore in place or route back to an earlier live primary. Restart
can reset quotas and interrupt leases. No durable rate ledger is provided.

## Failure handling, privacy and retention

One bounded in-memory queue per process accepts complete request bundles
without waiting. `USAGE_QUEUE_SIZE` defaults to 1024 and allows 1 to 8192.
One worker shares a separate two-connection pool with one concurrent
report reader. No overflow is permitted. Budget up to
`DB_POOL_SIZE + DB_MAX_OVERFLOW + 2` PostgreSQL connections per gateway
process plus separate capacity for migrations and administration.
A blocked insert cannot consume an authentication pool slot. The writer
snapshots the request and its immutable attempts on submission.
It drains at most 32 available events at a time, with three attempts
per operation, a one-second database budget per attempt and 50 and 100 ms
backoff. A batch integrity failure triggers individually bounded writes.
Prefer revocation for attribution. A deleted key leaves the tenant and
usage intact with a null actor, including authenticated queued events. Shutdown allows four seconds for draining before cancelling
the writer and counting unfinished work. A cancelled database operation
is retried within the same budget unless the worker itself is stopping.
Database driver cleanup may add time. Delivery is best effort. Crashes lose queued work and may prevent
drop counters from being scraped. An unacknowledged commit may already
exist. Stable IDs prevent replay from adding a second charge. No automatic
replay after process loss or payment-grade guarantees are provided.

Authentication remains fail-closed during database outages. Admission
still requires Redis. Readiness probes those dependencies independently
of exporter or accounting health. Capture failures, full queues, exhausted
writes and shutdown losses have separate drop reasons. Failed writes
increment `cacherelay_accounting_failures_total` even when retries recover.

Monitor `cacherelay_accounting_queue_seconds` for enqueue-to-dequeue
residence and `cacherelay_accounting_batch_size` for attempted group size.
Compare `cacherelay_accounting_checkout_seconds` including pool pre-ping
with `cacherelay_accounting_transaction_seconds` for inserts through commit
or failure. Session cleanup is outside that timer. Check
`cacherelay_auth_checkout_seconds`, `cacherelay_auth_seconds` and
`cacherelay_event_loop_lag_seconds` (delay beyond 100 ms) for contention.
A zero queue gauge can still hide in-flight writes. After draining, reconcile
authenticated requests and actual attempts with durable rows. Any missing
event fails the healthy workload acceptance check.

Configure `TRACE_ENDPOINT` with an internal OTLP HTTP URL ending in
`/v1/traces` to enable tracing. No collector is required by Compose.
Use TLS outside a trusted network. `TRACE_SAMPLE_RATIO` defaults to 0.05
and accepts 0 through 1. The SDK buffers 512 spans and exports batches of
up to 64 every 500 ms with a one-second exporter timeout and a two-second
shutdown wait. Overflow or collector failure may lose spans. W3C
`traceparent` links incoming requests, provider calls and the writer.
The server makes a local sampling draw for incoming remote trace IDs.
Children, including the writer, inherit that decision. Only traceparent
is forwarded. A collector rejection emits a fixed warning without remote
reason text. No baggage, prompt, response, key or exception message is
attached. Logs use generated request IDs and trace IDs. Restrict access
to internal audit logs containing actor and tenant UUIDs.

Keep ingress TLS-terminated and deny external access to `/metrics` even
when bearer authentication is enabled. Disable access logs containing
query strings and header/body capture at proxies. Keep PostgreSQL, Redis,
the trace collector and observability services on private networks.
Local Compose passwords and host bindings are development settings.
Use managed, separately rotated secrets and distinct migration and runtime
roles in deployment. Avoid sharing rendered Compose configuration.
The existing request body limit is 64 KiB and upstream reads stop at
512 KiB. Preserve request, provider and cache deadlines, per-provider
permits, the single native embedding slot, Redis noeviction and policy
TTL ceilings. Budget SQL and Redis connections across replicas.

Run the migration service before serving traffic. Revision `0006` requires
PostgreSQL 15 or newer and validates ownership of historical key IDs.
Plan for the unique index build and foreign-key validation on existing
tables. If an inconsistent tenant/key pair exists, the upgrade fails.
Investigate the source records before retrying. Never silently reassign
usage across tenants.

Accounting contains pseudonymous IDs and operational metadata. Set an
approved retention interval and backup expiry before deployment.
No automated deletion runs by default. A maintenance role can select up
to 1000 oldest request IDs before an approved UTC cutoff using the
retention index, delete that batch in one short transaction, and pause
between batches while checking locks, replica lag and autovacuum.
Attempts cascade on request deletion. Tenant deletion removes its history.
Deleting only a key clears its historical key reference. Archive required
records first and apply the same retention policy to exports.
