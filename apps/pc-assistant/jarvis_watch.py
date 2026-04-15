"""
JARVIS Watch - 행동 감지 + 음성 비서 통합 실행기

카메라로 사용자 행동을 실시간 분석하여 자비스처럼 반응한다.

이벤트 목록:
  - 기상 감지 → 아침 인사 + 오늘 일정 브리핑
  - 취침 감지 → "잘 자요" + 수면 시간 알림
  - 30분 앉아있음 → 스트레칭 권유
  - 자세 나쁨 → 자세 교정 알림
  - 자리 비움 1시간 → 근황 체크

실행:
  python jarvis_watch.py [--no-tts] [--camera 0] [--show]

옵션:
  --no-tts     : TTS 없이 터미널 출력만
  --camera N   : 카메라 번호 또는 RTSP URL (기본 0)
  --show       : 카메라 미리보기 창 표시
  --interval N : 분석 간격 프레임 수 (기본 5, 높을수록 CPU 절약)
"""

from __future__ import annotations

import argparse
import enum
import io
import logging
import os
import sys
import time
import threading
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
from dotenv import load_dotenv

load_dotenv()

from behavior_analyzer import BehaviorAnalyzer, BehaviorState
from db.sleep_log import start_sleep, end_sleep, get_open_session
from face_recognizer import FaceRecognizer
from nap_manager import NapManager
from config import (
    RTSP_CAMERA_URL,
    TTS_ENABLED,
    TTS_MODEL,
    TTS_VOICE,
    OUTPUT_DEVICE,
    TTS1_USD_PER_1K_CHAR,
    USE_LOCAL_TTS,
    LOCAL_TTS_VOICE,
)

# ── 지연 임포트 (선택적 모듈) ──────────────────────────────────────────────
try:
    from morning_briefing import run_morning_briefing as _run_morning_briefing
    _HAS_BRIEFING = True
except ImportError:
    _HAS_BRIEFING = False

try:
    from tapo_controller import get_controller as _get_tapo
    _HAS_TAPO = True
except ImportError:
    _HAS_TAPO = False

try:
    from fcm_sender import FCMSender as _FCMSender
    _fcm = _FCMSender()
    _HAS_FCM = True
except Exception:
    _fcm = None
    _HAS_FCM = False

# ────────────────────────────────────────────────────────────────────────────
# 로깅
# ────────────────────────────────────────────────────────────────────────────

