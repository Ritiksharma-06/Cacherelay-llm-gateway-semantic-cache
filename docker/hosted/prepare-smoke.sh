#!/usr/bin/env bash
set -euo pipefail
umask 077
: "${TLS_DIR:?Set TLS_DIR to a fresh certificate directory}"
: "${GITHUB_ENV:?Set GITHUB_ENV or point it to a private Compose env file}"
mkdir -p "$TLS_DIR"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost \
  -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' \
  -keyout "$TLS_DIR/edge.key" -out "$TLS_DIR/edge.crt"
echo "TLS_DIR=$TLS_DIR" >> "$GITHUB_ENV"
for key in POSTGRES_PASSWORD APP_DB_PASSWORD METRICS_TOKEN GRAFANA_PASSWORD; do
  value=$(openssl rand -hex 32)
  if [[ "${GITHUB_ACTIONS:-}" == true ]]; then echo "::add-mask::$value"; fi
  echo "$key=$value" >> "$GITHUB_ENV"
done
