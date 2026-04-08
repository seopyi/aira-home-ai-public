"""
아침 브리핑 자동화 모듈

기상 감지(jarvis_watch.py on_wake_up) → 자동으로 아침 브리핑 생성+TTS 재생.

브리핑 내용:
  1. 날씨 (기상청 API 있으면)
  2. 오늘 일정 요약
  3. 컨디션 스코어 + 한마디
  4. 오늘 할일 중 우선순위
  5. 루틴 제안 (있으면)

사용:
  from morning_briefing import generate_briefing, speak_briefing
  text = generate_briefing()
  speak_briefing(text)   # TTS 재생

단독 실행:
  python morning_briefing.py           # 텍스트 출력
  python morning_briefing.py --speak   # TTS 재생
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from typing import Optional


def generate_briefing(user_id: str = "default") -> str:
    """오늘 아침 브리핑 텍스트 생성"""
    now = datetime.now()
    hour = now.hour
    today = now.strftime("%Y-%m-%d")
    tomorrow = (now + timedelta(days=1)).strftime("%Y-%m-%d")

    # 인사말
    if 5 <= hour < 9:
        greeting = "좋은 아침이에요!"
    elif 9 <= hour < 12:
        greeting = "안녕하세요, 오전이네요!"
    else:
        greeting = "일어나셨군요!"

    weekday_ko = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]
    date_str = f"{now.month}월 {now.day}일 {weekday_ko[now.weekday()]}"

    parts: list[str] = [f"{greeting} {date_str}입니다."]

    # ── 컨디션 스코어 ───────────────────────────────────────────────────────
    try:
        from condition_score import get_today_score
        score = get_today_score(user_id)
        if score.sleep_hours > 0:
            parts.append(
                f"어제 {score.sleep_hours:.1f}시간 주무셨고, "
                f"오늘 컨디션은 {score.total}점({score.label})이에요. {score.emoji}"
            )
        else:
            parts.append(f"오늘 컨디션 스코어는 {score.total}점이에요.")
    except Exception:
        pass

    # ── 날씨 ────────────────────────────────────────────────────────────────
    try:
        from weather_client import get_weather_brief
        weather = get_weather_brief(hours_ahead=2)
        if weather:
            parts.append(weather)
    except Exception:
        pass

    # ── 오늘 일정 ───────────────────────────────────────────────────────────
    try:
        from db.calendar import list_events, format_events_for_gpt
        events = list_events(
            user_id=user_id,
            start_date=f"{today}T00:00:00",
            end_date=f"{today}T23:59:59",
        )
        if events:
            # 시간순 정렬, 완료 제외
            upcoming = sorted(
                [e for e in events if not e.get("is_completed")],
                key=lambda e: e.get("start_at", ""),
            )
            if upcoming:
                count = len(upcoming)
                first = upcoming[0]
                try:
                    first_dt = datetime.fromisoformat(first["start_at"])
                    h, m = first_dt.hour, first_dt.minute
                    ampm = "오전" if h < 12 else "오후"
                    h12 = h % 12 or 12
                    time_str = f"{ampm} {h12}시" + (f" {m}분" if m else "")
                    parts.append(
                        f"오늘 일정은 {count}개예요. "
                        f"첫 번째는 {time_str}에 '{first['title']}'이에요."
                    )
                except Exception:
                    parts.append(f"오늘 일정 {count}개가 있어요.")
            else:
                parts.append("오늘 예정된 일정이 없어요. 자유롭게 쓰셔도 돼요.")
        else:
            parts.append("오늘 일정이 없어요.")
    except Exception:
        pass

    # ── 할일 ────────────────────────────────────────────────────────────────
    try:
        from db.calendar import list_tasks
        tasks = list_tasks(user_id=user_id, include_completed=False)
        if tasks:
            # 우선순위 높은 순 정렬
            top = sorted(tasks, key=lambda t: -(t.get("priority") or 1))[:3]
            task_titles = ", ".join(f"'{t['title']}'" for t in top)
            parts.append(f"할일 {len(tasks)}개 중 오늘 중요한 건 {task_titles} 정도예요.")
    except Exception:
        pass

    # ── 루틴 제안 ──────────────────────────────────────────────────────────
    try:
        from routine_learner import RoutineLearner
        learner = RoutineLearner(user_id=user_id)
        suggestion = learner.get_suggestions_text()
        if suggestion:
            parts.append(suggestion)
    except Exception:
        pass

    # ── 컨디션 기반 조언 ────────────────────────────────────────────────────
    try:
        from condition_score import get_today_score
        score = get_today_score(user_id)
        if score.total < 50:
            parts.append(score.advice)
        elif score.water_cups < 2:
            parts.append("오늘 물 아직 안 마셨죠? 일어나면 먼저 물 한 잔 마시는 거 추천해요.")
    except Exception:
        pass

    return " ".join(parts)


def speak_briefing(text: str) -> None:
    """브리핑을 TTS로 재생"""
    try:
        from config import USE_LOCAL_TTS, LOCAL_TTS_VOICE, OUTPUT_DEVICE, TTS_ENABLED
        if not TTS_ENABLED:
            print(text)
            return
        if USE_LOCAL_TTS:
            import local_tts
            local_tts.speak(text, voice=LOCAL_TTS_VOICE, output_device=OUTPUT_DEVICE)
        else:
            # OpenAI TTS 필요 시 직접 호출하지 않고 출력만 (호출자가 처리)
            print(f"[브리핑]\n{text}")
    except Exception:
        print(text)


def run_morning_briefing(
    client=None,
    user_id: str = "default",
    use_tts: bool = True,
) -> str:
    """
    jarvis_watch.py on_wake_up 콜백에서 호출.
    브리핑 텍스트 생성 + TTS 재생 후 텍스트 반환.

    Parameters
    ----------
    client  : OpenAI client (USE_LOCAL_TTS=False일 때 필요)
    use_tts : TTS 재생 여부
    """
    text = generate_briefing(user_id=user_id)

    if use_tts:
        try:
            from config import USE_LOCAL_TTS, LOCAL_TTS_VOICE, OUTPUT_DEVICE
            if USE_LOCAL_TTS:
                import local_tts
                local_tts.speak(text, voice=LOCAL_TTS_VOICE, output_device=OUTPUT_DEVICE)
            elif client is not None:
                from voice_assistant import speak_tts
                speak_tts(client, text)
            else:
                print(text)
        except Exception:
            print(text)

    return text


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="JARVIS 아침 브리핑")
    parser.add_argument("--speak", action="store_true", help="TTS 재생")
    args = parser.parse_args()

    briefing = generate_briefing()
    print("=" * 50)
    print(briefing)
    print("=" * 50)

    if args.speak:
        speak_briefing(briefing)
