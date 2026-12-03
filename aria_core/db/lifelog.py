"""
라이프로그 CRUD - 운동·식사·일기·하이라이트

테이블:
  exercise_logs     : 운동 기록
  meal_logs         : 식사 기록
  journal_entries   : 하루 일기/메모
  lifelog_highlights: 자동 하이라이트 (역대 최장 수면 등)
  routine_patterns  : 반복 행동 패턴 학습

사용 예시:
  from aria_core.db.lifelog import add_exercise, add_meal, add_journal, get_daily_summary
  add_exercise("default", "걷기", 30)
  add_meal("default", "lunch", "닭가슴살 샐러드")
  add_journal("default", content="오늘은 공부를 많이 했다", mood="tired", mood_score=5)
  print(get_daily_summary("default"))
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Optional

from aria_core.db.connection import get_conn, Q, fetchall, fetchone, now_iso as _now_iso
from aria_core.time_utils import now_local

DEFAULT_USER = "default"


# ── 내부 헬퍼 ──────────────────────────────────────────────────────────────

def _conn():
    return get_conn()


def _now() -> str:
    return _now_iso()


def _today() -> str:
    # The app's day, as the API reads it; not the host clock, which may be UTC.
    return now_local().strftime("%Y-%m-%d")


# ── 운동 기록 ───────────────────────────────────────────────────────────────

def add_exercise(
    user_id: str = DEFAULT_USER,
    exercise_type: str = "걷기",
    duration_minutes: int = 30,
    note: Optional[str] = None,
    recorded_at: Optional[str] = None,
) -> str:
    """운동 기록 추가. 반환: log_id"""
    log_id = str(uuid.uuid4())
    at = recorded_at or _now()
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""INSERT INTO exercise_logs
               (id, user_id, recorded_at, exercise_type, duration_minutes, note)
               VALUES (?,?,?,?,?,?)"""),
        (log_id, user_id, at, exercise_type, duration_minutes, note))
    conn.commit(); conn.close()
    return log_id


def list_exercise_logs(user_id: str = DEFAULT_USER, days: int = 7) -> list[dict]:
    """최근 N일 운동 기록 (최신순)"""
    since = (now_local() - timedelta(days=days)).isoformat(timespec="seconds")
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""SELECT * FROM exercise_logs
               WHERE user_id=? AND recorded_at >= ?
               ORDER BY recorded_at DESC"""), (user_id, since))
    rows = fetchall(cur); conn.close()
    return rows


def get_today_exercise_minutes(user_id: str = DEFAULT_USER) -> int:
    """오늘 총 운동 시간(분)"""
    today = _today()
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""SELECT COALESCE(SUM(duration_minutes),0) FROM exercise_logs
               WHERE user_id=? AND recorded_at >= ? AND recorded_at < ?"""),
        (user_id, f"{today}T00:00:00", f"{today}T23:59:59"))
    row = cur.fetchone(); conn.close()
    return int(row[0] if not isinstance(row, dict) else list(row.values())[0]) if row else 0


# ── 식사 기록 ───────────────────────────────────────────────────────────────

_MEAL_TYPES = {"breakfast": "아침", "lunch": "점심", "dinner": "저녁", "snack": "간식", "unspecified": "식사"}

def add_meal(
    user_id: str = DEFAULT_USER,
    meal_type: str = "lunch",
    description: str = "",
    note: Optional[str] = None,
    recorded_at: Optional[str] = None,
) -> str:
    """식사 기록 추가. 반환: log_id"""
    log_id = str(uuid.uuid4())
    at = recorded_at or _now()
    # 시각에서 자동 추론
    if meal_type not in _MEAL_TYPES:
        hour = datetime.fromisoformat(at).hour
        if 5 <= hour < 10:
            meal_type = "breakfast"
        elif 10 <= hour < 15:
            meal_type = "lunch"
        elif 17 <= hour < 22:
            meal_type = "dinner"
        else:
            meal_type = "snack"
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""INSERT INTO meal_logs
               (id, user_id, recorded_at, meal_type, description, note)
               VALUES (?,?,?,?,?,?)"""),
        (log_id, user_id, at, meal_type, description, note))
    conn.commit(); conn.close()
    return log_id


def list_meal_logs(user_id: str = DEFAULT_USER, days: int = 7) -> list[dict]:
    """최근 N일 식사 기록 (최신순)"""
    since = (now_local() - timedelta(days=days)).isoformat(timespec="seconds")
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""SELECT * FROM meal_logs
               WHERE user_id=? AND recorded_at >= ?
               ORDER BY recorded_at DESC"""), (user_id, since))
    rows = fetchall(cur); conn.close()
    if rows:
        from .life_observations import meal_details_since
        evidence = meal_details_since(user_id, since)
        for row in rows:
            row.update(evidence.get(row['id'], {}))
    return rows