_log_dir = Path(__file__).parent / "logs"
_log_dir.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(_log_dir / "jarvis_watch.log", encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("jarvis_watch")


# ────────────────────────────────────────────────────────────────────────────
# TTS 헬퍼
# ────────────────────────────────────────────────────────────────────────────

_tts_lock = threading.Lock()  # TTS는 동시에 하나만

def speak(text: str, client=None, use_tts: bool = True) -> None:
    """
    텍스트를 TTS로 읽거나 터미널에 출력.
    client가 None이거나 use_tts=False면 터미널 출력만.
    """
    now_str = datetime.now().strftime("%H:%M:%S")
    print(f"\n[JARVIS {now_str}] {text}\n")
    logger.info("JARVIS: %s", text)

    if not use_tts:
        return

    def _tts():
        with _tts_lock:
            # 1) 로컬 TTS (edge-tts) 우선 시도
            if USE_LOCAL_TTS:
                try:
                    import local_tts
                    if local_tts.speak(text, voice=LOCAL_TTS_VOICE, output_device=OUTPUT_DEVICE):
                        return
                except Exception as e:
                    logger.warning("로컬 TTS 실패 → OpenAI 폴백: %s", e)

            # 2) OpenAI TTS 폴백
            if client is None:
                return
            try:
                import sounddevice as sd
                import soundfile as sf

                chars = len(text or "")
                usd = (chars / 1000.0) * TTS1_USD_PER_1K_CHAR
                logger.info("TTS API: chars=%d, usd=%.6f", chars, usd)

                resp = client.audio.speech.create(
                    model=TTS_MODEL,
                    voice=TTS_VOICE,
                    input=text,
                    response_format="wav",
                )
                audio_bytes = resp.read()
                data, sr = sf.read(io.BytesIO(audio_bytes), dtype="float32")
                sd.play(data, sr, device=OUTPUT_DEVICE)
                sd.wait()
            except Exception as e:
                logger.error("TTS 오류: %s", e)

    threading.Thread(target=_tts, daemon=True).start()


# ────────────────────────────────────────────────────────────────────────────
# 일정 브리핑 (DB에서 오늘 일정 조회)
# ────────────────────────────────────────────────────────────────────────────

def get_today_brief() -> str:
    """오늘 일정/할일 요약 텍스트 반환"""
    try:
        from db.calendar import list_events, list_tasks, format_events_for_gpt, format_tasks_for_gpt
        today = datetime.now().strftime("%Y-%m-%d")
        events = list_events(today)
        tasks  = list_tasks()

        parts = []
        if events:
            parts.append(f"오늘 일정이 {len(events)}개 있습니다. " + format_events_for_gpt(events))
        if tasks:
            pending = [t for t in tasks if not t.get("done")]
            if pending:
                parts.append(f"완료하지 않은 할일이 {len(pending)}개 있습니다.")

        if not parts:
            return "오늘은 특별한 일정이 없습니다."
        return " ".join(parts)
    except Exception as e:
        logger.warning("일정 조회 실패: %s", e)
        return ""


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except Exception:
        return None


def _format_time_for_voice(dt: datetime) -> str:
    period = "오전" if dt.hour < 12 else "오후"
    hour = dt.hour % 12 or 12
    if dt.minute:
        return f"{period} {hour}시 {dt.minute}분"
    return f"{period} {hour}시"


def get_today_brief() -> str:
    """오늘 남은 일정과 할 일을 짧게 요약한다."""
    try:
        from db.calendar import list_events, list_tasks

        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        events = list_events(
            start_date=f"{today}T00:00:00",
            end_date=f"{today}T23:59:59",
        )
        tasks = list_tasks(include_completed=False)

        parts = []
        remaining_events = [
            event for event in events
            if (_parse_iso_datetime(event.get("end_at")) or _parse_iso_datetime(event.get("start_at")) or now) >= now
        ]
        if remaining_events:
            first_event = remaining_events[0]
            start_at = _parse_iso_datetime(first_event.get("start_at"))
            title = first_event.get("title") or "일정"
            if start_at:
                parts.append(f"오늘 남은 일정 중 가장 가까운 건 {_format_time_for_voice(start_at)} '{title}'이에요.")
            else:
                parts.append(f"오늘 남은 일정은 {len(remaining_events)}개 있어요.")
        elif events:
            parts.append("오늘 남은 일정은 없어요.")

        if tasks:
            top_titles = ", ".join(
                f"'{task.get('title') or '할 일'}'"
                for task in tasks[:2]
            )
            if top_titles:
                parts.append(f"끝나지 않은 할 일은 {len(tasks)}개예요. 우선 {top_titles} 정도가 남아 있어요.")
            else:
                parts.append(f"끝나지 않은 할 일은 {len(tasks)}개예요.")

        if not parts:
            return "오늘은 급한 일정이 없어요."
        return " ".join(parts)
    except Exception as e:
        logger.warning("오늘 요약 조회 실패: %s", e)
        return ""


def build_home_checkin_summary() -> str:
    """귀가 직후 들려줄 짧은 체크인 멘트."""
    try:
        from db.calendar import list_events, list_tasks

        now = datetime.now()
        today = now.strftime("%Y-%m-%d")
        events = list_events(
            start_date=f"{today}T00:00:00",
            end_date=f"{today}T23:59:59",
        )
        tasks = list_tasks(include_completed=False)

        ongoing_event = None
        upcoming_event = None
        for event in events:
            start_at = _parse_iso_datetime(event.get("start_at"))
            end_at = _parse_iso_datetime(event.get("end_at")) or start_at
            if not start_at:
                continue
            if end_at and start_at <= now <= end_at:
                ongoing_event = event
                break
            if start_at > now:
                upcoming_event = event
                break

        parts = []
        if ongoing_event is not None:
            title = ongoing_event.get("title") or "일정"
            parts.append(f"지금은 '{title}' 일정 시간이에요.")
        elif upcoming_event is not None:
            start_at = _parse_iso_datetime(upcoming_event.get("start_at"))
            title = upcoming_event.get("title") or "일정"
            if start_at:
                parts.append(f"다음 일정은 {_format_time_for_voice(start_at)} '{title}'이에요.")
        else:
            parts.append("지금 남은 일정은 없어요.")

        overdue_tasks = []
        due_today_tasks = []
        for task in tasks:
            due_at = _parse_iso_datetime(task.get("due_at"))
            if due_at is None:
                continue
            if due_at < now:
                overdue_tasks.append(task)
            elif due_at.date() == now.date():
                due_today_tasks.append(task)

        if overdue_tasks:
            parts.append(f"밀린 할 일은 {len(overdue_tasks)}개 있어요.")
        elif due_today_tasks:
            parts.append(f"오늘 안에 챙길 할 일은 {len(due_today_tasks)}개 남아 있어요.")
        elif tasks:
            parts.append(f"남은 할 일은 {len(tasks)}개예요.")
        else:
            parts.append("급한 할 일은 없어요.")

        return " ".join(parts)
    except Exception as e:
        logger.warning("귀가 체크인 생성 실패: %s", e)
        return "지금 급한 일정은 없어요. 잠깐 쉬셔도 돼요."


class HomeAwayMode(enum.Enum):
    HOME = "재택"
    AWAY = "외출"


def _draw_stranger_notice(frame: np.ndarray):
    """모르는 사람이 감지됐을 때 화면에 표시"""
    cv2.putText(
        frame,
        "FACE NOT RECOGNIZED",
        (10, 35),
        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 50, 220), 2,
    )


