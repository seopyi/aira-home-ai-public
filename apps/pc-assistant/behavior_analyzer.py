"""
JARVIS 행동 분석기 - MediaPipe Pose 기반

감지 상태:
  SLEEPING  : 누워있음 (수면 or 침대에 누운 상태)
  SITTING   : 앉아있음 (책상, 소파 등)
  STANDING  : 서있음
  AWAY      : 화면에서 사라짐 (자리 비움)

이벤트:
  on_wake_up   : SLEEPING → 다른 상태 전환 (기상 감지)
  on_sleep     : 다른 상태 → SLEEPING (취침 감지)
  on_sitting_too_long : N분 이상 앉아있을 때
  on_posture_bad      : 자세 점수가 임계값 이하일 때
  on_away_too_long    : N분 이상 자리 비웠을 때

사용법:
  from behavior_analyzer import BehaviorAnalyzer, BehaviorState

  analyzer = BehaviorAnalyzer()
  analyzer.on_wake_up = lambda duration: print(f"{duration:.0f}초 수면 후 기상!")
  result = analyzer.process_frame(frame)  # numpy BGR 프레임
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, List, Optional

import cv2
import numpy as np

try:
    import mediapipe as mp
    _MP_AVAILABLE = True
except ImportError:
    _MP_AVAILABLE = False
    mp = None

logger = logging.getLogger("behavior_analyzer")


# ---------------------------------------------------------------------------
# 상태 정의
# ---------------------------------------------------------------------------

class BehaviorState(Enum):
    SLEEPING = "수면 중"
    SITTING  = "앉아있음"
    STANDING = "서있음"
    AWAY     = "자리 비움"
    UNKNOWN  = "알 수 없음"


@dataclass
class AnalysisResult:
    """process_frame() 반환값"""
    state: BehaviorState
    state_duration: float          # 현재 상태 지속 시간 (초)
    posture_score: float           # 자세 점수 0~100 (높을수록 좋음)
    confidence: float              # 포즈 감지 신뢰도 0~1
    body_angle: float              # 몸 기울기 각도 (0=수평, 90=수직)
    annotated_frame: np.ndarray    # 랜드마크 그려진 프레임
    landmarks: Optional[object]    # MediaPipe 랜드마크 (None이면 미감지)


# ---------------------------------------------------------------------------
# 핵심 분석기
# ---------------------------------------------------------------------------

class BehaviorAnalyzer:
    """
    MediaPipe Pose를 사용해 사람의 행동 상태를 분석한다.

    파라미터
    --------
    sitting_alert_minutes : float
        이 분 이상 앉아있으면 on_sitting_too_long 콜백 호출 (기본 30분)
    posture_alert_threshold : float
        자세 점수가 이 값 이하면 on_posture_bad 콜백 호출 (기본 50)
    away_alert_minutes : float
        이 분 이상 자리 비우면 on_away_too_long 콜백 호출 (기본 60분)
    sleep_confirm_seconds : float
        이 시간 이상 누운 채여야 SLEEPING으로 확정 (기본 30초)
        (잠깐 눕는 것과 수면을 구분)
    wake_confirm_seconds : float
        이 시간 이상 일어나있어야 기상으로 확정 (기본 10초)
    """

    def __init__(
        self,
        sitting_alert_minutes: float = 30.0,
        posture_alert_threshold: float = 50.0,
        away_alert_minutes: float = 60.0,
        sleep_confirm_seconds: float = 30.0,
        wake_confirm_seconds: float = 10.0,
        posture_confirm_seconds: float = 20.0,
    ):
        if not _MP_AVAILABLE:
            raise ImportError(
                "mediapipe가 설치되어 있지 않습니다.\n"
                "pip install mediapipe 를 실행하세요."
            )

        self._mp_pose = mp.solutions.pose
        self._mp_draw = mp.solutions.drawing_utils
        self._pose = self._mp_pose.Pose(
            static_image_mode=False,
            model_complexity=1,             # 0=빠름, 1=균형, 2=정확
            smooth_landmarks=True,
            min_detection_confidence=0.5,
            min_tracking_confidence=0.5,
        )

        # 설정값
        self._sitting_alert_sec = sitting_alert_minutes * 60
        self._posture_threshold = posture_alert_threshold
        self._away_alert_sec = away_alert_minutes * 60
        self._sleep_confirm_sec = sleep_confirm_seconds
        self._wake_confirm_sec = wake_confirm_seconds
        self._posture_confirm_sec = posture_confirm_seconds

        # 상태 추적
        self._current_state: BehaviorState = BehaviorState.UNKNOWN
        self._state_start: float = time.time()
        self._candidate_state: BehaviorState = BehaviorState.UNKNOWN
        self._candidate_start: float = time.time()

        # 알림 타이머 (중복 방지)
        self._last_sitting_alert: float = 0.0
        self._last_posture_alert: float = 0.0
        self._last_away_alert: float = 0.0
        self._posture_alert_cooldown: float = 300.0  # 5분마다 최대 1번
        self._bad_posture_start: Optional[float] = None

        # 연속 미감지 카운트 (AWAY 판정용)
        self._no_detect_start: Optional[float] = None
        self._AWAY_CONFIRM_SEC: float = 5.0  # 5초 연속 미감지 → AWAY

        # ----- 이벤트 콜백 (외부에서 교체 가능) -----
        self.on_wake_up: Callable[[float], None] = \
            lambda sleep_seconds: logger.info("기상 감지! 수면 시간: %.0f초", sleep_seconds)

        self.on_sleep: Callable[[], None] = \
            lambda: logger.info("취침 감지")

        self.on_sitting_too_long: Callable[[float], None] = \
            lambda minutes: logger.info("%.0f분째 앉아계십니다.", minutes)

        self.on_posture_bad: Callable[[float], None] = \
            lambda score: logger.info("자세 점수 낮음: %.1f", score)

        self.on_away_too_long: Callable[[float], None] = \
            lambda minutes: logger.info("%.0f분째 자리 비움.", minutes)

    # ------------------------------------------------------------------
    # 공개 API
    # ------------------------------------------------------------------

    def process_frame(self, frame: np.ndarray) -> AnalysisResult:
        """
        BGR 프레임 하나를 받아 분석하고 AnalysisResult를 돌려준다.
        카메라 루프에서 매 프레임(또는 N프레임마다) 호출.
        """
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        results = self._pose.process(rgb)

        annotated = frame.copy()
        now = time.time()

        if results.pose_landmarks is None:
            # 랜드마크 미감지
            return self._handle_no_detection(annotated, now)

        # 랜드마크 감지됨 → 포즈 분류
        lm = results.pose_landmarks.landmark
        self._mp_draw.draw_landmarks(
            annotated,
            results.pose_landmarks,
            self._mp_pose.POSE_CONNECTIONS,
            landmark_drawing_spec=self._mp_draw.DrawingSpec(
                color=(0, 255, 0), thickness=2, circle_radius=3
            ),
            connection_drawing_spec=self._mp_draw.DrawingSpec(
                color=(0, 200, 255), thickness=2
            ),
        )

        self._no_detect_start = None  # 감지 재개 → AWAY 타이머 리셋

        raw_state, body_angle, confidence = self._classify_pose(lm)
        posture_score = self._calc_posture_score(lm, raw_state)

        # 상태 확정 (급격한 전환 방지)
        confirmed_state = self._confirm_state(raw_state, now)

        # 이벤트 체크
        self._check_events(confirmed_state, posture_score, now)

        # 오버레이 그리기
        self._draw_overlay(annotated, confirmed_state, posture_score, now)

        return AnalysisResult(
            state=confirmed_state,
            state_duration=now - self._state_start,
            posture_score=posture_score,
            confidence=confidence,
            body_angle=body_angle,
            annotated_frame=annotated,
            landmarks=lm,
        )

    @property
    def current_state(self) -> BehaviorState:
        return self._current_state

    @property
    def state_duration(self) -> float:
        """현재 상태 지속 시간 (초)"""
        return time.time() - self._state_start

    def release(self):
        """MediaPipe 리소스 해제"""
        self._pose.close()

    # ------------------------------------------------------------------
    # 내부: 포즈 분류
    # ------------------------------------------------------------------

    def _classify_pose(self, lm) -> tuple[BehaviorState, float, float]:
        """
        랜드마크 → (상태, 몸 기울기 각도, 신뢰도) 반환

        핵심 알고리즘:
        - 어깨 중점 ~ 엉덩이 중점 벡터의 기울기 각도를 구한다.
          0°=수평(누움), 90°=수직(서있음)
        - 90°에 가까우면 STANDING/SITTING 구분, 0°에 가까우면 SLEEPING
        """
        PL = self._mp_pose.PoseLandmark

        # 주요 랜드마크 가져오기 (visibility 낮으면 신뢰도 감점)
        l_shoulder = lm[PL.LEFT_SHOULDER]
        r_shoulder = lm[PL.RIGHT_SHOULDER]
        l_hip      = lm[PL.LEFT_HIP]
        r_hip      = lm[PL.RIGHT_HIP]
        l_knee     = lm[PL.LEFT_KNEE]
        r_knee     = lm[PL.RIGHT_KNEE]
        l_ankle    = lm[PL.LEFT_ANKLE]
        r_ankle    = lm[PL.RIGHT_ANKLE]

        # 신뢰도: 어깨·엉덩이 visibility 평균
        confidence = (
            l_shoulder.visibility + r_shoulder.visibility
            + l_hip.visibility + r_hip.visibility
        ) / 4.0

        # 어깨 중점, 엉덩이 중점
        shoulder_cx = (l_shoulder.x + r_shoulder.x) / 2
        shoulder_cy = (l_shoulder.y + r_shoulder.y) / 2
        hip_cx = (l_hip.x + r_hip.x) / 2
        hip_cy = (l_hip.y + r_hip.y) / 2

        # 어깨→엉덩이 벡터 (정규화 좌표계: y는 아래가 +)
        dx = hip_cx - shoulder_cx
        dy = hip_cy - shoulder_cy  # 양수=엉덩이가 어깨보다 아래(정상)

        # 벡터 크기
        length = (dx**2 + dy**2) ** 0.5
        if length < 1e-6:
            return BehaviorState.UNKNOWN, 0.0, confidence

        # 수직 각도: 90° = 완전 직립, 0° = 완전 수평
        # dy가 커야 직립 → atan2(dy, |dx|) 사용
        import math
        body_angle = math.degrees(math.atan2(abs(dy), abs(dx)))
        # body_angle: 0°=수평, 90°=수직

        # ── 상태 분류 ──────────────────────────────────────────
        if body_angle < 35:
            # 35° 미만 → 몸이 거의 수평 → 누워있음
            return BehaviorState.SLEEPING, body_angle, confidence

        # 직립 상태 (SITTING vs STANDING)
        # 웹캠에서 하체가 잘 안 보일 수 있으므로 두 가지 방법 조합
        hip_y  = (l_hip.y + r_hip.y) / 2
        knee_y = (l_knee.y + r_knee.y) / 2
        ankle_y = (l_ankle.y + r_ankle.y) / 2

        # 방법 1: 발목-엉덩이 수직 거리 (클수록 서있음)
        leg_span = abs(ankle_y - hip_y)

        # 방법 2: 무릎이 화면에 보이는지 + 무릎 각도
        knee_visible = (l_knee.visibility + r_knee.visibility) / 2 > 0.5

        if knee_visible:
            # 무릎이 보이면 다리 정보로 판단
            if leg_span > 0.30:
                return BehaviorState.STANDING, body_angle, confidence
            else:
                return BehaviorState.SITTING, body_angle, confidence
        else:
            # 웹캠(상반신만 보임): 어깨 폭 대비 높이로 추정
            # 앉으면 프레임 내 몸이 상대적으로 크게 보임
            shoulder_width = abs(l_shoulder.x - r_shoulder.x)
            torso_height = abs(shoulder_cy - hip_cy)
            ratio = torso_height / max(shoulder_width, 0.01)
            if ratio > 1.0:
                return BehaviorState.STANDING, body_angle, confidence
            return BehaviorState.SITTING, body_angle, confidence

    # ------------------------------------------------------------------
    # 내부: 자세 점수
    # ------------------------------------------------------------------

    def _calc_posture_score(self, lm, state: BehaviorState) -> float:
        """
        자세 점수 계산 (0~100, 높을수록 좋음)

        감점 항목:
        - 어깨 좌우 기울기 (한쪽 어깨가 내려가있는 정도)
        - 머리 앞쏠림 (코가 어깨 중심보다 앞으로 나온 정도)
        - 등 구부정 (어깨가 엉덩이보다 앞으로 굽은 정도, 측면 감지시)
        """
        if state in (BehaviorState.SLEEPING, BehaviorState.AWAY, BehaviorState.UNKNOWN):
            return 100.0  # 누운 상태는 자세 점수 미적용

        PL = self._mp_pose.PoseLandmark
        l_shoulder = lm[PL.LEFT_SHOULDER]
        r_shoulder = lm[PL.RIGHT_SHOULDER]
        l_hip      = lm[PL.LEFT_HIP]
        r_hip      = lm[PL.RIGHT_HIP]
        nose       = lm[PL.NOSE]

        score = 100.0

        # 1. 어깨 좌우 기울기 감점 (최대 -30점)
        shoulder_tilt = abs(l_shoulder.y - r_shoulder.y)
        score -= min(shoulder_tilt * 300, 30)

        # 2. 머리 앞쏠림 감점 (최대 -35점)
        shoulder_cx = (l_shoulder.x + r_shoulder.x) / 2
        head_offset = abs(nose.x - shoulder_cx)
        score -= min(head_offset * 250, 35)

        # 3. 어깨 앞쏠림 (등 구부정): 어깨가 엉덩이보다 x축으로 많이 앞에 있을 때
        shoulder_cx = (l_shoulder.x + r_shoulder.x) / 2
        hip_cx = (l_hip.x + r_hip.x) / 2
        hunch = abs(shoulder_cx - hip_cx)
        score -= min(hunch * 150, 20)

        return max(0.0, min(100.0, score))

    # ------------------------------------------------------------------
    # 내부: 상태 확정 (디바운싱)
    # ------------------------------------------------------------------

    def _confirm_state(self, raw_state: BehaviorState, now: float) -> BehaviorState:
        """
        상태가 일정 시간 지속되어야 확정.
        - SLEEPING : sleep_confirm_seconds 이상 지속
        - 기상     : wake_confirm_seconds 이상 비수면 상태 유지
        """
        if raw_state != self._candidate_state:
            # 후보 상태가 바뀜 → 타이머 리셋
            self._candidate_state = raw_state
            self._candidate_start = now

        candidate_duration = now - self._candidate_start

        # 수면 확정: sleep_confirm_seconds 이상 누워있어야
        if raw_state == BehaviorState.SLEEPING:
            if candidate_duration >= self._sleep_confirm_sec:
                self._set_state(BehaviorState.SLEEPING, now)
        # 기상 확정: 현재 SLEEPING인데 비수면 상태가 wake_confirm_seconds 이상
        elif self._current_state == BehaviorState.SLEEPING:
            if candidate_duration >= self._wake_confirm_sec:
                self._set_state(raw_state, now)
        # 일반 상태 전환 (즉시 반영)
        else:
            if raw_state != self._current_state:
                self._set_state(raw_state, now)

        return self._current_state

    def _set_state(self, new_state: BehaviorState, now: float):
        """상태 전환 + 이벤트 발생"""
        old_state = self._current_state
        old_duration = now - self._state_start

        self._current_state = new_state
        self._state_start = now

        logger.info(
            "상태 전환: %s → %s (이전 상태 지속: %.0f초)",
            old_state.name, new_state.name, old_duration
        )

        # 기상 이벤트
        if old_state == BehaviorState.SLEEPING and new_state != BehaviorState.SLEEPING:
            try:
                self.on_wake_up(old_duration)
            except Exception:
                logger.exception("on_wake_up 콜백 오류")

        # 취침 이벤트
        if old_state != BehaviorState.SLEEPING and new_state == BehaviorState.SLEEPING:
            try:
                self.on_sleep()
            except Exception:
                logger.exception("on_sleep 콜백 오류")

    # ------------------------------------------------------------------
    # 내부: 미감지 처리
    # ------------------------------------------------------------------

    def _handle_no_detection(self, annotated: np.ndarray, now: float) -> AnalysisResult:
        if self._no_detect_start is None:
            self._no_detect_start = now

        no_detect_duration = now - self._no_detect_start

        if no_detect_duration >= self._AWAY_CONFIRM_SEC:
            if self._current_state != BehaviorState.AWAY:
                self._set_state(BehaviorState.AWAY, now)

        self._check_events(self._current_state, 100.0, now)
        self._draw_overlay(annotated, self._current_state, 100.0, now)

        return AnalysisResult(
            state=self._current_state,
            state_duration=now - self._state_start,
            posture_score=100.0,
            confidence=0.0,
            body_angle=0.0,
            annotated_frame=annotated,
            landmarks=None,
        )

    # ------------------------------------------------------------------
    # 내부: 이벤트 체크
    # ------------------------------------------------------------------

    def _check_events(self, state: BehaviorState, posture_score: float, now: float):
        duration = now - self._state_start

        # 오래 앉아있음
        if state == BehaviorState.SITTING and duration >= self._sitting_alert_sec:
            if now - self._last_sitting_alert >= self._sitting_alert_sec:
                self._last_sitting_alert = now
                try:
                    self.on_sitting_too_long(duration / 60)
                except Exception:
                    logger.exception("on_sitting_too_long 콜백 오류")

        # 자세 나쁨
        if state in (BehaviorState.SITTING, BehaviorState.STANDING):
            if posture_score < self._posture_threshold:
                if self._bad_posture_start is None:
                    self._bad_posture_start = now
                bad_posture_duration = now - self._bad_posture_start
                if (
                    bad_posture_duration >= self._posture_confirm_sec
                    and now - self._last_posture_alert >= self._posture_alert_cooldown
                ):
                    self._last_posture_alert = now
                    self._bad_posture_start = now
                    try:
                        self.on_posture_bad(posture_score)
                    except Exception:
                        logger.exception("on_posture_bad 콜백 오류")
            else:
                self._bad_posture_start = None
        else:
            self._bad_posture_start = None

        # 오래 자리 비움
        if state == BehaviorState.AWAY and duration >= self._away_alert_sec:
            if now - self._last_away_alert >= self._away_alert_sec:
                self._last_away_alert = now
                try:
                    self.on_away_too_long(duration / 60)
                except Exception:
                    logger.exception("on_away_too_long 콜백 오류")

    # ------------------------------------------------------------------
    # 내부: 화면 오버레이
    # ------------------------------------------------------------------

    def _draw_overlay(
        self,
        frame: np.ndarray,
        state: BehaviorState,
        posture_score: float,
        now: float,
    ):
        """상태/시간/자세점수를 프레임에 오버레이"""
        h, w = frame.shape[:2]
        duration = now - self._state_start
        mins, secs = divmod(int(duration), 60)

        state_color = {
            BehaviorState.SLEEPING : (180, 100, 220),  # 보라
            BehaviorState.SITTING  : (50,  200,  50),  # 초록
            BehaviorState.STANDING : (50,  150, 255),  # 파랑
            BehaviorState.AWAY     : (100, 100, 100),  # 회색
            BehaviorState.UNKNOWN  : (200, 200, 200),
        }.get(state, (200, 200, 200))

        # 반투명 배경 박스
        overlay = frame.copy()
        cv2.rectangle(overlay, (0, 0), (340, 90), (0, 0, 0), -1)
        cv2.addWeighted(overlay, 0.5, frame, 0.5, 0, frame)

        # 상태 텍스트 (영문)
        cv2.putText(
            frame,
            f"STATE: {state.name}",
            (10, 30),
            cv2.FONT_HERSHEY_SIMPLEX, 0.8, state_color, 2
        )
        # 지속 시간
        cv2.putText(
            frame,
            f"TIME : {mins:02d}m {secs:02d}s",
            (10, 58),
            cv2.FONT_HERSHEY_SIMPLEX, 0.7, (220, 220, 220), 2
        )
        # 자세 점수 (앉거나 서있을 때만)
        if state in (BehaviorState.SITTING, BehaviorState.STANDING):
            bar_color = (
                (50, 200, 50) if posture_score >= 70
                else (50, 200, 230) if posture_score >= 50
                else (50, 50, 230)
            )
            cv2.putText(
                frame,
                f"POSTURE: {posture_score:.0f}/100",
                (10, 83),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, bar_color, 2
            )
