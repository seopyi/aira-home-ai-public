"""
루틴 스케줄러 — 24시간 백그라운드 스레드.

매 30초마다 due 루틴을 체크하고 시간이 되면:
  1. GPT로 활동별 맞춤 격려 메시지 생성
  2. FCM 푸시 → iOS 알림
  3. TTS → 로컬 스피커 발화 (설정된 경우)
"""
from __future__ import annotations

import logging
import os
import threading
from datetime import datetime

logger = logging.getLogger("routine_scheduler")

_thread: threading.Thread | None = None
_stop = threading.Event()


# ─────────────────────────────────────────────
# 격려 메시지 생성
# ─────────────────────────────────────────────

def _make_encouragement(title: str) -> str:
    try:
        now = datetime.now()
        hour = now.hour
        time_label = (
            "새벽" if hour < 6 else
            "아침" if hour < 12 else
            "점심" if hour < 14 else
            "오후" if hour < 18 else
            "저녁" if hour < 22 else "밤"
        )

        # 로컬 LLM(Ollama) 우선, 없으면 OpenAI — 격려 문구는 로컬 모델로 충분
        from .assistant_service import _chat_backend
        client, model, _is_local = _chat_backend()
        if client is None:
            raise ValueError("no chat backend")

        resp = client.chat.completions.create(
            model=model,
            messages=[{
                "role": "system",
                "content": (
                    "너는 ARIA야. 사용자의 루틴 시간을 알려주는 짧은 격려 메시지를 생성해."
                    " 1~2문장, 해요체, 따뜻하고 가볍게, 이모지 1개 포함."
                    " 불필요한 서두 없이 바로 핵심만."
                ),
            }, {
                "role": "user",
                "content": f"지금 {time_label} {now.hour}시예요. 사용자의 '{title}' 루틴 시간이 됐어요.",
            }],
            max_tokens=80,
            temperature=0.9,
        )
        return (resp.choices[0].message.content or "").strip()
    except Exception:
        return f"{title} 시간이에요! 오늘도 화이팅! 💪"


# ─────────────────────────────────────────────
# 루틴 트리거
# ─────────────────────────────────────────────

def _notify(user_id: str, push_title: str, message: str, chat_label: str) -> None:
    """FCM 푸시 + 로컬 TTS + 채팅 기록 공통 발송."""
    try:
        from bootstrap import ensure_pc_assistant_on_path
        ensure_pc_assistant_on_path()
        from fcm_sender import send_push_to_user
        send_push_to_user(user_id=user_id, title=push_title, body=message)
    except Exception as e:
        logger.warning("FCM 발송 실패: %s", e)

    try:
        from tts_client import deliver_alert
        deliver_alert(message)
    except Exception as e:
        logger.warning("TTS 발화 실패: %s", e)

    try:
        from db.chat_history import save_turn
        save_turn(chat_label, message, user_id=user_id)
    except Exception:
        pass


def _trigger(routine: dict, user_id: str) -> None:
    title = str(routine.get("title") or "루틴")
    logger.info("루틴 트리거: %s (user=%s)", title, user_id)

    message = _make_encouragement(title)
    _notify(user_id, f"⏰ {title} 시간이에요", message, "(루틴 알림)")

    # 완료 추적 시작 — 넛지/스트릭의 기준점
    try:
        from db.routines import log_trigger
        log_trigger(str(routine.get("id")), user_id)
    except Exception:
        logger.debug("루틴 트리거 로깅 실패", exc_info=True)


# ─────────────────────────────────────────────
# 스케줄러 루프
# ─────────────────────────────────────────────

def _loop() -> None:
    logger.info("루틴 스케줄러 시작")
    while not _stop.is_set():
        try:
            _check_all()
        except Exception:
            logger.exception("루틴 체크 오류")
        try:
            _check_nudges()
        except Exception:
            logger.exception("넛지 체크 오류")
        try:
            _maybe_daily_push()
        except Exception:
            logger.exception("데일리 푸시 오류")
        try:
            _maybe_nightly_reflection()
        except Exception:
            logger.exception("야간 반성 오류")
        _stop.wait(30)
    logger.info("루틴 스케줄러 종료")


# ─────────────────────────────────────────────
# 넛지 — 루틴 시간이 지났는데 완료가 안 되면 한 번 더 부드럽게
# ─────────────────────────────────────────────