def get_today_meals(user_id: str = DEFAULT_USER) -> list[dict]:
    """오늘 식사 기록"""
    today = _today()
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""SELECT * FROM meal_logs
               WHERE user_id=? AND recorded_at >= ? AND recorded_at <= ?
               ORDER BY recorded_at"""),
        (user_id, f"{today}T00:00:00", f"{today}T23:59:59"))
    rows = fetchall(cur); conn.close()
    return rows


# ── 일기 ────────────────────────────────────────────────────────────────────

def add_journal(
    user_id: str = DEFAULT_USER,
    content: str = "",
    mood: Optional[str] = None,
    mood_score: Optional[int] = None,
    tags: Optional[str] = None,
    entry_date: Optional[str] = None,
) -> str:
    """하루 일기 추가/덮어쓰기 (같은 날 2번 쓰면 추가). 반환: entry_id"""
    entry_id = str(uuid.uuid4())
    date = entry_date or _today()
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""INSERT INTO journal_entries
               (id, user_id, entry_date, content, mood, mood_score, tags)
               VALUES (?,?,?,?,?,?,?)"""),
        (entry_id, user_id, date, content, mood, mood_score, tags))
    conn.commit(); conn.close()
    return entry_id


def get_journal(user_id: str = DEFAULT_USER, entry_date: Optional[str] = None) -> Optional[dict]:
    """특정 날짜 일기 조회 (없으면 None)"""
    date = entry_date or _today()
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""SELECT * FROM journal_entries
               WHERE user_id=? AND entry_date=?
               ORDER BY created_at DESC LIMIT 1"""), (user_id, date))
    row = fetchone(cur); conn.close()
    return row


def get_latest_condition_entry(
    user_id: str = DEFAULT_USER,
    entry_date: Optional[str] = None,
) -> Optional[dict]:
    """특정 날짜에 사용자가 직접 입력한 가장 최근 컨디션 기록."""
    date = entry_date or _today()
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""SELECT * FROM journal_entries
               WHERE user_id=? AND entry_date=? AND tags LIKE ?
               ORDER BY created_at DESC LIMIT 1"""), (user_id, date, "%condition%"))
    row = fetchone(cur); conn.close()
    return row


def list_journals(user_id: str = DEFAULT_USER, days: int = 30) -> list[dict]:
    """최근 N일 일기 목록 (최신순)"""
    since = (now_local() - timedelta(days=days)).strftime("%Y-%m-%d")
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""SELECT * FROM journal_entries
               WHERE user_id=? AND entry_date >= ?
               ORDER BY entry_date DESC"""), (user_id, since))
    rows = fetchall(cur); conn.close()
    return rows


# ── 하이라이트 ──────────────────────────────────────────────────────────────

def add_highlight(
    user_id: str = DEFAULT_USER,
    category: str = "milestone",
    title: str = "",
    description: Optional[str] = None,
    highlight_date: Optional[str] = None,
) -> str:
    """라이프로그 하이라이트 추가. 반환: highlight_id"""
    h_id = str(uuid.uuid4())
    date = highlight_date or _today()
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""INSERT INTO lifelog_highlights
               (id, user_id, highlight_date, category, title, description)
               VALUES (?,?,?,?,?,?)"""),
        (h_id, user_id, date, category, title, description))
    conn.commit(); conn.close()
    return h_id


