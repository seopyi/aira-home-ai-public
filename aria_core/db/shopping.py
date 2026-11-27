"""
장바구니(장보기 목록) DB 모듈.

"장바구니에 우유 추가해줘" / "장보기 목록 뭐 있어?" / "우유 샀어" 흐름 지원.
"""
from __future__ import annotations

import uuid
from datetime import timedelta

from aria_core.db.connection import Q, atomic, fetchall, fetchone, get_conn
from aria_core.time_utils import now_local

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
    with atomic() as conn:
        cur = conn.cursor()
        cur.execute(Q("SELECT item FROM shopping_items WHERE user_id=? AND done=0"), (user_id,))
        existing = {row["item"] for row in fetchall(cur)}
        new_items = [item for item in dict.fromkeys(cleaned) if item not in existing]
        if new_items:
            added_at = now_local()
            cur.executemany(
                Q("INSERT INTO shopping_items (id, user_id, item, added_at) VALUES (?,?,?,?)"),
                [(str(uuid.uuid4()), user_id, item, (added_at + timedelta(microseconds=index)).isoformat(timespec="microseconds"))
                 for index, item in enumerate(new_items)],
            )
        return len(new_items)


def list_items(user_id: str, *, include_completed: bool = False) -> list[dict]:
    """미완료 항목 목록 (추가순)."""
    _ensure_table()
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT id, item, added_at FROM shopping_items WHERE user_id=? AND done=0 ORDER BY added_at, id"), (user_id,))
        rows = fetchall(cur)
        if not include_completed:
            return rows
        cur.execute(Q("SELECT id, item, added_at FROM shopping_items WHERE user_id=? AND done=1 ORDER BY added_at DESC, id LIMIT 30"), (user_id,))
        return [dict(row, done=False) for row in rows] + [dict(row, done=True) for row in fetchall(cur)]
    finally:
        conn.close()


def set_done(user_id: str, identity: str, done: bool) -> bool:
    """Change exactly one item; undo cannot create duplicate active items."""
    _ensure_table()
    with atomic() as conn:
        cur = conn.cursor()
        cur.execute(Q("SELECT item, done FROM shopping_items WHERE user_id=? AND id=?"), (user_id, identity))
        row = fetchone(cur)
        if not row:
            return False
        if bool(row["done"]) == done:
            return True
        if not done:
            cur.execute(Q("SELECT id FROM shopping_items WHERE user_id=? AND item=? AND done=0"), (user_id, row["item"]))
            if cur.fetchone():
                raise ValueError("같은 항목이 이미 장보기 목록에 있어요.")
        cur.execute(Q("UPDATE shopping_items SET done=? WHERE user_id=? AND id=?"), (int(done), user_id, identity))
        return True


def delete_item(user_id: str, identity: str) -> bool:
    _ensure_table()
    with atomic() as conn:
        cur = conn.cursor()
        cur.execute(Q("DELETE FROM shopping_items WHERE user_id=? AND id=?"), (user_id, identity))
        return cur.rowcount > 0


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
