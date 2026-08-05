"""
장바구니(장보기 목록) DB 모듈.

"장바구니에 우유 추가해줘" / "장보기 목록 뭐 있어?" / "우유 샀어" 흐름 지원.
"""
from __future__ import annotations

import uuid
from datetime import datetime

from aria_core.db.connection import Q, fetchall, get_conn

_TABLE_READY = False


def _ensure_table() -> None:
    global _TABLE_READY
    if _TABLE_READY:
        return
    conn = get_conn()
    conn.cursor().execute(Q("""
        CREATE TABLE IF NOT EXISTS shopping_items (
            id        TEXT PRIMARY KEY,
            user_id   TEXT NOT NULL DEFAULT 'default',
            item      TEXT NOT NULL,
            done      INTEGER DEFAULT 0,
            added_at  TEXT NOT NULL
        )
    """))
    conn.commit()
    conn.close()
    _TABLE_READY = True


def add_items(user_id: str, items: list[str]) -> int:
    """항목 여러 개 추가. 이미 있는(미완료) 항목은 중복 추가 안 함. 추가된 개수 반환."""
    _ensure_table()
    cleaned = [i.strip() for i in items if i and i.strip()]
    if not cleaned:
        return 0
    conn = get_conn()
    cur = conn.cursor()
    existing = {
        r["item"] for r in fetchall(cur.execute(
            Q("SELECT item FROM shopping_items WHERE user_id=? AND done=0"), [user_id]
        ))
    }
    added = 0
    now = datetime.now().isoformat(timespec="seconds")
    for item in cleaned:
        if item in existing:
            continue
        cur.execute(
            Q("INSERT INTO shopping_items (id, user_id, item, added_at) VALUES (?,?,?,?)"),
            [str(uuid.uuid4()), user_id, item, now],
        )
        existing.add(item)
        added += 1
    conn.commit()
    conn.close()
    return added


def list_items(user_id: str) -> list[dict]:
    """미완료 항목 목록 (추가순)."""
    _ensure_table()
    conn = get_conn()
    rows = fetchall(conn.cursor().execute(
        Q("SELECT id, item, added_at FROM shopping_items "
          "WHERE user_id=? AND done=0 ORDER BY added_at"),
        [user_id],
    ))
    conn.close()
    return rows


def remove_item(user_id: str, hint: str) -> int:
    """항목명에 hint가 포함된 미완료 항목을 완료 처리. 처리 건수 반환."""
    _ensure_table()
    hint = (hint or "").strip()
    if not hint:
        return 0
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("UPDATE shopping_items SET done=1 WHERE user_id=? AND done=0 AND item LIKE ?"),
        [user_id, f"%{hint}%"],
    )
    count = cur.rowcount
    conn.commit()
    conn.close()
    return count


def clear_items(user_id: str) -> int:
    """미완료 항목 전체 비우기. 처리 건수 반환."""
    _ensure_table()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("UPDATE shopping_items SET done=1 WHERE user_id=? AND done=0"),
        [user_id],
    )
    count = cur.rowcount
    conn.commit()
    conn.close()
    return count
