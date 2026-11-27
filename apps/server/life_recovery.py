"""Reconcile old captures against their original, owner-scoped chat record."""
from dataclasses import asdict
from datetime import date, datetime, timedelta
import re

from aria_core.db import life_observations
from aria_core.db.connection import Q, atomic, fetchall, get_conn, is_postgres
from aria_core.text.domain import normalize_domain_text
from aria_core.time_utils import APP_TIMEZONE, now_local
from .dialogue_state import turn
from .life_conversation import _record
from .life_understanding import interpret
from .sleep_conversation import _CLOCK, _EDIT, _SLEEP, _WAKE, normalized_clocks, read_clocks, save_pair, sleep_precision
from .utterance_policy import non_execution_reason


def _rows(query, args):
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute(Q(query), args)
        return fetchall(cursor)
    finally:
        conn.close()


def _review(message: str) -> dict:
    return {'saved': False, 'status': 'needs_review', 'answer': message}


def recover_capture(user: str, text: str, recorded_on: date) -> dict:
    if not text or len(text) > 4000 or recorded_on > now_local().date():
        return _review('원래 입력과 입력한 날짜를 확인해 주세요.')
    normalized = normalize_domain_text(text)
    with turn(user), atomic():
        query = "SELECT id, content, created_at FROM chat_history WHERE user_id = ? AND session_date = ? AND role = 'user'"
        # Most captures retain the original spelling. Older chat rows can have normalized spacing.
        suffix = ' FOR UPDATE' if is_postgres() else ''
        day_args = (user, recorded_on.isoformat())
        candidates = _rows(query + " AND content = ?" + suffix, (*day_args, text))
        if not candidates:
            def compact(value: str) -> str:
                return re.sub(r'[\s,，]+', '', normalize_domain_text(value))

            fingerprint = compact(normalized)
            candidates = [row for row in _rows(query + suffix, day_args) if compact(row['content']) == fingerprint]
        if len(candidates) != 1:
            return _review('같은 날짜의 원래 채팅을 하나로 확인할 수 없어요. 기록 목록에서 확인해 주세요.')
        original = candidates[0]
        reported = datetime.fromisoformat(original['created_at'])
        if reported.tzinfo is not None:
            reported = reported.astimezone(APP_TIMEZONE).replace(tzinfo=None)
        if reported.date() != recorded_on or reported > now_local():
            return _review('채팅의 원래 접수 시각을 확인해 주세요.')
        source = original['content']
        normalized = normalize_domain_text(source)
        if (source.rstrip().endswith('?') or non_execution_reason(source) or non_execution_reason(normalized)
                or re.search(r'["“”‘’「」『』]|알람|알림|깨워|리마인드|(?:라고|다고|대요)\s*(?:했|하|말)', source)):
            return _review('실제로 한 식사나 수면 보고인지 먼저 확인해 주세요.')

        try:
            meal = interpret(source, reported)
            clocks_text = normalized_clocks(normalized)
            clocks = list(_CLOCK.finditer(clocks_text))
            paired = (len(clocks) == 2 and _SLEEP.search(normalized) and _WAKE.search(normalized)
                      and not _EDIT.search(normalized)
                      and not re.search(r'아니|않|안\s*(?:잤|잠들|일어)|못\s*(?:잤|잠들|일어)|예정|계획|려고|리\s*없', normalized))
            sleep, wake = read_clocks(clocks_text, clocks, reported) if paired else (None, None)
        except ValueError:
            return _review('기록할 날짜나 시각을 확인해 주세요.')
        if meal and meal.kind == 'meal' and meal.mode == 'report' and meal.foods:
            return _recover_meal(user, meal, original['id'], reported)
        if sleep and wake:
            if wake > reported:
                return _review('말씀한 시각이 당시 접수 시각보다 늦어요. 수면 시각을 확인해 주세요.')
            if _rows('SELECT id FROM wake_logs WHERE user_id = ? AND wake_at = ?',
                     (user, wake.isoformat(timespec='seconds'))):
                return _review('같은 시각의 별도 기상 기록이 있어요. 기존 기록을 확인해 주세요.')
            precision = sleep_precision(clocks_text, clocks)
            status = save_pair(user, sleep, wake, reported, source, precision, recovered_from_chat_id=original['id'])
            if status not in {'saved', 'duplicate'}:
                return _review('기존 수면과 시간이 겹쳐요. 어느 수면 기록인지 확인해 주세요.')
            minutes = int((wake - sleep).total_seconds() // 60)
            prefix = '약 ' if any(precision.values()) else ''
            return {'saved': True, 'status': status, 'kind': 'sleep',
                    'answer': f'{sleep:%m/%d %H:%M} ~ {wake:%m/%d %H:%M} 수면 {prefix}{minutes // 60}시간 {minutes % 60}분을 확인했어요.'}
        return _review('자동으로 복구할 수 있는 식사나 수면 보고인지 확인이 필요해요.')


def _recover_meal(user, meaning, chat_id, reported):
    day = meaning.at.date()
    rows = _rows(
        'SELECT description, note FROM meal_logs WHERE user_id = ? AND meal_type = ? AND recorded_at >= ? AND recorded_at < ?',
        (user, meaning.meal_type, day.isoformat() + 'T00:00:00', (day + timedelta(days=1)).isoformat() + 'T00:00:00'),
    )
    description = ' · '.join(item.label() for item in meaning.foods)
    if any(row['note'] == meaning.source or row['description'] in {meaning.source, description} for row in rows):
        return {'saved': True, 'status': 'duplicate', 'kind': 'meal', 'answer': '같은 식사 기록이 이미 저장되어 있어요.'}
    if rows:
        return _review('그날 같은 종류의 식사 기록이 이미 있어요. 같은 식사인지 확인해 주세요.')
    refs, _ = _record(user, meaning, reported, link_practice=False)
    stamp = meaning.at.isoformat(timespec='seconds')
    life_observations.save(user, kind='meal', status='actual', title=meaning.title, at=stamp,
                           reported=reported.isoformat(timespec='seconds'), source=meaning.source,
                           details=asdict(meaning) | {'at': stamp, 'recovered_from_chat_id': chat_id}, refs=refs)
    return {'saved': True, 'status': 'saved', 'kind': 'meal', 'answer': f'{day:%m/%d} 식사를 기록했어요. {description}'}