_NUDGE_AFTER_MIN = int(os.getenv("ROUTINE_NUDGE_MIN", "45"))


def _check_nudges() -> None:
    if _NUDGE_AFTER_MIN <= 0:
        return
    from bootstrap import ensure_pc_assistant_on_path
    ensure_pc_assistant_on_path()
    from db.routines import get_pending_nudges, mark_nudged

    for user_id in _active_user_ids():
        for row in get_pending_nudges(user_id, _NUDGE_AFTER_MIN):
            title = str(row.get("title") or "루틴")
            message = (
                f"아직 '{title}' 못 하셨죠? 괜찮아요 — "
                f"지금이라도 10분만 해보면 오늘 루틴은 지킨 거예요. 💪"
            )
            _notify(user_id, f"🔔 {title}, 잊지 않으셨죠?", message, "(루틴 넛지)")
            mark_nudged(str(row["log_id"]))
            logger.info("넛지 발송: %s (user=%s)", title, user_id)


# ─────────────────────────────────────────────
# 아침 브리핑 / 저녁 리뷰 자동 발송
# ─────────────────────────────────────────────

_MORNING_TIME = os.getenv("MORNING_BRIEFING_TIME", "08:30").strip()
_EVENING_TIME = os.getenv("EVENING_REVIEW_TIME", "22:30").strip()


def _daily_marker_path(name: str):
    from bootstrap import ensure_pc_assistant_on_path
    ensure_pc_assistant_on_path()
    from app_runtime import data_dir
    return data_dir() / f"last_{name}.txt"


def _should_send_daily(name: str, configured_time: str) -> bool:
    """설정 시각이 지났고 오늘 아직 안 보냈으면 True (마커 기록까지 수행)."""
    if not configured_time:
        return False
    now = datetime.now()
    if now.strftime("%H:%M") < configured_time:
        return False
    marker = _daily_marker_path(name)
    today = now.strftime("%Y-%m-%d")
    try:
        if marker.exists() and marker.read_text(encoding="utf-8").strip() == today:
            return False
        marker.write_text(today, encoding="utf-8")
        return True
    except Exception:
        return False


def _routine_summary_line(user_id: str, date_str: str | None = None) -> str:
    try:
        from db.routines import get_status
        status = get_status(user_id, date_str)
    except Exception:
        return ""
    if not status:
        return ""
    done = [s for s in status if s["done"]]
    parts = []
    for s in status:
        mark = "✅" if s["done"] else "⬜"
        streak = f" ({s['streak']}일 연속)" if s["done"] and s["streak"] >= 2 else ""
        parts.append(f"{mark} {s['title']}{streak}")
    return f"루틴 {len(done)}/{len(status)} 완료 — " + " · ".join(parts)


def _maybe_daily_push() -> None:
    from bootstrap import ensure_pc_assistant_on_path
    ensure_pc_assistant_on_path()

    # 아침 브리핑: 오늘 일정 + 어제 루틴 성과
    if _should_send_daily("morning_briefing", _MORNING_TIME):
        for user_id in _active_user_ids():
            try:
                from .agenda_service import build_today_briefing_text
                briefing = build_today_briefing_text(user_id=user_id)
            except Exception:
                briefing = ""
            from datetime import timedelta
            yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
            y_line = _routine_summary_line(user_id, yesterday)
            message = briefing or "오늘도 좋은 하루 보내요!"
            if y_line:
                message += f"\n\n어제 {y_line}"
            _notify(user_id, "🌅 아침 브리핑", message, "(아침 브리핑)")
            logger.info("아침 브리핑 발송 (user=%s)", user_id)

    # 저녁 리뷰: 오늘 루틴 결산
    if _should_send_daily("evening_review", _EVENING_TIME):
        for user_id in _active_user_ids():
            line = _routine_summary_line(user_id)
            if not line:
                continue
            done_all = "⬜" not in line
            closing = "완벽한 하루였어요! 🎉" if done_all else "내일은 남은 것도 같이 채워봐요."
            _notify(user_id, "🌙 오늘 하루 결산", f"오늘 {line}\n{closing}", "(저녁 리뷰)")
            logger.info("저녁 리뷰 발송 (user=%s)", user_id)


# ─────────────────────────────────────────────
# 야간 반성 — 하루 대화에서 오래 기억할 사실을 추출해 장기 기억으로
# ─────────────────────────────────────────────

