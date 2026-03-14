"""
DB 연결 추상화 레이어

환경변수 DATABASE_URL 기준:
  postgresql://...  → psycopg2 (PostgreSQL / Docker)
  미설정            → sqlite3 (로컬 개발 / voice assistant)

사용:
  from db.connection import get_conn, Q, fetchall, fetchone

  conn = get_conn()
  cur  = conn.cursor()
  cur.execute(Q("SELECT * FROM events WHERE user_id = ?"), ("default",))
  rows = fetchall(cur)
  conn.close()
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

_DATABASE_URL: str = os.getenv("DATABASE_URL", "")


def is_postgres() -> bool:
    return _DATABASE_URL.startswith(("postgresql://", "postgres://"))


def get_conn():
    """DB 연결 반환 (SQLite or PostgreSQL)"""
    if is_postgres():
        import psycopg2
        import psycopg2.extras
        conn = psycopg2.connect(_DATABASE_URL)
        conn.autocommit = False
        return conn
    else:
        from config import DB_PATH
        Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DB_PATH)
        return conn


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
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")
