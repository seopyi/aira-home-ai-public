"""Deterministic wake commands: snooze a ringing cycle, or move one day's wake briefing."""
import re
import time
from datetime import date, datetime, timedelta

from aria_core.db.calendar import get_alarm_by_dedupe_key, list_alarms
from aria_core.goals.wake import snooze
from aria_core.time_utils import now_local
from aria_core.text.domain import normalize_domain_text
from .utterance_policy import non_execution_reason


TTL = 600
_pending: dict[str, dict] = {}
_DAYS = {"오늘": 0, "내일": 1, "모레": 2}
_RESCHEDULE = re.compile(
    r"^(?P<day>오늘|내일|모레)\s*(?:아침\s*)?(?P<wake>기상\s*)?(?:알림|알람)\s*(?:을|를|은|는|시간을|시간|시각을|시각)?\s*"
    r"(?:(?P<period>오전|오후|아침|저녁|밤|새벽)\s*)?(?P<hour>\d{1,2})\s*(?:시\s*(?:(?P<minute>\d{1,2})\s*분?|(?P<half>반))?|:(?P<colon>\d{2}))\s*"
    r"(?:으로|로)\s*(?:바꿔|변경해|수정해|맞춰|옮겨)\s*(?:줘|주세요|줄래)?[.!~\s]*$")


def _has_wake(user_id: str, day: date) -> bool:
    from aria_core.goals.wake import wake_goal
    goal = wake_goal(user_id)
    return bool(goal and goal.get("reminder_enabled")) or get_alarm_by_dedupe_key(
        user_id=user_id, dedupe_key=f"day-plan:wake:{day.isoformat()}") is not None


def _other_alarms(user_id: str, day: date) -> list[dict]:
    """Alarms the owner set for that day themselves; practice nudges are not a rival meaning of "알림"."""
    return [alarm for alarm in list_alarms(user_id=user_id, start_date=day.isoformat(), end_date=(day + timedelta(days=1)).isoformat())
            if str(alarm.get("trigger_at") or "")[:10] == day.isoformat()
            and alarm.get("alarm_type") not in {"wake_up", "goal_nudge"}
            and not str(alarm.get("dedupe_key") or "").startswith("day-plan:wake:")]


def _set_day(user_id: str, at: datetime, now: datetime, source: str):
    from .life_conversation import plan_wake
    plan_wake(user_id, at, now, source)
    return "wake_day_plan", f"{at:%m월 %d일} {at:%H:%M}에만 기상 브리핑을 맞췄어요. 평소 기상 시각은 그대로예요.", True


def _reschedule(text: str, user_id: str):
    now = now_local()
    waiting = _pending.pop(user_id, None)
    if waiting and waiting["expires"] > time.monotonic() and (choice := text.strip(" .!~")) in {"오늘", "내일"}:
        day = now.date() + timedelta(days=_DAYS[choice])
        at = datetime.combine(day, datetime.strptime(waiting["clock"], "%H:%M").time())
        if at <= now:
            return "wake_day_plan", f"{at:%m월 %d일 %H:%M}은 이미 지났어요. 바꾸지 않았어요.", False
        return _set_day(user_id, at, now, waiting["source"])
    match = _RESCHEDULE.fullmatch(text.strip())
    if not match:
        return None
    hour = int(match["hour"])
    minute = 30 if match["half"] else int(match["minute"] or match["colon"] or 0)
    if match["period"] in {"오후", "저녁", "밤"} and hour < 12:
        hour += 12
    if hour > 23 or minute > 59:
        return None
    day = now.date() + timedelta(days=_DAYS[match["day"]])
    if not (_has_wake(user_id, day) or match["wake"]):
        return None  # no wake briefing to move; the alarm commands answer
    others = [] if match["wake"] else _other_alarms(user_id, day)
    if others:
        names = ", ".join(f"'{alarm.get('title') or '알림'}'" for alarm in others[:3])
        return "wake_day_clarify", (f"{day:%m월 %d일}에는 기상 브리핑 말고 {names} 알림도 있어요. 기상 시각이면 "
                                    f"'{match['day']} 기상 알림 {hour:02d}:{minute:02d}으로 바꿔줘', 다른 알림이면 이름과 함께 말씀해 주세요."), False
    at = datetime.combine(day, datetime.min.time().replace(hour=hour, minute=minute))
    today_at = datetime.combine(now.date(), at.time())
    if match["day"] == "내일" and now.hour < 5 and today_at > now:
        # Still up after midnight: "내일" usually means the morning that is hours away.
        _pending[user_id] = {"clock": f"{hour:02d}:{minute:02d}", "source": text, "expires": time.monotonic() + TTL}
        return "wake_day_clarify", (f"자정이 지났어요. 오늘({today_at:%m월 %d일}) {at:%H:%M}인가요, "
                                    f"내일({at:%m월 %d일}) {at:%H:%M}인가요? '오늘' 또는 '내일'로 답해 주세요."), False
    if at <= now:
        return "wake_day_plan", f"{at:%m월 %d일 %H:%M}은 이미 지났어요. 바꾸지 않았어요.", False
    return _set_day(user_id, at, now, text)


def handle(text: str, user_id: str):
    if non_execution_reason(text):
        return None
    text = normalize_domain_text(text)
    if not re.fullmatch(
        r"(?:기상\s*(?:알림|알람)\s*)?(?:10|십)\s*분\s*만?\s*더"
        r"(?:\s*(?:잘게(?:요)?|잘래(?:요)?|자고\s*싶어(?:요)?|미뤄\s*(?:줘|주세요|줄래)?|있다가\s*깨워\s*줘))?[.!~\s]*", text
    ):
        return _reschedule(text, user_id)
    due = snooze(user_id)
    if due:
        return "wake_snooze", f"10분 뒤 {due}에 다시 깨울게요.", True
    return "wake_snooze", "지금 반복 중인 기상 알림이 없어요.", False
