"""소셜 로그인 신원과 로그인 nonce 저장소.

- 신원 = (공급자, 그 공급자가 준 `sub`). 이메일은 키로 쓰지 않는다(바뀌거나 다른 사람에게 재사용될 수 있다).
- 신원 하나는 ARIA 사용자 하나에 묶이고, 그 사용자에게 줄 역할·범위를 함께 가진다.
  로그인하면 이 값으로 `auth_devices`에 기기 토큰을 만든다 (`device_auth.issue_device`).
- 처음 보는 신원은 세 길로만 생긴다 (`linked_via`).
  - `owner`: 서버 설정이 주인이라고 정한 신원. 주인 사용자 + 관리자.
  - `invite`: 일회용 초대 코드를 같이 낸 신원. 초대 코드의 사용자·범위를 그대로 받는다.
  - `link`: 이미 로그인한 기기가 다른 공급자를 더 연결. 그 기기의 사용자·역할·범위를 받는다.
- 검증(서명·iss·aud·exp·nonce)은 서버(`apps/server/oidc.py`)가 한다. 여기서는 저장만 한다.
"""
from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timedelta

from aria_core.db.connection import Q, atomic, fetchall, fetchone, get_conn
from aria_core.db.device_auth import (
    DEFAULT_TOKEN_TTL,
    InviteError,
    _clean_scopes,
    _insert_device,
    _iso,
    _parse,
    hash_secret,
    normalize_invite_code,
    utcnow,
)

NONCE_TTL = timedelta(minutes=10)
LINK_KINDS = frozenset({"owner", "invite", "link"})


class IdentityError(ValueError):
    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


# ── nonce ──

def issue_nonce(*, now: datetime | None = None) -> dict:
    """로그인 한 번에 쓸 nonce를 만든다. 원문은 돌려주기만 하고 해시를 저장한다."""
    now = now or utcnow()
    nonce = secrets.token_urlsafe(32)
    expires_at = _iso(now + NONCE_TTL)
    conn = get_conn()
    try:
        cur = conn.cursor()
        # 만료된 것은 만들 때마다 지워서 표가 커지지 않게 한다.
        cur.execute(Q("DELETE FROM auth_login_nonces WHERE expires_at <= ?"), (_iso(now),))
        cur.execute(Q("INSERT INTO auth_login_nonces (nonce_hash, created_at, expires_at) VALUES (?, ?, ?)"),
                    (hash_secret(nonce), _iso(now), expires_at))
        conn.commit()
    finally:
        conn.close()
    return {"nonce": nonce, "expires_at": expires_at}


def consume_nonce(nonce: str, *, now: datetime | None = None) -> bool:
    """nonce를 한 번 쓰고 지운다. 모르거나 만료됐으면 False. 같은 nonce로 두 번 오면 한쪽만 True."""
    if not nonce:
        return False
    now = now or utcnow()
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("DELETE FROM auth_login_nonces WHERE nonce_hash = ? AND expires_at > ?"),
                    (hash_secret(nonce), _iso(now)))
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


# ── 신원 ──

def _row(row: dict | None) -> dict | None:
    if row is not None:
        row["scopes"] = json.loads(row["scopes"] or "[]")
    return row


def find_identity(provider: str, subject: str) -> dict | None:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT * FROM auth_identities WHERE provider = ? AND subject = ?"), (provider, subject))
        return _row(fetchone(cur))
    finally:
        conn.close()


def _insert_identity(cur, *, provider: str, subject: str, user_id: str, role: str, scopes: list[str],
                     linked_via: str, now: datetime) -> dict:
    if linked_via not in LINK_KINDS:
        raise ValueError(f"linked_via: {linked_via}")
    cur.execute(Q("SELECT id FROM auth_identities WHERE provider = ? AND subject = ?"), (provider, subject))
    if fetchone(cur) is not None:
        raise IdentityError("already_linked", "이 계정은 이미 ARIA 사용자에 연결돼 있어요.")
    identity_id = str(uuid.uuid4())
    cur.execute(
        Q("INSERT INTO auth_identities (id, provider, subject, user_id, role, scopes, linked_via, created_at, last_login_at)"
          " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"),
        (identity_id, provider, subject, user_id, role, json.dumps(sorted(scopes)), linked_via, _iso(now), _iso(now)),
    )
    return {"id": identity_id, "provider": provider, "subject": subject, "user_id": user_id, "role": role,
            "scopes": sorted(scopes), "linked_via": linked_via}


