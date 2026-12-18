-- Local Compose only. The application role cannot create roles or databases.
CREATE ROLE cacherelay LOGIN PASSWORD 'local-only';
CREATE DATABASE cacherelay OWNER cacherelay;
CREATE DATABASE cacherelay_test OWNER cacherelay;
