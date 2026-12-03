"""Shared life interpretation, checked adapters and durable conversational focus.

The existing domain tables remain authoritative. Receipts retain the evidence,
submission time and exact referenced rows used for safe follow-up corrections.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta
import logging
import re
import time

from aria_core.db import daily_plan, life_observations as observations
from aria_core.db.connection import Q, atomic, fetchall, fetchone, get_conn
from aria_core.text.domain import normalize_domain_text
from .life_understanding import (Clarify, INTENTION, LABELS, Meaning, _CLOCK, _DONE, clauses, clock_at, interpret,
                                 is_past_report, is_tenseless, kind_of, timed_meals)
from .sleep_conversation import normalized_clocks

logger = logging.getLogger(__name__)
_recent: dict[str, dict] = {}
_pending: dict[str, dict] = {}
TTL = 600
TABLES = {'sleep_logs', 'wake_logs', 'water_logs', 'meal_logs', 'exercise_logs', 'journal_entries', 'daily_plan_items', 'alarms', 'tracked_goals'}


def _rows(sql, args):
    conn = get_conn()
    try:
        cur = conn.cursor(); cur.execute(Q(sql), args)
        return fetchall(cur)
    finally:
        conn.close()


def _reference(user: str, table: str, identity: str) -> dict:
    if table not in TABLES:
        raise ValueError('Unsupported life record')
    rows = _rows(f'SELECT * FROM {table} WHERE id = ? AND user_id = ?', (identity, user))
    if not rows:
        raise Clarify('기록을 찾지 못했어요. 현재 기록을 다시 확인해 주세요.')
    return {'table': table, 'id': identity, 'snapshot': rows[0]}


def _check_refs(user, row):
    for ref in row['refs']:
        if _reference(user, ref['table'], ref['id'])['snapshot'] != ref['snapshot']:
            raise Clarify('기록이 그 사이에 바뀌었어요. 현재 기록을 다시 확인한 뒤 수정해 주세요.')


def _remember(user, row):
    _recent[user] = {'id': row['id'], 'revision': row['revision'], 'expires': time.monotonic() + TTL}


def _packet(intent, answer, changed=False, meanings=()):
    return {'intent': intent, 'answer': answer, 'mutated': changed,
            'understanding': [{**asdict(item), 'at': item.at.isoformat(timespec='seconds')} for item in meanings]}


def _sync_wake(user, day, now):
    from aria_core.goals.wake import sync_report
    return sync_report(user, day, checked_at=now.isoformat(timespec='seconds'))


def _linked_practice(user, meaning, now):
    from aria_core.db.goals import list_goals, add_checkin
    if meaning.at.date() != now.date() or meaning.kind == 'wake':
        return
    if meaning.kind == 'supplements' and re.search(r'비타민|오메가\s*3|유산균', meaning.source) and not re.search(r'전부|모두|다\s*(?:먹|챙|마)', meaning.source):
        return
    compact = re.sub(r'\s+', '', meaning.source)
    matches = []
    for goal in list_goals(user_id=user):
        alias = re.sub(r'(?:하기|가기|챙기기|먹기)$', '', re.sub(r'\s+', '', goal['title']))
        if (len(alias) >= 2 and alias in compact) or (meaning.kind == 'supplements' and goal.get('source_ref') == 'daily-check:supplements' and '영양제' in compact):
            matches.append(goal)
    # A report of one named supplement must not check the entire daily bundle.
    if len(matches) == 1:
        if meaning.kind == 'supplements':
            from aria_core.goals.service import reports_full_supplement_bundle
            if not reports_full_supplement_bundle(matches[0], meaning.source):
                return
        add_checkin(matches[0]['id'], user_id=user, event_type='practice', note=meaning.source)
    def key(title):
        return re.sub(r'(?:하기|마시기|먹기|챙기기|가기)$', '', re.sub(r'\s+', '', title))
    items = [item for item in daily_plan.list_items(user, now.date().isoformat())
             if key(item['title']) == key(meaning.title)]
    if len(items) == 1:
        daily_plan.complete_item(user, items[0]['id'])


def _record(user: str, meaning: Meaning, now: datetime, *, link_practice: bool = True) -> tuple[list[dict], bool]:
    from aria_core.db import calendar, lifelog, sleep_log
    at = meaning.at.isoformat(timespec='seconds')
    refs = []
    changed = True
    if meaning.kind in {'wake', 'sleep'}:
        entries = [r for r in sleep_log.list_sleep_timeline(user, meaning.at.date()) if r['kind'] == meaning.kind]
        if meaning.kind == 'wake' and entries and not sleep_log.get_open_session(user):
            if not any(r['recorded_at'] == at for r in entries):
                raise Clarify('이날 기상 기록이 이미 있어요. 기존 기록을 수정하려면 기상 시각과 함께 수정해 달라고 말씀해 주세요.')
        status = sleep_log.save_reported_sleep(user_id=user, sleep_at=at if meaning.kind == 'sleep' else None,
            wake_at=at if meaning.kind == 'wake' else None, note=meaning.source)
        if status not in {'saved', 'duplicate'}:
            raise Clarify('기존 수면과 시간이 겹쳐요. 어느 기록을 수정할지 확인해 주세요.')
        changed = status == 'saved'
        if meaning.kind == 'wake':
            changed = _sync_wake(user, meaning.at.date().isoformat(), now) or changed
        entry = next(r for r in sleep_log.list_sleep_timeline(user, meaning.at.date()) if r['kind'] == meaning.kind and r['recorded_at'] == at)
        identity = entry['id'].split(':', 1)[1]
        rows = _rows('SELECT id FROM sleep_logs WHERE id = ? AND user_id = ?', (identity, user))
        refs.append(_reference(user, 'sleep_logs' if rows else 'wake_logs', identity))
    elif meaning.kind == 'water':
        for _ in range(meaning.quantity if meaning.unit == 'cups' else 1):
            identity = calendar.add_water_log(user, recorded_at=at, amount_ml=meaning.quantity if meaning.unit == 'ml' else None)
            refs.append(_reference(user, 'water_logs', identity))
    elif meaning.kind == 'exercise':
        identity = lifelog.add_exercise(user, exercise_type=meaning.title, duration_minutes=meaning.duration, note=meaning.source, recorded_at=at)
        refs.append(_reference(user, 'exercise_logs', identity))
    elif meaning.kind == 'meal':
        meal_type = meaning.meal_type or 'unspecified'
        description = ' · '.join(item.label() for item in meaning.foods) or meaning.source
        identity = lifelog.add_meal(user, meal_type=meal_type, description=description, note=meaning.source, recorded_at=at)
        refs.append(_reference(user, 'meal_logs', identity))
    else:
        identity = lifelog.add_journal(user, content=meaning.source, tags='life:' + meaning.kind, entry_date=meaning.at.date().isoformat())
        refs.append(_reference(user, 'journal_entries', identity))
    if changed and link_practice:
        _linked_practice(user, meaning, now)
    return refs, changed


def set_wake_plan(user: str, at: datetime, now: datetime, *, delivery='auto') -> str:
    from aria_core.alarms.service import create_or_update_alarm
    from aria_core.goals.wake import stop
    if at <= now:
        raise Clarify('앞으로 기상할 날짜와 시각을 알려주세요.')
    day = at.date().isoformat()
    stop(user, day)
    return create_or_update_alarm(user_id=user, trigger_at=at.isoformat(timespec='seconds'), title='기상 · 오늘 할 일 브리핑',
        alarm_type='wake_up', delivery_mode=delivery, dedupe_key='day-plan:wake:' + day,
        payload={'route': 'goals', 'kind': 'day_plan_wake'})


def plan_wake(user: str, at: datetime, now: datetime, source: str) -> dict:
    """Set one day's wake briefing and keep it available for a follow-up correction."""
    with atomic():
        identity = set_wake_plan(user, at, now)
        row = observations.save(user, kind='wake', status='planned', title=LABELS['wake'],
            at=at.isoformat(timespec='seconds'), reported=now.isoformat(timespec='seconds'), source=source,
            details={'recurring': False}, refs=[_reference(user, 'alarms', identity)])
    _remember(user, row)
    return row


