"""
JARVIS 보안 알림 시스템

모르는 사람이 감지되면:
  1. 침입자 사진과 함께 Telegram 즉시 알림
  2. N초 카운트다운 (기본 60초)
  3. 사용자가 "취소" 응답 → 오작동 처리
  4. 무응답 또는 "신고" 응답 → 긴급 연락처 SMS / 112 문자 신고

설정 방법:
  .env 파일에 아래 값 추가:
    TELEGRAM_BOT_TOKEN=7xxxxxxxxx:AAxxxx...
    TELEGRAM_CHAT_ID=123456789
    EMERGENCY_PHONE=010-0000-0000      (긴급 연락처, 선택)
    HOME_ADDRESS=서울시 강남구 ...       (112 신고 시 주소 포함)
    ALERT_COUNTDOWN_SECONDS=60         (자동 신고까지 대기 시간, 기본 60)

Telegram Bot 만들기:
  1. Telegram에서 @BotFather 검색
  2. /newbot → 이름 입력 → 토큰 발급
  3. 발급된 토큰을 TELEGRAM_BOT_TOKEN에 입력
  4. 봇과 대화 시작 후 Chat ID 확인:
     https://api.telegram.org/bot<토큰>/getUpdates
"""

from __future__ import annotations

import io
import logging
import os
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

logger = logging.getLogger("alert_system")

# 캡처 이미지 저장 경로
_ALERT_DIR = Path(__file__).parent / "data" / "alerts"


