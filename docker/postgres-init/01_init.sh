#!/usr/bin/env bash
# Executed by the official Postgres image only for a fresh PGDATA volume.
set -Eeuo pipefail

: "${POSTGRES_USER:?POSTGRES_USER is required by the Postgres image}"
: "${POSTGRES_DB:?POSTGRES_DB is required by the Postgres image}"
: "${AGENT_RO_PASSWORD:?Set AGENT_RO_PASSWORD in the runtime environment}"

# gexec makes database creation idempotent without relying on unsupported
# CREATE DATABASE IF NOT EXISTS syntax. Database identifiers are fixed here.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
SELECT format('CREATE DATABASE %I', 'airflow')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'airflow')\gexec
SELECT format('CREATE DATABASE %I', 'mlflow')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'mlflow')\gexec
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'agent_ro') THEN
        CREATE ROLE agent_ro LOGIN;
    END IF;
END $$;
SQL

# Use psql's literal quoting for credentials; never interpolate them in shell SQL.
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=agent_password="$AGENT_RO_PASSWORD" \
  --set=db_name="$POSTGRES_DB" --set=owner="$POSTGRES_USER" <<'SQL'
ALTER ROLE agent_ro PASSWORD :'agent_password';
CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;
CREATE SCHEMA IF NOT EXISTS ops;
GRANT CONNECT ON DATABASE :"db_name" TO agent_ro;
REVOKE ALL ON SCHEMA public, bronze, silver, ops FROM agent_ro;
REVOKE ALL ON ALL TABLES IN SCHEMA public, bronze, silver, ops FROM agent_ro;
GRANT USAGE ON SCHEMA gold TO agent_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA gold TO agent_ro;
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA gold
    GRANT SELECT ON TABLES TO agent_ro;
ALTER ROLE agent_ro SET default_transaction_read_only = on;
ALTER ROLE agent_ro SET statement_timeout = '10s';
ALTER ROLE agent_ro SET search_path = gold;
SQL
