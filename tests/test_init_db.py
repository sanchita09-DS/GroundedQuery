from __future__ import annotations

import pytest
from psycopg2 import sql

from scripts import init_db


class _FakeCursor:
    def __init__(self, existing_roles: set[str], existing_dbs: set[str], executed: list):
        self.existing_roles = existing_roles
        self.existing_dbs = existing_dbs
        self.executed = executed
        self._last_result = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, params=None):
        query_text = repr(query) if isinstance(query, sql.Composable) else str(query)
        self.executed.append((query, query_text, params))
        if "FROM pg_roles WHERE rolname = %s" in query_text:
            self._last_result = (1,) if params and params[0] in self.existing_roles else None
        elif "FROM pg_database WHERE datname = %s" in query_text:
            self._last_result = (1,) if params and params[0] in self.existing_dbs else None
        elif "FROM pg_roles WHERE rolname = 'agent_ro'" in query_text:
            self._last_result = (1,) if "agent_ro" in self.existing_roles else None
        elif "FROM pg_roles WHERE rolname = 'ops_ro'" in query_text:
            self._last_result = (1,) if "ops_ro" in self.existing_roles else None
        else:
            self._last_result = None

    def fetchone(self):
        return self._last_result


class _FakeConn:
    def __init__(self, existing_roles: set[str], existing_dbs: set[str], executed: list):
        self.existing_roles = existing_roles
        self.existing_dbs = existing_dbs
        self.executed = executed
        self.autocommit_calls = []

    def set_session(self, autocommit: bool = False):
        self.autocommit_calls.append(autocommit)

    def cursor(self):
        return _FakeCursor(self.existing_roles, self.existing_dbs, self.executed)

    def close(self):
        return None


def test_init_db_connects_as_admin_first_and_uses_parameterized_passwords(monkeypatch):
    connections = []
    executed = []

    def fake_connect(dbname, user, password, host, port):
        connections.append((dbname, user, password, host, port))
        return _FakeConn(existing_roles=set(), existing_dbs=set(), executed=executed)

    monkeypatch.setattr(init_db.psycopg2, "connect", fake_connect)
    monkeypatch.setenv("POSTGRES_HOST", "localhost")
    monkeypatch.setenv("POSTGRES_PORT", "5432")
    monkeypatch.setenv("POSTGRES_USER", "gq")
    monkeypatch.setenv("POSTGRES_PASSWORD", "app-pw-secret")
    monkeypatch.setenv("POSTGRES_DB", "grounded")
    monkeypatch.setenv("AGENT_RO_PASSWORD", "agent-pw-secret")
    monkeypatch.setenv("OPS_RO_PASSWORD", "ops-pw-secret")
    monkeypatch.setenv("POSTGRES_ADMIN_USER", "postgres")
    monkeypatch.setenv("POSTGRES_ADMIN_PASSWORD", "admin-pw-secret")
    monkeypatch.setenv("POSTGRES_ADMIN_DB", "postgres")

    init_db.init_database()

    assert connections[0] == ("postgres", "postgres", "admin-pw-secret", "localhost", 5432)
    assert connections[1] == ("grounded", "postgres", "admin-pw-secret", "localhost", 5432)

    all_sql_text = "\n".join(text for _, text, _ in executed)
    assert "DROP " not in all_sql_text.upper()
    assert "DELETE " not in all_sql_text.upper()
    assert "ALTER ROLE postgres" not in all_sql_text
    assert "app-pw-secret" not in all_sql_text
    assert "agent-pw-secret" not in all_sql_text
    assert "ops-pw-secret" not in all_sql_text
    assert "admin-pw-secret" not in all_sql_text

    role_creates = [
        (text, params) for _, text, params in executed if "CREATE ROLE" in text and params
    ]
    assert any("gq" in text and params == ("app-pw-secret",) for text, params in role_creates)


def test_init_db_is_idempotent_and_never_touches_postgres_password(monkeypatch):
    executed = []

    def fake_connect(dbname, user, password, host, port):
        return _FakeConn(
            existing_roles={"postgres", "gq", "agent_ro", "ops_ro"},
            existing_dbs={"grounded", "mlflow"},
            executed=executed,
        )

    monkeypatch.setattr(init_db.psycopg2, "connect", fake_connect)
    monkeypatch.setenv("POSTGRES_USER", "postgres")
    monkeypatch.setenv("POSTGRES_PASSWORD", "should-not-reset-postgres")
    monkeypatch.setenv("POSTGRES_ADMIN_USER", "postgres")
    monkeypatch.setenv("POSTGRES_ADMIN_PASSWORD", "admin-pw")

    init_db.init_database()

    all_sql_text = "\n".join(text for _, text, _ in executed)
    assert "CREATE ROLE" not in all_sql_text
    assert "CREATE DATABASE" not in all_sql_text
    assert not any("ALTER ROLE" in text and "postgres" in text for _, text, _ in executed)
    assert all(params != ("should-not-reset-postgres",) for _, _, params in executed)


def test_init_db_requires_admin_password(monkeypatch):
    monkeypatch.delenv("POSTGRES_ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("POSTGRES_SUPERUSER_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="POSTGRES_ADMIN_PASSWORD"):
        init_db.init_database()
