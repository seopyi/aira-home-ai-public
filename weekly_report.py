"""
주간/월간 자동 리포트 생성기

매주 월요일 아침 자동 브리핑 or 음성 명령으로 호출.

사용:
  python weekly_report.py              # 이번 주 리포트 출력
  python weekly_report.py --monthly    # 이번 달 리포트 출력
  python weekly_report.py --speak      # TTS로 읽어주기

voice_assistant.py 연동:
  "지난주 리포트 알려줘" → get_weekly_report_text() 반환
  "이번달 요약해줘"      → get_monthly_report_text() 반환
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from typing import Optional

from config import DB_PATH


def get_weekly_report_text(user_id: str = "default", weeks_ago: int = 0) -> str:
    """
    주간 리포트 텍스트 생성.
    weeks_ago=0: 이번 주 / weeks_ago=1: 지난 주
    """
    now = datetime.now()
    # 이번 주 월요일 기준
    monday = now - timedelta(days=now.weekday()) - timedelta(weeks=weeks_ago)
    monday = monday.replace(hour=0, minute=0, second=0, microsecond=0)
    sunday = monday + timedelta(days=6, hours=23, minutes=59, seconds=59)

    start = monday.isoformat(timespec="seconds")
    end = sunday.isoformat(timespec="seconds")
    week_label = "이번 주" if weeks_ago == 0 else f"{weeks_ago}주 전"

    sections: list[str] = [f"📊 {week_label} 리포트 ({monday.strftime('%m/%d')}~{sunday.strftime('%m/%d')})"]

    # ── 수면 ────────────────────────────────────────────────────────────────
    try:
        from db.sleep_log import list_sleep_logs
        logs = list_sleep_logs(user_id=user_id, days=7 + weeks_ago * 7)
        week_logs = [
            l for l in logs
            if start <= (l.get("sleep_at") or "") <= end
        ]
        if week_logs:
            durations = [l["duration_minutes"] for l in week_logs if l.get("duration_minutes")]
            avg_h = sum(durations) / len(durations) / 60.0 if durations else 0
            night_count = sum(1 for l in week_logs if l.get("sleep_type") == "night")
            sections.append(
                f"😴 수면: 평균 {avg_h:.1f}시간 / 야간 수면 {night_count}회"
            )
        else:
            sections.append("😴 수면: 기록 없음")
    except Exception:
        sections.append("😴 수면: 조회 실패")

    # ── 운동 ────────────────────────────────────────────────────────────────
    try:
        from db.lifelog import list_exercise_logs
        ex_logs = list_exercise_logs(user_id=user_id, days=7 + weeks_ago * 7)
        week_ex = [e for e in ex_logs if start <= e.get("recorded_at", "") <= end]
        if week_ex:
            total_min = sum(e.get("duration_minutes", 0) or 0 for e in week_ex)
            types = list({e["exercise_type"] for e in week_ex})
            sections.append(
                f"🏃 운동: {len(week_ex)}회 / 총 {total_min}분 ({', '.join(types[:3])})"
            )
        else:
            sections.append("🏃 운동: 기록 없음")
    except Exception:
        sections.append("🏃 운동: 조회 실패")

    # ── 일정 완료율 ──────────────────────────────────────────────────────────
    try:
        from db.calendar import list_events
        events = list_events(user_id=user_id, start_date=start, end_date=end)
        total_ev = len(events)
        done_ev = sum(1 for e in events if e.get("is_completed"))
        if total_ev > 0:
            rate = done_ev / total_ev * 100
            sections.append(f"📅 일정: {total_ev}개 중 {done_ev}개 완료 ({rate:.0f}%)")
        else:
            sections.append("📅 일정: 없음")
    except Exception:
        sections.append("📅 일정: 조회 실패")

    # ── 물 섭취 ──────────────────────────────────────────────────────────────
    try:
        import sqlite3
        from pathlib import Path
        Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(DB_PATH) as con:
            row = con.execute(
                """SELECT COUNT(*) FROM water_logs
                   WHERE user_id=? AND recorded_at >= ? AND recorded_at <= ?""",
                (user_id, start, end),
            ).fetchone()
        total_cups = row[0] if row else 0
        avg_cups = total_cups / 7.0
        sections.append(f"💧 물: 주간 {total_cups}잔 (하루 평균 {avg_cups:.1f}잔)")
    except Exception:
        sections.append("💧 물: 조회 실패")

    # ── 컨디션 평균 ──────────────────────────────────────────────────────────
    try:
        from condition_score import get_today_score
        score = get_today_score(user_id)
        sections.append(f"⚡ 현재 컨디션: {score.total}점 ({score.label}) {score.emoji}")
    except Exception:
        pass

    # ── 하이라이트 ──────────────────────────────────────────────────────────
    try:
        from db.lifelog import list_highlights
        highlights = list_highlights(user_id=user_id, days=7 + weeks_ago * 7)
        week_hl = [h for h in highlights if start[:10] <= h.get("highlight_date", "") <= end[:10]]
        if week_hl:
            sections.append("✨ 이번 주 하이라이트:")
            for h in week_hl[:3]:
                sections.append(f"  - {h['highlight_date']} {h['title']}")
    except Exception:
        pass

    return "\n".join(sections)


def get_monthly_report_text(user_id: str = "default", months_ago: int = 0) -> str:
    """월간 리포트 텍스트 생성."""
    now = datetime.now()
    year = now.year
    month = now.month - months_ago
    while month <= 0:
        month += 12
        year -= 1

    start = f"{year}-{month:02d}-01T00:00:00"
    # 다음달 1일 - 1초
    if month == 12:
        end = f"{year+1}-01-01T00:00:00"
    else:
        end = f"{year}-{month+1:02d}-01T00:00:00"

    month_label = "이번 달" if months_ago == 0 else f"{months_ago}달 전"
    sections: list[str] = [f"📊 {month_label} 리포트 ({year}년 {month}월)"]

    # 수면
    try:
        from db.sleep_log import list_sleep_logs
        logs = list_sleep_logs(user_id=user_id, days=35)
        month_logs = [l for l in logs if start <= (l.get("sleep_at") or "") < end]
        if month_logs:
            durations = [l["duration_minutes"] for l in month_logs if l.get("duration_minutes")]
            avg_h = sum(durations) / len(durations) / 60.0 if durations else 0
            sections.append(f"😴 수면: 평균 {avg_h:.1f}시간 / {len(month_logs)}회 기록")
        else:
            sections.append("😴 수면: 기록 없음")
    except Exception:
        pass

    # 운동
    try:
        from db.lifelog import list_exercise_logs
        ex_logs = list_exercise_logs(user_id=user_id, days=35)
        month_ex = [e for e in ex_logs if start <= e.get("recorded_at", "") < end]
        if month_ex:
            total_min = sum(e.get("duration_minutes", 0) or 0 for e in month_ex)
            sections.append(f"🏃 운동: {len(month_ex)}회 / 총 {total_min}분 ({total_min//60}시간 {total_min%60}분)")
        else:
            sections.append("🏃 운동: 기록 없음")
    except Exception:
        pass

    # 일기
    try:
        from db.lifelog import list_journals
        journals = list_journals(user_id=user_id, days=35)
        month_j = [j for j in journals if start[:7] <= j.get("entry_date", "") < end[:7]]
        if month_j:
            moods = [j["mood"] for j in month_j if j.get("mood")]
            mood_summary = ""
            if moods:
                from collections import Counter
                top_mood = Counter(moods).most_common(1)[0]
                _MOOD_KO = {"happy": "행복", "neutral": "보통", "tired": "피곤", "stressed": "스트레스", "sad": "슬픔"}
                mood_summary = f" (주 감정: {_MOOD_KO.get(top_mood[0], top_mood[0])})"
            sections.append(f"📓 일기: {len(month_j)}개{mood_summary}")
        else:
            sections.append("📓 일기: 기록 없음")
    except Exception:
        pass

    return "\n".join(sections)


def _speak_report(text: str) -> None:
    """리포트를 TTS로 읽어줌"""
    try:
        from config import USE_LOCAL_TTS, LOCAL_TTS_VOICE, OUTPUT_DEVICE
        if USE_LOCAL_TTS:
            import local_tts
            local_tts.speak(text, voice=LOCAL_TTS_VOICE)
        else:
            print(text)
    except Exception:
        print(text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JARVIS 주간/월간 리포트")
    parser.add_argument("--monthly", action="store_true", help="월간 리포트")
    parser.add_argument("--last", action="store_true", help="지난 주/달")
    parser.add_argument("--speak", action="store_true", help="TTS 재생")
    args = parser.parse_args()

    ago = 1 if args.last else 0
    if args.monthly:
        report = get_monthly_report_text(months_ago=ago)
    else:
        report = get_weekly_report_text(weeks_ago=ago)

    print(report)
    if args.speak:
        _speak_report(report)
