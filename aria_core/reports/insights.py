"""앱 인사이트용 날짜 범위 집계. 표시 문구나 이모지를 API에 섞지 않는다."""
from datetime import timedelta

from aria_core.db.calendar import get_water_summary, list_events
from aria_core.db.connection import Q, fetchall, get_conn
from aria_core.time_utils import now_local


def get_insight_summary(user_id: str = "default", days: int = 7) -> dict:
    if not 1 <= days <= 90:
        raise ValueError("기간은 1~90일이어야 합니다.")
    end_date = now_local().date()
    start_date = end_date - timedelta(days=days - 1)
    start = f"{start_date}T00:00:00"
    end = f"{end_date + timedelta(days=1)}T00:00:00"

    # 기상 날짜를 기준으로 집계해 범위 전날 시작한 수면도 포함한다.
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("""SELECT wake_at, sleep_at, duration_minutes FROM sleep_logs
            WHERE user_id = ? AND wake_at >= ? AND wake_at < ? ORDER BY wake_at"""),
            (user_id, start, end))
        sleep = fetchall(cur)
        cur.execute(Q("""SELECT id FROM wake_logs
            WHERE user_id = ? AND wake_at >= ? AND wake_at < ?"""),
            (user_id, start, end))
        wake_only_count = len(fetchall(cur))
        cur.execute(Q("""SELECT duration_minutes FROM exercise_logs
            WHERE user_id = ? AND recorded_at >= ? AND recorded_at < ?"""),
            (user_id, start, end))
        exercise = fetchall(cur)
    finally:
        conn.close()

    completed_sleep = [row for row in sleep if row["sleep_at"] and (row["duration_minutes"] or 0) > 0]
    by_day = {}
    for row in completed_sleep:
        day = row["wake_at"][:10]
        by_day[day] = by_day.get(day, 0) + row["duration_minutes"]
    # 일정의 시작 날짜 기준. 완료한 일정도 반드시 포함한다.
    events = list_events(user_id=user_id, start_date=start,
                         end_date=f"{end_date}T23:59:59.999999", include_completed=True)
    water = get_water_summary(user_id, start, end)
    return {
        "start_date": str(start_date),
        "end_date": str(end_date),
        "days": days,
        "sleep": {
            "average_minutes": round(sum(row["duration_minutes"] for row in completed_sleep) / len(completed_sleep)) if completed_sleep else None,
            "records": len(completed_sleep),
            "wake_only_records": wake_only_count,
            "daily": [{"date": str(start_date + timedelta(days=i)),
                       "minutes": by_day.get(str(start_date + timedelta(days=i)))} for i in range(days)],
        },
        "exercise": {"records": len(exercise), "minutes": sum(row["duration_minutes"] or 0 for row in exercise)},
        "events": {"total": len(events), "completed": sum(1 for event in events if event["is_completed"])},
        "water": {**water, "daily_average_ml": round(water["total_ml"] / days)},
    }
