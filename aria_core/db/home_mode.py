"""Durable home/away state shared by the mobile app and home speaker."""
from __future__ import annotations

from datetime import datetime, timedelta

from .connection import get_conn, Q, fetchone, atomic, now_iso
from aria_core.time_utils import now_local


def get_home_mode(user_id: str = "default") -> dict:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT * FROM home_settings WHERE user_id = ?"), (user_id,))
        row = fetchone(cur)
        if row is None:
            row = {"user_id": user_id, "mode": "home", "updated_at": None, "last_goal_voice_at": None}
        return {**row, "home_audio_enabled": row["mode"] == "home"}
    finally:
        conn.close()


def set_home_mode(user_id: str, mode: str) -> dict:
    if mode not in {"home", "away"}:
        raise ValueError("집 또는 외출 모드를 선택해 주세요.")
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("""INSERT INTO home_settings (user_id, mode, updated_at) VALUES (?, ?, ?)
                         ON CONFLICT (user_id) DO UPDATE
                         SET mode = excluded.mode, updated_at = excluded.updated_at"""),
                    (user_id, mode, now_iso()))
        conn.commit()
    finally:
        conn.close()
    return get_home_mode(user_id)


def goal_voice_ready(user_id: str) -> bool:
    state = get_home_mode(user_id)
    now = now_local()
    if state["mode"] != "home" or not 8 <= now.hour < 22:
        return False
    previous = state.get("last_goal_voice_at")
    return not previous or now - datetime.fromisoformat(previous) >= timedelta(minutes=30)


def claim_goal_voice(user_id: str) -> bool:
    """Reserve one voice slot without overwriting a concurrent away switch."""
    now = now_local()
    if not 8 <= now.hour < 22:
        return False
    with atomic():
        conn = get_conn()
        try:
            cur = conn.cursor()
            cur.execute(Q("""INSERT INTO home_settings (user_id, mode, updated_at)
                             VALUES (?, 'home', ?) ON CONFLICT (user_id) DO NOTHING"""),
                        (user_id, now_iso()))
            cur.execute(Q("""UPDATE home_settings SET last_goal_voice_at = ?
                             WHERE user_id = ? AND mode = 'home'
                               AND (last_goal_voice_at IS NULL OR last_goal_voice_at <= ?)"""),
                        (now.isoformat(timespec="seconds"), user_id,
                         (now - timedelta(minutes=30)).isoformat(timespec="seconds")))
            return cur.rowcount == 1
        finally:
            conn.close()
