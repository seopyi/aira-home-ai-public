"""기기별 ARIA 토큰과 일회용 초대 코드 저장소.

흐름: 관리자가 이 Mac에서 초대 코드를 만든다 → 기기가 코드로 등록하고 토큰을 한 번 받는다
→ 이후 요청은 `Authorization: Bearer <토큰>`으로 온다.

- 토큰·초대 코드는 원문을 저장하지 않고 SHA-256 해시만 저장한다. 둘 다 서버가 만든 긴 난수라
  bcrypt 같은 느린 해시가 필요 없고, 해시로 바로 찾을 수 있다 (docs/decision_log 참고).
- 초대 코드는 사용자·범위가 코드에 고정되고, 관리자 역할·`admin` 범위는 발급하지 않는다.
- 범위 이름이 무엇인지는 서버(`apps/server/auth_scopes.py`)가 정한다. 여기서는 저장만 한다.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from aria_core.db.connection import Q, atomic, fetchall, fetchone, get_conn

TOKEN_PREFIX = "aria_dev_"
# 사람이 아이폰에 옮겨 적는 코드라 헷갈리는 글자(0 O 1 I L)를 뺐다. 31글자 × 16자리 ≈ 79비트.
INVITE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
INVITE_GROUPS = 4
INVITE_GROUP_LENGTH = 4
DEFAULT_INVITE_TTL = timedelta(minutes=30)
MAX_INVITE_TTL = timedelta(days=1)
DEFAULT_TOKEN_TTL = timedelta(days=180)
ISSUABLE_ROLES = frozenset({"user"})
ADMIN_SCOPE = "admin"
LAST_USED_WRITE_INTERVAL = timedelta(minutes=1)


class InviteError(ValueError):
    """초대 코드를 만들거나 쓸 수 없을 때. `reason`은 기계가 읽는 이유."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class DeviceIdentity:
    device_id: str
    user_id: str
    device_name: str
    scopes: frozenset[str]
    role: str

    def allows(self, scope: str) -> bool:
        return self.role == "admin" or scope in self.scopes


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def hash_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def normalize_invite_code(code: str) -> str:
    return "".join(ch for ch in str(code or "").upper() if ch.isalnum())


def _new_invite_code() -> str:
    raw = "".join(secrets.choice(INVITE_ALPHABET) for _ in range(INVITE_GROUPS * INVITE_GROUP_LENGTH))
    return "-".join(raw[i:i + INVITE_GROUP_LENGTH] for i in range(0, len(raw), INVITE_GROUP_LENGTH))


def _clean_scopes(scopes) -> list[str]:
    cleaned = sorted({str(scope).strip() for scope in (scopes or []) if str(scope).strip()})
    if ADMIN_SCOPE in cleaned:
        raise InviteError("admin_not_issuable", "관리자 범위는 초대 코드로 발급할 수 없어요.")
    return cleaned


def create_invite(
    user_id: str,
    scopes,
    *,
    role: str = "user",
    ttl: timedelta = DEFAULT_INVITE_TTL,
    note: str | None = None,
    now: datetime | None = None,
) -> dict:
    """초대 코드를 만들고 원문을 한 번만 돌려준다. DB에는 해시만 남는다."""
    user_id = str(user_id or "").strip()
    if not user_id:
        raise InviteError("user_required", "초대할 사용자를 정해 주세요.")
    if role not in ISSUABLE_ROLES:
        raise InviteError("admin_not_issuable", "관리자 역할은 초대 코드로 발급할 수 없어요.")
    if ttl <= timedelta(0) or ttl > MAX_INVITE_TTL:
        raise InviteError("bad_ttl", "초대 코드 유효 시간은 1분에서 24시간 사이여야 해요.")
    cleaned = _clean_scopes(scopes)
    if not cleaned:
        raise InviteError("scopes_required", "기기에 줄 범위를 하나 이상 정해 주세요.")
    now = now or utcnow()
    code = _new_invite_code()
    invite_id = str(uuid.uuid4())
    expires_at = _iso(now + ttl)
    conn = get_conn()
    try:
        conn.cursor().execute(
            Q("INSERT INTO auth_invites (id, code_hash, user_id, scopes, role, note, created_at, expires_at)"
              " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"),
            (invite_id, hash_secret(normalize_invite_code(code)), user_id, json.dumps(cleaned),
             role, note, _iso(now), expires_at),
        )
        conn.commit()
    finally:
        conn.close()
    return {"invite_id": invite_id, "code": code, "user_id": user_id, "scopes": cleaned,
            "role": role, "expires_at": expires_at}


_REDEEM_FAILURE = "초대 코드가 맞지 않거나, 이미 쓰였거나, 만료됐어요."


