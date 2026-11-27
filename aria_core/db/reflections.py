"""One editable reflection per owner/day; other journal and condition rows stay intact."""
from __future__ import annotations

import json
from datetime import date, timedelta
from uuid import NAMESPACE_URL, uuid5

from aria_core.db.connection import Q, atomic, fetchall, fetchone, get_conn
from aria_core.db.sleep_log import list_sleep_timeline
from aria_core.time_utils import now_iso

TAG = "daily-reflection"


class RevisionConflict(Exception):
    def __init__(self, entry):
        self.entry = entry


def _identity(user: str, day: str) -> str:
    date.fromisoformat(day)
    return str(uuid5(NAMESPACE_URL, "aria:reflection:" + json.dumps([user, day])))


def get_entry(user: str, day: str) -> dict | None:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT * FROM journal_entries WHERE id = ? AND user_id = ? AND entry_date = ?"),
                    (_identity(user, day), user, day))
        return fetchone(cur)
    finally:
        conn.close()


def save_entry(user: str, day: str, content: str, revision: int, *, english_content: str | None = None) -> dict:
    identity = _identity(user, day)
    with atomic() as conn:
        current = get_entry(user, day)
        if english_content is None:
            english_content = current["english_content"] if current else ""
        # A retry after a lost response is safe even with the previous revision.
        if current and current["content"] == content and current["english_content"] == english_content:
            return current
        if revision != (current["revision"] if current else 0):
            raise RevisionConflict(current)
        cur = conn.cursor()
        if current:
            cur.execute(Q("""UPDATE journal_entries SET content = ?, english_content = ?, revision = revision + 1, updated_at = ?
                WHERE id = ? AND user_id = ? AND revision = ?"""),
                (content, english_content, now_iso(), identity, user, revision))
        else:
            stamp = now_iso()
            cur.execute(Q("""INSERT INTO journal_entries
                (id, user_id, entry_date, content, english_content, tags, revision, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?) ON CONFLICT (id) DO NOTHING"""),
                (identity, user, day, content, english_content, TAG, stamp, stamp))
        if cur.rowcount != 1:
            raise RevisionConflict(get_entry(user, day))
        return get_entry(user, day)


def list_entries(user: str, before: str | None = None, limit: int = 30) -> list[dict]:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("""SELECT entry_date, SUBSTR(COALESCE(NULLIF(content, ''), english_content), 1, 120) AS preview,
            revision, updated_at FROM journal_entries
            WHERE user_id = ? AND tags = ? AND (content <> '' OR english_content <> '')
            AND entry_date < ? ORDER BY entry_date DESC LIMIT ?"""),
            (user, TAG, before or "9999-12-31", limit))
        return fetchall(cur)
    finally:
        conn.close()


def day_context(user: str, day: str) -> list[dict]:
    """Recorded activity only. Scheduled events and unchecked plans aren't accomplishments."""
    start = day + "T00:00:00"
    end = (date.fromisoformat(day) + timedelta(days=1)).isoformat() + "T00:00:00"
    items = [{"title": row["title"], "at": row["recorded_at"], "kind": row["kind"]}
             for row in list_sleep_timeline(user, date.fromisoformat(day))]
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("""SELECT exercise_type, duration_minutes, recorded_at FROM exercise_logs
            WHERE user_id = ? AND recorded_at >= ? AND recorded_at < ? ORDER BY recorded_at"""), (user, start, end))
        items.extend({"title": f"{row['exercise_type']} {row['duration_minutes']}분", "at": row["recorded_at"], "kind": "exercise"}
                     for row in fetchall(cur))
        cur.execute(Q("""SELECT meal_type, description, recorded_at FROM meal_logs
            WHERE user_id = ? AND recorded_at >= ? AND recorded_at < ? ORDER BY recorded_at"""), (user, start, end))
        meals = {"breakfast": "아침", "lunch": "점심", "dinner": "저녁", "snack": "간식"}
        items.extend({"title": meals.get(row["meal_type"], "식사") + (" · " + row["description"] if row["description"] else ""),
                      "at": row["recorded_at"], "kind": "meal"} for row in fetchall(cur))
        cur.execute(Q("""SELECT COALESCE(SUM(amount_ml), 0) AS ml, COUNT(*) AS records FROM water_logs
            WHERE user_id = ? AND recorded_at >= ? AND recorded_at < ?"""), (user, start, end))
        water = fetchone(cur)
        if water["records"]:
            items.append({"title": f"물 {water['ml']:,}mL" if water["ml"] else "물 마신 기록 (용량 미기록)", "at": None, "kind": "water"})
        cur.execute(Q("""SELECT title, completed_at FROM daily_plan_items WHERE user_id = ?
            AND planned_for = ? AND completed_at IS NOT NULL ORDER BY position"""), (user, day))
        items.extend({"title": row["title"] + " · 완료", "at": row["completed_at"], "kind": "task"} for row in fetchall(cur))
        cur.execute(Q("""SELECT g.title, g.source_ref, c.event_type, c.performed_at, c.checked_at FROM goal_checkins c
            JOIN tracked_goals g ON g.id = c.goal_id AND g.user_id = c.user_id
            WHERE c.user_id = ? AND c.recorded_on = ? AND c.event_type IN ('practice', 'rest')
            ORDER BY c.created_at"""), (user, day))
        has_wake = any(item["kind"] == "wake" for item in items)
        for row in fetchall(cur):
            if has_wake and row["source_ref"] == "daily-check:wake" and row["event_type"] == "practice":
                continue
            items.append({"title": row["title"] + (" · 실천" if row["event_type"] == "practice" else " · 쉬어가기"),
                          "at": row["performed_at"] or row["checked_at"], "kind": "practice"})
    finally:
        conn.close()
    return sorted(items, key=lambda row: row["at"] or end)
