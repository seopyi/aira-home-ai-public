"""
FCM 푸시 알림 발송 모듈 (Firebase Cloud Messaging)

iOS / Android 동시 지원. firebase-admin SDK 사용.

설정:
  .env 파일에 FIREBASE_CREDENTIALS_PATH=path/to/serviceAccountKey.json 추가
  또는 FIREBASE_PROJECT_ID + FIREBASE_PRIVATE_KEY + FIREBASE_CLIENT_EMAIL 개별 설정

  Firebase Console → 프로젝트 설정 → 서비스 계정 → 새 비공개 키 생성

설치:
  pip install firebase-admin

사용:
  from fcm_sender import send_push, send_push_to_user, register_token, FCMSender

  # 단일 토큰으로 발송
  send_push(token="...", title="알람", body="일어날 시간이에요!")

  # 특정 유저의 모든 디바이스로 발송
  send_push_to_user(user_id="default", title="JARVIS", body="취침 기록했어요.")

  # 디바이스 토큰 등록
  register_token(user_id="default", token="...", platform="android")
"""
from __future__ import annotations

import logging
import os
import uuid
import json
from datetime import datetime
from typing import Optional

logger = logging.getLogger("fcm_sender")

# ─────────────────────────────────────────────────────────────────────────────
# Firebase Admin 초기화 (지연 로드, 없으면 graceful 비활성화)
# ─────────────────────────────────────────────────────────────────────────────

_firebase_app = None
_fcm_enabled = False


def _init_firebase() -> bool:
    """Firebase Admin SDK 초기화. 성공 시 True."""
    global _firebase_app, _fcm_enabled
    if _fcm_enabled:
        return True

    try:
        import firebase_admin
        from firebase_admin import credentials
    except ImportError:
        logger.warning("firebase-admin 미설치. pip install firebase-admin")
        return False

    # 이미 초기화된 앱 재사용
    if firebase_admin._apps:
        _firebase_app = firebase_admin.get_app()
        _fcm_enabled = True
        return True

    # 1) JSON 파일 경로
    cred_path = os.getenv("FIREBASE_CREDENTIALS_PATH", "")
    if cred_path and os.path.exists(cred_path):
        cred = credentials.Certificate(cred_path)
        _firebase_app = firebase_admin.initialize_app(cred)
        _fcm_enabled = True
        logger.info("Firebase Admin 초기화 완료 (JSON 파일)")
        return True

    # 2) 환경변수 개별 설정
    project_id = os.getenv("FIREBASE_PROJECT_ID", "")
    private_key = os.getenv("FIREBASE_PRIVATE_KEY", "").replace("\\n", "\n")
    client_email = os.getenv("FIREBASE_CLIENT_EMAIL", "")

    if project_id and private_key and client_email:
        cred = credentials.Certificate({
            "type": "service_account",
            "project_id": project_id,
            "private_key": private_key,
            "client_email": client_email,
            "token_uri": "https://oauth2.googleapis.com/token",
        })
        _firebase_app = firebase_admin.initialize_app(cred)
        _fcm_enabled = True
        logger.info("Firebase Admin 초기화 완료 (환경변수)")
        return True

    logger.warning(
        "Firebase 인증 정보 없음. .env에 FIREBASE_CREDENTIALS_PATH 또는 "
        "FIREBASE_PROJECT_ID/PRIVATE_KEY/CLIENT_EMAIL 설정 필요"
    )
    return False


# ─────────────────────────────────────────────────────────────────────────────
# 토큰 관리 (DB)
# ─────────────────────────────────────────────────────────────────────────────

DEFAULT_USER = "default"


