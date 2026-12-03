"""Past sleep reports use their stated clocks; they never create alarms."""
from datetime import datetime, timedelta
import re
import time

from aria_core.db import life_observations
from aria_core.db.connection import atomic
from aria_core.db.sleep_log import save_reported_sleep, list_sleep_timeline, reported_sleep_targets
from aria_core.text.domain import LATE_NIGHT_HOURS

_pending: dict[str, dict] = {}

_CLOCK = re.compile(r"(?<!\d)(?:(?P<period>오전|오후|아침|저녁|밤|새벽)\s*)?(?P<hour>\d{1,2})(?:\s*시(?!간)(?:\s*(?P<minute>\d{1,2})\s*분?|\s*(?P<half>반))?|:(?P<colon>\d{2}))(?!\d)")
_SLEEP = re.compile(r"잠들(?:었|어|고)|자서|잤|잣|취침했")
_WAKE = re.compile(r"일어(?:났|낫|남)|깼|기상\s*(?:했|함|완(?:료)?)")
_EDIT = re.compile(r"바꿔|수정|정정|변경")
_COMPACT_REPORT = re.compile(r"^(?:(?:나|내가|저|제가)\s*)?(?:(?:오늘|어제|그제|\d{4}-\d{2}-\d{2})\s*)?(?:(?:오전|오후|아침|저녁|밤|새벽)\s*)?\d{1,2}(?:\s*시(?:\s*\d{1,2}\s*분?|\s*반)?|:\d{2})\s*(?:에\s*)?(?P<kind>기상|취침)(?:\s*(?:기록해\s*줘|기록해\s*주세요))?[.!\s]*$")


def _day(fragment: str, now: datetime):
    relative = list(re.finditer(r"그저께|그제|어제|어젯|오늘|내일|모레", fragment))
    if relative:
        return now.date() + timedelta(days={"그저께": -2, "그제": -2, "어제": -1, "어젯": -1, "오늘": 0, "내일": 1, "모레": 2}[relative[-1][0]])
    explicit = re.search(r"(\d{4})-(\d{2})-(\d{2})", fragment)
    if explicit:
        return datetime(*map(int, explicit.groups())).date()
    korean = re.search(r"(?:(\d{4})\s*년\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일", fragment)
    if korean:
        return datetime(int(korean[1] or now.year), int(korean[2]), int(korean[3])).date()
    if re.search(r"지난|작년|달\s*전|주일\s*전|요일", fragment):
        raise ValueError('historical date needs an explicit day')
    return None


def normalized_clocks(text: str) -> str:
    return re.sub(
        r"(?<!\d)(\d{1,2})(\d{2})\s*(?:분)?(?=\s*(?:정도|쯤|경)?\s*(?:에)?\s*(?:잠들|취침|일어|기상))",
        r"\1시 \2분", text,
    )


def _wake_first(normalized: str, clocks) -> bool:
    if len(clocks) != 2:
        return False
    between = normalized[clocks[0].end():clocks[1].start()]
    after = normalized[clocks[1].end():]
    return bool(_WAKE.search(between) and _SLEEP.search(after))


def late_night(period: str | None, hour: int) -> bool:
    return period == "밤" and hour in LATE_NIGHT_HOURS


def after_midnight(value: datetime, limit: datetime) -> datetime:
    """"어제 밤 12시" is the end of 어제, unless that is later than the report allows."""
    later = value + timedelta(days=1)
    return later if later <= limit else value


def read_clocks(normalized: str, clocks, now: datetime, *, single_wake: bool = False):
    values = []
    previous = 0
    for clock in clocks:
        hour = int(clock['hour'])
        minute = int(clock['minute'] or clock['colon'] or (30 if clock['half'] else 0))
        period = clock['period']
        if hour > 23 or minute > 59 or (period and not 1 <= hour <= 12):
            raise ValueError("invalid clock")
        late = late_night(period, hour)
        if period:
            hour = hour % 12 + (12 if period in {"오후", "저녁", "밤"} and not late else 0)
        day = _day(normalized[previous:clock.start()], now)
        values.append((hour, minute, day, late))
        previous = clock.end()
    if len(values) == 1:
        hour, minute, day, late = values[0]
        value = datetime.combine(day or now.date(), datetime.min.time()).replace(hour=hour, minute=minute)
        if late and day:
            value = after_midnight(value, now)
        return (None, value) if single_wake else (value, None)

    (sh, sm, sd, sleep_late), (wh, wm, wd, wake_late) = reversed(values) if _wake_first(normalized, clocks) else values
    wake = datetime.combine(wd or now.date(), datetime.min.time()).replace(hour=wh, minute=wm)
    if wake_late and wd:
        wake = after_midnight(wake, now)
    sleep = datetime.combine(sd or wake.date(), datetime.min.time()).replace(hour=sh, minute=sm)
    if sleep_late and sd:
        sleep = after_midnight(sleep, wake)
    if sd is None and sleep >= wake:
        sleep -= timedelta(days=1)
    elif sd is not None and wd is None and sleep >= wake:
        wake = datetime.combine(sleep.date() + timedelta(days=1), wake.time())
    if not timedelta(0) < wake - sleep <= timedelta(days=1):
        raise ValueError("invalid interval")
    return sleep, wake


