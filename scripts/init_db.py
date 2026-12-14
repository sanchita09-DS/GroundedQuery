"""Idempotent PostgreSQL schema, database, and read-only role initializer.

Connects first as POSTGRES_ADMIN_USER (default 'postgres') to POSTGRES_ADMIN_DB
(default 'postgres'), creates or updates the application role and read-only roles
using parameterized queries and quoted identifiers, and never modifies the postgres
administrator password or drops existing databases/roles.
"""

from __future__ import annotations

import contextlib
import os
import sys

import psycopg2
from psycopg2 import sql

from common.env import load_dotenv


def _connect(dbname: str, user: str, password: str, host: str, port: int):
    conn = psycopg2.connect(dbname=dbname, user=user, password=password, host=host, port=port)
    conn.set_session(autocommit=True)
    return conn


def init_database() -> None:
    load_dotenv()
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = int(os.getenv("POSTGRES_PORT", "5432"))
    owner = os.getenv("POSTGRES_USER", "gq").strip() or "gq"
    owner_password = os.getenv("POSTGRES_PASSWORD", "gqpass")
    db_name = os.getenv("POSTGRES_DB", "grounded").strip() or "grounded"
    agent_password = os.getenv("AGENT_RO_PASSWORD", "agentro")
    ops_password = os.getenv("OPS_RO_PASSWORD", "opsro")

    admin_user = (os.getenv("POSTGRES_ADMIN_USER") or "postgres").strip()
    admin_password = (
        os.getenv("POSTGRES_ADMIN_PASSWORD") or os.getenv("POSTGRES_SUPERUSER_PASSWORD") or ""
    )
    admin_db = (os.getenv("POSTGRES_ADMIN_DB") or "postgres").strip()

    if not admin_password:
        raise RuntimeError(
            "POSTGRES_ADMIN_PASSWORD is required in the environment to connect as the PostgreSQL administrator."
        )

    with contextlib.closing(_connect(admin_db, admin_user, admin_password, host, port)) as conn:
        with conn.cursor() as cur:
            # Never create, alter, or reset the 'postgres' or active administrator role password.
            if owner.casefold() not in {"postgres", admin_user.casefold()}:
                cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (owner,))
                if cur.fetchone() is None:
                    cur.execute(
                        sql.SQL("CREATE ROLE {} WITH LOGIN PASSWORD %s").format(
                            sql.Identifier(owner)
                        ),
                        (owner_password,),
                    )
                else:
                    cur.execute(
                        sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD %s").format(
                            sql.Identifier(owner)
                        ),
                        (owner_password,),
                    )

            for target_db in (db_name, "mlflow"):
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target_db,))
                if cur.fetchone() is None:
                    cur.execute(
                        sql.SQL("CREATE DATABASE {} OWNER {}").format(
                            sql.Identifier(target_db), sql.Identifier(owner)
                        )
                    )
                else:
                    cur.execute(
                        sql.SQL("GRANT ALL PRIVILEGES ON DATABASE {} TO {}").format(
                            sql.Identifier(target_db), sql.Identifier(owner)
                        )
                    )

    with contextlib.closing(_connect(db_name, admin_user, admin_password, host, port)) as conn:
        with conn.cursor() as cur:
            for schema_name in ("bronze", "silver", "gold", "ops"):
                cur.execute(
                    sql.SQL("CREATE SCHEMA IF NOT EXISTS {} AUTHORIZATION {}").format(
                        sql.Identifier(schema_name), sql.Identifier(owner)
                    )
                )

            # agent_ro: read-only, 10s timeout, SELECT on gold only
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = 'agent_ro'")
            if cur.fetchone() is None:
                cur.execute("CREATE ROLE agent_ro LOGIN")
            cur.execute("ALTER ROLE agent_ro PASSWORD %s", (agent_password,))
            cur.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO agent_ro").format(sql.Identifier(db_name))
            )
            cur.execute("REVOKE ALL ON SCHEMA public, bronze, silver, ops FROM agent_ro")
            cur.execute(
                "REVOKE ALL ON ALL TABLES IN SCHEMA public, bronze, silver, ops FROM agent_ro"
            )
            cur.execute("GRANT USAGE ON SCHEMA gold TO agent_ro")
            cur.execute("GRANT SELECT ON ALL TABLES IN SCHEMA gold TO agent_ro")
            cur.execute(
                sql.SQL(
                    "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA gold GRANT SELECT ON TABLES TO agent_ro"
                ).format(sql.Identifier(owner))
            )
            cur.execute("ALTER ROLE agent_ro SET default_transaction_read_only = on")
            cur.execute("ALTER ROLE agent_ro SET statement_timeout = '10s'")
            cur.execute("ALTER ROLE agent_ro SET search_path = gold")

            # ops_ro: read-only, 5s timeout, SELECT on ops only
            cur.execute("SELECT 1 FROM pg_roles WHERE rolname = 'ops_ro'")
            if cur.fetchone() is None:
                cur.execute("CREATE ROLE ops_ro LOGIN")
            cur.execute("ALTER ROLE ops_ro PASSWORD %s", (ops_password,))
            cur.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO ops_ro").format(sql.Identifier(db_name))
            )
            cur.execute("REVOKE ALL ON SCHEMA public, bronze, silver, gold FROM ops_ro")
            cur.execute("GRANT USAGE ON SCHEMA ops TO ops_ro")
            cur.execute("GRANT SELECT ON ALL TABLES IN SCHEMA ops TO ops_ro")
            cur.execute(
                sql.SQL(
                    "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA ops GRANT SELECT ON TABLES TO ops_ro"
                ).format(sql.Identifier(owner))
            )
            cur.execute("ALTER ROLE ops_ro SET default_transaction_read_only = on")
            cur.execute("ALTER ROLE ops_ro SET statement_timeout = '5s'")

    print(
        f"[init_db] PostgreSQL databases ('{db_name}', 'mlflow'), schemas, '{owner}', and read-only roles ready."
    )


if __name__ == "__main__":
    try:
        init_database()
    except Exception as exc:
        print(f"[init_db] failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