def login_existing(identity: dict, device_name: str, *, token_ttl: timedelta | None = DEFAULT_TOKEN_TTL,
                   now: datetime | None = None) -> dict:
    """이미 연결된 신원으로 로그인: 그 신원의 사용자·역할·범위로 기기 토큰을 만든다."""
    if identity.get("disabled_at"):
        raise IdentityError("disabled", "이 계정의 ARIA 로그인은 막혀 있어요. 관리자에게 물어봐 주세요.")
    now = now or utcnow()
    with atomic() as conn:
        cur = conn.cursor()
        cur.execute(Q("UPDATE auth_identities SET last_login_at = ? WHERE id = ? AND disabled_at IS NULL"),
                    (_iso(now), identity["id"]))
        if cur.rowcount != 1:
            raise IdentityError("disabled", "이 계정의 ARIA 로그인은 막혀 있어요. 관리자에게 물어봐 주세요.")
        return _insert_device(cur, device_id=str(uuid.uuid4()), user_id=identity["user_id"],
                              scopes=identity["scopes"], role=identity["role"], device_name=device_name,
                              invite_id=None, token_ttl=token_ttl, now=now)


def link_owner_and_login(provider: str, subject: str, *, user_id: str, scopes, device_name: str,
                         token_ttl: timedelta | None = DEFAULT_TOKEN_TTL, now: datetime | None = None) -> dict:
    """주인 신원을 처음 연결하고 관리자 기기 토큰을 만든다. 서버 설정이 주인이라고 확인한 뒤에만 부른다."""
    now = now or utcnow()
    cleaned = sorted({str(scope) for scope in scopes} - {"admin"})
    with atomic() as conn:
        cur = conn.cursor()
        identity = _insert_identity(cur, provider=provider, subject=subject, user_id=user_id, role="admin",
                                    scopes=cleaned, linked_via="owner", now=now)
        device = _insert_device(cur, device_id=str(uuid.uuid4()), user_id=user_id, scopes=cleaned, role="admin",
                                device_name=device_name, invite_id=None, token_ttl=token_ttl, now=now)
    return {**device, "identity": identity}


_INVITE_FAILURE = "초대 코드가 맞지 않거나, 이미 쓰였거나, 만료됐어요."


def signup_with_invite(provider: str, subject: str, invite_code: str, device_name: str, *,
                       token_ttl: timedelta | None = DEFAULT_TOKEN_TTL, now: datetime | None = None) -> dict:
    """처음 보는 신원 + 일회용 초대 코드로 가입한다. 초대 코드 사용, 신원 연결, 기기 토큰 발급을 한 번에 한다."""
    now = now or utcnow()
    code_hash = hash_secret(normalize_invite_code(invite_code))
    with atomic() as conn:
        cur = conn.cursor()
        cur.execute(Q("SELECT * FROM auth_invites WHERE code_hash = ?"), (code_hash,))
        invite = fetchone(cur)
        if invite is None:
            raise InviteError("invalid", _INVITE_FAILURE)
        if invite["used_at"]:
            raise InviteError("used", _INVITE_FAILURE)
        if _parse(invite["expires_at"]) <= now:
            raise InviteError("expired", _INVITE_FAILURE)
        if invite["role"] != "user":
            raise InviteError("admin_not_issuable", _INVITE_FAILURE)
        scopes = _clean_scopes(json.loads(invite["scopes"] or "[]"))
        device_id = str(uuid.uuid4())
        cur.execute(
            Q("UPDATE auth_invites SET used_at = ?, used_by_device_id = ? WHERE id = ? AND used_at IS NULL"),
            (_iso(now), device_id, invite["id"]),
        )
        if cur.rowcount != 1:
            raise InviteError("used", _INVITE_FAILURE)
        identity = _insert_identity(cur, provider=provider, subject=subject, user_id=invite["user_id"], role="user",
                                    scopes=scopes, linked_via="invite", now=now)
        device = _insert_device(cur, device_id=device_id, user_id=invite["user_id"], scopes=scopes, role="user",
                                device_name=device_name, invite_id=invite["id"], token_ttl=token_ttl, now=now)
    return {**device, "identity": identity}


def link_to_device_user(provider: str, subject: str, *, user_id: str, role: str, scopes,
                        now: datetime | None = None) -> dict:
    """이미 로그인한 기기가 다른 공급자 계정을 더 연결한다. 그 기기의 사용자·역할·범위를 그대로 준다."""
    now = now or utcnow()
    with atomic() as conn:
        return _insert_identity(conn.cursor(), provider=provider, subject=subject, user_id=user_id, role=role,
                                scopes=sorted(set(scopes) - {"admin"}), linked_via="link", now=now)


def list_identities(user_id: str | None = None) -> list[dict]:
    sql = ("SELECT id, provider, subject, user_id, role, scopes, linked_via, created_at, last_login_at, disabled_at"
           " FROM auth_identities")
    params: tuple = ()
    if user_id:
        sql += " WHERE user_id = ?"
        params = (user_id,)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q(sql + " ORDER BY created_at"), params)
        return [_row(row) for row in fetchall(cur)]
    finally:
        conn.close()


def disable_identity(identity_id: str, *, now: datetime | None = None) -> bool:
    """이 신원으로 더는 로그인하지 못하게 한다. 이미 받은 기기 토큰은 따로 폐기한다."""
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("UPDATE auth_identities SET disabled_at = ? WHERE id = ? AND disabled_at IS NULL"),
                    (_iso(now or utcnow()), identity_id))
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()
