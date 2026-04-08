"""
JARVIS 얼굴 인식 모듈 - DeepFace + ArcFace 백엔드

폰 Face ID와 동일한 원리:
  1. 등록(Enrollment): face_registrar.py 로 얼굴 사진 저장
  2. 인식(Recognition): 카메라 프레임에서 얼굴 검출 → 저장된 사진과 비교

백엔드: DeepFace (ArcFace 모델, ONNX)
  - dlib/face_recognition 불필요 → Python 3.13 완벽 지원
  - ArcFace 정확도: dlib HOG 보다 높음 (SOTA 수준)
  - 첫 실행 시 ArcFace 모델 자동 다운로드 (~100MB)

등록 이미지 경로: data/face_images/{name}/
저장 포맷: PNG (얼굴 클로즈업 이미지 5~10장 권장)
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

logger = logging.getLogger("face_recognizer")

# 등록 이미지 폴더
_IMAGES_DIR = Path(__file__).parent / "data" / "face_images"

# 인식 판정 임계값
# ArcFace cosine distance 기준: 낮을수록 유사 (0=동일, 1=완전 다름)
# DeepFace default: 0.68 (ArcFace)
# 0.50 = 매우 엄격 / 0.60 = 균형(권장) / 0.70 = 관대
DEFAULT_THRESHOLD = 0.60

# DeepFace 모델/백엔드 설정
_MODEL_NAME = "ArcFace"          # Facenet512, VGG-Face, ArcFace
_DETECTOR_BACKEND = "opencv"     # opencv(빠름), retinaface(정확), mtcnn(균형)


@dataclass
class RecognitionResult:
    is_me: bool
    confidence: float        # 0.0~1.0 (1.0 = 완벽 일치)
    face_location: Optional[tuple] = None   # (top, right, bottom, left)
    num_faces: int = 0

    @property
    def distance(self) -> float:
        return 1.0 - self.confidence


class FaceRecognizer:
    """
    등록된 얼굴을 실시간으로 인식하는 클래스.

    사용 예시
    ---------
    recognizer = FaceRecognizer()
    if not recognizer.is_registered:
        print("먼저 face_registrar.py 를 실행하세요.")
        return

    result = recognizer.recognize(frame)
    if result.is_me:
        print(f"본인 확인 (신뢰도 {result.confidence:.0%})")
    """

    def __init__(
        self,
        images_dir: Path = _IMAGES_DIR,
        threshold: float = DEFAULT_THRESHOLD,
    ):
        self._images_dir = images_dir
        self._threshold = threshold
        self._name: str = "사용자"
        self._ref_images: list[np.ndarray] = []  # 등록된 얼굴 이미지들

        self._deepface = self._import_deepface()
        if self._deepface:
            self._load_profile()

    # ── 공개 API ───────────────────────────────────────────────────────────

    @property
    def is_registered(self) -> bool:
        return len(self._ref_images) > 0

    @property
    def name(self) -> str:
        return self._name

    def recognize(self, frame: np.ndarray) -> RecognitionResult:
        """
        BGR 프레임에서 얼굴을 찾아 등록된 얼굴과 비교.

        Returns
        -------
        RecognitionResult
          - is_me=True  : 본인 확인
          - is_me=False : 모르는 사람이거나 얼굴 미감지
        """
        if self._deepface is None:
            return RecognitionResult(is_me=True, confidence=1.0, num_faces=0)

        if not self.is_registered:
            logger.warning("등록된 얼굴 없음. face_registrar.py 를 먼저 실행하세요.")
            return RecognitionResult(is_me=False, confidence=0.0, num_faces=0)

        try:
            # 속도를 위해 1/2 크기로 다운샘플
            small = cv2.resize(frame, (0, 0), fx=0.5, fy=0.5)
            rgb_small = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)

            # 얼굴 감지
            face_objs = self._deepface.extract_faces(
                img_path=rgb_small,
                detector_backend=_DETECTOR_BACKEND,
                enforce_detection=False,
                align=True,
            )

            # 얼굴 없음
            real_faces = [f for f in face_objs if f.get("confidence", 0) > 0.5]
            if not real_faces:
                return RecognitionResult(is_me=False, confidence=0.0, num_faces=0)

            num_faces = len(real_faces)

            # 가장 큰 얼굴 선택 (화면 중앙에 가장 가까운 사람)
            largest = max(
                real_faces,
                key=lambda f: f["facial_area"]["w"] * f["facial_area"]["h"],
            )
            face_img = (largest["face"] * 255).astype(np.uint8)
            area = largest["facial_area"]
            # 좌표 2배 복원 (다운샘플 역보정)
            loc = (
                area["y"] * 2,
                (area["x"] + area["w"]) * 2,
                (area["y"] + area["h"]) * 2,
                area["x"] * 2,
            )

            # 등록된 이미지들과 비교 → 최소 거리
            min_dist = 1.0
            for ref_img in self._ref_images:
                try:
                    result = self._deepface.verify(
                        img1_path=face_img,
                        img2_path=ref_img,
                        model_name=_MODEL_NAME,
                        detector_backend="skip",  # 이미 크롭된 얼굴
                        enforce_detection=False,
                        silent=True,
                    )
                    d = result.get("distance", 1.0)
                    if d < min_dist:
                        min_dist = d
                except Exception:
                    continue

            confidence = max(0.0, 1.0 - min_dist)
            is_me = min_dist <= self._threshold

            logger.debug(
                "얼굴 인식: dist=%.3f, conf=%.1f%%, is_me=%s",
                min_dist, confidence * 100, is_me,
            )
            return RecognitionResult(
                is_me=is_me,
                confidence=confidence,
                face_location=loc,
                num_faces=num_faces,
            )

        except Exception:
            logger.exception("얼굴 인식 오류 → 패스스루")
            return RecognitionResult(is_me=True, confidence=0.0, num_faces=0)

    def draw_result(self, frame: np.ndarray, result: RecognitionResult) -> np.ndarray:
        """인식 결과를 프레임에 오버레이해서 반환"""
        out = frame.copy()
        if result.face_location:
            top, right, bottom, left = result.face_location
            color = (0, 220, 0) if result.is_me else (0, 60, 220)
            label = (
                f"{self._name} ({result.confidence:.0%})"
                if result.is_me
                else "Unknown"
            )
            cv2.rectangle(out, (left, top), (right, bottom), color, 2)
            cv2.rectangle(out, (left, bottom - 30), (right, bottom), color, -1)
            cv2.putText(
                out, label,
                (left + 6, bottom - 8),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1,
            )
        return out

    # ── 내부 ──────────────────────────────────────────────────────────────

    def _load_profile(self) -> None:
        """등록된 얼굴 이미지 로드"""
        if not self._images_dir.exists():
            logger.info("얼굴 이미지 폴더 없음: %s", self._images_dir)
            return

        user_dirs = [d for d in self._images_dir.iterdir() if d.is_dir()]
        if not user_dirs:
            logger.info("등록된 사용자 없음")
            return

        # 첫 번째 사용자 폴더만 사용 (단일 사용자)
        user_dir = user_dirs[0]
        self._name = user_dir.name

        images = []
        for img_path in sorted(user_dir.glob("*.png")):
            img = cv2.imread(str(img_path))
            if img is not None:
                images.append(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))

        self._ref_images = images
        logger.info(
            "얼굴 프로필 로드: name=%s, 이미지 %d장",
            self._name, len(images),
        )

    @staticmethod
    def _import_deepface():
        try:
            import os
            os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")  # TF 로그 억제
            from deepface import DeepFace
            return DeepFace
        except ImportError:
            logger.warning(
                "deepface 미설치 → 얼굴 인식 비활성\n"
                "설치: pip install deepface tf-keras"
            )
            return None
        except Exception:
            logger.exception("deepface 로드 실패")
            return None
