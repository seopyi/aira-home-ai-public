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
import io
import logging
import os
import sys
import time
import threading
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from dotenv import load_dotenv

load_dotenv()

from behavior_analyzer import BehaviorAnalyzer, BehaviorState
from db.sleep_log import start_sleep, end_sleep, get_open_session
from config import (
    RTSP_CAMERA_URL,
    TTS_ENABLED,
    TTS_MODEL,
    TTS_VOICE,
    OUTPUT_DEVICE,
    TTS1_USD_PER_1K_CHAR,
)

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

    if not use_tts or client is None:
        return

    def _tts():
        with _tts_lock:
            try:
                import sounddevice as sd
                import soundfile as sf

                chars = len(text or "")
                usd = (chars / 1000.0) * TTS1_USD_PER_1K_CHAR
                logger.info("TTS: chars=%d, usd=%.6f", chars, usd)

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

        # 현재 진행 중인 수면 세션 ID (취침→기상 대응용)
        self._sleep_log_id: str | None = None
        # 앱 재시작 시 이전에 열린 세션 이어받기
        open_session = get_open_session()
        if open_session:
            self._sleep_log_id = open_session["id"]
            logger.info("이전 수면 세션 이어받음: id=%s, sleep_at=%s",
                        open_session["id"], open_session["sleep_at"])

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

            brief = get_today_brief()
            full_msg = f"{greeting} {sleep_str} 주무셨네요. {brief}"
            speak(full_msg, self._client, self._use_tts)

        def _on_sleep():
            """취침 감지 → DB 취침 기록 + 음성 알림"""
            hour = datetime.now().hour
            note = "야간 수면 감지" if (hour >= 20 or hour < 6) else "낮잠 감지"

            # DB 취침 기록
            try:
                self._sleep_log_id = start_sleep(note=note)
                logger.info("수면 기록 시작: log_id=%s (%s)", self._sleep_log_id, note)
            except Exception:
                logger.exception("수면 기록(start_sleep) 저장 실패")

            if hour >= 20 or hour < 6:
                speak("잘 자요! 푹 쉬세요.", self._client, self._use_tts)
            else:
                speak("낮잠 드시는 것 같아요. 편히 쉬세요.", self._client, self._use_tts)

        def _on_sitting_too_long(minutes: float):
            """장시간 착석 → 스트레칭 권유"""
            messages = [
                f"{minutes:.0f}분째 앉아 계세요. 잠깐 일어나서 스트레칭해 보세요!",
                f"벌써 {minutes:.0f}분이 지났어요. 허리 좀 펴시는 게 어떨까요?",
                "오래 앉아 계셨어요. 물 한 잔 드시면서 잠깐 쉬어가요.",
            ]
            import random
            speak(random.choice(messages), self._client, self._use_tts)

        def _on_posture_bad(score: float):
            """자세 나쁨 → 자세 교정 알림"""
            messages = [
                "자세가 조금 구부정한 것 같아요. 등을 펴봐요!",
                "어깨가 앞으로 쏠린 것 같아요. 등받이에 기대어 바르게 앉아봐요.",
                "목이 앞으로 나온 것 같아요. 화면을 눈높이에 맞춰보세요.",
            ]
            import random
            speak(random.choice(messages), self._client, self._use_tts)

        def _on_away_too_long(minutes: float):
            """장시간 자리 비움"""
            speak(f"{minutes:.0f}분째 안 보이시네요. 돌아오시면 말씀해 주세요!", self._client, self._use_tts)

        self._analyzer.on_wake_up         = _on_wake_up
        self._analyzer.on_sleep           = _on_sleep
        self._analyzer.on_sitting_too_long = _on_sitting_too_long
        self._analyzer.on_posture_bad     = _on_posture_bad
        self._analyzer.on_away_too_long   = _on_away_too_long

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

                # N 프레임마다 분석 (CPU 절약)
                if frame_count % self._frame_interval == 0:
                    result = self._analyzer.process_frame(frame)
                    display_frame = result.annotated_frame
                else:
                    display_frame = frame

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
    )
    watcher.run()


if __name__ == "__main__":
    main()