def sleep_precision(normalized: str, clocks) -> dict[str, bool]:
    fields = ('wake_at', 'sleep_at') if _wake_first(normalized, clocks) else ('sleep_at', 'wake_at')
    return {
        name: bool(re.match(r"\s*(?:정도|쯤|경)", normalized[clock.end():]))
        for name, clock in zip(fields, clocks)
    }


def save_pair(user: str, sleep: datetime, wake: datetime, reported: datetime, source: str, precision: dict,
              *, edit: bool = False, recovered_from_chat_id: str | None = None) -> str:
    first, last = (value.isoformat(timespec='seconds') for value in (sleep, wake))
    with atomic():
        status = save_reported_sleep(user_id=user, sleep_at=first, wake_at=last, edit=edit, note=source,
                                     sync_wake=recovered_from_chat_id is None)
        if status != 'saved':
            return status
        row = next(row for row in reported_sleep_targets(user, first, last)
                   if row['sleep_at'] == first and row['wake_at'] == last)
        details = {
            'sleep_at': first, 'wake_at': last, 'approximate': precision,
            'duration_minutes': int((wake - sleep).total_seconds() // 60),
        }
        if recovered_from_chat_id:
            details['recovered_from_chat_id'] = recovered_from_chat_id
        life_observations.save(user, kind='sleep', status='actual', title='수면', at=first,
                               reported=reported.isoformat(timespec='seconds'), source=source, details=details,
                               refs=[{'table': 'sleep_logs', 'id': row['id'], 'snapshot': row}])
        return status


def handle(text: str, user_id: str, now: datetime, *, query_only: bool = False, source_text: str | None = None):
    pending = _pending.get(user_id)
    if pending and pending['expires'] <= time.monotonic():
        _pending.pop(user_id, None); pending = None
    if pending:
        match = re.fullmatch(r"\s*(첫|두|세|마지막|\d+)\s*(?:번째|번)?\s*(?:거|꺼|것)?[.!?\s]*", text)
        if match:
            token = match[1]
            index = {'첫': 0, '두': 1, '세': 2, '마지막': len(pending['candidates']) - 1}.get(token)
            if index is None: index = int(token) - 1
            if not 0 <= index < len(pending['candidates']):
                return 'sleep_select', '목록에 있는 번호를 알려주세요.', False
            _pending.pop(user_id, None)
            status = save_reported_sleep(user_id=user_id, sleep_at=pending['sleep_at'], wake_at=pending['wake_at'],
                                         edit=True, note=pending['note'], target=pending['candidates'][index])
            if status == 'stale':
                return 'sleep_clarify', '선택한 수면 기록이 그 사이에 바뀌었어요. 현재 기록을 확인하고 다시 말씀해 주세요.', False
            if status == 'overlap':
                return 'sleep_clarify', '바꾸려는 시각이 다른 수면 기록과 겹쳐요. 취침·기상 시각을 다시 확인해 주세요.', False
            return 'sleep_record', '선택한 수면 기록을 ' + f"취침 {pending['sleep_at'] or '기존 시각'} · 기상 {pending['wake_at'] or '기존 시각'}" + ('으로 이미 기록되어 있어요.' if status == 'duplicate' else '으로 수정했어요.'), status != 'duplicate'
        if re.fullmatch(r"응|네|예|그래", text.strip()):
            return 'sleep_select', '어느 수면 기록인지 목록의 번호를 알려주세요.', False
        _pending.pop(user_id, None)
    topic = re.search(r"수면|취침|기상|잠들|잤|잣|자서|일어(?:났|낫|남)|깼", text)
    if not topic:
        return None
    if re.search(r"알람|알림|깨워", text) and not (_SLEEP.search(text) or _WAKE.search(text)):
        return None
    if query_only or (re.search(r"몇\s*시|언제|얼마나|몇\s*시간|기록.*(?:보여|알려|확인)", text) and not _EDIT.search(text)):
        try:
            day = _day(text, now) or now.date()
        except ValueError:
            return 'sleep_clarify', '조회할 날짜를 연월일이나 어제·오늘로 알려주세요.', False
        rows = list_sleep_timeline(user_id, day)
        if not rows:
            return "sleep_query", f"{day:%m월 %d일} 수면 기록은 아직 없어요.", False
        details = []
        for row in rows:
            detail = f"{row['title']} {row['recorded_at'][11:16]}"
            minutes = row.get('duration_minutes')
            if minutes is not None and minutes > 0:
                detail += f" (수면 {minutes // 60}시간 {minutes % 60}분)"
            details.append(detail)
        return "sleep_query", f"{day:%m월 %d일} 기록은 " + ", ".join(details) + "예요.", False
    compact_report = _COMPACT_REPORT.fullmatch(text)
    compact_wake = compact_report and compact_report['kind'] == '기상'
    report = bool(compact_report or _SLEEP.search(text) or _WAKE.search(text) or re.search(r"수면\s*기록|(?:취침|기상).*(?:바꿔|수정|정정)", text))
    if not report:
        return None
    # Compact mobile typing: '1030분 정도에 잠들어서' is a clock in a report.
    normalized = normalized_clocks(text)
    clocks = list(_CLOCK.finditer(normalized))
    if not clocks:
        # Keep the existing immediate "지금 일어났어" flow. Historical reports
        # without clocks must not silently record the time the message was sent.
        if re.search(r"어제|어젯|그제|아까|시간.*(?:수정|바꿔)", text):
            return "sleep_clarify", "기록할 취침·기상 시각을 알려주세요. 예: 오늘 새벽 4시에 자서 오전 9시 10분에 일어났어.", False
        return None
    if len(clocks) > 2:
        return "sleep_clarify", "수정할 취침 시각과 기상 시각을 각각 하나씩 알려주세요.", False
    try:
        single_wake = bool(compact_wake or _WAKE.search(normalized) or re.search(r"기상\s*(?:시간|기록)", text)
                           or ('기상' in text and _EDIT.search(text)))
        sleep, wake = read_clocks(normalized, clocks, now, single_wake=single_wake)
        if any(value and value > now for value in (sleep, wake)):
            return "sleep_clarify", "말씀한 시각은 미래예요. 이미 잔 시간을 기록하는 건지, 앞으로의 취침·기상 계획인지 확인해 주세요.", False
        precision = sleep_precision(normalized, clocks) if sleep and wake else {}
        source = source_text or text
        if sleep and wake:
            status = save_pair(user_id, sleep, wake, now, source, precision, edit=bool(_EDIT.search(text)))
        else:
            status = save_reported_sleep(user_id=user_id, sleep_at=sleep.isoformat(timespec='seconds') if sleep else None,
                                         wake_at=wake.isoformat(timespec='seconds') if wake else None, edit=bool(_EDIT.search(text)), note=source)
    except ValueError:
        return "sleep_clarify", "취침·기상 시각을 다시 확인해 주세요. 0~23시와 0~59분으로 알려주시면 기록할게요.", False
    if status == 'overlap':
        return 'sleep_clarify', '바꾸려는 시각이 다른 수면 기록과 겹쳐요. 취침·기상 시각을 다시 확인해 주세요.', False
    if status == 'ambiguous':
        candidates = reported_sleep_targets(user_id, sleep.isoformat(timespec='seconds') if sleep else None, wake.isoformat(timespec='seconds') if wake else None)
        if _EDIT.search(text) and len(candidates) > 1:
            _pending[user_id] = {'sleep_at': sleep.isoformat(timespec='seconds') if sleep else None, 'wake_at': wake.isoformat(timespec='seconds') if wake else None,
                                 'note': text, 'candidates': candidates, 'expires': time.monotonic() + 600}
            return 'sleep_select', '어느 수면 기록을 수정할까요? 번호를 알려주세요.\n' + '\n'.join(f"{i}. {row['sleep_at'][5:16]} ~ {(row['wake_at'] or '진행 중')[5:16]}" for i, row in enumerate(candidates, 1)), False
        return "sleep_clarify", "이미 기록한 수면과 시간이 겹쳐요. 기존 기록을 수정하려는 경우 취침·기상 시각과 함께 수정해 달라고 말씀해 주세요.", False
    label = " · ".join(f"{name} {value:%m/%d %H:%M}{'경' if precision.get(key) else ''}"
                       for key, name, value in (('sleep_at', "취침", sleep), ('wake_at', "기상", wake)) if value)
    if sleep and wake:
        minutes = int((wake - sleep).total_seconds() // 60)
        label += f" · 수면 {'약 ' if any(precision.values()) else ''}{minutes // 60}시간 {minutes % 60}분"
    answer = label + ("으로 이미 기록되어 있어요." if status == 'duplicate' else "으로 기록했어요.")
    if wake:
        from aria_core.goals.wake import wake_goal
        from aria_core.insights.condition import get_today_score
        goal = wake_goal(user_id)
        if goal and wake.date() == now.date():
            answer += " 꾸준히의 기상도 함께 체크했어요."
        if wake.date() == now.date():
            condition = get_today_score(user_id)
            if condition.total is not None:
                answer += " 수면 시간과 컨디션에도 반영했어요."
            elif not sleep:
                answer += " 취침 시각이 없어 수면 시간과 컨디션은 아직 계산할 수 없어요."
    return "sleep_record", answer, status != 'duplicate'
