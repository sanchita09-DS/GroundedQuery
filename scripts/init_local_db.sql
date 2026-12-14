-- Idempotent PostgreSQL setup for non-Docker initialization.
-- Run as a PostgreSQL administrator (e.g. postgres) with psql variables:
--   admin_user, owner, owner_password, db_name, agent_password, ops_password
-- Never drops databases/roles and never alters the 'postgres' or admin_user password.

SELECT format('CREATE ROLE %I WITH LOGIN PASSWORD %L', :'owner', :'owner_password')
WHERE :'owner' <> 'postgres'
  AND :'owner' <> :'admin_user'
  AND NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'owner')\gexec

SELECT format('ALTER ROLE %I WITH LOGIN PASSWORD %L', :'owner', :'owner_password')
WHERE :'owner' <> 'postgres'
  AND :'owner' <> :'admin_user'
  AND EXISTS (SELECT FROM pg_roles WHERE rolname = :'owner')\gexec

SELECT format('CREATE DATABASE %I OWNER %I', :'db_name', :'owner')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'db_name')\gexec

SELECT format('GRANT ALL PRIVILEGES ON DATABASE %I TO %I', :'db_name', :'owner')\gexec

SELECT format('CREATE DATABASE %I OWNER %I', 'mlflow', :'owner')
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'mlflow')\gexec

SELECT format('GRANT ALL PRIVILEGES ON DATABASE %I TO %I', 'mlflow', :'owner')\gexec

\connect :db_name

SELECT format('CREATE SCHEMA IF NOT EXISTS bronze AUTHORIZATION %I', :'owner')\gexec
SELECT format('CREATE SCHEMA IF NOT EXISTS silver AUTHORIZATION %I', :'owner')\gexec
SELECT format('CREATE SCHEMA IF NOT EXISTS gold AUTHORIZATION %I', :'owner')\gexec
SELECT format('CREATE SCHEMA IF NOT EXISTS ops AUTHORIZATION %I', :'owner')\gexec

DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'agent_ro') THEN
        CREATE ROLE agent_ro LOGIN;
    END IF;
END $$;
ALTER ROLE agent_ro PASSWORD :'agent_password';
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
ALTER DEFAULT PRIVILEGES FOR ROLE :"owner" IN SCHEMA ops
    GRANT SELECT ON TABLES TO ops_ro;
ALTER ROLE ops_ro SET default_transaction_read_only = on;
ALTER ROLE ops_ro SET statement_timeout = '5s';
