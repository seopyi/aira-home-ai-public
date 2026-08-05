"""
사용자 패턴 분석 — 이미 ARIA에 저장된 데이터만 사용.

분석 대상:
- sleep_logs: 평균 기상 시각
- events: 바쁜 요일 패턴
- water_logs: 하루 평균 수분 섭취 횟수

수집하지 않는 것:
- 대화 내용 / 위치 / 신체 활동 / 외부 앱 데이터
"""
from __future__ import annotations

import logging
from collections import Counter
from datetime import datetime, timedelta

from aria_core.db.connection import Q, get_conn
from aria_core.time_utils import now_local

logger = logging.getLogger("user_patterns")

_WEEKDAY_KO = ["월", "화", "수", "목", "금", "토", "일"]


def _fetch_all(sql: str, params: tuple) -> list:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q(sql), params)
        return cur.fetchall()
    finally:
        conn.close()


def _fetch_one(sql: str, params: tuple):
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q(sql), params)
        return cur.fetchone()
    finally:
        conn.close()


def get_avg_wake_hour(user_id: str = "default", days: int = 14) -> float | None:
    """
    최근 N일 sleep_logs에서 평균 기상 시각(소수 시간).
    데이터 없으면 None.
    """
    try:
        since = (now_local() - timedelta(days=days)).strftime("%Y-%m-%d")
        rows = _fetch_all(
            "SELECT wake_at FROM sleep_logs "
            "WHERE user_id = ? AND wake_at IS NOT NULL AND sleep_at >= ? "
            "ORDER BY sleep_at DESC LIMIT 20",
            (user_id, since),
        )
        if not rows:
            return None
        hours = []
        for (wake_at,) in rows:
            try:
                dt = datetime.fromisoformat(wake_at)
                hours.append(dt.hour + dt.minute / 60)
            except Exception:
                pass
        return round(sum(hours) / len(hours), 1) if hours else None
    except Exception as exc:
        logger.debug("get_avg_wake_hour failed: %s", exc)
        return None


def get_busy_weekdays(user_id: str = "default", days: int = 28) -> list[str]:
    """
    최근 N일 events에서 일정이 많은 요일 반환 (예: ["월", "수"]).
    평균보다 1.3배 이상 많은 요일만 포함.
    """
    try:
        since = (now_local() - timedelta(days=days)).strftime("%Y-%m-%dT00:00:00")
        rows = _fetch_all(
            "SELECT start_at FROM events "
            "WHERE user_id = ? AND start_at >= ? AND is_completed = 0",
            (user_id, since),
        )
        if not rows:
            return []
        counter: Counter[int] = Counter()
        for (start_at,) in rows:
            try:
                counter[datetime.fromisoformat(start_at).weekday()] += 1
            except Exception:
                pass
        if not counter:
            return []
        avg = sum(counter.values()) / 7
        threshold = avg * 1.3
        return [_WEEKDAY_KO[wd] for wd, cnt in counter.items() if cnt >= threshold]
    except Exception as exc:
        logger.debug("get_busy_weekdays failed: %s", exc)
        return []


def get_avg_daily_water(user_id: str = "default", days: int = 7) -> float | None:
    """
    최근 N일 water_logs에서 하루 평균 수분 섭취 횟수.
    """
    try:
        since = (now_local() - timedelta(days=days)).strftime("%Y-%m-%d")
        rows = _fetch_all(
            "SELECT recorded_at FROM water_logs "
            "WHERE user_id = ? AND recorded_at >= ?",
            (user_id, since),
        )
        if not rows:
            return None
        dates = set()
        for (recorded_at,) in rows:
            try:
                dates.add(datetime.fromisoformat(recorded_at).date())
            except Exception:
                pass
        if not dates:
            return None
        return round(len(rows) / len(dates), 1)
    except Exception as exc:
        logger.debug("get_avg_daily_water failed: %s", exc)
        return None


def get_last_sleep_duration(user_id: str = "default") -> int | None:
    """
    가장 최근 수면 기록의 수면 시간(분). 없으면 None.
    """
    try:
        row = _fetch_one(
            "SELECT duration_minutes FROM sleep_logs "
            "WHERE user_id = ? AND duration_minutes IS NOT NULL "
            "ORDER BY sleep_at DESC LIMIT 1",
            (user_id,),
        )
        return int(row[0]) if row else None
    except Exception as exc:
        logger.debug("get_last_sleep_duration failed: %s", exc)
        return None


def format_habits_context(user_id: str = "default") -> str:
    """
    ARIA가 알아두면 좋은 사용자 생활 패턴 요약.
    GPT 시스템 프롬프트에 추가하거나 자율 트리거 조건 판단에 사용.
    """
    lines: list[str] = []

    avg_wake = get_avg_wake_hour(user_id)
    if avg_wake is not None:
        h = int(avg_wake)
        m = int((avg_wake - h) * 60)
        time_str = f"{h}시" if m == 0 else f"{h}시 {m}분"
        lines.append(f"최근 평균 기상 시각: {time_str}대")

    busy_days = get_busy_weekdays(user_id)
    if busy_days:
        lines.append(f"일정이 많은 요일: {'·'.join(busy_days)}요일")

    avg_water = get_avg_daily_water(user_id)
    if avg_water is not None:
        lines.append(f"하루 평균 수분 섭취: {avg_water}잔")

    sleep_min = get_last_sleep_duration(user_id)
    if sleep_min is not None:
        h, m = divmod(sleep_min, 60)
        dur_str = f"{h}시간 {m}분" if m else f"{h}시간"
        lines.append(f"최근 수면 시간: {dur_str}")

    if not lines:
        return ""

    return "\n── 사용자 생활 패턴 (참고용) ──\n" + "\n".join(f"- {l}" for l in lines)
