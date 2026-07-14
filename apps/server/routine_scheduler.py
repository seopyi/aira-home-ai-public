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

def _trigger(routine: dict, user_id: str) -> None:
    title = str(routine.get("title") or "루틴")
    logger.info("루틴 트리거: %s (user=%s)", title, user_id)

    message = _make_encouragement(title)

    # FCM 푸시
    try:
        from bootstrap import ensure_pc_assistant_on_path
        ensure_pc_assistant_on_path()
        from fcm_sender import send_push_to_user
        send_push_to_user(
            user_id=user_id,
            title=f"⏰ {title} 시간이에요",
            body=message,
        )
        logger.info("FCM 발송 완료: %s", title)
    except Exception as e:
        logger.warning("FCM 발송 실패: %s", e)

    # TTS 로컬 발화
    try:
        from tts_client import deliver_alert
        deliver_alert(message)
    except Exception as e:
        logger.warning("TTS 발화 실패: %s", e)

    # 채팅 히스토리에도 기록 (iOS 대화창에서 볼 수 있게)
    try:
        from db.chat_history import save_turn
        save_turn("(루틴 알림)", message, user_id=user_id)
    except Exception:
        pass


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
            _maybe_nightly_reflection()
        except Exception:
            logger.exception("야간 반성 오류")
        _stop.wait(30)
    logger.info("루틴 스케줄러 종료")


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
