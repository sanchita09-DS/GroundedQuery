-- Idempotent: creates/updates a SELECT-only role for the ops schema (pipeline runs, promotions, drift).
-- Run through docker/postgres-init/02_ops_reader.sh, which passes the psql variables used below.
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'ops_ro') THEN
        CREATE ROLE ops_ro LOGIN;
    END IF;
END $$;
ALTER ROLE ops_ro PASSWORD :'ops_password';
GRANT CONNECT ON DATABASE :"db_name" TO ops_ro;
REVOKE ALL ON SCHEMA public, bronze, silver, gold FROM ops_ro;
GRANT USAGE ON SCHEMA ops TO ops_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA ops TO ops_ro;
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA ops GRANT SELECT ON TABLES TO ops_ro;
ALTER ROLE ops_ro SET default_transaction_read_only = on;
ALTER ROLE ops_ro SET statement_timeout = '5s';
