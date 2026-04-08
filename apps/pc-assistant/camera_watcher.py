"""
카메라 감시/귀가 감지용 워커

- OpenCV로 RTSP(또는 웹캠)를 계속 보고 있다가
  '사람이 들어온 것 같은 움직임'이 감지되면 콜백(on_user_arrived)을 호출한다.
- 지금은 단순 모션 감지 + 로그/프린트까지만 구현해 두고,
  나중에 voice_assistant와 연동(귀가 루틴 호출, 인사/브리핑) 쪽을 붙일 계획.

실행:
  python camera_watcher.py
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Callable, Optional

import cv2

from config import RTSP_CAMERA_URL


logger = logging.getLogger("camera")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    _log_dir = Path(__file__).parent / "logs"
    _log_dir.mkdir(parents=True, exist_ok=True)
    _fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")

    fh = logging.FileHandler(_log_dir / "camera.log", encoding="utf-8")
    fh.setLevel(logging.INFO)
    fh.setFormatter(_fmt)

    sh = logging.StreamHandler(sys.stdout)
    sh.setLevel(logging.INFO)
    sh.setFormatter(_fmt)

    logger.addHandler(fh)
    logger.addHandler(sh)


def _open_capture() -> Optional[cv2.VideoCapture]:
    """
    RTSP_CAMERA_URL이 설정되어 있으면 RTSP 스트림을, 아니면 기본 웹캠(0번)을 연다.
    """
    src = RTSP_CAMERA_URL or 0
    cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        logger.error("카메라를 열 수 없습니다. src=%r", src)
        return None

    # 프레임 크기/속도 로그용
    width = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
    height = cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    fps = cap.get(cv2.CAP_PROP_FPS)
    logger.info("카메라 열림: src=%r, size=%dx%d, fps=%.1f", src, width, height, fps)
    return cap


def _detect_motion_loop(
    cap: cv2.VideoCapture,
    on_arrived: Callable[[], None],
    idle_seconds_for_arrival: float = 60.0,
    min_motion_interval: float = 10.0,
) -> None:
    """
    단순 프레임 차분 기반 모션 감지 루프.

    - 일정 시간 이상 아무 움직임이 없다가 다시 큰 움직임이 들어오면 '귀가'로 본다.
    - idle_seconds_for_arrival: 이 시간 이상 정적이었다가 움직임이 생기면 on_arrived 호출.
    - min_motion_interval: on_arrived 호출 간 최소 간격(스팸 방지).
    """
    prev_gray = None
    last_motion_ts: float | None = None
    last_arrival_ts: float | None = None

    # 감지 민감도 (너무 민감하면 TV나 조명 변화에도 반응하므로 적당히 조정)
    MOTION_THRESHOLD = 30  # 픽셀 차이 임계값 (0~255)
    MOTION_AREA_RATIO = 0.02  # 전체 픽셀 대비 움직임 비율(2% 이상이면 모션)

    while True:
        ok, frame = cap.read()
        if not ok:
            logger.warning("프레임을 읽지 못했습니다. 잠시 후 재시도합니다.")
            time.sleep(1.0)
            continue

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (21, 21), 0)

        if prev_gray is None:
            prev_gray = gray
            continue

        diff = cv2.absdiff(prev_gray, gray)
        _, thresh = cv2.threshold(diff, MOTION_THRESHOLD, 255, cv2.THRESH_BINARY)

        motion_pixels = cv2.countNonZero(thresh)
        total_pixels = thresh.shape[0] * thresh.shape[1]
        motion_ratio = motion_pixels / float(total_pixels or 1)

        now = time.time()

        if motion_ratio >= MOTION_AREA_RATIO:
            # 모션 감지
            last_motion_ts = now

            # 오랫동안 정적이었다가 다시 움직임이 들어온 경우 → 귀가로 간주
            if last_arrival_ts is None or (now - last_arrival_ts) >= min_motion_interval:
                if last_motion_ts is not None:
                    # idle_seconds_for_arrival 초 동안 아무 모션이 없었다면 '귀가' 판정
                    # (이전 모션 시각이 없거나, 충분히 오래 지났는지 검사)
                    # 여기서는 단순하게 이전 모션 이후 idle_seconds_for_arrival 이상 지나면 귀가로 본다.
                    # 더 정교한 로직(현관 영역만 ROI로 본다 등)은 나중에 추가.
                    if (
                        last_motion_ts is None
                        or now - last_motion_ts >= idle_seconds_for_arrival
                    ):
                        logger.info("귀가/입장으로 추정되는 모션 감지. on_arrived 호출.")
                        try:
                            on_arrived()
                        except Exception as e:
                            logger.exception("on_arrived 콜백 실행 중 오류: %s", e)
                        last_arrival_ts = now

        prev_gray = gray

        # CPU 부담 줄이기 위해 약간 쉼 (예: 0.2초)
        time.sleep(0.2)


def on_user_arrived_default() -> None:
    """
    기본 귀가 콜백: 지금은 로그/프린트만 하고,
    나중에 여기서 voice_assistant의 '귀가 루틴'을 호출하도록 확장할 수 있다.
    """
    logger.info("사용자 귀가/입장 감지! (여기서 귀가 루틴을 호출하면 됩니다)")
    print("\n[CAMERA] 사용자가 집에 들어온 것 같아요. (임시 감지)\n")


def main() -> None:
    cap = _open_capture()
    if cap is None:
        print("❌ 카메라를 열 수 없습니다. RTSP_CAMERA_URL 또는 웹캠을 확인해 주세요.")
        return

    try:
        _detect_motion_loop(cap, on_arrived=on_user_arrived_default)
    except KeyboardInterrupt:
        print("\n👋 카메라 워커를 종료합니다.")
    finally:
        cap.release()


if __name__ == "__main__":
    main()