_LEAD = re.compile(r'^(?P<head>(?:(?:오늘|어제|그제)\s*)?(?:(?:오전|오후|아침|저녁|밤|새벽)\s*)?'
                   r'\d{1,2}(?:\s*시(?:\s*\d{1,2}\s*분?|\s*반)?|:\d{2})\s*(?:에\s*)?(?:기상|취침))\s+(?P<rest>\S.*)$')
_LEAD_BLOCK = re.compile(r'알람|알림|깨워|리마인드|일정|할\s*일|목표|루틴|예정|계획|도전|싶|해야|하자|할까|을까|가능|어때|추천|[?？]|안\s|못\s|않')


def _leading_report(text, now, aliases):
    """"9시30분 기상 롤드컵 보고 …": a stated wake or bedtime that opens a story."""
    match = _LEAD.match(normalize_domain_text(text).strip())
    if not match or _LEAD_BLOCK.search(match['rest']) or INTENTION.search(match['rest']) or kind_of(match['rest'], aliases):
        return None
    try:
        meaning = interpret(match['head'], now, aliases)
    except (Clarify, ValueError):
        return None
    if meaning is None or meaning.mode != 'report':
        return None
    meaning.source = text
    return meaning


def _plan(user, meaning, now):
    if meaning.kind == 'wake':
        if not meaning.clock:
            raise Clarify('기상할 시각도 알려주세요.')
        identity = set_wake_plan(user, meaning.at, now)
        return [_reference(user, 'alarms', identity)]
    title = (meaning.at.strftime('%H:%M ') if meaning.clock else '') + meaning.title
    if meaning.duration:
        title += f' {meaning.duration}분'
    row = daily_plan.add_item(user, meaning.at.date().isoformat(), title)
    return [_reference(user, 'daily_plan_items', row['id'])]


