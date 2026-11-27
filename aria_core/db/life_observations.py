"""Owner-scoped interpretation receipts and explicitly taught expressions."""
from __future__ import annotations

import json
import uuid

from .connection import Q, fetchall, fetchone, get_conn


def _decode(row):
    if row:
        row['details'] = json.loads(row.pop('details_json'))
        row['refs'] = json.loads(row.pop('refs_json'))
    return row


def get(user: str, identity: str) -> dict | None:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q('SELECT * FROM life_observations WHERE id = ? AND user_id = ?'), (identity, user))
        return _decode(fetchone(cur))
    finally:
        conn.close()


def list_day(user: str, day: str) -> list[dict]:
    from datetime import date, timedelta
    end = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q('SELECT * FROM life_observations WHERE user_id = ? AND occurred_at >= ? AND occurred_at < ? ORDER BY occurred_at, reported_at, id'),
                    (user, day + 'T00:00:00', end + 'T00:00:00'))
        return [_decode(row) for row in fetchall(cur)]
    finally:
        conn.close()


def meal_details_since(user: str, since: str) -> dict[str, dict]:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q('''SELECT details_json, refs_json, source_text FROM life_observations
            WHERE user_id = ? AND kind = 'meal' AND status = 'actual' AND occurred_at >= ?
            ORDER BY reported_at, id'''), (user, since))
        result = {}
        for row in fetchall(cur):
            evidence = _decode(row)
            for ref in evidence['refs']:
                if ref['table'] == 'meal_logs':
                    result[ref['id']] = {
                        'foods': evidence['details'].get('foods', []),
                        'source_text': evidence['source_text'],
                        'has_exact_time': bool(evidence['details'].get('clock')),
                    }
        return result
    finally:
        conn.close()


def save(user: str, *, kind: str, status: str, title: str, at: str, reported: str,
         source: str, details: dict, refs: list[dict]) -> dict:
    identity = str(uuid.uuid4())
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q('''INSERT INTO life_observations
            (id, user_id, kind, status, title, occurred_at, reported_at, source_text, details_json, refs_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)'''),
            (identity, user, kind, status, title, at, reported, source,
             json.dumps(details, ensure_ascii=False), json.dumps(refs, ensure_ascii=False)))
        conn.commit()
    finally:
        conn.close()
    return get(user, identity)


def revise(user: str, row: dict, *, at: str, source: str, details: dict, refs: list[dict]) -> dict:
    details = {**details, 'previous': row['details'].get('previous', []) + [
        {'at': row['occurred_at'], 'source': row['source_text'], 'details': {k: v for k, v in row['details'].items() if k != 'previous'}}]}
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q('''UPDATE life_observations SET occurred_at = ?, source_text = ?, details_json = ?,
            refs_json = ?, revision = revision + 1 WHERE id = ? AND user_id = ? AND revision = ?'''),
            (at, source, json.dumps(details, ensure_ascii=False), json.dumps(refs, ensure_ascii=False), row['id'], user, row['revision']))
        if cur.rowcount != 1:
            raise ValueError('기록이 그 사이에 바뀌었어요. 현재 내용을 다시 확인해 주세요.')
        conn.commit()
    finally:
        conn.close()
    return get(user, row['id'])


def aliases(user: str) -> dict[str, str]:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q('SELECT expression, kind FROM life_expression_aliases WHERE user_id = ? ORDER BY created_at DESC LIMIT 100'), (user,))
        return {row['expression']: row['kind'] for row in fetchall(cur)}
    finally:
        conn.close()


def teach(user: str, expression: str, kind: str, source: str, at: str) -> None:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q('''INSERT INTO life_expression_aliases (user_id, expression, kind, source_text, created_at)
            VALUES (?, ?, ?, ?, ?) ON CONFLICT (user_id, expression) DO UPDATE SET
            kind = excluded.kind, source_text = excluded.source_text, created_at = excluded.created_at'''),
            (user, expression, kind, source, at))
        conn.commit()
    finally:
        conn.close()


def timeline(user: str, day: str) -> list[dict]:
    entries = []
    for row in list_day(user, day):
        if row['status'] != 'actual' or row['kind'] in {'sleep', 'wake'}:
            continue
        detail = row['details']
        title = row['title']
        if row['kind'] == 'meal' and detail.get('foods'):
            from .lifelog import _MEAL_TYPES
            meal = _MEAL_TYPES.get(detail.get('meal_type'), '식사')
            items = [f"{item['name']} {item['quantity']}{item['unit']}" if item['quantity'] is not None
                     else item['name'] for item in detail['foods']]
            title = meal + ' · ' + ', '.join(items)
        if detail.get('quantity'):
            title += f" {detail['quantity']}{'mL' if detail.get('unit') == 'ml' else '잔'}"
        if detail.get('duration'):
            title += f" {detail['duration']}분"
        entry = {'id': 'life:' + row['id'], 'kind': row['kind'], 'title': title,
                 'recorded_at': row['occurred_at'], 'reported_at': row['reported_at'], 'duration_minutes': None}
        if row['kind'] == 'meal':
            entry['has_exact_time'] = bool(detail.get('clock'))
        entries.append(entry)
    return entries