class AlertSystem:
    """
    침입자 감지 시 Telegram 알림 + 긴급 신고 연동.

    사용 예시
    ---------
    alert = AlertSystem()
    alert.trigger(frame, reason="모르는 사람 감지")
    """

    # Telegram 응답 키워드
    _CANCEL_KEYWORDS  = {"취소", "cancel", "false alarm", "오작동", "아니", "아니야", "괜찮아"}
    _CONFIRM_KEYWORDS = {"신고", "112", "확인", "긴급", "도움", "help"}

    def __init__(self):
        self._bot_token  = os.getenv("TELEGRAM_BOT_TOKEN", "")
        self._chat_id    = os.getenv("TELEGRAM_CHAT_ID", "")
        self._emergency_phone = os.getenv("EMERGENCY_PHONE", "")
        self._home_address    = os.getenv("HOME_ADDRESS", "")
        self._countdown_sec   = int(os.getenv("ALERT_COUNTDOWN_SECONDS", "60"))

        # 진행 중인 경보 상태 (중복 방지)
        self._alert_active = False
        self._alert_lock   = threading.Lock()

        _ALERT_DIR.mkdir(parents=True, exist_ok=True)
        self._check_config()

    # ── 공개 API ───────────────────────────────────────────────────────────

    @property
    def is_configured(self) -> bool:
        return bool(self._bot_token and self._chat_id)

    def trigger(
        self,
        frame: np.ndarray,
        reason: str = "모르는 사람이 감지되었습니다",
    ) -> None:
        """
        경보 트리거. 이미 경보 진행 중이면 무시(중복 방지).
        백그라운드 스레드에서 실행되므로 카메라 루프를 블로킹하지 않음.
        """
        with self._alert_lock:
            if self._alert_active:
                logger.debug("경보 이미 진행 중, 중복 무시")
                return
            self._alert_active = True

        threading.Thread(
            target=self._alert_flow,
            args=(frame.copy(), reason),
            daemon=True,
        ).start()

    def cancel(self) -> None:
        """외부에서 경보 취소 (사용자가 직접 호출 시)"""
        with self._alert_lock:
            self._alert_active = False
        logger.info("경보 취소됨 (외부 호출)")

    # ── 내부: 경보 흐름 ───────────────────────────────────────────────────

    def _alert_flow(self, frame: np.ndarray, reason: str) -> None:
        """
        1. 사진 저장
        2. Telegram 알림 전송
        3. 카운트다운
        4. 사용자 응답 확인
        5. 긴급 신고 또는 취소
        """
        try:
            now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
            photo_path = _ALERT_DIR / f"alert_{now_str}.jpg"
            cv2.imwrite(str(photo_path), frame)
            logger.info("경보 사진 저장: %s", photo_path)

            # Telegram 알림
            if self.is_configured:
                self._send_telegram_alert(frame, reason, now_str)
            else:
                logger.warning("Telegram 미설정 — 터미널 경보만 출력")
                print(f"\n🚨 [JARVIS 보안 경보] {reason}\n   사진: {photo_path}\n")

            # 카운트다운 + 응답 대기
            cancelled = self._wait_for_response()

            if cancelled:
                logger.info("사용자가 경보를 취소했습니다.")
                if self.is_configured:
                    self._send_telegram_message("✅ 경보 취소됨. 오작동으로 처리했어요.")
            else:
                logger.warning("응답 없음 → 긴급 신고 절차 시작")
                self._escalate_emergency(photo_path)

        except Exception:
            logger.exception("경보 흐름 중 오류")
        finally:
            with self._alert_lock:
                self._alert_active = False

    def _wait_for_response(self) -> bool:
        """
        카운트다운 동안 Telegram 응답을 폴링.
        Returns True if cancelled, False if timed out / confirmed emergency.
        """
        if not self.is_configured:
            # Telegram 없으면 카운트다운만 (자동 신고)
            logger.info("Telegram 미설정, %d초 후 자동 신고", self._countdown_sec)
            time.sleep(self._countdown_sec)
            return False

        deadline = time.time() + self._countdown_sec
        last_update_id: Optional[int] = None

        while time.time() < deadline:
            remaining = int(deadline - time.time())
            if remaining % 15 == 0 and remaining > 0:
                # 15초마다 남은 시간 알림
                self._send_telegram_message(
                    f"⏰ {remaining}초 후 자동 신고됩니다.\n"
                    f"오작동이면 '취소' 라고 입력하세요."
                )

            # Telegram 업데이트 확인
            updates = self._get_telegram_updates(last_update_id)
            for upd in updates:
                last_update_id = upd.get("update_id", last_update_id)
                text = (
                    upd.get("message", {}).get("text", "") or ""
                ).strip().lower()

                if any(kw in text for kw in self._CANCEL_KEYWORDS):
                    return True  # 취소

                if any(kw in text for kw in self._CONFIRM_KEYWORDS):
                    return False  # 즉시 신고

            time.sleep(3)

        return False  # 타임아웃 → 신고

    def _escalate_emergency(self, photo_path: Path) -> None:
        """긴급 신고 절차"""
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        address_str = self._home_address or "(주소 미설정)"

        # 1. Telegram에 신고 완료 메시지
        if self.is_configured:
            self._send_telegram_message(
                f"🚨 긴급 신고 절차 시작\n"
                f"시각: {now_str}\n"
                f"주소: {address_str}"
            )

        # 2. 112 문자 신고 (SMS)
        msg_112 = (
            f"[JARVIS 자동신고] 침입자 감지 "
            f"주소: {address_str} "
            f"시각: {now_str}"
        )
        sms_sent = self._send_sms_112(msg_112)

        # 3. 긴급 연락처 전화 (Windows: 전화앱 실행)
        if self._emergency_phone:
            self._call_emergency_contact()

        if sms_sent:
            logger.warning("112 문자 신고 완료: %s", msg_112)
        else:
            logger.error("112 문자 신고 실패 — 수동 신고 필요")
            if self.is_configured:
                self._send_telegram_message(
                    "⚠️ 자동 112 문자 발송에 실패했어요.\n"
                    "직접 112에 신고해 주세요!\n"
                    f"주소: {address_str}"
                )

    # ── 내부: Telegram ─────────────────────────────────────────────────────

    def _send_telegram_alert(
        self,
        frame: np.ndarray,
        reason: str,
        now_str: str,
    ) -> None:
        """침입자 사진 + 경보 메시지를 Telegram으로 전송"""
        import requests

        caption = (
            f"🚨 *JARVIS 보안 경보*\n"
            f"📅 {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"📍 {self._home_address or '주소 미설정'}\n\n"
            f"⚠️ {reason}\n\n"
            f"*{self._countdown_sec}초 안에 응답하지 않으면 자동으로 신고됩니다.*\n"
            f"오작동이면 '취소' 라고 입력하세요."
        )

        # 프레임 → JPEG 바이트
        _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        photo_bytes = io.BytesIO(buf.tobytes())
        photo_bytes.name = f"alert_{now_str}.jpg"

        url = f"https://api.telegram.org/bot{self._bot_token}/sendPhoto"
        try:
            resp = requests.post(
                url,
                data={
                    "chat_id": self._chat_id,
                    "caption": caption,
                    "parse_mode": "Markdown",
                },
                files={"photo": photo_bytes},
                timeout=10,
            )
            if resp.status_code == 200:
                logger.info("Telegram 경보 사진 전송 성공")
            else:
                logger.error("Telegram 전송 실패: %s %s", resp.status_code, resp.text)
        except Exception:
            logger.exception("Telegram 전송 중 오류")

    def _send_telegram_message(self, text: str) -> bool:
        """텍스트만 전송"""
        if not self.is_configured:
            return False
        import requests
        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        try:
            resp = requests.post(
                url,
                json={"chat_id": self._chat_id, "text": text},
                timeout=10,
            )
            return resp.status_code == 200
        except Exception:
            logger.exception("Telegram 메시지 전송 오류")
            return False

    def _get_telegram_updates(self, offset: Optional[int]) -> list:
        """새 메시지 폴링"""
        if not self.is_configured:
            return []
        import requests
        url = f"https://api.telegram.org/bot{self._bot_token}/getUpdates"
        params = {"timeout": 2, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset + 1
        try:
            resp = requests.get(url, params=params, timeout=5)
            if resp.status_code == 200:
                return resp.json().get("result", [])
        except Exception:
            pass
        return []

    # ── 내부: 긴급 신고 ────────────────────────────────────────────────────

    def _send_sms_112(self, message: str) -> bool:
        """
        112 문자 신고.
        Windows: 기본 SMS앱 또는 mailto: URI로 대체
        실제 SMS 발송은 통신사 API(예: NHN Cloud) 또는 Twilio 필요.
        """
        # 방법 1: Windows 전화/메시지 앱으로 112 문자 열기
        if os.name == "nt":
            try:
                # ms-sms: URI 스킴으로 메시지 앱 열기
                import urllib.parse
                encoded = urllib.parse.quote(message)
                subprocess.Popen(
                    f'explorer "ms-sms:?To=112&Body={encoded}"',
                    shell=True,
                )
                logger.info("Windows SMS 앱으로 112 문자 열기 시도")
                return True
            except Exception:
                logger.exception("Windows SMS 앱 열기 실패")

        # 방법 2: Twilio SMS (TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM 설정 시)
        twilio_sid  = os.getenv("TWILIO_ACCOUNT_SID", "")
        twilio_auth = os.getenv("TWILIO_AUTH_TOKEN", "")
        twilio_from = os.getenv("TWILIO_FROM_NUMBER", "")
        if twilio_sid and twilio_auth and twilio_from:
            try:
                from twilio.rest import Client
                client = Client(twilio_sid, twilio_auth)
                client.messages.create(
                    body=message,
                    from_=twilio_from,
                    to="112",
                )
                logger.info("Twilio로 112 문자 전송")
                return True
            except Exception:
                logger.exception("Twilio SMS 전송 실패")

        return False

    def _call_emergency_contact(self) -> None:
        """
        긴급 연락처 전화 발신.
        Windows: 전화앱 URI 스킴 사용.
        """
        phone = self._emergency_phone.replace("-", "").replace(" ", "")
        if not phone:
            return

        logger.warning("긴급 연락처 전화 시도: %s", self._emergency_phone)

        if os.name == "nt":
            try:
                subprocess.Popen(f'explorer "tel:{phone}"', shell=True)
            except Exception:
                logger.exception("전화 앱 열기 실패")

    # ── 내부: 설정 확인 ────────────────────────────────────────────────────

    def _check_config(self) -> None:
        if not self._bot_token:
            logger.warning(
                "TELEGRAM_BOT_TOKEN 미설정. .env에 추가하면 폰 알림이 활성화됩니다."
            )
        if not self._chat_id:
            logger.warning(
                "TELEGRAM_CHAT_ID 미설정. .env에 추가하면 폰 알림이 활성화됩니다."
            )
        if not self._home_address:
            logger.warning(
                "HOME_ADDRESS 미설정. 112 신고 시 주소가 포함되지 않아요."
            )
