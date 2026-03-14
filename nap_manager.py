"""
JARVIS 스마트 낮잠 관리자

카메라로 누운 것이 감지되면 일정 DB를 확인하여:
  - 중요 일정 있음 → 안전한 낮잠 시간 계산 후 타이머 설정
  - 일정 없음      → 자유롭게 자게 둠

깨우기 흐름:
  잠든 것 감지
      ↓
  3시간 내 일정 확인
      ├─ 없음 → "편히 쉬세요" 한마디만
      └─ 있음 → 안전 낮잠 시간 계산
                  ├─ 5분 이하 남음 → 즉시 경고
                  └─ 여유 있음 → X분 후 깨우기 타이머
                                        ↓ 타이머 만료
                                    TTS 알람 (최대 3회, 3분 간격 재알림)
                                    그래도 안 일어나면 볼륨/강도 높임
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Optional

logger = logging.getLogger("nap_manager")

# 일정 준비 시간 (기본 30분) - 일정 시작 전 이 시간만큼 여유를 둠
DEFAULT_PREP_MINUTES = 30
# 낮잠 최대 허용 시간 (기본 30분) - 과수면 방지
MAX_NAP_MINUTES = 30
# 깨우기 재시도 간격 (초)
WAKE_RETRY_INTERVAL = 180   # 3분
# 최대 재시도 횟수
MAX_WAKE_RETRIES = 3


class NapManager:
    """
    수면 감지 이벤트를 받아 일정 기반 스마트 낮잠 관리를 수행.

    사용 예시
    ---------
    nap = NapManager(speak_fn=speak, client=openai_client)
    # jarvis_watch.py의 on_sleep 콜백에서 호출:
    analyzer.on_sleep = lambda: nap.on_sleep_detected()
    # on_wake_up 콜백에서 타이머 취소:
    analyzer.on_wake_up = lambda secs: nap.on_woke_up(secs)
    """

    def __init__(self, speak_fn, client=None, use_tts: bool = True):
        """
        speak_fn : jarvis_watch.py 의 speak() 함수
        client   : OpenAI 클라이언트 (TTS용)
        use_tts  : TTS 사용 여부
        """
        self._speak = speak_fn
        self._client = client
        self._use_tts = use_tts

        self._wake_timer: Optional[threading.Timer] = None
        self._nap_start: Optional[datetime] = None
        self._scheduled_event: Optional[dict] = None
        self._wake_retries: int = 0
        self._lock = threading.Lock()

    # ── 공개 API ───────────────────────────────────────────────────────────

    def on_sleep_detected(self) -> None:
        """behavior_analyzer의 on_sleep 콜백에서 호출"""
        with self._lock:
            if self._nap_start is not None:
                return  # 이미 낮잠 세션 진행 중
            self._nap_start = datetime.now()
            self._wake_retries = 0

        logger.info("낮잠 감지: %s", self._nap_start.strftime("%H:%M:%S"))

        # 일정 확인은 별도 스레드 (카메라 루프 블로킹 방지)
        threading.Thread(target=self._evaluate_and_schedule, daemon=True).start()

    def on_woke_up(self, sleep_seconds: float) -> None:
        """behavior_analyzer의 on_wake_up 콜백에서 호출 — 타이머 취소"""
        with self._lock:
            self._cancel_timer()
            self._nap_start = None
            self._scheduled_event = None
            self._wake_retries = 0
        logger.info("기상 감지, 낮잠 타이머 취소")

    # ── 내부: 일정 평가 + 타이머 설정 ──────────────────────────────────────

    def _evaluate_and_schedule(self) -> None:
        """3시간 내 일정을 확인하고 깨우기 타이머를 설정"""
        upcoming = self._get_upcoming_events(within_hours=3)
        now = datetime.now()

        if not upcoming:
            # 일정 없음 → 자유롭게
            self._say("편히 쉬세요.")
            logger.info("3시간 내 일정 없음, 자유 낮잠")
            return

        # 가장 가까운 일정 기준으로 계산
        next_event = upcoming[0]
        event_title = next_event.get("title", "일정")

        try:
            event_dt = datetime.fromisoformat(next_event["start_at"])
        except Exception:
            self._say("편히 쉬세요.")
            return

        mins_until = (event_dt - now).total_seconds() / 60

        # 이미 너무 임박 (준비 시간도 없음)
        if mins_until <= DEFAULT_PREP_MINUTES:
            self._say(
                f"잠깐요! {event_title}까지 {mins_until:.0f}분밖에 안 남았어요. "
                f"지금 바로 준비하셔야 할 것 같아요!"
            )
            logger.warning("임박 일정으로 낮잠 불가: %s (%d분 후)", event_title, mins_until)
            with self._lock:
                self._nap_start = None
            return

        # 안전한 낮잠 시간 = 일정까지 남은 시간 - 준비 시간
        safe_minutes = mins_until - DEFAULT_PREP_MINUTES
        nap_minutes = min(safe_minutes, MAX_NAP_MINUTES)
        nap_minutes = max(nap_minutes, 5)  # 최소 5분은 보장

        # 시간 표현 만들기
        event_time_str = event_dt.strftime("%H시 %M분") if event_dt.minute else event_dt.strftime("%H시")
        nap_str = f"{nap_minutes:.0f}분"

        self._say(
            f"잠드셨나요? {event_time_str}에 {event_title}이 있어요. "
            f"{nap_str} 후에 깨워드릴게요."
        )
        logger.info(
            "낮잠 타이머 설정: %s분 후 기상 (일정: %s @ %s)",
            nap_minutes, event_title, event_time_str
        )

        with self._lock:
            self._scheduled_event = next_event
            self._cancel_timer()
            self._wake_timer = threading.Timer(
                nap_minutes * 60,
                self._trigger_wake_alarm,
                args=[next_event, 1],
            )
            self._wake_timer.daemon = True
            self._wake_timer.start()

    def _trigger_wake_alarm(self, event: dict, attempt: int) -> None:
        """깨우기 알람 — 일어나지 않으면 재시도"""
        with self._lock:
            if self._nap_start is None:
                # 이미 일어났음
                return

        event_title = event.get("title", "일정")
        try:
            event_dt = datetime.fromisoformat(event["start_at"])
            mins_left = max(0, (event_dt - datetime.now()).total_seconds() / 60)
            time_str = f"{mins_left:.0f}분"
        except Exception:
            time_str = "곧"

        # 시도 횟수에 따라 멘트 강도 높이기
        if attempt == 1:
            msg = (
                f"일어나실 시간이에요! "
                f"{event_title}까지 {time_str} 남았어요."
            )
        elif attempt == 2:
            msg = (
                f"아직 주무시나요? {event_title}가 {time_str} 후예요. "
                f"지금 일어나셔야 해요!"
            )
        else:
            msg = (
                f"마지막 알람이에요! {event_title} 놓치기 전에 지금 당장 일어나세요!"
            )

        self._say(msg)
        logger.warning("깨우기 알람 %d회: %s", attempt, msg)

        if attempt < MAX_WAKE_RETRIES:
            with self._lock:
                if self._nap_start is None:
                    return  # 그 사이에 일어남
                self._wake_timer = threading.Timer(
                    WAKE_RETRY_INTERVAL,
                    self._trigger_wake_alarm,
                    args=[event, attempt + 1],
                )
                self._wake_timer.daemon = True
                self._wake_timer.start()
        else:
            logger.error("최대 재시도 횟수 초과 — 사용자가 일정을 놓칠 수 있음")

    # ── 내부: 일정 조회 ─────────────────────────────────────────────────────

    @staticmethod
    def _get_upcoming_events(within_hours: int = 3) -> list[dict]:
        """지금부터 N시간 내 완료되지 않은 일정 조회 (시작 시각 오름차순)"""
        try:
            from db.calendar import list_events
            now = datetime.now()
            end = now + timedelta(hours=within_hours)
            events = list_events(
                start_date=now.isoformat(),
                end_date=end.isoformat(),
            )
            # 시작 시각 기준 정렬
            return sorted(events, key=lambda e: e.get("start_at", ""))
        except Exception:
            logger.exception("일정 조회 실패")
            return []

    # ── 내부: 타이머/TTS 헬퍼 ──────────────────────────────────────────────

    def _cancel_timer(self) -> None:
        """진행 중인 타이머 취소 (이미 _lock 보유 상태에서 호출)"""
        if self._wake_timer is not None:
            self._wake_timer.cancel()
            self._wake_timer = None

    def _say(self, text: str) -> None:
        """TTS 발화"""
        try:
            self._speak(text, self._client, self._use_tts)
        except Exception:
            logger.exception("TTS 발화 실패: %s", text)
