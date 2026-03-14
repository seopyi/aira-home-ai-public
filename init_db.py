"""
DB 초기화 - schema.sql 실행 + 기본 사용자 생성

실행: python init_db.py
"""

import os
from pathlib import Path

from config import DB_PATH


def init_db():
    from db.connection import is_postgres, get_conn, Q

    base = Path(__file__).parent
    schema_path = base / "db" / "schema.sql"
    if not schema_path.exists():
        schema_path = base / "schema.sql"

    with open(schema_path, encoding="utf-8") as f:
        schema_sql = f.read()

    if is_postgres():
        # PostgreSQL: 세미콜론으로 분리해서 개별 실행
        import psycopg2
        conn = get_conn()
        cur = conn.cursor()
        statements = [s.strip() for s in schema_sql.split(";") if s.strip()]
        for stmt in statements:
            try:
                cur.execute(stmt)
            except Exception as e:
                if "already exists" not in str(e).lower():
                    print(f"  [skip] {e}")
                conn.rollback()
                # 새 트랜잭션 시작
                conn = get_conn()
                cur = conn.cursor()
        # 기본 사용자
        try:
            cur.execute(
                Q("INSERT INTO users (id, name) VALUES (?, ?) ON CONFLICT DO NOTHING"),
                ("default", "사용자"),
            )
        except Exception:
            pass
        conn.commit()
        conn.close()
        print("DB init OK: PostgreSQL")
    else:
        # SQLite
        import sqlite3
        db_dir = Path(DB_PATH).parent
        db_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DB_PATH)
        conn.executescript(schema_sql)
        conn.execute(
            "INSERT OR IGNORE INTO users (id, name) VALUES (?, ?)",
            ("default", "사용자"),
        )
        # 알람 escalation 컬럼 마이그레이션
        cur = conn.cursor()
        cur.execute("PRAGMA table_info(alarms)")
        cols = [r[1] for r in cur.fetchall()]
        for col, sql in [
            ("escalation_count", "ALTER TABLE alarms ADD COLUMN escalation_count INTEGER DEFAULT 0"),
            ("last_escalation_at", "ALTER TABLE alarms ADD COLUMN last_escalation_at TEXT"),
        ]:
            if col not in cols:
                try:
                    conn.execute(sql)
                except Exception:
                    pass
        conn.commit()
        conn.close()
        print(f"DB init OK: {DB_PATH}")


if __name__ == "__main__":
    init_db()