def redeem_invite(
    code: str,
    device_name: str,
    *,
    token_ttl: timedelta | None = DEFAULT_TOKEN_TTL,
    now: datetime | None = None,
) -> dict:
    """초대 코드를 한 번 쓰고 기기 토큰을 만든다. 토큰 원문은 이 반환값에만 있다."""
    device_name = str(device_name or "").strip()[:80]
    if not device_name:
        raise InviteError("device_name_required", "기기 이름을 정해 주세요.")
    now = now or utcnow()
    code_hash = hash_secret(normalize_invite_code(code))
    with atomic() as conn:
        cur = conn.cursor()
        cur.execute(Q("SELECT * FROM auth_invites WHERE code_hash = ?"), (code_hash,))
        invite = fetchone(cur)
        if invite is None:
            raise InviteError("invalid", _REDEEM_FAILURE)
        if invite["used_at"]:
            raise InviteError("used", _REDEEM_FAILURE)
        if _parse(invite["expires_at"]) <= now:
            raise InviteError("expired", _REDEEM_FAILURE)
        if invite["role"] not in ISSUABLE_ROLES:  # 스키마 CHECK가 막지만 한 번 더 본다
            raise InviteError("admin_not_issuable", _REDEEM_FAILURE)
        scopes = _clean_scopes(json.loads(invite["scopes"] or "[]"))
        device_id = str(uuid.uuid4())
        # 같은 코드로 동시에 두 번 와도 한쪽만 이 UPDATE에 성공한다.
        cur.execute(
            Q("UPDATE auth_invites SET used_at = ?, used_by_device_id = ? WHERE id = ? AND used_at IS NULL"),
            (_iso(now), device_id, invite["id"]),
        )
        if cur.rowcount != 1:
            raise InviteError("used", _REDEEM_FAILURE)
        return _insert_device(cur, device_id=device_id, user_id=invite["user_id"], scopes=scopes,
                              role=invite["role"], device_name=device_name, invite_id=invite["id"],
                              token_ttl=token_ttl, now=now)


def _insert_device(cur, *, device_id: str, user_id: str, scopes: list[str], role: str, device_name: str,
                   invite_id: str | None, token_ttl: timedelta | None, now: datetime) -> dict:
    """토큰을 만들어 해시만 저장하고, 원문이 든 결과를 한 번 돌려준다."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    expires_at = _iso(now + token_ttl) if token_ttl else None
    cur.execute(
        Q("INSERT INTO auth_devices (id, user_id, token_hash, device_name, scopes, role, invite_id, created_at, expires_at)"
          " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"),
        (device_id, user_id, hash_secret(token), device_name, json.dumps(scopes), role, invite_id,
         _iso(now), expires_at),
    )
    return {"device_id": device_id, "token": token, "user_id": user_id, "scopes": scopes,
            "role": role, "device_name": device_name, "expires_at": expires_at}


def authenticate(token: str, *, now: datetime | None = None) -> tuple[DeviceIdentity | None, str | None]:
    """토큰으로 기기를 찾는다. 실패하면 (None, 'unknown'|'revoked'|'expired')."""
    if not token or not token.startswith(TOKEN_PREFIX):
        return None, "unknown"
    now = now or utcnow()
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT * FROM auth_devices WHERE token_hash = ?"), (hash_secret(token),))
        row = fetchone(cur)
        if row is None:
            return None, "unknown"
        if row["revoked_at"]:
            return None, "revoked"
        expires_at = _parse(row["expires_at"])
        if expires_at is not None and expires_at <= now:
            return None, "expired"
        last_used = _parse(row["last_used_at"])
        if last_used is None or now - last_used >= LAST_USED_WRITE_INTERVAL:
            # 요청마다 쓰면 DB 쓰기가 늘어서 1분에 한 번만 남긴다.
            cur.execute(Q("UPDATE auth_devices SET last_used_at = ? WHERE id = ?"), (_iso(now), row["id"]))
            conn.commit()
    finally:
        conn.close()
    return DeviceIdentity(
        device_id=row["id"],
        user_id=row["user_id"],
        device_name=row["device_name"],
        scopes=frozenset(json.loads(row["scopes"] or "[]")),
        role=row["role"],
    ), None


def revoke_device(device_id: str, *, now: datetime | None = None) -> bool:
    """기기 토큰을 폐기한다. 이미 폐기됐거나 없으면 False."""
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            Q("UPDATE auth_devices SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL"),
            (_iso(now or utcnow()), device_id),
        )
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def set_device_role(device_id: str, role: str) -> bool:
    """이미 등록된 기기의 역할을 바꾼다. 관리자로 올리는 유일한 길이며, 이 Mac에서만 부른다.

    초대 코드로는 관리자를 만들 수 없다. 주인이 자기 기기를 등록한 뒤 이 Mac에서 직접 올린다.
    폐기된 기기는 바꾸지 않는다 (없거나 폐기됐으면 False).
    """
    if role not in {"user", "admin"}:
        raise ValueError("역할은 user 또는 admin이에요.")
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("UPDATE auth_devices SET role = ? WHERE id = ? AND revoked_at IS NULL"), (role, device_id))
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


def list_devices(user_id: str | None = None) -> list[dict]:
    """관리 화면용 목록. 토큰 해시는 돌려주지 않는다."""
    sql = ("SELECT id, user_id, device_name, scopes, role, created_at, expires_at, revoked_at, last_used_at"
           " FROM auth_devices")
    params: tuple = ()
    if user_id:
        sql += " WHERE user_id = ?"
        params = (user_id,)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q(sql + " ORDER BY created_at"), params)
        rows = fetchall(cur)
    finally:
        conn.close()
    for row in rows:
        row["scopes"] = json.loads(row["scopes"] or "[]")
    return rows
