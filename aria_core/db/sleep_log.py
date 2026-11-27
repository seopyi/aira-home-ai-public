"""
수면 기록 CRUD + 통계

카메라 행동 감지(behavior_analyzer.py)에서 자동으로 호출된다.

주요 함수
---------
start_sleep(user_id)          → log_id (취침 기록 시작)
end_sleep(log_id, wake_at)    → 기상 시각 및 수면 시간 기록
get_open_session(user_id)     → 현재 진행 중인 수면 세션 (wake_at IS NULL)
list_sleep_logs(user_id, days)→ 최근 N일 수면 기록 목록
get_sleep_stats(user_id, days)→ 수면 통계 딕셔너리
format_sleep_for_gpt(logs)    → GPT에 전달할 텍스트 요약
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Optional

from aria_core.db.connection import get_conn, Q, fetchall, fetchone, now_iso as _now_iso, transactional
from aria_core.time_utils import APP_TIMEZONE, now_local

DEFAULT_USER = "default"


# ────────────────────────────────────────────────────────────────────────────
# 내부 헬퍼
# ────────────────────────────────────────────────────────────────────────────

def _conn():
    return get_conn()


def _local_stamp(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo:
        parsed = parsed.astimezone(APP_TIMEZONE).replace(tzinfo=None)
    return parsed.isoformat(timespec="seconds")


def _row_dict(cursor, row) -> dict:
    return dict(zip([d[0] for d in cursor.description], row))


def _sleep_type(sleep_at: str) -> str:
    """취침 시각이 22시~06시면 'night', 나머지는 'nap'"""
    try:
        hour = datetime.fromisoformat(sleep_at).hour
        return "night" if hour >= 22 or hour < 6 else "nap"
    except Exception:
        return "night"


# ────────────────────────────────────────────────────────────────────────────
# CRUD
# ────────────────────────────────────────────────────────────────────────────

def start_sleep(
    user_id: str = DEFAULT_USER,
    sleep_at: Optional[str] = None,
    note: Optional[str] = None,
) -> str:
    """
    취침 기록 시작.

    Parameters
    ----------
    sleep_at : ISO 8601 문자열 (None이면 현재 시각)
    note     : 메모 (예: "소파에서 잠든 것 감지")

    Returns
    -------
    log_id : 생성된 수면 기록 ID (end_sleep에 필요)
    """
    sleep_at = _local_stamp(sleep_at or now_local().isoformat())
    log_id = str(uuid.uuid4())
    stype = _sleep_type(sleep_at)

    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        Q("""INSERT INTO sleep_logs (id, user_id, sleep_at, sleep_type, note, created_at)
               VALUES (?, ?, ?, ?, ?, ?)"""),
        (log_id, user_id, sleep_at, stype, note, _now_iso()),
    )
    conn.commit()
    conn.close()
    return log_id


@transactional
def end_sleep(
    log_id: str,
    wake_at: Optional[str] = None,
    *,
    sync_wake: bool = True,
) -> Optional[int]:
    """
    기상 기록 및 수면 시간 계산.

    Parameters
    ----------
    log_id  : start_sleep()이 반환한 ID
    wake_at : ISO 8601 문자열 (None이면 현재 시각)

    Returns
    -------
    duration_minutes : 수면 시간(분), 계산 실패 시 None
    """
    wake_at = _local_stamp(wake_at or now_local().isoformat())

    conn = _conn()
    cur = conn.cursor()
    cur.execute(Q("SELECT sleep_at, user_id FROM sleep_logs WHERE id = ?"), (log_id,))
    row = fetchone(cur)
    conn.close()

    if not row:
        return None

    try:
        sleep_dt = datetime.fromisoformat(row["sleep_at"])
        wake_dt  = datetime.fromisoformat(wake_at)
        duration = max(0, int((wake_dt - sleep_dt).total_seconds() / 60))
    except Exception:
        duration = None

    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        Q("UPDATE sleep_logs SET wake_at = ?, duration_minutes = ? WHERE id = ?"),
        (wake_at, duration, log_id),
    )
    conn.commit()
    conn.close()
    if sync_wake:
        from aria_core.goals.wake import sync_report
        sync_report(row["user_id"], wake_at[:10])
    return duration


def get_open_session(user_id: str = DEFAULT_USER) -> Optional[dict]:
    """
    아직 기상 기록이 없는(wake_at IS NULL) 수면 세션 반환.
    카메라가 재시작되어도 이전 취침 기록을 이어받을 수 있다.
    """
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        Q("""SELECT * FROM sleep_logs
               WHERE user_id = ? AND wake_at IS NULL
               ORDER BY sleep_at DESC LIMIT 1"""),
        (user_id,),
    )
    row = fetchone(cur)
    conn.close()
    return row


@transactional
def record_wake(
    user_id: str = DEFAULT_USER,
    wake_at: Optional[str] = None,
    note: Optional[str] = None,
) -> dict:
    """진행 중인 수면을 끝내거나, 취침 시각 없는 기상만 기록한다."""
    wake_at = _local_stamp(wake_at or _now_iso())
    session = get_open_session(user_id)
    if session:
        if datetime.fromisoformat(wake_at) < datetime.fromisoformat(_local_stamp(session["sleep_at"])):
            raise ValueError("기상 시각은 취침 시각 이후여야 해요.")
        duration = end_sleep(session["id"], wake_at=wake_at)
        return {"id": session["id"], "wake_at": wake_at, "duration_minutes": duration}

    existing = [row for row in list_sleep_timeline(user_id, datetime.fromisoformat(wake_at).date()) if row["kind"] == "wake"]
    if existing:
        from aria_core.goals.wake import sync_report
        sync_report(user_id, wake_at[:10])
        row = existing[0]
        return {"id": row["id"].split(":", 1)[1], "wake_at": row["recorded_at"], "duration_minutes": row["duration_minutes"]}

    log_id = str(uuid.uuid4())
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        Q("INSERT INTO wake_logs (id, user_id, wake_at, note) VALUES (?, ?, ?, ?)"),
        (log_id, user_id, wake_at, note),
    )
    conn.commit()
    conn.close()
    from aria_core.goals.wake import sync_report
    sync_report(user_id, wake_at[:10])
    return {"id": log_id, "wake_at": wake_at, "duration_minutes": None}


def list_sleep_timeline(user_id: str = DEFAULT_USER, day: Optional[date] = None) -> list[dict]:
    """선택한 한국 날짜의 취침·기상 지점. 전날 취침한 기상도 포함한다."""
    day = day or now_local().date()
    start = f"{(day - timedelta(days=1)).isoformat()}T00:00:00"
    end = f"{(day + timedelta(days=2)).isoformat()}T00:00:00"
    conn = _conn()
    cur = conn.cursor()
    cur.execute(Q("""
        SELECT 'sleep:' || id AS id, 'sleep' AS kind, '취침' AS title,
               sleep_at AS recorded_at, NULL AS duration_minutes
        FROM sleep_logs WHERE user_id = ? AND sleep_at >= ? AND sleep_at < ?
        UNION ALL
        SELECT 'wake:' || id AS id, 'wake' AS kind, '기상' AS title,
               wake_at AS recorded_at, duration_minutes
        FROM sleep_logs WHERE user_id = ? AND wake_at >= ? AND wake_at < ?
        UNION ALL
        SELECT 'wake:' || id AS id, 'wake' AS kind, '기상' AS title,
               wake_at AS recorded_at, NULL AS duration_minutes
        FROM wake_logs WHERE user_id = ? AND wake_at >= ? AND wake_at < ?
        ORDER BY recorded_at, id
    """), (user_id, start, end, user_id, start, end, user_id, start, end))
    rows = fetchall(cur)
    conn.close()
    result = []
    for row in rows:
        try:
            row["recorded_at"] = _local_stamp(row["recorded_at"])
            if row["recorded_at"][:10] == day.isoformat():
                result.append(row)
        except (ValueError, TypeError):
            continue
    return sorted(result, key=lambda row: (row["recorded_at"], row["id"]))


@transactional
def save_reported_sleep(*, user_id: str, sleep_at: Optional[str], wake_at: Optional[str], edit: bool = False, note: str = "",
                        target: Optional[dict] = None, sync_wake: bool = True) -> str:
    """Record past clocks; correct only a unique session, never a guessed one."""
    sleep_at = _local_stamp(sleep_at) if sleep_at else None
    wake_at = _local_stamp(wake_at) if wake_at else None
    start = datetime.fromisoformat(sleep_at) if sleep_at else None
    end = datetime.fromisoformat(wake_at) if wake_at else None
    if not (start or end) or (start and end and not timedelta(0) < end - start <= timedelta(days=1)):
        raise ValueError("invalid sleep report")
    day = (end or start).date()
    first_day, next_day = day.isoformat() + "T00:00:00", (day + timedelta(days=1)).isoformat() + "T00:00:00"
    conn = _conn(); cur = conn.cursor()
    column = 'wake_at' if end else 'sleep_at'
    cur.execute(Q(f"SELECT * FROM sleep_logs WHERE user_id = ? AND {column} >= ? AND {column} < ? ORDER BY sleep_at"), (user_id, first_day, next_day))
    candidates = fetchall(cur)
    if target:
        selected = next((row for row in candidates if row['id'] == target['id']), None)
        if selected != target:
            conn.close(); return 'stale'
        candidates = [selected]
    for row in candidates:
        if (not start or row['sleep_at'] == sleep_at) and (not end or row['wake_at'] == wake_at):
            conn.close()
            if end and sync_wake:
                from aria_core.goals.wake import sync_report
                return 'saved' if sync_report(user_id, day.isoformat()) else 'duplicate'
            return 'duplicate'
    if edit and len(candidates) > 1:
        conn.close(); return 'ambiguous'
    if edit and candidates:
        target = candidates[0]
        first = sleep_at or target['sleep_at']; last = wake_at or target['wake_at']
        if first and last and not timedelta(0) < datetime.fromisoformat(last) - datetime.fromisoformat(first) <= timedelta(days=1):
            raise ValueError("invalid corrected interval")
        if first and last:
            cur.execute(Q("SELECT id FROM sleep_logs WHERE user_id = ? AND id != ? AND sleep_at < ? AND (wake_at IS NULL OR wake_at > ?)"),
                        (user_id, target['id'], last, first))
            if cur.fetchone():
                conn.close(); return 'overlap'
        duration = int((datetime.fromisoformat(last) - datetime.fromisoformat(first)).total_seconds() // 60) if first and last else None
        cur.execute(Q("UPDATE sleep_logs SET sleep_at = ?, wake_at = ?, duration_minutes = ?, sleep_type = ?, note = ? WHERE id = ? AND user_id = ?"),
                    (first, last, duration, _sleep_type(first), note, target['id'], user_id))
    elif start and end:
        cur.execute(Q("SELECT id FROM sleep_logs WHERE user_id = ? AND sleep_at < ? AND (wake_at IS NULL OR wake_at > ?)"), (user_id, wake_at, sleep_at))
        if cur.fetchone():
            conn.close(); return 'ambiguous'
        identity = start_sleep(user_id, sleep_at, note)
        end_sleep(identity, wake_at, sync_wake=sync_wake)
    elif end:
        cur.execute(Q("SELECT * FROM wake_logs WHERE user_id = ? AND wake_at >= ? AND wake_at < ? ORDER BY wake_at"), (user_id, first_day, next_day))
        wakes = fetchall(cur)
        if any(row['wake_at'] == wake_at for row in wakes):
            conn.close()
            from aria_core.goals.wake import sync_report
            return 'saved' if sync_report(user_id, day.isoformat()) else 'duplicate'
        if edit and len(wakes) > 1:
            conn.close(); return 'ambiguous'
        if edit and wakes:
            cur.execute(Q("UPDATE wake_logs SET wake_at = ?, note = ? WHERE id = ? AND user_id = ?"), (wake_at, note, wakes[0]['id'], user_id))
            conn.commit(); conn.close()
            from aria_core.goals.wake import sync_report
            sync_report(user_id, day.isoformat())
            return 'saved'
        opened = get_open_session(user_id)
        if opened:
            delta = end - datetime.fromisoformat(opened['sleep_at'])
            if not timedelta(0) < delta <= timedelta(days=1):
                conn.close(); return 'ambiguous'
            end_sleep(opened['id'], wake_at)
        else:
            cur.execute(Q("INSERT INTO wake_logs (id, user_id, wake_at, note) VALUES (?, ?, ?, ?)"), (str(uuid.uuid4()), user_id, wake_at, note))
    else:
        if get_open_session(user_id):
            conn.close(); return 'ambiguous'
        # A bedtime supplied after the wake completes that same record instead
        # of leaving a new, incorrectly open sleep session.
        cur.execute(Q("SELECT * FROM wake_logs WHERE user_id = ? AND wake_at > ? AND wake_at <= ? ORDER BY wake_at"),
                    (user_id, sleep_at, (start + timedelta(days=1)).isoformat(timespec='seconds')))
        wakes = fetchall(cur)
        if len(wakes) > 1:
            conn.close(); return 'ambiguous'
        if wakes:
            wake_at = wakes[0]['wake_at']
            cur.execute(Q("SELECT id FROM sleep_logs WHERE user_id = ? AND sleep_at < ? AND (wake_at IS NULL OR wake_at > ?)"), (user_id, wake_at, sleep_at))
            if cur.fetchone():
                conn.close(); return 'overlap'
        identity = start_sleep(user_id, sleep_at, note)
        if wakes:
            end_sleep(identity, wake_at)
            cur.execute(Q("DELETE FROM wake_logs WHERE id = ? AND user_id = ?"), (wakes[0]['id'], user_id))
    if start and end and sync_wake:
        cur.execute(Q("DELETE FROM wake_logs WHERE user_id = ? AND wake_at = ?"), (user_id, wake_at))
    conn.commit(); conn.close()
    if end and sync_wake:
        from aria_core.goals.wake import sync_report
        sync_report(user_id, day.isoformat())
    return 'saved'


def reported_sleep_targets(user_id: str, sleep_at: Optional[str], wake_at: Optional[str]) -> list[dict]:
    day = datetime.fromisoformat(wake_at or sleep_at).date()
    first_day, next_day = day.isoformat() + 'T00:00:00', (day + timedelta(days=1)).isoformat() + 'T00:00:00'
    column = 'wake_at' if wake_at else 'sleep_at'
    conn = _conn()
    try:
        cur = conn.cursor()
        cur.execute(Q(f'SELECT * FROM sleep_logs WHERE user_id = ? AND {column} >= ? AND {column} < ? ORDER BY sleep_at'), (user_id, first_day, next_day))
        return fetchall(cur)
    finally: conn.close()


def list_sleep_logs(
    user_id: str = DEFAULT_USER,
    days: int = 7,
) -> list[dict]:
    """최근 N일 수면 기록 (최신 순)"""
    since = (datetime.now() - timedelta(days=days)).isoformat()
    conn = _conn()
    cur = conn.cursor()
    cur.execute(
        Q("""SELECT * FROM sleep_logs
               WHERE user_id = ? AND sleep_at >= ?
               ORDER BY sleep_at DESC"""),
        (user_id, since),
    )
    rows = fetchall(cur)
    conn.close()
    return rows


def get_last_night_sleep_hours(user_id: str = DEFAULT_USER) -> Optional[float]:
    """
    방금 자서 일어난 수면 시간(시간 단위). 아침 기상 멘트용.
    - 진행 중 세션(wake_at NULL): now - sleep_at
    - 없으면 오늘 기상한 가장 최근 기록의 duration_minutes 사용
    """
    now = datetime.now()
    open_s = get_open_session(user_id)
    if open_s:
        try:
            sleep_dt = datetime.fromisoformat(open_s["sleep_at"])
            minutes = max(0, (now - sleep_dt).total_seconds() / 60.0)
            return round(minutes / 60.0, 1)
        except Exception:
            pass
    logs = list_sleep_logs(user_id, days=1)
    today_str = now.strftime("%Y-%m-%d")
    for log in logs:
        wake = log.get("wake_at")
        if not wake:
            continue
        if wake.startswith(today_str) and log.get("duration_minutes") is not None:
            return round(log["duration_minutes"] / 60.0, 1)
    return None


# ────────────────────────────────────────────────────────────────────────────
# 통계
# ────────────────────────────────────────────────────────────────────────────

def get_sleep_stats(
    user_id: str = DEFAULT_USER,
    days: int = 7,
) -> dict:
    """
    최근 N일 수면 통계.

    반환 딕셔너리
    -------------
    total_nights    : 야간 수면 횟수
    total_naps      : 낮잠 횟수
    avg_duration_h  : 평균 수면 시간 (시간, 소수점)
    avg_sleep_time  : 평균 취침 시각 (HH:MM 문자열)
    avg_wake_time   : 평균 기상 시각 (HH:MM 문자열)
    last_sleep_at   : 가장 최근 취침 시각
    last_wake_at    : 가장 최근 기상 시각
    last_duration_h : 가장 최근 수면 시간 (시간)
    """
    logs = [l for l in list_sleep_logs(user_id, days) if l.get("wake_at")]

    nights = [l for l in logs if l.get("sleep_type") == "night"]
    naps   = [l for l in logs if l.get("sleep_type") == "nap"]

    def avg_minutes(lst: list[dict]) -> Optional[float]:
        vals = [l["duration_minutes"] for l in lst if l.get("duration_minutes")]
        return sum(vals) / len(vals) if vals else None

    def avg_time_of_day(lst: list[dict], key: str) -> Optional[str]:
        """여러 날의 시:분 평균 (자정 경계 고려)"""
        minutes_list = []
        for l in lst:
            val = l.get(key)
            if not val:
                continue
            try:
                dt = datetime.fromisoformat(val)
                m = dt.hour * 60 + dt.minute
                # 취침 시각이 0~6시면 다음날로 간주 (+1440)해서 평균 왜곡 방지
                if key == "sleep_at" and dt.hour < 12:
                    m += 1440
                minutes_list.append(m)
            except Exception:
                pass
        if not minutes_list:
            return None
        avg_m = int(sum(minutes_list) / len(minutes_list)) % 1440
        return f"{avg_m // 60:02d}:{avg_m % 60:02d}"

    all_with_wake = logs
    last = all_with_wake[0] if all_with_wake else {}

    avg_dur = avg_minutes(logs)

    return {
        "total_nights":   len(nights),
        "total_naps":     len(naps),
        "avg_duration_h": round(avg_dur / 60, 1) if avg_dur else None,
        "avg_sleep_time": avg_time_of_day(nights, "sleep_at"),
        "avg_wake_time":  avg_time_of_day(nights, "wake_at"),
        "last_sleep_at":  last.get("sleep_at"),
        "last_wake_at":   last.get("wake_at"),
        "last_duration_h": (
            round(last["duration_minutes"] / 60, 1)
            if last.get("duration_minutes") else None
        ),
    }


# ────────────────────────────────────────────────────────────────────────────
# GPT 포맷
# ────────────────────────────────────────────────────────────────────────────

def format_sleep_for_gpt(
    user_id: str = DEFAULT_USER,
    days: int = 7,
) -> str:
    """
    최근 수면 기록을 GPT 시스템 프롬프트에 넣기 좋은 텍스트로 변환.

    예시 출력:
      [수면 기록 - 최근 7일]
      평균 수면: 7.2시간 | 평균 취침: 23:45 | 평균 기상: 07:30
      어제 밤: 23:12 취침 → 07:45 기상 (8.5시간)
    """
    stats = get_sleep_stats(user_id, days)
    logs  = [l for l in list_sleep_logs(user_id, days) if l.get("wake_at")]

    lines = [f"[수면 기록 - 최근 {days}일]"]

    if stats["avg_duration_h"]:
        parts = [f"평균 수면: {stats['avg_duration_h']}시간"]
        if stats["avg_sleep_time"]:
            parts.append(f"평균 취침: {stats['avg_sleep_time']}")
        if stats["avg_wake_time"]:
            parts.append(f"평균 기상: {stats['avg_wake_time']}")
        lines.append(" | ".join(parts))
    else:
        lines.append("(기록된 수면 데이터 없음)")

    # 최근 3개 기록
    for log in logs[:3]:
        try:
            s = datetime.fromisoformat(log["sleep_at"]).strftime("%m/%d %H:%M")
            w = datetime.fromisoformat(log["wake_at"]).strftime("%H:%M")
            h = f"{log['duration_minutes'] / 60:.1f}시간" if log.get("duration_minutes") else "?"
            tag = "[낮잠]" if log.get("sleep_type") == "nap" else ""
            lines.append(f"  {tag} {s} 취침 → {w} 기상 ({h})")
        except Exception:
            pass

    return "\n".join(lines)


# ────────────────────────────────────────────────────────────────────────────
# CLI (직접 실행 시 통계 출력)
# ────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import json
    print("=== 수면 통계 (최근 7일) ===")
    stats = get_sleep_stats()
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print()
    print("=== GPT 요약 ===")
    print(format_sleep_for_gpt())
