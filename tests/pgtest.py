"""Disposable databases on the server that `IG_TEST_DATABASE_URL` names (an administrator).

The roles that the migrations create belong to the server and outlive each database.
"""

import contextlib
import os
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import psycopg
import pytest
from ig_common.migrate import apply
from psycopg import sql

MIGRATIONS = Path(__file__).resolve().parents[1] / "deploy" / "postgres" / "migrations"
ADMIN_URL = os.environ.get("IG_TEST_DATABASE_URL", "")
needs_database = pytest.mark.skipif(not ADMIN_URL, reason="IG_TEST_DATABASE_URL is not set")


@contextlib.contextmanager
def database() -> Iterator[str]:
    """A new empty database, dropped on exit; yields its URL."""
    name = f"ig_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            yield psycopg.conninfo.make_conninfo(ADMIN_URL, dbname=name)
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def role_url(url: str, role: str, **params: str) -> str:
    """`url` with its sessions switched to `role` from the start, as a service connects."""
    return psycopg.conninfo.make_conninfo(url, options=f"-c role={role}", **params)


def connect(url: str, role: str | None = None) -> psycopg.Connection:
    """An autocommit connection, switched to `role` for the session when one is given."""
    conn = psycopg.connect(url, autocommit=True)
    if role:
        conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role)))
    return conn


def rows(url: str, query: str, *params: Any) -> list[tuple[Any, ...]]:
    """The query's rows, read as the administrator."""
    with connect(url) as conn:
        return conn.execute(query, params).fetchall()


def held(
    url: str,
    statements: Sequence[str | tuple[str, tuple[Any, ...] | Mapping[str, Any]]],
    *requests: Callable[[], Any],
    role: str | None = None,
) -> list[Any]:
    """The responses to `requests`, sent together while another transaction, as `role`, has run `statements` (a
    statement or a statement and its parameters). It commits once every request waits on a lock, none having finished
    before."""
    waiting = "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND wait_event_type = 'Lock'"
    with ThreadPoolExecutor(len(requests)) as pool, connect(url) as watcher:
        with connect(url, role) as holder, holder.transaction():
            for statement in statements:
                holder.execute(*((statement, None) if isinstance(statement, str) else statement))
            responses = [pool.submit(request) for request in requests]
            deadline = time.monotonic() + 10
            while watcher.execute(waiting).fetchone() != (len(requests),):
                assert time.monotonic() < deadline and not any(r.done() for r in responses)
                time.sleep(0.05)
        return [r.result() for r in responses]


@contextlib.contextmanager
def migrated() -> Iterator[str]:
    """A new database migrated to the last file of deploy/postgres/migrations; yields its URL."""
    with database() as url:
        with connect(url) as conn:
            apply(conn, MIGRATIONS)
        yield url