def register_token(
    token: str,
    user_id: str = DEFAULT_USER,
    platform: str = "android",
    device_name: Optional[str] = None,
) -> str:
    """FCM 디바이스 토큰 등록/갱신. 반환: record id"""
    from aria_core.db.connection import get_conn, Q, fetchone, now_iso
    now = now_iso()
    conn = get_conn()
    cur = conn.cursor()
    # 이미 있으면 last_seen 갱신
    cur.execute(Q("SELECT id FROM device_tokens WHERE token = ?"), (token,))
    existing = fetchone(cur)
    if existing:
        cur.execute(
            Q("UPDATE device_tokens SET last_seen=?, is_active=1, user_id=? WHERE id=?"),
            (now, user_id, existing["id"]),
        )
        conn.commit()
        conn.close()
        return existing["id"]
    rid = str(uuid.uuid4())
    cur.execute(
        Q("""INSERT INTO device_tokens
             (id, user_id, token, platform, device_name, is_active, created_at, last_seen)
             VALUES (?,?,?,?,?,1,?,?)"""),
        (rid, user_id, token, platform, device_name, now, now),
    )
    conn.commit()
    conn.close()
    logger.info("FCM 토큰 등록: user=%s platform=%s", user_id, platform)
    return rid


def unregister_token(token: str, user_id: str | None = None) -> bool:
    """Deactivate an owned token; internal invalid-token cleanup may omit user."""
    from aria_core.db.connection import get_conn, Q
    conn = get_conn()
    try:
        cur = conn.cursor()
        sql = "UPDATE device_tokens SET is_active=0 WHERE token=?"
        params = [token]
        if user_id is not None:
            sql += " AND user_id=?"
            params.append(user_id)
        cur.execute(Q(sql), params)
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def get_user_tokens(user_id: str = DEFAULT_USER) -> list[str]:
    """특정 유저의 활성 FCM 토큰 목록"""
    from aria_core.db.connection import get_conn, Q, fetchall
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("SELECT token FROM device_tokens WHERE user_id=? AND is_active=1"),
        (user_id,),
    )
    rows = fetchall(cur)
    conn.close()
    return [r["token"] for r in rows]


# ─────────────────────────────────────────────────────────────────────────────
# 발송
# ─────────────────────────────────────────────────────────────────────────────

def send_push(
    token: str,
    title: str,
    body: str,
    data: Optional[dict] = None,
    sound: str = "default",
) -> bool:
    """
    단일 FCM 토큰으로 푸시 발송.
    반환: True=성공, False=실패(토큰 무효 등)
    """
    if not _init_firebase():
        logger.debug("FCM 비활성화 상태 — 발송 건너뜀: %s", title)
        return False

    try:
        from firebase_admin import messaging

        msg = messaging.Message(
            notification=messaging.Notification(title=title, body=body),
            android=messaging.AndroidConfig(
                notification=messaging.AndroidNotification(sound=sound),
                priority="high",
            ),
            apns=messaging.APNSConfig(
                payload=messaging.APNSPayload(
                    aps=messaging.Aps(sound=sound, badge=1,
                                      category="ARIA_PRACTICE" if (data or {}).get("alarm_type") == "goal_nudge" else None)
                )
            ),
            data={k: str(v) for k, v in (data or {}).items()},
            token=token,
        )
        result = messaging.send(msg)
        logger.info("FCM 발송 성공: %s → %s", title, result)
        return True

    except Exception as e:
        err_str = str(e)
        # 무효 토큰이면 DB에서 비활성화
        if "registration-token-not-registered" in err_str or "invalid-argument" in err_str:
            logger.warning("무효 토큰 비활성화: %s", token[:20])
            try:
                unregister_token(token)
            except Exception:
                pass
        else:
            logger.error("FCM 발송 실패: %s — %s", title, e)
        return False


def send_push_to_user(
    title: str,
    body: str,
    user_id: str = DEFAULT_USER,
    data: Optional[dict] = None,
    sound: str = "default",
) -> int:
    """
    특정 유저의 모든 활성 디바이스로 발송.
    반환: 성공한 발송 수
    """
    tokens = get_user_tokens(user_id)
    if not tokens:
        logger.debug("등록된 FCM 토큰 없음: user=%s", user_id)
        return 0

    success = 0
    for token in tokens:
        if send_push(token, title, body, data=data, sound=sound):
            success += 1
    return success


