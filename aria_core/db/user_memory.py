"""
장기 기억 저장소.

대화 중 사용자가 언급한 개인 정보(취향, 습관, 건강, 목표 등)를 SQLite에 보관한다.
GPT 호출 시 관련 기억을 시스템 프롬프트에 주입해 "나를 아는 AI" 경험을 만든다.

카테고리:
    preference  — 좋아함/싫어함, 취향
    fact        — 나이, 직업, 생일 등 변하지 않는 사실
    habit       — 루틴, 생활 패턴
    health      — 건강 상태, 다이어트, 증상
    goal        — 목표, 계획
    relationship — 가족, 친구, 지인
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from aria_core.db.connection import Q, fetchall, fetchone, get_conn

CATEGORIES = {"preference", "fact", "habit", "health", "goal", "relationship"}

_TABLE_READY = False


def _ensure_table() -> None:
    global _TABLE_READY
    if _TABLE_READY:
        return
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(Q("""
        CREATE TABLE IF NOT EXISTS user_memory (
            id          TEXT PRIMARY KEY,
            user_id     TEXT NOT NULL DEFAULT 'default',
            category    TEXT NOT NULL,
            key         TEXT NOT NULL,
            value       TEXT NOT NULL,
            source      TEXT,
            confidence  REAL DEFAULT 1.0,
            created_at  TEXT NOT NULL,
            updated_at  TEXT NOT NULL,
            is_active   INTEGER DEFAULT 1
        )
    """))
    cur.execute(Q(
        "CREATE INDEX IF NOT EXISTS idx_memory_user "
        "ON user_memory(user_id, is_active, updated_at)"
    ))
    try:
        cur.execute(Q(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_memory_user_key "
            "ON user_memory(user_id, key)"
        ))
    except Exception:
        pass
    conn.commit()
    conn.close()
    _TABLE_READY = True


def save_memory(
    user_id: str,
    category: str,
    key: str,
    value: str,
    source: Optional[str] = None,
    confidence: float = 1.0,
) -> None:
    """
    기억 저장. 같은 user_id + key가 이미 있으면 value/updated_at만 갱신.
    """
    if not key.strip() or not value.strip():
        return
    category = category.strip().lower()
    if category not in CATEGORIES:
        category = "fact"

    _ensure_table()
    now = datetime.now().isoformat()
    conn = get_conn()
    cur = conn.cursor()
    existing = fetchone(cur.execute(
        Q("SELECT id FROM user_memory WHERE user_id=? AND key=?"),
        [user_id, key.strip()],
    ))
    if existing:
        cur.execute(
            Q("UPDATE user_memory SET value=?, source=?, confidence=?, updated_at=?, is_active=1 WHERE id=?"),
            [value.strip(), (source or "")[:300], float(confidence), now, existing["id"]],
        )
    else:
        cur.execute(
            Q("""INSERT INTO user_memory
                   (id, user_id, category, key, value, source, confidence, created_at, updated_at)
                 VALUES (?,?,?,?,?,?,?,?,?)"""),
            [
                str(uuid.uuid4()), user_id, category, key.strip(), value.strip(),
                (source or "")[:300], float(confidence), now, now,
            ],
        )
    conn.commit()
    conn.close()


def fetch_memories(
    user_id: str,
    limit: int = 20,
    category: Optional[str] = None,
) -> list[dict]:
    """최근 갱신 순으로 활성 기억 반환."""
    _ensure_table()
    conn = get_conn()
    if category:
        rows = fetchall(conn.cursor().execute(
            Q("SELECT id, category, key, value, updated_at FROM user_memory "
              "WHERE user_id=? AND is_active=1 AND category=? "
              "ORDER BY updated_at DESC LIMIT ?"),
            [user_id, category, limit],
        ))
    else:
        rows = fetchall(conn.cursor().execute(
            Q("SELECT id, category, key, value, updated_at FROM user_memory "
              "WHERE user_id=? AND is_active=1 "
              "ORDER BY updated_at DESC LIMIT ?"),
            [user_id, limit],
        ))
    conn.close()
    return rows


def forget_memory(user_id: str, key: str) -> bool:
    """특정 기억 비활성화 (소프트 삭제)."""
    _ensure_table()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("UPDATE user_memory SET is_active=0 WHERE user_id=? AND key=?"),
        [user_id, key.strip()],
    )
    changed = cur.rowcount > 0
    conn.commit()
    conn.close()
    return changed


def forget_all(user_id: str) -> int:
    """사용자의 모든 기억 비활성화."""
    _ensure_table()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("UPDATE user_memory SET is_active=0 WHERE user_id=? AND is_active=1"),
        [user_id],
    )
    count = cur.rowcount
    conn.commit()
    conn.close()
    return count


def format_for_gpt(memories: list[dict]) -> str:
    """GPT 시스템 프롬프트에 주입할 텍스트로 변환."""
    if not memories:
        return ""
    lines = [f"- {m['key']}: {m['value']}" for m in memories]
    return "이 사용자에 대해 기억하는 것들:\n" + "\n".join(lines)


def format_for_user(memories: list[dict]) -> str:
    """사용자에게 보여줄 기억 목록 포맷."""
    if not memories:
        return "아직 특별히 기억하는 게 없어요. 대화하다 보면 자연스럽게 기억해둘게요!"
    by_cat: dict[str, list[str]] = {}
    cat_labels = {
        "preference": "취향", "fact": "기본 정보", "habit": "생활 습관",
        "health": "건강", "goal": "목표", "relationship": "주변 사람",
    }
    for m in memories:
        cat = cat_labels.get(m["category"], m["category"])
        by_cat.setdefault(cat, []).append(f"{m['key']}: {m['value']}")
    lines = []
    for cat, items in by_cat.items():
        lines.append(f"[{cat}]")
        lines.extend(f"  • {item}" for item in items)
    return "\n".join(lines)