_REFLECTION_HOUR = int(os.getenv("REFLECTION_HOUR", "3"))


def _reflection_marker_path():
    from bootstrap import ensure_pc_assistant_on_path
    ensure_pc_assistant_on_path()
    from app_runtime import data_dir
    return data_dir() / "last_reflection.txt"


def _maybe_nightly_reflection() -> None:
    """매일 REFLECTION_HOUR시에 어제 대화를 요약해 장기 기억으로 저장 (하루 1회)."""
    now = datetime.now()
    if now.hour != _REFLECTION_HOUR:
        return
    marker = _reflection_marker_path()
    today = now.strftime("%Y-%m-%d")
    try:
        if marker.exists() and marker.read_text(encoding="utf-8").strip() == today:
            return
    except Exception:
        pass

    from bootstrap import ensure_pc_assistant_on_path
    ensure_pc_assistant_on_path()

    for user_id in set(_active_user_ids()) | {"default"}:
        try:
            _reflect_user(user_id)
        except Exception:
            logger.exception("반성 실패: user=%s", user_id)

    try:
        marker.write_text(today, encoding="utf-8")
    except Exception:
        pass


def _reflect_user(user_id: str) -> None:
    from db.chat_history import load_recent_with_timestamps
    rows = load_recent_with_timestamps(user_id=user_id, days=1, max_rows=120)
    if len(rows) < 6:  # 대화가 거의 없던 날은 스킵
        return

    convo = "\n".join(
        f"{'사용자' if r.get('role') == 'user' else 'ARIA'}: {str(r.get('content') or '')[:200]}"
        for r in rows
    )

    from .assistant_service import _chat_backend
    client, model, _is_local = _chat_backend()
    if client is None:
        return

    resp = client.chat.completions.create(
        model=model,
        messages=[{
            "role": "system",
            "content": (
                "아래는 사용자와 AI 비서의 어제 대화 기록이다. "
                "사용자에 대해 오래 기억할 가치가 있는 사실만 골라 최대 5줄로 출력해. "
                "형식: category|key|value (한 줄에 하나). "
                "category는 preference, fact, habit, health, goal, relationship 중 하나. "
                "일회성 잡담·이미 뻔한 내용은 제외. 기억할 게 없으면 NONE만 출력."
            ),
        }, {"role": "user", "content": convo[:6000]}],
        max_tokens=300,
        temperature=0.2,
    )
    raw = str(resp.choices[0].message.content or "").strip()
    if not raw or raw.upper().startswith("NONE"):
        return

    from db.user_memory import save_memory
    saved = 0
    for line in raw.splitlines():
        parts = [p.strip() for p in line.split("|")]
        if len(parts) == 3 and parts[1] and parts[2]:
            save_memory(user_id, parts[0], parts[1], parts[2], source="nightly_reflection")
            saved += 1
    if saved:
        logger.info("야간 반성: user=%s 기억 %d개 저장", user_id, saved)


def _check_all() -> None:
    from bootstrap import ensure_pc_assistant_on_path
    ensure_pc_assistant_on_path()

    from db.routines import get_due_routines, mark_triggered

    # 현재는 default 유저만 — 나중에 multi-user 확장 가능
    user_ids = _active_user_ids()
    for user_id in user_ids:
        try:
            due = get_due_routines(user_id)
            for r in due:
                _trigger(r, user_id)
                mark_triggered(r["id"])
        except Exception:
            logger.exception("user=%s 루틴 처리 오류", user_id)


def _active_user_ids() -> list[str]:
    try:
        from bootstrap import ensure_pc_assistant_on_path
        ensure_pc_assistant_on_path()
        from db.connection import get_conn
        conn = get_conn()
        cur = conn.execute("SELECT DISTINCT user_id FROM daily_routines WHERE enabled = 1")
        ids = [r[0] for r in cur.fetchall()]
        conn.close()
        return ids or ["default"]
    except Exception:
        return ["default"]


# ─────────────────────────────────────────────
# 공개 API
# ─────────────────────────────────────────────

def start() -> None:
    global _thread
    if _thread and _thread.is_alive():
        logger.info("루틴 스케줄러 이미 실행 중")
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, daemon=True, name="routine-scheduler")
    _thread.start()


def stop() -> None:
    _stop.set()


def is_alive() -> bool:
    return bool(_thread and _thread.is_alive())
