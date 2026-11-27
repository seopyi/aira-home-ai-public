"""A user's dated checklist, independent of recurring practices and calendars."""
from __future__ import annotations

from datetime import date
import uuid

from aria_core.db.connection import Q, fetchall, fetchone, get_conn, transactional
from aria_core.time_utils import now_local


def list_items(user_id: str, day: str) -> list[dict]:
    date.fromisoformat(day)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT * FROM daily_plan_items WHERE user_id = ? AND planned_for = ? ORDER BY position, created_at, id"), (user_id, day))
        return fetchall(cur)
    finally:
        conn.close()


@transactional
def add_item(user_id: str, day: str, title: str, item_id: str | None = None) -> dict:
    date.fromisoformat(day)
    title = title.strip()
    if not title or len(title) > 200:
        raise ValueError("할 일을 200자 이내로 적어 주세요.")
    identity = item_id or str(uuid.uuid4())
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT COALESCE(MAX(position), 0) + 1 AS next_position FROM daily_plan_items WHERE user_id = ? AND planned_for = ?"), (user_id, day))
        position = fetchone(cur)["next_position"]
        cur.execute(Q("""INSERT INTO daily_plan_items (id, user_id, planned_for, title, created_at, position)
            VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO NOTHING"""),
            (identity, user_id, day, title, now_local().isoformat(timespec="microseconds"), position))
        cur.execute(Q("SELECT * FROM daily_plan_items WHERE id = ? AND user_id = ? AND planned_for = ?"), (identity, user_id, day))
        row = fetchone(cur)
        if not row or row["title"] != title:
            raise ValueError("다른 기록에 사용된 요청 번호예요. 다시 추가해 주세요.")
        conn.commit()
        return row
    finally:
        conn.close()


def complete_item(user_id: str, identity: str) -> dict | None:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT * FROM daily_plan_items WHERE id = ? AND user_id = ?"), (identity, user_id))
        row = fetchone(cur)
        if not row:
            return None
        if row["planned_for"] > now_local().date().isoformat():
            raise ValueError("미리 정한 할 일은 해당 날짜부터 체크할 수 있어요.")
        cur.execute(Q("UPDATE daily_plan_items SET completed_at = COALESCE(completed_at, ?) WHERE id = ? AND user_id = ?"),
                    (now_local().isoformat(timespec="seconds"), identity, user_id))
        conn.commit()
        cur.execute(Q("SELECT * FROM daily_plan_items WHERE id = ? AND user_id = ?"), (identity, user_id))
        return fetchone(cur)
    finally:
        conn.close()


def delete_item(user_id: str, identity: str) -> bool:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("DELETE FROM daily_plan_items WHERE id = ? AND user_id = ?"), (identity, user_id))
        deleted = cur.rowcount > 0
        conn.commit()
        return deleted
    finally:
        conn.close()


def briefing(user_id: str, day: str | None = None) -> str:
    day = day or now_local().date().isoformat()
    rows = [row for row in list_items(user_id, day) if not row["completed_at"]]
    if not rows:
        return ""
    titles = "、".join(row["title"] for row in rows[:8])
    extra = f" 외 {len(rows) - 8}개" if len(rows) > 8 else ""
    return f"미리 정해 둔 오늘 할 일은 {titles}{extra}예요. 하나씩 체크해 주세요."


def has_wake_override(user_id: str, day: str) -> bool:
    from aria_core.db.calendar import get_alarm_by_dedupe_key
    return get_alarm_by_dedupe_key(user_id=user_id, dedupe_key=f"day-plan:wake:{day}", include_triggered=True) is not None


@transactional
def simplify_practices(user_id: str) -> dict:
    """Explicit user action only: preserve old plans and stop their reminders."""
    from aria_core.db.goals import add_goal, list_goals, update_goal
    archived = 0
    rows = list_goals(user_id=user_id, status=None, include_archived=True)
    wake = next((goal for goal in rows if str(goal.get("source_ref") or "").startswith("lifestyle-reset-")
                 and str(goal["source_ref"]).endswith(":wake") and goal["status"] == "active"), None)
    for goal in rows:
        if wake and goal["id"] == wake["id"]:
            update_goal(goal["id"], user_id=user_id, source_ref="daily-check:wake", starts_on=None, ends_on=None,
                        description="일어나면 체크해 주세요. 체크한 시각을 따로 남겨요. 전날 기상 시각을 정하면 그날만 우선해요.")
            continue
        if str(goal.get("source_ref") or "").startswith("lifestyle-reset-") and goal["status"] != "archived":
            update_goal(goal["id"], user_id=user_id, status="archived", reminder_enabled=False)
            archived += 1
    created = []
    for key, title in (("wake", "기상"), ("supplements", "영양제 챙기기")):
        if not (key == "wake" and wake) and not any(goal.get("source_ref") == f"daily-check:{key}" for goal in rows):
            created.append(add_goal(user_id=user_id, title=title, source="api", source_ref=f"daily-check:{key}"))
    return {"archived": archived, "created": created}