def _draw_away_mode(frame: np.ndarray):
    """외출 모드 중 화면에 표시"""
    cv2.putText(
        frame,
        "AWAY MODE - MONITORING",
        (10, 35),
        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 165, 255), 2,
    )


# ────────────────────────────────────────────────────────────────────────────
# 메인 감시 클래스
# ────────────────────────────────────────────────────────────────────────────

class JarvisWatch:
    """
    카메라 루프를 돌리면서 BehaviorAnalyzer와 TTS를 통합 관리.
    """

    GREETINGS_BY_HOUR = {
        range(5, 12): "좋은 아침이에요!",
        range(12, 18): "좋은 오후예요!",
        range(18, 22): "좋은 저녁이에요!",
    }

    def __init__(
        self,
        camera_src=0,
        use_tts: bool = True,
        show_preview: bool = True,
        frame_interval: int = 5,
        sitting_alert_min: float = 30.0,
        posture_threshold: float = 50.0,
        away_alert_min: float = 60.0,
        face_recognition: bool = True,
    ):
        self._camera_src = camera_src
        self._use_tts = use_tts
        self._show_preview = show_preview
        self._frame_interval = frame_interval
        self._client = None

        if use_tts:
            api_key = os.getenv("OPENAI_API_KEY")
            if api_key:
                from openai import OpenAI
                self._client = OpenAI(api_key=api_key)
            else:
                logger.warning("OPENAI_API_KEY 없음 → TTS 비활성화")
                self._use_tts = False

        # 얼굴 인식기 초기화
        self._face_recognizer: FaceRecognizer | None = None
        if face_recognition:
            self._face_recognizer = FaceRecognizer()
            if not self._face_recognizer.is_registered:
                logger.warning(
                    "등록된 얼굴 없음 → 얼굴 인식 비활성. "
                    "먼저 python face_registrar.py 를 실행하세요."
                )
                self._face_recognizer = None
            else:
                logger.info("얼굴 인식 활성: name=%s", self._face_recognizer.name)

        # 얼굴 인식 관련 상태
        self._face_confirmed = False          # 현재 프레임에서 본인 확인됐는지
        self._face_check_interval = 10        # N 프레임마다 얼굴 인식 실행
        self._last_face_result = None         # 마지막 인식 결과 캐시

        # 재택/외출 모드
        self._mode = HomeAwayMode.HOME
        self._last_owner_seen_at: datetime | None = None   # 마지막으로 주인 얼굴을 본 시각
        self._away_after_minutes: float = away_alert_min   # 이 시간 이상 미감지 → 외출 모드 전환
        self._intruder_alerted = False                     # 이번 외출 세션에서 침입자 경고 발송 여부
        self._mode_check_interval = 60                     # N 프레임마다 모드 전환 체크

        # 현재 진행 중인 수면 세션 ID (취침→기상 대응용)
        self._sleep_log_id: str | None = None
        # 앱 재시작 시 이전에 열린 세션 이어받기
        open_session = get_open_session()
        if open_session:
            self._sleep_log_id = open_session["id"]
            logger.info("이전 수면 세션 이어받음: id=%s, sleep_at=%s",
                        open_session["id"], open_session["sleep_at"])

        # 낮잠 관리자 초기화
        self._nap_manager = NapManager(
            speak_fn=speak,
            client=self._client,
            use_tts=self._use_tts,
        )

        # 행동 분석기 초기화
        self._analyzer = BehaviorAnalyzer(
            sitting_alert_minutes=sitting_alert_min,
            posture_alert_threshold=posture_threshold,
            away_alert_minutes=away_alert_min,
            sleep_confirm_seconds=30.0,
            wake_confirm_seconds=10.0,
        )
        self._setup_callbacks()

        logger.info(
            "JarvisWatch 초기화 완료 | camera=%r | tts=%s | preview=%s",
            camera_src, self._use_tts, show_preview
        )

    # ── 콜백 연결 ─────────────────────────────────────────────────────────

    def _setup_callbacks(self):
        def _on_wake_up(sleep_seconds: float):
            """기상 감지 → DB 기상 기록 + 아침 인사 + 일정 브리핑"""
            # DB 기상 기록
            actual_minutes: int | None = None
            if self._sleep_log_id:
                try:
                    actual_minutes = end_sleep(self._sleep_log_id)
                    logger.info("수면 기록 완료: log_id=%s, duration=%s분",
                                self._sleep_log_id, actual_minutes)
                except Exception:
                    logger.exception("수면 기록(end_sleep) 저장 실패")
                finally:
                    self._sleep_log_id = None

            # 실제 DB에서 계산한 시간 우선, 없으면 인자값 사용
            duration_min = actual_minutes if actual_minutes is not None else int(sleep_seconds / 60)
            h, m = divmod(duration_min, 60)
            sleep_str = f"{h}시간 {m}분" if h > 0 else f"{m}분"

            hour = datetime.now().hour
            greeting = "좋은 아침이에요!"
            for hr_range, msg in self.GREETINGS_BY_HOUR.items():
                if hour in hr_range:
                    greeting = msg
                    break

            # morning_briefing 모듈이 있으면 풍부한 브리핑, 없으면 기본 브리핑
            if _HAS_BRIEFING:
                try:
                    full_msg = _run_morning_briefing(
                        client=self._client,
                        use_tts=False,  # speak()로 직접 재생
                    )
                except Exception:
                    brief = get_today_brief()
                    full_msg = f"{greeting} {sleep_str} 주무셨네요. {brief}"
            else:
                brief = get_today_brief()
                full_msg = f"{greeting} {sleep_str} 주무셨네요. {brief}"

            speak(full_msg, self._client, self._use_tts)

            # Tapo 기상 모드
            if _HAS_TAPO:
                try:
                    _get_tapo().wake_mode()
                except Exception:
                    pass

            # FCM 기상 푸시
            if _HAS_FCM:
                try:
                    _fcm.wake_detected(sleep_duration_min=duration_min)
                except Exception:
                    pass

            # 낮잠 타이머 취소 (야간 수면으로 기상한 경우도 포함)
            self._nap_manager.on_woke_up(sleep_seconds)

        def _on_sleep():
            """취침 감지 → DB 취침 기록 + 스마트 낮잠 판단"""
            hour = datetime.now().hour
            is_night = hour >= 20 or hour < 6
            note = "야간 수면 감지" if is_night else "낮잠 감지"

            # DB 취침 기록
            try:
                self._sleep_log_id = start_sleep(note=note)
                logger.info("수면 기록 시작: log_id=%s (%s)", self._sleep_log_id, note)
            except Exception:
                logger.exception("수면 기록(start_sleep) 저장 실패")

            if is_night:
                # Tapo 취침 모드 (조용히)
                if _HAS_TAPO:
                    try:
                        _get_tapo().sleep_mode()
                    except Exception:
                        pass
                # FCM 취침 푸시
                if _HAS_FCM:
                    try:
                        _fcm.sleep_detected()
                    except Exception:
                        pass
                speak("잘 자요! 푹 쉬세요.", self._client, self._use_tts)
            else:
                # 낮잠 → NapManager가 일정 확인 후 적절하게 반응
                self._nap_manager.on_sleep_detected()

        def _on_sitting_too_long(minutes: float):
            """장시간 착석 → 스트레칭 권유"""
            messages = [
                f"{minutes:.0f}분째 앉아 계세요. 잠깐 일어나서 스트레칭해 보세요!",
                f"벌써 {minutes:.0f}분이 지났어요. 허리 좀 펴시는 게 어떨까요?",
                "오래 앉아 계셨어요. 물 한 잔 드시면서 잠깐 쉬어가요.",
            ]
            import random
            speak(random.choice(messages), self._client, self._use_tts)
            # FCM 스트레칭 푸시
            if _HAS_FCM:
                try:
                    _fcm.sitting_too_long(int(minutes))
                except Exception:
                    pass

        def _on_posture_bad(score: float):
            """자세 나쁨 → 자세 교정 알림"""
            messages = [
                "자세가 조금 구부정한 것 같아요. 등을 펴봐요!",
                "어깨가 앞으로 쏠린 것 같아요. 등받이에 기대어 바르게 앉아봐요.",
                "목이 앞으로 나온 것 같아요. 화면을 눈높이에 맞춰보세요.",
            ]
            import random
            speak(random.choice(messages), self._client, self._use_tts)
            if _HAS_FCM:
                try:
                    _fcm.posture_bad(score)
                except Exception:
                    pass

        def _on_away_too_long(minutes: float):
            """장시간 자리 비움"""
            speak(f"{minutes:.0f}분째 안 보이시네요. 돌아오시면 말씀해 주세요!", self._client, self._use_tts)

        self._analyzer.on_wake_up         = _on_wake_up
        self._analyzer.on_sleep           = _on_sleep
        self._analyzer.on_sitting_too_long = _on_sitting_too_long
        self._analyzer.on_posture_bad     = _on_posture_bad
        self._analyzer.on_away_too_long   = _on_away_too_long

    # ── 재택/외출 모드 관리 ────────────────────────────────────────────────

    def _on_owner_seen(self):
        """주인 얼굴 확인 시 호출 — 재택 모드로 전환"""
        now = datetime.now()
        was_away = self._mode == HomeAwayMode.AWAY
        self._last_owner_seen_at = now
        self._mode = HomeAwayMode.HOME

        if was_away:
            self._intruder_alerted = False  # 귀가했으므로 경고 플래그 초기화
            hour = now.hour
            if 5 <= hour < 12:
                greeting = "좋은 아침이에요! 돌아오셨네요."
            elif 12 <= hour < 18:
                greeting = "돌아오셨어요! 좋은 오후예요."
            elif 18 <= hour < 22:
                greeting = "어서 오세요! 오늘 하루 어떠셨어요?"
            else:
                greeting = "늦게 들어오셨네요. 피곤하시죠?"
            checkin = build_home_checkin_summary()
            message = f"{greeting} {checkin}".strip()
            speak(message, self._client, self._use_tts)
            logger.info("귀가 감지 → 재택 모드 전환")
            # Tapo 귀가 모드
            if _HAS_TAPO:
                try:
                    _get_tapo().home_mode()
                except Exception:
                    pass

    def _check_mode_transition(self):
        """주기적으로 외출 모드 전환 여부 확인"""
        if self._mode == HomeAwayMode.AWAY:
            return  # 이미 외출 모드
        if self._last_owner_seen_at is None:
            return  # 아직 한 번도 얼굴 확인 안 됨 (초기 상태)

        elapsed = (datetime.now() - self._last_owner_seen_at).total_seconds() / 60
        if elapsed >= self._away_after_minutes:
            self._mode = HomeAwayMode.AWAY
            logger.info("외출 모드 전환 (마지막 감지 %.0f분 전)", elapsed)
            speak(
                "자리를 비우신 것 같아요. 외출 모드로 전환할게요. 안전하게 다녀오세요!",
                self._client,
                self._use_tts,
            )
            # Tapo 외출 모드 (불/플러그 끄기)
            if _HAS_TAPO:
                try:
                    _get_tapo().away_mode()
                except Exception:
                    pass

    def _handle_intruder(self, frame: np.ndarray, face_result):
        """외출 모드 중 모르는 얼굴 감지 시 처리"""
        if self._intruder_alerted:
            return  # 이미 이번 외출 세션에서 경고함

        num_faces = getattr(face_result, "num_faces", 0)
        if num_faces == 0:
            return  # 얼굴 없음 (오탐 방지)

        self._intruder_alerted = True
        logger.warning("외출 중 침입자 감지! 얼굴 수=%d", num_faces)

        # FCM 침입자 경고 푸시 (앱으로 즉시 알림)
        if _HAS_FCM:
            try:
                _fcm.intruder_detected()
            except Exception:
                pass

        # TODO: alert_system.py 연결 시 여기서 AlertSystem.trigger(frame, reason) 호출
        speak(
            "주의! 집에 모르는 사람이 감지됐어요. 확인해 보세요.",
            self._client,
            self._use_tts,
        )

    # ── 카메라 루프 ────────────────────────────────────────────────────────

    def run(self):
        """메인 루프 실행 (KeyboardInterrupt로 종료)"""
        cap = cv2.VideoCapture(self._camera_src)
        if not cap.isOpened():
            logger.error("카메라를 열 수 없습니다: %r", self._camera_src)
            print(f"카메라 {self._camera_src}를 열 수 없습니다.")
            return

        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 30
        logger.info("카메라 열림: %dx%d @ %.1f fps", w, h, fps)

        speak(
            "JARVIS 카메라 감시 시작합니다. 행동을 분석하고 있어요.",
            self._client,
            self._use_tts,
        )

        frame_count = 0
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    logger.warning("프레임 읽기 실패, 재시도...")
                    time.sleep(0.5)
                    continue

                frame_count += 1
                display_frame = frame

                # ── 얼굴 인식 (N 프레임마다) ──────────────────────────────
                if (
                    self._face_recognizer is not None
                    and frame_count % self._face_check_interval == 0
                ):
                    face_result = self._face_recognizer.recognize(frame)
                    self._face_confirmed = face_result.is_me
                    self._last_face_result = face_result
                    display_frame = self._face_recognizer.draw_result(frame, face_result)

                    if face_result.is_me:
                        self._on_owner_seen()
                    elif self._mode == HomeAwayMode.AWAY:
                        # 외출 모드 + 모르는 얼굴 → 침입자 처리
                        self._handle_intruder(display_frame, face_result)

                # ── 모드 전환 체크 (M 프레임마다) ────────────────────────
                if frame_count % self._mode_check_interval == 0:
                    self._check_mode_transition()

                # ── 행동 분석 (N 프레임마다) ─────────────────────────────
                if frame_count % self._frame_interval == 0:
                    if self._mode == HomeAwayMode.AWAY:
                        # 외출 모드: 행동 분석 중단, 모니터링 표시만
                        _draw_away_mode(display_frame)
                    elif self._face_recognizer is None or self._face_confirmed:
                        # 재택 모드 + 본인 확인: 행동 분석 실행
                        result = self._analyzer.process_frame(display_frame)
                        display_frame = result.annotated_frame
                    else:
                        # 재택 모드인데 모르는 사람: 경고 표시
                        _draw_stranger_notice(display_frame)

                if self._show_preview:
                    cv2.imshow("JARVIS - Behavior Watch (Q to quit)", display_frame)
                    key = cv2.waitKey(1) & 0xFF
                    if key == ord("q"):
                        logger.info("사용자가 Q를 눌러 종료.")
                        break

        except KeyboardInterrupt:
            logger.info("KeyboardInterrupt 종료.")
        finally:
            cap.release()
            cv2.destroyAllWindows()
            self._analyzer.release()
            speak("JARVIS 감시 종료합니다.", self._client, self._use_tts)
            logger.info("JarvisWatch 종료.")