def send_multicast(
    tokens: list[str],
    title: str,
    body: str,
    data: Optional[dict] = None,
) -> int:
    """여러 토큰에 한 번에 발송 (MulticastMessage). 반환: 성공 수."""
    if not tokens:
        return 0
    if not _init_firebase():
        return 0

    try:
        from firebase_admin import messaging

        msg = messaging.MulticastMessage(
            notification=messaging.Notification(title=title, body=body),
            android=messaging.AndroidConfig(priority="high"),
            apns=messaging.APNSConfig(
                payload=messaging.APNSPayload(aps=messaging.Aps(sound="default", badge=1,
                    category="ARIA_PRACTICE" if (data or {}).get("alarm_type") == "goal_nudge" else None))
            ),
            data={k: str(v) for k, v in (data or {}).items()},
            tokens=tokens,
        )
        resp = messaging.send_each_for_multicast(msg)
        logger.info("FCM multicast: %d성공 / %d실패", resp.success_count, resp.failure_count)

        # 무효 토큰 비활성화
        for idx, r in enumerate(resp.responses):
            if not r.success:
                err = str(getattr(r, "exception", ""))
                if "registration-token-not-registered" in err:
                    try:
                        unregister_token(tokens[idx])
                    except Exception:
                        pass

        return resp.success_count

    except Exception as e:
        logger.error("FCM multicast 실패: %s", e)
        return 0


# ─────────────────────────────────────────────────────────────────────────────
# 편의 함수 (JARVIS 이벤트별)
# ─────────────────────────────────────────────────────────────────────────────

