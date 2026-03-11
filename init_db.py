"""
DB 초기화 - schema.sql 실행 + 기본 사용자 생성

실행: python init_db.py
"""

import os
from pathlib import Path

from config import DB_PATH


def init_db():
    base = Path(__file__).parent
    schema_path = base / "db" / "schema.sql"
    if not schema_path.exists():
        schema_path = base / "schema.sql"

    db_dir = Path(DB_PATH).parent
    db_dir.mkdir(parents=True, exist_ok=True)

    import sqlite3
    conn = sqlite3.connect(DB_PATH)
    with open(schema_path, encoding="utf-8") as f:
        conn.executescript(f.read())

    # 기본 사용자 (MVP 1인용)
    conn.execute(
        "INSERT OR IGNORE INTO users (id, name) VALUES (?, ?)",
        ("default", "사용자"),
    )
    conn.commit()
    conn.close()

    print(f"DB init OK: {DB_PATH}")


if __name__ == "__main__":
    init_db()
