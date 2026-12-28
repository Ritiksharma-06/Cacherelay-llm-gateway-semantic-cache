# Disposable HTTPS verification

Use a new local Compose project and volume. This overlay requires Compose
with `!override` and `!reset`. Use an empty provider environment, the
development Python lock, Node 24 and installed Chrome. Only Nginx listens
on the host at 127.0.0.1 port 38443. Both replicas use the deterministic
fake. The collector logs batch counts and discards traces. This fixture
uses local test credentials and has no production certificate management.

From the repository root in a fresh PowerShell session, build the production
frontend in a clean source copy and set up disposable certificates. Keep
the private directory outside the source tree.

```powershell
Push-Location frontend
npm.cmd ci
npm.cmd run build
Pop-Location
$env:COMPOSE_PROJECT_NAME = "crverify" + [guid]::NewGuid().ToString("N")
$env:COMPOSE_FILE = "compose.yaml;docker/verification/compose.yaml"
$env:COMPOSE_PROFILES = "checks"
$env:CACHERELAY_TEST_ISOLATED = "1"
$env:TLS_DIR = (New-Item -ItemType Directory -Path "$env:TEMP\cr-$([guid]::NewGuid())").FullName
$env:METRICS_TOKEN = python -c "import secrets; print(secrets.token_hex(32))"
openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 2 -subj "/CN=edge" -addext "subjectAltName=DNS:edge,IP:127.0.0.1" -keyout "$env:TLS_DIR\edge.key" -out "$env:TLS_DIR\edge.crt"
docker compose config --quiet
docker compose build gateway peer migrate probe
docker compose up -d --wait edge
docker compose run --rm --no-deps -T probe routes
foreach ($i in 1,2,3) { docker compose run --rm --no-deps -T probe burst }
docker compose logs --tail 10 collector
```

Run the production browser suite before changing the worker settings.
Use a fresh shell environment without any real keys. The fixture skips
browser verification of the self-signed chain only for the fixed loopback
target. The probe and k6 verify the certificate against the generated CRT.

```powershell
$env:CACHERELAY_TLS_TEST = "1"
$env:PLAYWRIGHT_CHANNEL = "chrome"
foreach ($kind in 'SMOKE_ADMIN','LAB_ADMIN','PLAYGROUND_ADMIN','PLAYGROUND_MEMBER') {
    $extra = @()
    if ($kind -notmatch 'MEMBER') { $extra += '--admin' }
    $key = docker compose exec -T gateway python -m app.db.provision --name ("tls-"+[guid]::NewGuid()) --exact-ttl-seconds 600 @extra
    if (!$key -or $LASTEXITCODE) { throw 'Provisioning failed' }
    [Environment]::SetEnvironmentVariable("CACHERELAY_${kind}_KEY",$key,'Process')
}
Push-Location frontend
npm.cmd run test:e2e -- --workers=1 --output=test-results/ingress
Pop-Location
```

The pressure probe locks the accounting table briefly. The shutdown probe
signals when a successful hit is waiting on that lock. Stop only the
disposable peer. Check for a completed shutdown and a committed event.
Restart Nginx after replacing workers to refresh the upstream addresses.

```powershell
$env:USAGE_QUEUE_SIZE = '4'
docker compose up -d --wait edge
docker compose restart edge
docker compose run --rm --no-deps -T probe pressure
docker compose run --rm --no-deps -T probe shutdown | ForEach-Object {
    $_
    if ($_ -eq 'PENDING') { docker compose stop peer }
}
docker compose logs --tail 10 peer
$env:USAGE_QUEUE_SIZE = '1024'
$env:FAKE_LATENCY_MS = '50'
$env:TRACE_SAMPLE_RATIO = '0.05'
docker compose up -d --wait edge
docker compose restart edge
python -m benchmarks.ingress_load
docker compose stop
```

The load command creates a fresh tenant per trial and keeps its key in a
private pipe and disposable k6 environment. Never run the internal
`prepare` command interactively. Inspect all appended results in
`benchmarks/results/local/ingress.jsonl`. The local checks require 30,000
hits per trial, zero errors and scheduling drops, hit p95 at most 30 ms,
both workers used, no generation and complete accounting. Keep the
original direct measurements separate. Close the test shell when done.
