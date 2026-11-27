"""수면 기록 기반 컨디션 추정. 7시간 기준의 충분도를 0~100으로 표시한다.

AASM/SRS 성인 수면 권고는 7시간 이상이다. 점수 환산은 ARIA의 단순
표시 규칙이며 임상적으로 검증된 피로·질병·수면의 질 점수가 아니다.
물·몸무게·일정·체감 점수는 이 추정치에 합산하지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from aria_core.db.calendar import list_events, get_today_water_count
from aria_core.db.connection import Q, fetchall, get_conn
from aria_core.time_utils import APP_TIMEZONE, now_local

REFERENCE_MINUTES = 7 * 60
BASIS = "sleep_duration_v1"


def _korean_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(APP_TIMEZONE).replace(tzinfo=None)
    return parsed


def _main_sleep(user_id: str, now: datetime) -> dict | None:
    """오늘 기상한 유효한 수면 중 가장 긴 기록. 낮잠이 본 수면을 덮지 않는다.

    기상 날짜는 한국 시각으로 판단한다. 진행 중·미래·0분·역전·24시간
    초과 기록은 제외한다. 자동 sleep_type은 취침 시각으로 추측한 값이라
    사용하지 않으며 낮에 자는 사용자도 같은 규칙으로 처리한다.
    """
    start = (now.date() - timedelta(days=1)).isoformat()
    end = (now.date() + timedelta(days=2)).isoformat()
    conn = get_conn()
    try:
        cur = conn.cursor()
        # Offset timestamps are normalized below; a 1-day SQL margin covers them.
        cur.execute(Q("""SELECT * FROM sleep_logs
            WHERE user_id = ? AND wake_at >= ? AND wake_at < ?"""), (user_id, start, end))
        records = fetchall(cur)
    finally:
        conn.close()
    candidates = []
    for record in records:
        try:
            sleep = _korean_datetime(record["sleep_at"])
            wake = _korean_datetime(record["wake_at"])
        except (TypeError, ValueError, AttributeError):
            continue
        seconds = (wake - sleep).total_seconds()
        minutes = int(seconds // 60)
        if wake.date() != now.date() or wake > now or not 0 < minutes <= 24 * 60 or seconds > 24 * 3600:
            continue
        # Use timestamps, not rounded hours or an outdated stored duration.
        candidates.append({**record, "duration_minutes": minutes,
                           "sleep_at": sleep.isoformat(timespec="seconds"),
                           "wake_at": wake.isoformat(timespec="seconds")})
    return max(candidates, key=lambda record: (record["duration_minutes"], record["wake_at"], record["id"]), default=None)


def duration_text(minutes: int) -> str:
    hours, remainder = divmod(minutes, 60)
    return (f"{hours}시간 {remainder}분" if remainder else f"{hours}시간") if hours else f"{remainder}분"


@dataclass
class ConditionScore:
    sleep_record: dict | None = None
    water_cups: int = 0
    focus_hours: float = 0.0

    @property
    def sleep_minutes(self) -> int | None:
        return self.sleep_record["duration_minutes"] if self.sleep_record else None

    @property
    def deficit_minutes(self) -> int | None:
        return max(0, REFERENCE_MINUTES - self.sleep_minutes) if self.sleep_minutes is not None else None

    @property
    def sleep_hours(self) -> float:
        # Legacy consumers use this numeric field; APIs also expose nullable minutes.
        return (self.sleep_minutes or 0) / 60

    @property
    def total(self) -> int | None:
        if self.sleep_minutes is None:
            return None
        return min(100, self.sleep_minutes * 100 // REFERENCE_MINUTES)

    @property
    def sleep_score(self) -> int | None:
        return self.total

    # Retained response keys for clients predating the sleep-only estimate.
    load_score: float = 0.0
    water_score: float = 0.0
    stability_score: float = 0.0

    @property
    def label(self) -> str:
        if self.sleep_minutes is None:
            return "수면 기록 없음"
        return "7시간 기준 충족" if self.deficit_minutes == 0 else "수면 부족"

    @property
    def advice(self) -> str:
        if self.sleep_minutes is None:
            return "취침과 기상을 기록해 주세요."
        if self.deficit_minutes:
            return f"7시간 기준보다 {duration_text(self.deficit_minutes)} 부족해요."
        return "7시간 기준을 채웠어요."

    @property
    def emoji(self) -> str:
        if self.total is None:
            return "⚪"
        return "🟢" if self.deficit_minutes == 0 else "🟡"

    def as_dict(self) -> dict:
        return {
            "total": self.total, "label": self.label, "advice": self.advice,
            "basis": BASIS, "reference_minutes": REFERENCE_MINUTES,
            "sleep_minutes": self.sleep_minutes, "deficit_minutes": self.deficit_minutes,
        }

    def for_gpt(self) -> str:
        return "\n\n── 오늘 수면 기록 ──\n" + _summary(self)


_FOCUS_CATEGORIES = {"work", "study", "exercise", "공부", "업무", "운동"}
_FOCUS_KEYWORDS = ["공부", "업무", "회의", "미팅", "면접", "시험", "운동", "헬스", "스터디", "과제", "프로젝트", "발표"]


def _is_focus(title: str, category: str | None) -> bool:
    return bool(category and category.lower() in _FOCUS_CATEGORIES) or any(keyword in title for keyword in _FOCUS_KEYWORDS)


def get_today_score(user_id: str = "default") -> ConditionScore:
    now = now_local()
    score = ConditionScore(sleep_record=_main_sleep(user_id, now))
    # Context remains available to the planner, without affecting the score.
    try:
        score.water_cups = get_today_water_count(user_id=user_id) or 0
        for event in list_events(user_id=user_id, start_date=f"{now.date()}T00:00:00", end_date=f"{now.date()}T23:59:59"):
            if not _is_focus(event.get("title", ""), event.get("category")):
                continue
            try:
                score.focus_hours += max(0, (_korean_datetime(event["end_at"]) - _korean_datetime(event["start_at"])).total_seconds() / 3600)
            except (KeyError, TypeError, ValueError):
                continue
    except Exception:
        pass
    return score


def _summary(score: ConditionScore) -> str:
    if score.total is None:
        return "오늘 완료된 수면 기록이 없어 컨디션을 계산할 수 없어요."
    return f"컨디션 {score.total}점 · 수면 기록 기반 추정. {duration_text(score.sleep_minutes)} 수면. {score.advice}"


def get_score_summary(user_id: str = "default") -> str:
    return _summary(get_today_score(user_id))
