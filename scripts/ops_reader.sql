-- Run as the database owner/superuser with psql variables set:
--   psql -v ops_password="$OPS_RO_PASSWORD" -v db_name="$POSTGRES_DB" \
--     -v owner="$POSTGRES_USER" -f scripts/ops_reader.sql
-- This role is intentionally isolated from bronze, silver, and gold.

DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ops_ro') THEN
        CREATE ROLE ops_ro LOGIN;
    END IF;
END
$$;

ALTER ROLE ops_ro LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS
    PASSWORD :'ops_password';
CREATE SCHEMA IF NOT EXISTS ops;
GRANT CONNECT ON DATABASE :"db_name" TO ops_ro;
REVOKE ALL ON SCHEMA public, bronze, silver, gold, ops FROM ops_ro;
REVOKE ALL ON ALL TABLES IN SCHEMA public, bronze, silver, gold, ops FROM ops_ro;
GRANT USAGE ON SCHEMA ops TO ops_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA ops TO ops_ro;
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA ops
    GRANT SELECT ON TABLES TO ops_ro;
ALTER ROLE ops_ro SET default_transaction_read_only = on;
ALTER ROLE ops_ro SET statement_timeout = '5s';
ALTER ROLE ops_ro SET search_path = ops;