def _describe(meaning):
    detail = ''
    if meaning.kind == 'water':
        detail = f' {meaning.quantity}{"mL" if meaning.unit == "ml" else "잔"}'
    elif meaning.duration:
        detail = f' {meaning.duration}분'
    if meaning.kind == 'meal' and meaning.foods:
        from aria_core.db.lifelog import _MEAL_TYPES
        label = _MEAL_TYPES[meaning.meal_type or 'unspecified']
        # Each entry of a timed list was given its own clock; say it back.
        stamp = meaning.at.strftime('%m월 %d일 %H:%M' if 'timed' in meaning.inferred else '%m월 %d일')
        return f'{stamp} {label} · ' + ', '.join(item.label() for item in meaning.foods)
    stamp = meaning.at.strftime('%m월 %d일 %H:%M' if meaning.mode == 'report' or meaning.clock else '%m월 %d일')
    return f'{stamp} {meaning.title}{detail}'


_YES = {'네', '응', '맞아', '맞아요'}


def _wake_feedback(user, meaning, now):
    if meaning.kind != 'wake' or meaning.mode != 'report' or meaning.at.date() != now.date():
        return ''
    from aria_core.goals.wake import wake_goal
    from aria_core.insights.condition import get_today_score
    goal = wake_goal(user)
    check = ' 꾸준히의 기상도 함께 체크했어요.' if goal and goal['practice_summary']['today_status'] == 'practice' else ''
    return check + (' 수면 시간과 컨디션에도 반영했어요.' if get_today_score(user).total is not None
                    else ' 취침 시각이 없어 수면 시간과 컨디션은 아직 계산할 수 없어요.')


def _query(user, meaning):
    from aria_core.db.sleep_log import list_sleep_timeline
    from aria_core.db.calendar import get_water_summary
    day = meaning.at.date().isoformat()
    if meaning.kind == 'wake' and re.search(r'내일|모레|계획|예정', meaning.source):
        from aria_core.db.calendar import get_alarm_by_dedupe_key
        from aria_core.goals.wake import wake_goal
        alarm = get_alarm_by_dedupe_key(user, 'day-plan:wake:' + day)
        goal = wake_goal(user)
        if alarm:
            return f'{day} 기상 계획은 {alarm["trigger_at"][11:16]}예요.'
        if goal and goal.get('reminder_enabled'):
            return f'날짜별 기상 설정은 없고, 기본 기상 시각은 {goal["preferred_time"]}예요.'
        return f'{day}에 정해 둔 기상 시각이 없어요.'
    start = day + 'T00:00:00'; end = (meaning.at + timedelta(days=1)).date().isoformat() + 'T00:00:00'
    if meaning.kind in {'wake', 'sleep'}:
        entries = [row for row in list_sleep_timeline(user, meaning.at.date()) if row['kind'] == meaning.kind]
        return f'{day} {meaning.title} 기록은 ' + (' · '.join(row['recorded_at'][11:16] for row in entries) + '예요.' if entries else '아직 없어요.')
    if meaning.kind == 'water':
        summary = get_water_summary(user, start, end)
        parts = []
        if summary.get('total_ml'): parts.append(f"{summary['total_ml']}mL")
        if summary.get('legacy_cups'): parts.append(f"용량 없이 기록한 {summary['legacy_cups']}잔")
        return f'{day} 물 기록은 ' + (' · '.join(parts) + '이에요.' if parts else '아직 없어요.')
    table = {'exercise': 'exercise_logs', 'meal': 'meal_logs'}.get(meaning.kind)
    if table:
        rows = _rows(f'SELECT * FROM {table} WHERE user_id = ? AND recorded_at >= ? AND recorded_at < ? ORDER BY recorded_at', (user, start, end))
        details = [row['recorded_at'][11:16] + ' ' + (row.get('exercise_type') or row.get('description') or meaning.title)
                   + (f" {row['duration_minutes']}분" if row.get('duration_minutes') is not None else '') for row in rows]
        return f'{day} {meaning.title} 기록은 ' + (' · '.join(details[-8:]) + '예요.' if details else '아직 없어요.')
    rows = [row for row in observations.list_day(user, day) if row['kind'] == meaning.kind and row['status'] == 'actual']
    return f'{day} {meaning.title} 기록은 ' + (' · '.join(row['occurred_at'][11:16] + ' ' + row['title'] for row in rows[-8:]) + '예요.' if rows else '아직 없어요.')