class FCMSender:
    """JARVIS 이벤트별 푸시 알림 발송 편의 클래스."""

    def __init__(self, user_id: str = DEFAULT_USER):
        self.user_id = user_id

    def _send(self, title: str, body: str, data: Optional[dict] = None, sound: str = "default") -> int:
        return send_push_to_user(title, body, user_id=self.user_id, data=data, sound=sound)

    def _send_alarm_to_user(self, alarm: dict, title: str, body: str, data: dict, sound: str) -> int:
        return send_push_to_user(
            title=title,
            body=body,
            user_id=str(alarm.get("user_id") or self.user_id),
            data=data,
            sound=sound,
        )

    # ── 알람 ──────────────────────────────────────────────────────────────

    def alarm(self, alarm_title: str, alarm_id: str = "") -> int:
        return self._send(
            title="⏰ 알람",
            body=alarm_title,
            data={"type": "alarm", "alarm_id": alarm_id},
            sound="alarm",
        )

    def wake_up_alarm(self, alarm_id: str = "") -> int:
        return self._send(
            title="🌅 기상 알람",
            body="일어날 시간이에요! 좋은 아침이에요.",
            data={"type": "wake_up", "alarm_id": alarm_id},
            sound="alarm",
        )

    def alarm_event(self, alarm: dict) -> int:
        alarm_type = str(alarm.get("alarm_type") or "reminder")
        delivery_mode = str(alarm.get("delivery_mode") or "notification")
        alarm_id = str(alarm.get("id") or "")
        event_id = str(alarm.get("event_id") or "")
        task_id = str(alarm.get("task_id") or "")
        route = None
        extra: dict = {}
        raw_payload = alarm.get("payload_json")
        if raw_payload:
            try:
                extra = json.loads(str(raw_payload))
                route = str(extra.get("route") or route or "")
            except Exception:
                extra = {}

        if alarm_type == "wake_up":
            title = "🌅 기상 알람"
            body = str(alarm.get("title") or "일어날 시간이에요!")
            route = route or "aria"
        elif alarm_type == "schedule_reminder":
            title = "📅 일정 알림"
            body = str(alarm.get("title") or "곧 일정이 있어요.")
            route = route or "schedule"
        elif alarm_type == "departure_reminder":
            title = "🚪 출발 준비"
            body = str(alarm.get("title") or "출발 준비할 시간이에요.")
            route = route or "briefing"
        elif alarm_type == "sleep_briefing":
            title = "🌙 취침 브리핑"
            body = str(alarm.get("title") or "자기 전 브리핑을 확인해 주세요.")
            route = route or "briefing"
        elif alarm_type == "goal_nudge":
            title = "오늘의 작은 실천"
            body = str(extra.get("message") or "오늘도 나를 위한 시간을 잠깐 가져볼까요?")
            route = "goals"
        else:
            title = "⏰ 알림" if delivery_mode == "notification" else "⏰ 알람"
            body = str(alarm.get("title") or "설정한 시간이 되었어요.")
            route = route or "today"

        data = {
            "type": "alarm",
            "alarm_id": alarm_id,
            "alarm_type": alarm_type,
            "delivery_mode": delivery_mode,
            "priority": str(alarm.get("priority") or 1),
            "event_id": event_id,
            "task_id": task_id,
            "route": route,
            "trigger_at": str(alarm.get("trigger_at") or ""),
            "user_id": str(alarm.get("user_id") or self.user_id),
            "action": "open_" + route,
        }
        for key, value in extra.items():
            if key not in data and value is not None:
                data[key] = str(value)

        return self._send_alarm_to_user(
            alarm,
            title=title,
            body=body,
            data=data,
            sound="alarm" if delivery_mode == "alarm" else "default",
        )

    # ── 행동 감지 이벤트 ─────────────────────────────────────────────────

    def sleep_detected(self) -> int:
        return self._send(
            title="😴 취침 감지",
            body="잠드셨네요. 수면 기록을 시작할게요.",
            data={"type": "sleep_detected"},
        )

    def wake_detected(self, sleep_duration_min: int = 0) -> int:
        h, m = divmod(sleep_duration_min, 60)
        dur = f"{h}시간 {m}분" if h > 0 else f"{m}분"
        return self._send(
            title="☀️ 기상 감지",
            body=f"{dur} 주무셨어요. 오늘도 힘차게 시작해봐요!",
            data={"type": "wake_detected", "duration_min": str(sleep_duration_min)},
        )

    def sitting_too_long(self, minutes: int) -> int:
        return self._send(
            title="🧘 스트레칭 시간",
            body=f"{minutes}분째 앉아계세요. 잠깐 일어나서 스트레칭해 보세요!",
            data={"type": "sitting_too_long", "minutes": str(minutes)},
        )

    def posture_bad(self, score: float) -> int:
        return self._send(
            title="🪑 자세 알림",
            body=f"자세 점수가 {score:.0f}점이에요. 등을 펴봐요!",
            data={"type": "posture_bad", "score": str(score)},
        )

    def intruder_detected(self) -> int:
        return self._send(
            title="⚠️ 침입자 감지",
            body="외출 중 집에 모르는 사람이 감지됐어요. 확인해 보세요!",
            data={"type": "intruder"},
            sound="alarm",
        )

    # ── 일정/컨디션 알림 ─────────────────────────────────────────────────

    def event_reminder(self, event_title: str, minutes_before: int = 30) -> int:
        return self._send(
            title="📅 일정 알림",
            body=f"{minutes_before}분 후 '{event_title}' 일정이 있어요.",
            data={"type": "event_reminder", "title": event_title},
        )

    def condition_alert(self, score: int, advice: str) -> int:
        return self._send(
            title=f"💡 오늘 컨디션 {score}점",
            body=advice,
            data={"type": "condition", "score": str(score)},
        )

    def weekly_report_ready(self) -> int:
        return self._send(
            title="📊 주간 리포트",
            body="이번 주 리포트가 준비됐어요. 확인해 보세요!",
            data={"type": "weekly_report"},
        )