# ────────────────────────────────────────────────────────────────────────────
# CLI 진입점
# ────────────────────────────────────────────────────────────────────────────

def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="JARVIS 행동 감시 모듈")
    p.add_argument(
        "--camera",
        default=None,
        help="카메라 번호(0,1,...) 또는 RTSP URL. 미입력 시 config.py 값 사용",
    )
    p.add_argument("--no-tts", action="store_true", help="TTS 비활성화 (터미널 출력만)")
    p.add_argument("--no-face", action="store_true", help="얼굴 인식 비활성화 (face_recognition 미설치 시)")
    p.add_argument("--show", action="store_true", help="카메라 미리보기 창 표시")
    p.add_argument(
        "--interval",
        type=int,
        default=5,
        help="분석 간격 (N 프레임마다 1회 분석, 기본 5)",
    )
    p.add_argument(
        "--sitting-min",
        type=float,
        default=30.0,
        help="착석 경고 기준 분 (기본 30)",
    )
    p.add_argument(
        "--posture-threshold",
        type=float,
        default=50.0,
        help="자세 경고 점수 기준 (기본 50)",
    )
    p.add_argument(
        "--away-min",
        type=float,
        default=60.0,
        help="자리 비움 경고 기준 분 (기본 60)",
    )
    return p.parse_args()


def main():
    args = _parse_args()

    # 카메라 소스 결정
    camera_src = args.camera
    if camera_src is None:
        camera_src = RTSP_CAMERA_URL or 0
    elif camera_src.isdigit():
        camera_src = int(camera_src)

    watcher = JarvisWatch(
        camera_src=camera_src,
        use_tts=not args.no_tts and TTS_ENABLED,
        show_preview=args.show,
        frame_interval=args.interval,
        sitting_alert_min=args.sitting_min,
        posture_threshold=args.posture_threshold,
        away_alert_min=args.away_min,
        face_recognition=not args.no_face,
    )
    watcher.run()


if __name__ == "__main__":
    main()