def _model_candidate(user, text):
    from .utterance_policy import non_execution_reason
    kind = kind_of(text)
    if (not kind or non_execution_reason(text) or re.search(
            r'[?"“”]|엄마|아빠|친구|동생|기록하지|저장하지|안\s|못\s|않|말|내일|모레|일정|알람|알림|할\s*일|'
            r'추천|어떻게|왜|방법|좋|싫|싶|생각|생일|심심|외롭|지루|(?:을까|할까)\s*[.?!？]*$', text)):
        return None
    from .local_life_language import suggest
    try:
        suggestion = suggest(text)
    except Exception:
        logger.info('Local life suggestion unavailable', exc_info=True)
        return None
    if not suggestion or suggestion['kind'] != kind:
        return None
    _pending[user] = {'source': text, 'kind': kind, 'type': 'model', 'expires': time.monotonic() + TTL}
    question = {'water': '물을 마셨다는', 'meal': '식사하셨다는', 'supplements': '영양제를 드셨다는',
                'wake': '일어나셨다는', 'sleep': '취침하셨다는', 'exercise': '운동하셨다는',
                'chore': '집안일을 하셨다는', 'study': '공부하셨다는', 'outing': '외출하셨다는',
                'return_home': '귀가하셨다는'}[kind]
    return _packet('life_clarify', f'실제로 {question} 뜻인가요? 맞으면 “네”라고 알려주세요.')


def _resolve(user, text):
    pending = _pending.get(user)
    if not pending:
        return text
    if pending['expires'] <= time.monotonic():
        _pending.pop(user, None)
        return text
    clean = normalize_domain_text(text).strip(' .!~')
    if re.fullmatch(r'아니|아니요|취소|됐어', clean):
        _pending.pop(user, None)
        return None
    replacement = None
    if clean in _YES and pending['type'] == 'model':
        # Preserve quantities and clocks from the user's original evidence.
        replacement = pending['source'] + ' 완료'
    elif clean in _YES | {'저장해', '저장해줘', '저장해 줘'} and pending['type'] == 'timed':
        replacement = pending['source']
    elif clean in {'오전', '오후', '아침', '저녁'}:
        replacement = re.sub(r'(오전|오후|아침|저녁|밤|새벽)\s*(?=\d)', '', pending['source'])
        replacement = _CLOCK.sub(lambda m: clean + ' ' + m[0], replacement, count=1)
    elif re.fullmatch(r'(?:오늘\s*)?(?:기록|실제|일어난\s*시간)(?:이야|이에요)?', clean):
        replacement = re.sub(r'내일|모레', '오늘', pending['source']) + ' 완료'
    elif re.fullmatch(r'(?:내일\s*)?(?:계획|예정)(?:이야|이에요)?', clean):
        replacement = pending['source']
        if clean.startswith('내일'):
            replacement = '내일 ' + re.sub(r'오늘|내일|모레', '', replacement)
        pending['forced_mode'] = 'plan'
    _pending.pop(user, None)
    return replacement or text


