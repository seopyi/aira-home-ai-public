"""
DB 연결 추상화 레이어

환경변수 DATABASE_URL 기준:
  postgresql://...  → psycopg2 (PostgreSQL / Docker)
  미설정            → sqlite3 (로컬 개발 / voice assistant)

사용:
  from aria_core.db.connection import get_conn, Q, fetchall, fetchone

  conn = get_conn()
  cur  = conn.cursor()
  cur.execute(Q("SELECT * FROM events WHERE user_id = ?"), ("default",))
  rows = fetchall(cur)
  conn.close()
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from aria_core.time_utils import now_iso as _app_now_iso
from aria_core.runtime_config import data_dir, load_runtime_env, pc_assistant_home

load_runtime_env()
_DATABASE_URL: str = os.getenv("DATABASE_URL", "")
_transaction: ContextVar = ContextVar("aria_db_transaction", default=None)


class _TransactionConnection:
    """Reuse one connection while leaf helpers retain their commit/close API."""
    def __init__(self, connection):
        self.connection = connection
        self.failed = False

    def __getattr__(self, name):
        return getattr(self.connection, name)

    def commit(self):
        pass

    def close(self):
        pass

    def rollback(self):
        self.failed = True
        self.connection.rollback()

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        if kind:
            self.rollback()
        return False


def is_postgres() -> bool:
    return _DATABASE_URL.startswith(("postgresql://", "postgres://"))


def get_sqlite_db_path() -> Path:
    """Resolve SQLite storage without requiring the desktop config module.

    Relative paths retain the historical desktop base, regardless of cwd.
    Containers should continue to use an absolute DB_PATH.
    """
    configured_path = os.getenv("DB_PATH", "").strip()
    if configured_path:
        path = Path(configured_path).expanduser()
        # Windows drive paths must remain intact in cross-platform tooling.
        if path.is_absolute() or (len(configured_path) > 2 and configured_path[1] == ":"):
            return path
        return (pc_assistant_home() / path).resolve()
    return data_dir() / "calendar.db"


def get_conn():
    """DB 연결 반환 (SQLite or PostgreSQL)"""
    active = _transaction.get()
    if active is not None:
        return active
    if is_postgres():
        import psycopg2
        import psycopg2.extras
        conn = psycopg2.connect(_DATABASE_URL)
        conn.autocommit = False
        return conn
    db_path = get_sqlite_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(db_path)


@contextmanager
def atomic():
    """Commit all local tool writes together, or roll all of them back."""
    existing = _transaction.get()
    if existing is not None:
        try:
            yield existing
        except BaseException:
            existing.failed = True
            raise
        return
    connection = get_conn()
    shared = _TransactionConnection(connection)
    token = _transaction.set(shared)
    try:
        if not is_postgres():
            connection.execute("BEGIN IMMEDIATE")
        yield shared
        if shared.failed:
            raise RuntimeError("A local tool rolled back the transaction")
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        _transaction.reset(token)
        connection.close()


def transactional(function):
    """Keep a public DB operation and its linked writes in one transaction."""
    from functools import wraps
    @wraps(function)
    def wrapped(*args, **kwargs):
        with atomic():
            return function(*args, **kwargs)
    return wrapped


def in_transaction() -> bool:
    return _transaction.get() is not None


def Q(sql: str) -> str:
    """SQLite ? 플레이스홀더 → PostgreSQL %s 로 변환"""
    if is_postgres():
        return sql.replace("?", "%s")
    return sql


def fetchall(cursor) -> list[dict]:
    """cursor.fetchall() → list[dict]"""
    cols = [d[0] for d in cursor.description]
    return [dict(zip(cols, row)) for row in cursor.fetchall()]


def fetchone(cursor) -> dict | None:
    """cursor.fetchone() → dict | None"""
    row = cursor.fetchone()
    if row is None:
        return None
    cols = [d[0] for d in cursor.description]
    return dict(zip(cols, row))


def now_iso() -> str:
    """현재 시각 ISO 8601 문자열"""
    return _app_now_iso()