def list_highlights(user_id: str = DEFAULT_USER, days: int = 90) -> list[dict]:
    """최근 N일 하이라이트"""
    since = (now_local() - timedelta(days=days)).strftime("%Y-%m-%d")
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""SELECT * FROM lifelog_highlights
               WHERE user_id=? AND highlight_date >= ?
               ORDER BY highlight_date DESC"""), (user_id, since))
    rows = fetchall(cur); conn.close()
    return rows


# ── 통합 일별 요약 ──────────────────────────────────────────────────────────

def get_daily_summary(
    user_id: str = DEFAULT_USER,
    date: Optional[str] = None,
) -> str:
    """특정 날 라이프로그를 GPT용 텍스트 요약으로 반환"""
    target = date or _today()
    parts: list[str] = [f"[{target} 라이프로그]"]

    # 운동
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""SELECT exercise_type, duration_minutes FROM exercise_logs
               WHERE user_id=? AND recorded_at >= ? AND recorded_at <= ?
               ORDER BY recorded_at"""),
        (user_id, f"{target}T00:00:00", f"{target}T23:59:59"))
    ex_rows = fetchall(cur); conn.close()
    if ex_rows:
        ex_text = ", ".join(f"{r['exercise_type']} {r['duration_minutes']}분" for r in ex_rows)
        parts.append(f"운동: {ex_text}")
    else:
        parts.append("운동: 없음")

    # 식사
    meals = get_today_meals(user_id) if target == _today() else _get_meals_for_date(user_id, target)
    if meals:
        meal_text = " / ".join(
            f"{_MEAL_TYPES.get(m['meal_type'], m['meal_type'])}: {m['description']}"
            for m in meals if m.get("description")
        )
        parts.append(f"식사: {meal_text}" if meal_text else "식사: 기록됨")
    else:
        parts.append("식사: 기록 없음")

    # 일기
    journal = get_journal(user_id, target)
    if journal:
        mood_str = f" (기분: {journal['mood']}, {journal['mood_score']}점)" if journal.get("mood") else ""
        parts.append(f"일기{mood_str}: {journal['content'][:100]}")

    return "\n".join(parts)


def _get_meals_for_date(user_id: str, date: str) -> list[dict]:
    conn = _conn(); cur = conn.cursor()
    cur.execute(Q("""SELECT * FROM meal_logs
               WHERE user_id=? AND recorded_at >= ? AND recorded_at <= ?
               ORDER BY recorded_at"""),
        (user_id, f"{date}T00:00:00", f"{date}T23:59:59"))
    rows = fetchall(cur); conn.close()
    return rows


# ── GPT 질의용 포맷 ──────────────────────────────────────────────────────────

def format_lifelog_for_gpt(user_id: str = DEFAULT_USER, days: int = 7) -> str:
    """최근 N일 라이프로그를 GPT 컨텍스트용 텍스트로 변환"""
    exercises = list_exercise_logs(user_id, days)
    meals = list_meal_logs(user_id, days)
    journals = list_journals(user_id, days)

    lines = [f"[최근 {days}일 라이프로그]"]

    if exercises:
        total_min = sum(e.get("duration_minutes", 0) or 0 for e in exercises)
        lines.append(f"운동: {len(exercises)}회, 총 {total_min}분")
        for e in exercises[:3]:
            at = e["recorded_at"][:10]
            lines.append(f"  - {at} {e['exercise_type']} {e.get('duration_minutes',0)}분")
    else:
        lines.append("운동: 기록 없음")

    if meals:
        lines.append(f"식사: {len(meals)}끼 기록됨")
    else:
        lines.append("식사: 기록 없음")

    if journals:
        lines.append(f"일기: {len(journals)}개")
        for j in journals[:2]:
            mood_str = f" [{j['mood']}]" if j.get("mood") else ""
            lines.append(f"  - {j['entry_date']}{mood_str}: {j['content'][:60]}...")
    else:
        lines.append("일기: 없음")

    return "\n".join(lines)