def _correction(user, text, now):
    recent = _recent.get(user)
    if not recent or recent['expires'] <= time.monotonic():
        _recent.pop(user, None)
        return None
    if not re.fullmatch(r'(?:아니[, ]*|아니라\s*|정정\s*|수정\s*)?.+?(?:로\s*(?:수정|바꿔|정정)\s*(?:줘|주세요)?)?[.!~\s]*', text):
        return None
    # Bare clocks are corrections only when explicitly introduced as such.
    if not re.search(r'^(?:아니|정정|수정|내일만|오늘만)|수정|바꿔|정정', text):
        return None
    rest = re.sub(r'^(?:아니(?:라)?[, ]*|정정\s*|수정\s*)', '', text)
    rest = re.sub(r'(?:로|으로)?\s*(?:수정|바꿔|정정)\s*(?:줘|주세요)?[.!~\s]*$', '', rest)
    if re.search(r'알람|알림|일정|할\s*일', rest):
        return None
    row = observations.get(user, recent['id'])
    if not row or row['revision'] != recent['revision']:
        raise Clarify('수정할 기록이 바뀌었어요. 날짜와 항목을 다시 알려주세요.')
    if not _CLOCK.search(rest):
        if row['status'] != 'actual' or not re.fullmatch(r'(?:물\s*|운동\s*)?(?:\d+(?:\.\d+)?|한|두|세|네)\s*(?:잔|컵|mL|ml|리터|분|시간)', rest):
            return None
        if row['kind'] not in {'water', 'exercise'}:
            return None
        if row['kind'] == 'exercise' and not re.search(r'분|시간', rest):
            raise Clarify('운동 시간은 분이나 시간으로 알려주세요.')
        named = kind_of(rest)
        if named and named != row['kind']:
            return None
        replacement = interpret(LABELS[row['kind']] + ' ' + rest + ' 완료', now)
        replacement.at = datetime.fromisoformat(row['occurred_at'])
        replacement.source = text
        _check_refs(user, row)
        conn = get_conn()
        try:
            cur = conn.cursor()
            if row['kind'] == 'water':
                for ref in row['refs']:
                    cur.execute(Q('DELETE FROM water_logs WHERE id = ? AND user_id = ?'), (ref['id'], user))
                refs, _ = _record(user, replacement, now)
            else:
                for ref in row['refs']:
                    cur.execute(Q('UPDATE exercise_logs SET duration_minutes = ? WHERE id = ? AND user_id = ?'),
                                (replacement.duration, ref['id'], user))
                refs = [_reference(user, ref['table'], ref['id']) for ref in row['refs']]
            conn.commit()
        finally:
            conn.close()
        updated = observations.revise(user, row, at=row['occurred_at'], source=text,
            details=asdict(replacement) | {'at': row['occurred_at']}, refs=refs)
        return _packet('life_correct', _describe(replacement) + '으로 수정했어요.', True), updated
    named = kind_of(rest)
    if named and named != row['kind']:
        return None
    day = datetime.fromisoformat(row['occurred_at']).date()
    if re.match(r'^(?:내일만|오늘만)', text):
        if row['kind'] != 'wake' or row['status'] != 'planned':
            return None
        day = (now + timedelta(days=1 if text.startswith('내일') else 0)).date()
    # Explicit AM/PM is inherited only from the exact preceding record.
    if not re.search(r'오전|오후|아침|저녁|밤|새벽', rest):
        old = datetime.fromisoformat(row['occurred_at'])
        rest = ('오후 ' if old.hour >= 12 else '오전 ') + rest
    at, _, inferred = clock_at(rest, now, row['kind'], 'plan' if row['status'] == 'planned' else 'report', day=day)
    if at.date() != datetime.fromisoformat(row['occurred_at']).date() and not row['details'].get('recurring'):
        raise Clarify('이 후속 수정은 같은 날짜의 시각만 바꿀 수 있어요. 날짜를 바꿀 항목을 먼저 확인해 주세요.')
    if row['status'] == 'actual' and at > now:
        raise Clarify('실제 행동한 시각은 미래로 바꿀 수 없어요.')
    _check_refs(user, row)
    if row['details'].get('recurring') and re.match(r'^(?:내일만|오늘만)', text):
        identity = set_wake_plan(user, at, now)
        updated = observations.save(user, kind='wake', status='planned', title='기상', at=at.isoformat(timespec='seconds'),
            reported=now.isoformat(timespec='seconds'), source=text, details={'inferred': inferred, 'recurring': False},
            refs=[_reference(user, 'alarms', identity)])
        return _packet('life_plan', f'{at:%m월 %d일 %H:%M}에만 기상 브리핑을 맞췄어요. 기본 기상 시각은 유지했어요.', True), updated
    conn = get_conn()
    try:
        cur = conn.cursor()
        if row['status'] == 'planned':
            if row['kind'] != 'wake':
                raise Clarify('계획 이름과 바꿀 시각을 함께 알려주세요.')
            if row['details'].get('recurring'):
                from aria_core.db.goals import update_goal
                identity = row['refs'][0]['id']
                update_goal(identity, user_id=user, preferred_time=at.strftime('%H:%M'))
                refs = [_reference(user, 'tracked_goals', identity)]
            else:
                delivery = row['refs'][0]['snapshot']['delivery_mode']
                identity = set_wake_plan(user, at, now, delivery=delivery)
                refs = [_reference(user, 'alarms', identity)]
        else:
            refs = []
            for ref in row['refs']:
                table = ref['table']; old = ref['snapshot']
                column = 'wake_at' if row['kind'] == 'wake' else 'sleep_at' if row['kind'] == 'sleep' else 'recorded_at'
                if table == 'journal_entries':
                    raise Clarify('이 항목은 날짜와 내용을 함께 말씀해 주세요.')
                if table == 'sleep_logs':
                    first = at if column == 'sleep_at' else datetime.fromisoformat(old['sleep_at'])
                    last = at if column == 'wake_at' else datetime.fromisoformat(old['wake_at']) if old['wake_at'] else None
                    if last and not timedelta(0) < last - first <= timedelta(days=1):
                        raise Clarify('취침과 기상 순서가 맞지 않아요. 두 시각을 다시 확인해 주세요.')
                    overlap = _rows('SELECT id FROM sleep_logs WHERE user_id = ? AND id != ? AND sleep_at < ? AND (wake_at IS NULL OR wake_at > ?)',
                                    (user, old['id'], (last or now).isoformat(), first.isoformat()))
                    if overlap:
                        raise Clarify('다른 수면 기록과 시간이 겹쳐요.')
                    duration = int((last - first).total_seconds() // 60) if last else None
                    cur.execute(Q(f'UPDATE sleep_logs SET {column} = ?, duration_minutes = ? WHERE id = ? AND user_id = ?'),
                                (at.isoformat(timespec='seconds'), duration, old['id'], user))
                else:
                    cur.execute(Q(f'UPDATE {table} SET {column} = ? WHERE id = ? AND user_id = ?'),
                                (at.isoformat(timespec='seconds'), old['id'], user))
                refs.append(_reference(user, table, old['id']))
            if row['kind'] == 'wake':
                _sync_wake(user, at.date().isoformat(), now)
        conn.commit()
    finally:
        conn.close()
    updated = observations.revise(user, row, at=at.isoformat(timespec='seconds'), source=text,
                                  details={**row['details'], 'inferred': inferred}, refs=refs)
    return _packet('life_correct', f'{at:%m월 %d일 %H:%M} {row["title"]}으로 수정했어요.', True), updated


def _recurring(user, text, now):
    match = re.fullmatch(r'(?:앞으로\s*)?매일\s*(.+?)(?:\s*로\s*(?:바꿔\s*줘|정해\s*줘))?[.!~\s]*', text)
    if not match or not re.search(r'기상', text) or re.search(r'[?]|안\s|않|말|엄마|아빠|친구|동생', text):
        return None
    compact = re.sub(r'기상', '', match[1]).strip()
    if not _CLOCK.fullmatch(compact):
        return None
    from aria_core.goals.wake import wake_goal
    from aria_core.db.goals import update_goal, add_goal
    at, _, inferred = clock_at(compact, now, 'wake', 'plan')
    at = at if at > now else at + timedelta(days=1)
    with atomic():
        goal = wake_goal(user)
        if goal:
            identity = goal['id']
            update_goal(identity, user_id=user, preferred_time=at.strftime('%H:%M'), reminder_enabled=True,
                        reminder_kind='scheduled', reminder_interval_days=1, reminder_weekdays=list(range(7)))
        else:
            identity = add_goal(user_id=user, title='기상', source='conversation', source_ref='daily-check:wake',
                preferred_time=at.strftime('%H:%M'), reminder_enabled=True, reminder_kind='scheduled',
                reminder_interval_days=1, reminder_weekdays=list(range(7)), reminder_delivery_mode='auto')
        row = observations.save(user, kind='wake', status='planned', title='기상', at=at.isoformat(timespec='seconds'),
            reported=now.isoformat(timespec='seconds'), source=text, details={'recurring': True, 'inferred': inferred},
            refs=[_reference(user, 'tracked_goals', identity)])
    _remember(user, row)
    return _packet('life_recurring', f'매일 {at:%H:%M} 기상으로 설정했어요.', True)


def _teach(user, text, now):
    match = re.fullmatch(r'''(?:앞으로\s*)?["“'](.{1,30}?)["”'](?:은|는|이란\s*말은)?\s*["“']?(기상|취침|물|식사|운동|영양제|집안일|공부|외출|귀가)["”']?(?:이라는?\s*뜻으로|으로)\s*(?:기억해|알아들어)(?:\s*줘)?[.!]*''', text)
    if not match:
        return None
    expression = normalize_domain_text(match[1]).strip(' .!~')
    if len(expression) < 2 or re.search(r'\d|[?]|안\s|못\s|내일|어제|오늘|알람|삭제|취소', expression):
        return _packet('life_alias_clarify', '날짜·수량·부정이 없는 짧은 생활 표현을 알려주세요.')
    kind = next(key for key, label in LABELS.items() if label == match[2])
    existing_kind = kind_of(expression)
    if existing_kind and existing_kind != kind:
        return _packet('life_alias_clarify', '이미 다른 생활 행동을 뜻하는 표현이에요. 구분할 수 있는 새 표현을 알려주세요.')
    observations.teach(user, expression, kind, text, now.isoformat(timespec='seconds'))
    return _packet('life_alias', f'앞으로 “{expression}”은 {LABELS[kind]} 보고로 알아들을게요.', True)


def handle(text: str, user: str, now: datetime, *, allow_model=True) -> dict | None:
    if len(text) > 4000:
        return None
    taught = _teach(user, text, now)
    if taught:
        return taught
    original_text = text
    previous_pending = _pending.get(user)
    resolved = _resolve(user, text)
    if resolved is None:
        return _packet('life_cancel', '확인 중인 생활 기록을 취소했어요.')
    text = resolved
    aliases = observations.aliases(user)
    normalized = normalize_domain_text(text)
    if kind_of(normalized, aliases) and not re.search(r'알람|알림|깨워|리마인드', text) and re.search(
            r'(?:엄마|아빠|친구|동생|형|누나|지인|아내|남편|그분|그사람)(?:이|가|는|은)|(?:다고|라고|다며)\s*(?:했|하|말)', text):
        return _packet('life_non_execution', '다른 사람이나 인용한 행동을 내 생활 기록으로 저장하지 않았어요.')
    if kind_of(normalized, aliases) and re.search(r'''["“”‘’「」『』]''', text):
        return _packet('life_quoted', '인용한 표현은 실제 생활 기록으로 저장하지 않았어요.')
    if normalized.strip(' .!~') in {'기상', '취침'}:
        return None  # A bare label may select an existing pending alarm.
    if re.match(r'^(오늘|내일)\s*할\s*일', normalized):
        return None
    # Existing pair reports and explicit edits retain their tested date handling.
    if len(list(_CLOCK.finditer(normalized_clocks(normalized)))) > 1 and re.search(r'잠들|잤|취침|자서', normalized):
        _recent.pop(user, None)
        return None
    try:
        recurring = _recurring(user, normalized, now)
        if recurring:
            return recurring
        with atomic():
            corrected = _correction(user, normalized, now)
            if corrected:
                result, row = corrected
            else:
                result = row = None
        if corrected:
            _remember(user, row)
            return result
        # Preserve immediate wake semantics, including duplicate checks and naps.
        from . import assistant_service as service
        if service._WAKE_REPORT_RE.fullmatch(normalized):
            return None
        skipped = []
        timed = timed_meals(text, now)
        if timed:
            meanings, evident = timed
            confirmed = bool(previous_pending and previous_pending.get('type') == 'timed' and resolved != original_text)
            if not (evident or confirmed):
                _pending[user] = {'source': text, 'kind': 'meal', 'type': 'timed', 'expires': time.monotonic() + TTL}
                listing = ', '.join(f'{item.at:%H:%M} {item.foods[0].label()}' for item in meanings)
                return _packet('life_clarify', f'식사 기록 {len(meanings)}건으로 이해했어요: {listing}. 저장할까요?')
            parts = [text] * len(meanings)
        else:
            parts = clauses(text)
            if len(parts) > 8:
                return None
            # "먹고 … 챙겨먹었고": a bare connective is as finished as the clause it leads into.
            settled = [False] * len(parts)
            for index in range(len(parts) - 2, -1, -1):
                settled[index] = is_tenseless(parts[index]) and (settled[index + 1] or is_past_report(parts[index + 1]))
            forced = (previous_pending or {}).get('forced_mode') if resolved != original_text else None
            meanings = [interpret(part, now, aliases, forced_mode=forced, settled=settled[index]) for index, part in enumerate(parts)]
            # What the speaker is about to do next is context for the reports before it.
            kept = [index for index, (part, meaning) in enumerate(zip(parts, meanings))
                    if not (meaning is None and INTENTION.search(part))]
            if kept and len(kept) < len(parts) and all(meanings[index] is not None and meanings[index].mode == 'report' for index in kept):
                skipped = [part for index, part in enumerate(parts) if index not in kept]
                parts, meanings = [parts[index] for index in kept], [meanings[index] for index in kept]
            if len(parts) == 1 and meanings[0] is None and (leading := _leading_report(text, now, aliases)):
                meanings = [leading]
        recognized = [meaning for meaning in meanings if meaning is not None]
        if recognized and len(recognized) < len(meanings):
            # A story can mention an ordinary meal or activity among unrelated
            # events. Keep it intact for conversation and avoid a partial write.
            if (all(meaning.mode == 'report' for meaning in recognized)
                    and not service._has_local_action_cue(normalized)
                    and not re.search(r'기록|체크|완료', normalized)
                    and all(not kind_of(part, aliases) for part, meaning in zip(parts, meanings) if meaning is None)):
                return _packet('life_story', '오늘 있었던 일 중에 뭐가 가장 기억에 남아요?')
            return _packet('life_clarify', '생활 기록 중 일부를 확실히 이해하지 못했어요. 아직 저장하지 않았으니 항목을 나눠서 알려주세요.')
        if not meanings or any(item is None for item in meanings):
            return _model_candidate(user, text) if allow_model and len(parts) == 1 else None
        if resolved != original_text and previous_pending:
            for meaning in meanings:
                meaning.source = previous_pending['source']
                meaning.confirmed_by = original_text
        if len(meanings) == 1 and meanings[0].mode == 'query':
            # Existing sleep/status queries also establish references for task
            # follow-ups. Keep that behavior for domains already supported there.
            from aria_core.db.goals import list_goals
            if (meanings[0].kind in {'sleep', 'water'} or (meanings[0].kind == 'wake' and not re.search(r'내일|모레|계획|예정', text))) or any(
                    re.sub(r'\s+', '', g['title']) in re.sub(r'\s+', '', normalized)
                    for g in list_goals(user_id=user)):
                return None
        # Validate the complete request before executing any clause.
        answers = []
        changed = False
        last = None
        with atomic():
            for meaning in meanings:
                if meaning.mode == 'query':
                    answers.append(_query(user, meaning)); continue
                if meaning.mode == 'deny':
                    answers.append(f'{meaning.title}은 완료한 것으로 기록하지 않았어요.'); continue
                if meaning.mode == 'plan':
                    refs = _plan(user, meaning, now); mutated = True
                    answers.append(_describe(meaning) + ('으로 기상 브리핑을 맞췄어요.' if meaning.kind == 'wake' else ' 계획을 적어뒀어요.'))
                else:
                    refs, mutated = _record(user, meaning, now)
                    answers.append(_describe(meaning) + (' 기록을 남겼어요.' if mutated else ' 기록이 이미 있어요.') + _wake_feedback(user, meaning, now))
                if mutated:
                    last = observations.save(user, kind=meaning.kind, status='planned' if meaning.mode == 'plan' else 'actual',
                        title=meaning.title, at=meaning.at.isoformat(timespec='seconds'), reported=now.isoformat(timespec='seconds'),
                        source=meaning.source, details=asdict(meaning) | {'at': meaning.at.isoformat(timespec='seconds')}, refs=refs)
                changed = mutated or changed
        if skipped and changed:
            answers.append('앞으로 하려는 일은 기록하지 않았어요.')
        if last:
            _remember(user, last)
        elif all(item.mode in {'query', 'deny'} for item in meanings):
            _recent.pop(user, None)
        only = meanings[0]
        intent = 'sleep_record' if len(meanings) == 1 and only.kind in {'wake', 'sleep'} and only.mode == 'report' else 'life_' + only.mode if len(meanings) == 1 else 'life_compound'
        if len(meanings) == 1 and only.kind == 'water' and only.mode == 'report':
            intent = 'water_record'
        return _packet(intent, '\n'.join(answers), changed, meanings)
    except (Clarify, ValueError) as exc:
        if kind_of(normalized, aliases):
            _pending[user] = {'source': normalized, 'kind': kind_of(normalized, aliases), 'type': 'clarify', 'expires': time.monotonic() + TTL}
        return _packet('life_clarify', str(exc))


def finish_turn(user: str, intent: str, *, understood_life=False):
    if not understood_life and not intent.startswith(('life_', 'sleep_')):
        _recent.pop(user, None)
        _pending.pop(user, None)
