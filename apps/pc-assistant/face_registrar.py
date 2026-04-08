"""
JARVIS 얼굴 등록 도구 - DeepFace + ArcFace 백엔드

최초 1회만 실행하면 됩니다.

실행:
  python face_registrar.py
  python face_registrar.py --name "홍길동" --samples 20
  python face_registrar.py --verify   # 인식 테스트
  python face_registrar.py --delete   # 프로필 삭제

동작 순서:
  1. 웹캠 미리보기 창이 열림
  2. 얼굴이 감지되면 초록 박스 표시
  3. N장 자동 캡처 (0.3초 간격)
  4. data/face_images/{name}/ 에 PNG로 저장
  5. 완료 메시지 표시

등록 팁:
  - 실제 사용 환경(같은 방, 같은 조명)에서 등록
  - 고개를 천천히 좌우/상하로 움직여 다양한 각도 학습
  - 20장 이상 권장
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import cv2


_IMAGES_DIR = Path(__file__).parent / "data" / "face_images"
CAPTURE_INTERVAL = 0.3   # 초


def register_face(
    camera_src=0,
    num_samples: int = 20,
    name: str = "사용자",
):
    """
    웹캠으로 얼굴을 캡처하여 data/face_images/{name}/ 에 저장.
    """
    save_dir = _IMAGES_DIR / name
    save_dir.mkdir(parents=True, exist_ok=True)

    # 기존 이미지 정리
    for old in save_dir.glob("*.png"):
        old.unlink()

    cap = cv2.VideoCapture(camera_src)
    if not cap.isOpened():
        print(f"❌ 카메라 {camera_src}를 열 수 없습니다.")
        return False

    # OpenCV 얼굴 검출기 (가볍고 빠름)
    face_cascade = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    )

    print(f"""
╔══════════════════════════════════════════╗
║  JARVIS 얼굴 등록 - {name:<20} ║
╠══════════════════════════════════════════╣
║  목표: {num_samples}장 캡처                          ║
║  카메라를 정면으로 바라보세요             ║
║  천천히 고개를 좌우로 움직여주세요        ║
║  Q 키: 취소                              ║
╚══════════════════════════════════════════╝
""")

    captured = 0
    last_capture_time = 0.0

    while captured < num_samples:
        ok, frame = cap.read()
        if not ok:
            continue

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = face_cascade.detectMultiScale(
            gray, scaleFactor=1.1, minNeighbors=5, minSize=(80, 80)
        )

        now = time.time()
        display = frame.copy()

        for (x, y, w, h) in faces:
            # 자동 캡처
            if now - last_capture_time >= CAPTURE_INTERVAL:
                # 얼굴 영역에 여유 마진 추가
                margin = int(min(w, h) * 0.2)
                x1 = max(0, x - margin)
                y1 = max(0, y - margin)
                x2 = min(frame.shape[1], x + w + margin)
                y2 = min(frame.shape[0], y + h + margin)

                face_img = frame[y1:y2, x1:x2]
                save_path = save_dir / f"{captured:04d}.png"
                cv2.imwrite(str(save_path), face_img)
                captured += 1
                last_capture_time = now

                # 캡처 순간 노란 박스
                cv2.rectangle(display, (x, y), (x + w, y + h), (0, 200, 255), 3)
            else:
                cv2.rectangle(display, (x, y), (x + w, y + h), (0, 220, 0), 2)

        # 진행률
        bar_len = 30
        filled = int(bar_len * captured / num_samples)
        bar = "█" * filled + "░" * (bar_len - filled)
        cv2.putText(
            display,
            f"[{bar}] {captured}/{num_samples}",
            (10, 30),
            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (50, 220, 50), 2,
        )

        if len(faces) == 0:
            cv2.putText(
                display, "얼굴을 카메라 앞에 위치시키세요",
                (10, 65),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (50, 50, 220), 2,
            )

        cv2.imshow("JARVIS - 얼굴 등록 (Q: 취소)", display)
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            print("\n취소되었습니다.")
            cap.release()
            cv2.destroyAllWindows()
            return False

    cap.release()
    cv2.destroyAllWindows()

    print(f"""
╔══════════════════════════════════════════╗
║  ✅ 얼굴 등록 완료!                       ║
╠══════════════════════════════════════════╣
║  이름   : {name:<30} ║
║  이미지 : {captured}장                              ║
║  저장   : data/face_images/{name}/       ║
╠══════════════════════════════════════════╣
║  python face_registrar.py --verify       ║
║  → 인식 테스트를 해보세요                ║
╚══════════════════════════════════════════╝
""")
    return True


def verify_registration(camera_src=0, duration: float = 15.0):
    """등록이 잘 됐는지 테스트."""
    from face_recognizer import FaceRecognizer
    recognizer = FaceRecognizer()

    if not recognizer.is_registered:
        print("등록된 얼굴 없음. 먼저 등록하세요.")
        return

    print(f"\n얼굴 인식 테스트 ({duration:.0f}초)... 카메라를 바라봐 주세요\n")
    print("첫 실행 시 ArcFace 모델 다운로드가 있을 수 있습니다 (~100MB)\n")

    cap = cv2.VideoCapture(camera_src)
    if not cap.isOpened():
        print(f"❌ 카메라 {camera_src}를 열 수 없습니다.")
        return

    start = time.time()
    while time.time() - start < duration:
        ok, frame = cap.read()
        if not ok:
            continue

        result = recognizer.recognize(frame)
        display = recognizer.draw_result(frame, result)

        status = f"{'✅ 본인 확인' if result.is_me else '❌ 미인식'} ({result.confidence:.0%})"
        cv2.putText(
            display, status,
            (10, frame.shape[0] - 15),
            cv2.FONT_HERSHEY_SIMPLEX, 0.7,
            (0, 220, 0) if result.is_me else (0, 50, 220), 2,
        )
        remaining = duration - (time.time() - start)
        cv2.putText(
            display, f"남은 시간: {remaining:.0f}s",
            (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1,
        )

        cv2.imshow("얼굴 인식 테스트 (Q: 종료)", display)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break

    cap.release()
    cv2.destroyAllWindows()


def delete_profile():
    images_dir = _IMAGES_DIR
    if not images_dir.exists():
        print("삭제할 프로필 없음.")
        return
    import shutil
    shutil.rmtree(images_dir)
    print("✅ 얼굴 프로필 삭제 완료.")


# ── CLI ───────────────────────────────────────────────────────────────────────

def _parse_args():
    p = argparse.ArgumentParser(description="JARVIS 얼굴 등록")
    p.add_argument("--name", default="사용자", help="이름 (기본: 사용자)")
    p.add_argument("--samples", type=int, default=20, help="캡처 장수 (기본 20)")
    p.add_argument("--camera", default=0, help="카메라 번호 or RTSP URL")
    p.add_argument("--verify", action="store_true", help="인식 테스트")
    p.add_argument("--delete", action="store_true", help="프로필 삭제")
    return p.parse_args()


if __name__ == "__main__":
    args = _parse_args()
    camera = int(args.camera) if str(args.camera).isdigit() else args.camera

    if args.delete:
        delete_profile()
    elif args.verify:
        verify_registration(camera_src=camera)
    else:
        register_face(camera_src=camera, num_samples=args.samples, name=args.name)
