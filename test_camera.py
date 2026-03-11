"""
RTSP 카메라 연결 테스트

실행: python test_camera.py
"""

from dotenv import load_dotenv

load_dotenv()
from config import RTSP_CAMERA_URL

try:
    import cv2
except ImportError:
    print("opencv-python이 필요합니다. 설치 후 다시 실행:")
    print("  pip install opencv-python")
    exit(1)


def main():
    if not RTSP_CAMERA_URL:
        print("❌ .env에 RTSP_CAMERA_URL을 설정해 주세요.")
        return

    print(f"연결 시도: {RTSP_CAMERA_URL.split('@')[1] if '@' in RTSP_CAMERA_URL else RTSP_CAMERA_URL}")
    print("잠시만 기다려 주세요...")

    cap = cv2.VideoCapture(RTSP_CAMERA_URL)

    if not cap.isOpened():
        print("❌ 연결 실패. IP/포트/비밀번호를 확인해 주세요.")
        return

    ret, frame = cap.read()
    if not ret or frame is None:
        cap.release()
        print("⚠️ 연결되긴 했으나 프레임을 읽지 못했습니다.")
        return

    print("✅ 카메라 연결 성공! (창이 뜨면 영상이 보입니다)")
    print("   종료: 창에서 'q' 키 누르기")
    print("-" * 40)

    cv2.namedWindow("RTSP 카메라", cv2.WINDOW_NORMAL)
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        cv2.imshow("RTSP 카메라", frame)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break
    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
