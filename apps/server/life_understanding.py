"""Pure life-language interpretation. No storage, model calls or side effects."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import re

from aria_core.text.domain import normalize_domain_text, _parse_korean_number_token
from .meal_understanding import EATEN, Food, MEAL_MARKER, food, meal_details
from .sleep_conversation import _CLOCK, _day, after_midnight, late_night
from .utterance_policy import non_execution_reason

LABELS = {'wake': '기상', 'sleep': '취침', 'water': '물', 'meal': '식사',
          'exercise': '운동', 'supplements': '영양제', 'chore': '집안일',
          'study': '공부', 'outing': '외출', 'return_home': '귀가'}
TOPICS = {
    'wake': r'기상|일어(?:났|낫|남|나|날)|깨어났|잠\s*깼',
    'sleep': r'취침|잠들|잤|자러|잘게|지금\s*잔다',
    'water': r'물(?=\s|[은을도한두세네0-9]|$)',
    'supplements': r'영양제|비타민|오메가\s*3|유산균',
    'exercise': r'운동|산책|걷기|러닝|달리기|헬스|스트레칭',
    'meal': r'식사|밥|(?:아침|저녁)(?=\s*(?:먹|식사|으?로))|점심|간식',
    'chore': r'청소|세탁|설거지|분리수거|쓰레기\s*(?:버리|버렸)',
    'study': r'공부|독서|책\s*(?:읽|봤)',
    'outing': r'외출|출근|나왔|나갔',
    'return_home': r'귀가|퇴근|집(?:에|으로)?\s*(?:왔|도착|옴)',
}
# "들어왔어" is a homecoming only when the speaker is the one who came in;
# 월급·택배·주문 also "come in", so the whole utterance has to be just this.
_HOME_ARRIVAL = re.compile(
    r'^(?:(?:나|저|내가|제가)\s*)?(?:(?:이제|지금|방금|막)\s*)*(?:집(?:에|으로)?\s*)?'
    r'(?:들어왔(?:어요|어|습니다|음|다)?|들어옴|다녀왔(?:어요|어|습니다))[.!~\s]*$')
# 받침 ㅆ을 ㅅ으로 친 과거형(먹엇고, 햇어). One character for one, so offsets
# into the original text stay valid and the evidence is kept as typed.
_PAST_TYPO = re.compile(r'(?<=[가-힣])[엇앗햇갓왓셧겻렷봣](?=어|고|다|음|네|는데|지만|으니|습니다)')
_PAST_REPAIR = str.maketrans('엇앗햇갓왓셧겻렷봣', '었았했갔왔셨겼렸봤')
# A clause ending in bare "-고" has no tense of its own.
_TENSELESS = ((re.compile(r'먹고$'), '먹었어'), (re.compile(r'마시고$'), '마셨어'), (re.compile(r'챙기고$'), '챙겼어'),
              (re.compile(r'다녀오고$'), '다녀왔어'), (re.compile(r'읽고$'), '읽었어'), (re.compile(r'일어나고$'), '일어났어'),
              (re.compile(r'하고$'), '했어'))
# Something the speaker is about to do. Said after a report it is context, not a record.
INTENTION = re.compile(r'(?:려고|려구|을게|할게|갈게|올게|볼게|ㄹ게|예정|생각)(?:\s*(?:해|함|해요|이야|이에요|중이야|중))?(?:요)?[.!~\s]*$')


def repair_past_typos(text: str) -> str:
    return _PAST_TYPO.sub(lambda match: match[0].translate(_PAST_REPAIR), text)


def is_tenseless(clause: str) -> bool:
    clause = clause.strip(' .!~')
    return any(pattern.search(clause) for pattern, _ in _TENSELESS)


def is_past_report(clause: str) -> bool:
    clause = repair_past_typos(normalize_domain_text(clause))
    return bool(_DONE.search(clause) or EATEN.search(clause))
_DONE = re.compile(r'(?:했|마셨|먹었|끝냈|마쳤|다녀왔|읽었|걸었|뛰었|버렸|일어났|일어낫|잠들었|깼|나갔|나왔|왔|도착했|잤)'
                   r'(?:어(?:요)?|어요|습니다|다|음|네|고)?(?:\s*(?:기록|저장|체크)\s*(?:해\s*줘|해\s*주세요))?[.!~\sㅋㅎ]*$'
                   r'|(?:완료|완|끝|기상함|일어남)(?:했어요|했어|요)?[.!~\sㅋㅎ]*$')
_COMPACT = re.compile(r'^(?:(?:나|내가|저|제가)\s*)?(?:(?:그제|어제|오늘|내일|모레)\s*)?'
                      r'(?:(?:오전|오후|아침|점심|저녁|밤|새벽)\s*)?'
                      r'(?:\d{1,2}(?:\s*시(?:\s*\d{1,2}\s*분?)?|:\d{2})\s*)?'
                      r'(?:기상|취침)[.!~\s]*$')
_PLAN = re.compile(r'예정|계획|할게|갈게|먹을게|마실게|일어날게|하려고|자려고')
_REQUEST = re.compile(r'기록|저장|체크|완료\s*처리')
_QUERY = re.compile(r'몇\s*시|언제|얼마나|몇\s*잔|몇\s*번|했는지|먹었는지|마셨는지|기록.*(?:보여|알려|확인)')


@dataclass
class Meaning:
    kind: str
    mode: str
    source: str
    at: datetime
    title: str
    clock: bool = False
    inferred: list[str] = field(default_factory=list)
    quantity: int | None = None
    unit: str | None = None
    duration: int | None = None
    confirmed_by: str | None = None
    meal_type: str | None = None
    foods: list[Food] = field(default_factory=list)


class Clarify(ValueError):
    pass


def clauses(text: str) -> list[str]:
    # Only explicit conjunctions; never split "운동하고 싶어" or "자서 일어났어".
    probe = repair_past_typos(text)
    parts, start = [], 0
    for boundary in re.finditer(
            r'[,，;\n]+|\s+그리고\s+|(?<=고)\s+(?=(?:물|운동|영양제|비타민|오메가|유산균|점심|저녁|식사|청소|세탁|독서|공부|오늘|어제|내일|기상|취침))'
            # A past-tense connective closes its clause whatever follows it.
            r'|(?<=[었았였했갔왔셨겼렸봤]고)\s+', probe):
        parts.append(text[start:boundary.start()]); start = boundary.end()
    parts = [part.strip() for part in parts + [text[start:]] if part.strip()]
    merged = []
    for part in parts:
        if EATEN.search(repair_past_typos(part)) and MEAL_MARKER.search(part):
            # A comma before a portion can join foods sharing the final verb.
            while merged and not kind_of(merged[-1]) and not _DONE.search(repair_past_typos(merged[-1])):
                item = food(merged[-1])
                if not item or item.quantity is None:
                    break
                part = merged.pop() + ', ' + part
        merged.append(part)
    return [text.strip()] if len(merged) == 1 else merged


def kind_of(text: str, aliases: dict[str, str] | None = None) -> str | None:
    matches = [kind for kind, pattern in TOPICS.items() if re.search(pattern, text)]
    # Supplements are not a meal; "아침 영양제 먹었어" is one supplement report.
    if 'supplements' in matches and 'meal' in matches:
        matches.remove('meal')
    if len(matches) == 1:
        return matches[0]
    if not matches:
        if _HOME_ARRIVAL.fullmatch(text.strip()):
            return 'return_home'
        return next((kind for expression, kind in (aliases or {}).items() if expression in text), None)
    return None


def clock_at(text: str, now: datetime, kind: str, mode: str, *, day=None) -> tuple[datetime, bool, list[str]]:
    spoken_day, given_day = _day(text, now), day
    day = spoken_day or given_day or now.date()
    clocks = list(_CLOCK.finditer(text))
    if len(clocks) > 1:
        raise Clarify('시각을 하나씩 알려주세요. 취침·기상을 함께 보고할 때는 각각의 시각을 알려주세요.')
    if not clocks:
        if mode == 'report' and day != now.date() and kind != 'meal':
            raise Clarify('지난 생활 기록은 실제로 행동한 시각도 알려주세요.')
        if kind == 'meal' and day != now.date():
            return datetime.combine(day, datetime.min.time()), False, ['date_only']
        return (now if day == now.date() else datetime.combine(day, datetime.min.time())), False, ['reported_time' if mode == 'report' else 'date_only']
    clock = clocks[0]
    hour = int(clock['hour'])
    minute = int(clock['minute'] or clock['colon'] or (30 if clock['half'] else 0))
    period = clock['period']
    if hour > 23 or minute > 59 or (period and not 1 <= hour <= 12):
        raise Clarify('시각은 0~23시, 분은 0~59분으로 알려주세요.')
    inferred = []
    late = late_night(period, hour)
    if period:
        hour = hour % 12 + (12 if period in {'오후', '저녁', '밤'} and not late else 0)
    elif 1 <= hour <= 12:
        if kind == 'wake':
            # "9시 기상" can be submitted later in the evening. Its clock
            # still means the morning; an afternoon wake can say 오후/13~23시.
            inferred.append('morning_wake')
        elif kind == 'meal' and re.search(r'점심|저녁', text):
            hour = hour % 12 + 12
            inferred.append('meal_period')
        elif not re.search(r'오늘|어제|그제|오전|오후', text):
            raise Clarify('오전과 오후 중 어느 시각인지 알려주세요.')
    at = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
    if late and spoken_day:
        at = after_midnight(at, now) if mode == 'report' else at + timedelta(days=1)
    elif late and not given_day and mode != 'report' and at <= now:
        at += timedelta(days=1)
    return at, True, inferred


def interpret(text: str, now: datetime, aliases: dict[str, str] | None = None, *, forced_mode: str | None = None,
              settled: bool = False) -> Meaning | None:
    raw = text
    text = repair_past_typos(normalize_domain_text(text))
    if settled:
        # The caller saw that the clause after this one reports a finished act.
        text = text.strip(' .!~')
        for pattern, past in _TENSELESS:
            if pattern.search(text):
                text = pattern.sub(past, text)
                break
    kind = kind_of(text, aliases)
    details = meal_details(text, without_clocks=_CLOCK.sub('', text)) if kind in {None, 'meal'} else None
    if details and kind is None and not any(re.search(pattern, text) for topic, pattern in TOPICS.items() if topic != 'meal'):
        kind = 'meal'
    if not kind:
        return None
    if re.search(r'(?:엄마|아빠|친구|동생|형|누나|지인|아내|남편|그분|그사람)(?:이|가|는|은)|(?:라고|다며|다고)\s*(?:했|하|말)', raw):
        return None
    reason = non_execution_reason(raw) or non_execution_reason(text)
    # These are descriptions of language or other people, never personal facts.
    if reason in {'third_party', 'quoted', 'hypothetical'} or re.search(r'라고|라는|다던|다는데|뜻|번역|알아들|인식|로직', raw):
        return None
    query = reason == 'question' or bool(_QUERY.search(text))
    if re.search(r'알람|알림|깨워|리마인드|일정|할\s*일|목표|루틴', text):
        return None  # Explicit reminders retain the existing alarm handlers.
    negative = reason == 'negative' or bool(re.search(r'안\s*했|못\s*했|안\s*먹|안\s*마|하지\s*않|아직.*(?:안|못)|기록하지', text))
    compact = bool(_COMPACT.fullmatch(text))
    expression = next((alias for alias, target in (aliases or {}).items() if target == kind and alias in text), None)
    taught = bool(expression and re.fullmatch(r'[\s0-9:시분오전후아침저녁밤새벽오늘어제그제내일모레.!~]*', text.replace(expression, '', 1)))
    future_day = bool(re.search(r'내일|모레', text))
    terse_plan = bool(future_day and not _DONE.search(text) and re.fullmatch(
        r'[\s0-9:시분시간오전후아침점심저녁밤새벽내일모레.!~]*', re.sub(TOPICS[kind], '', text)))
    if query:
        mode = 'query'
    elif negative:
        mode = 'deny'
    elif forced_mode == 'plan' or future_day and (compact or terse_plan or _REQUEST.search(text)):
        mode = 'plan'
    elif _PLAN.search(text) or reason == 'plan':
        # A conversational intention is not an instruction to change schedules.
        return None
    elif _DONE.search(text) or compact or taught or kind == 'meal' and details:
        mode = 'report'
    else:
        return None
    if mode in {'query', 'deny'}:
        day = _day(text, now) or now.date()
        return Meaning(kind, mode, raw, datetime.combine(day, datetime.min.time()), LABELS[kind])
    if future_day and mode == 'report':
        raise Clarify('말씀한 시각은 미래예요. 실제 기록인지 앞으로의 계획인지 알려주세요.')
    at, clock, inferred = clock_at(text, now, kind, mode)
    if mode == 'report' and at > now:
        raise Clarify('이미 행동한 시각을 기록할까요, 앞으로의 계획을 정할까요?')
    if compact and not clock:
        raise Clarify(f'{LABELS[kind]}한 시각인가요, 앞으로의 계획인가요? 시각도 함께 알려주세요.')
    title = LABELS[kind]
    if kind in {'exercise', 'chore', 'study'}:
        topic = re.search(TOPICS[kind], text)
        title = topic[0]
    meaning = Meaning(kind, mode, raw, at, title, clock, inferred)
    if kind == 'meal' and details:
        meaning.meal_type, meaning.foods = details
    if kind == 'water':
        volume = re.search(r'(?<![\d.])(\d+(?:\.\d+)?)\s*(ml|mL|밀리리터|리터|[lL])(?![a-zA-Z])', text)
        cups = re.search(r'([\d한두세네]+)\s*(?:잔|컵)', text)
        if re.search(r'(?:잔|컵)\s*반|반\s*(?:잔|컵)', text) or (not cups and not volume and re.search(r'\d', _CLOCK.sub('', text))):
            raise Clarify('마신 물의 양을 잔 수나 mL로 알려주세요.')
        if volume and cups:
            raise Clarify('물의 양은 잔 수 또는 mL 중 하나로 알려주세요.')
        if volume:
            value = float(volume[1]) * (1000 if volume[2] in {'리터', 'l', 'L'} else 1)
            if not value.is_integer():
                raise Clarify('물의 양은 정수 mL로 알려주세요.')
            meaning.quantity = int(value)
            meaning.unit = 'ml'
            if not 1 <= meaning.quantity <= 10000:
                raise Clarify('물의 양을 다시 확인해 주세요. 한 번에 1~10000mL까지 기록할 수 있어요.')
        else:
            meaning.quantity = _parse_korean_number_token(cups[1]) if cups else 1
            meaning.unit = 'cups'
            if not meaning.quantity or not 1 <= meaning.quantity <= 30:
                raise Clarify('물은 한 번에 1~30잔까지 기록할 수 있어요.')
    if kind in {'exercise', 'study'}:
        duration = re.search(r'(?<!\d)(\d+)\s*분(?!\s*(?:전|뒤|후))', _CLOCK.sub('', text))
        hours = re.search(r'(?<!\d)(\d+)\s*시간', text)
        if duration or hours:
            meaning.duration = (int(duration[1]) if duration else 0) + (int(hours[1]) * 60 if hours else 0)
            if not 1 <= meaning.duration <= 1440:
                raise Clarify('활동 시간을 다시 확인해 주세요.')
    return meaning


_TIMED_BLOCK = re.compile(r'알람|알림|깨워|리마인드|일정|약속|예약|회의|할\s*일|목표|루틴|예정|계획|[?？]')
_PRICE = re.compile(r'\d[\d,]*\s*(?:천|만)?\s*원')


def timed_meals(text: str, now: datetime) -> tuple[list[Meaning], bool] | None:
    """Read "17시20분 텐동 18시 호떡1개" as a log of what was eaten when.

    Returns the entries and whether the wording itself shows they are food
    (a portion or a price). Without that evidence the caller confirms first.
    """
    normalized = repair_past_typos(normalize_domain_text(text)).strip()
    clocks = list(_CLOCK.finditer(normalized))
    lead = normalized[:clocks[0].start()].strip() if clocks else ''
    if len(clocks) < 2 or lead not in {'', '오늘', '어제'} or _TIMED_BLOCK.search(normalized):
        return None
    day_word = lead or '오늘'
    entries, evident, previous = [], False, None
    for index, clock in enumerate(clocks):
        end = clocks[index + 1].start() if index + 1 < len(clocks) else len(normalized)
        rest = re.sub(r'^(?:쯤|경)?(?:에는|에|엔)?\s*', '', normalized[clock.end():end]).strip(' ,.·!~')
        # A finished verb means a story; another life topic means another kind of record.
        if not rest or len(rest) > 40 or re.search(r'[었았였했갔왔봤났샀]', rest) or kind_of(rest) not in {None, 'meal'}:
            return None
        try:
            at, _, _ = clock_at(f'{day_word} {clock[0]}', now, 'meal', 'report')
        except Clarify:
            return None
        if not clock['period'] and at.hour <= 11 and previous and at <= previous:
            at += timedelta(hours=12)  # a list is told in order: "13시 … 6시 …" is 18:00
        if at > now:
            return None  # still ahead, so a plan and not something eaten
        marker = MEAL_MARKER.search(rest)
        name = MEAL_MARKER.sub(' ', rest).strip() if marker else rest
        item = food(name)
        if not item:
            return None
        evident = evident or item.quantity is not None or bool(_PRICE.search(name))
        from .meal_understanding import MEAL_TYPES
        entries.append(Meaning('meal', 'report', text, at, LABELS['meal'], True, ['timed'],
                               meal_type=MEAL_TYPES[marker['meal']] if marker else None, foods=[item]))
        previous = at
    return entries, evident
