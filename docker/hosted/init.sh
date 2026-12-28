#!/bin/sh
# Sourced by the official PostgreSQL entrypoint on a new volume.
psql -X --set=ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<'SQL'
\getenv app_password APP_DB_PASSWORD
CREATE ROLE cacherelay LOGIN PASSWORD :'app_password';
CREATE DATABASE cacherelay OWNER cacherelay;
REVOKE CONNECT ON DATABASE cacherelay FROM PUBLIC;
SQL
