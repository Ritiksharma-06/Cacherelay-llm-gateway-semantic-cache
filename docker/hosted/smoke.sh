#!/usr/bin/env bash
set -euo pipefail
: "${TLS_DIR:?Set TLS_DIR to the test certificates}"
base="https://127.0.0.1:${HTTPS_PORT:-38443}"
request() { curl --cacert "$TLS_DIR/edge.crt" --silent --show-error --max-time 10 "$@"; }
status() { request --write-out '\n%{http_code}\n' "$@" | tail -n 1; }

docker compose exec -T gateway python -m pip check
docker compose exec -T gateway python -m alembic check
docker compose exec -T peer python -c 'from urllib.request import urlopen; urlopen("http://127.0.0.1:8000/health/ready", timeout=4).close()'
docker compose exec -T edge nginx -t
request --fail "$base/health/ready"
request --fail "$base/architecture?view=engineering" | grep -F '<div id="root"></div>'
code=$(status "$base/v1/models")
test "$code" = 401
for path in metrics openapi.json redoc docs/oauth2-redirect v1/cache/invalidate v1/usage 'health/live?probe=1'; do
  code=$(status "$base/$path")
  test "$code" = 404
done
if [[ "${COMPOSE_PROFILES:-}" == *observability* ]]; then
  docker compose exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
  docker compose exec -T gateway python - <<'PY'
import json
import time
from urllib.request import urlopen

expected = {"gateway:8000", "peer:8000"}
for _ in range(12):
    with urlopen("http://prometheus:9090/api/v1/targets", timeout=3) as response:
        targets = json.load(response)["data"]["activeTargets"]
    if {target["labels"]["instance"] for target in targets if target["health"] == "up"} == expected:
        print("Prometheus scraped both replicas")
        break
    time.sleep(2)
else:
    raise SystemExit("Both replicas must pass authenticated Prometheus scrapes")
PY
fi
