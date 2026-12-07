"""구글·카카오 로그인 → 기기 토큰 발급.

흐름 (앱 기준)
1. `GET /api/auth/providers` — 서버에 설정된 공급자만 받아 버튼을 그린다.
2. `POST /api/auth/nonce` — 이번 로그인에 쓸 일회용 nonce를 받는다.
3. 공급자 로그인 화면에 그 nonce를 넣어 ID 토큰을 받는다.
4. `POST /api/auth/login` `{provider, id_token, nonce, device_name, invite_code?}` — 서버가 검증하고
   기존 기기 토큰(`auth_devices`)을 발급한다. 토큰 원문은 이 응답에만 있다.

가입 통제 (처음 보는 신원)
- 주인: `ARIA_OWNER_IDENTITIES`(`google:<sub>,kakao:<sub>`)에 있거나, `ARIA_OWNER_EMAILS`에 있는 이메일이
  공급자가 확인한(`email_verified`) 이메일일 때. `ARIA_OWNER_USER_ID`(기본 `default`) + 관리자로 묶는다.
- 그 밖: 일회용 초대 코드(`invite_code`)를 같이 내야 가입된다. 없으면 403 `signup_requires_invite`.
- 이미 로그인한 기기는 `POST /api/auth/identities`로 다른 공급자 계정을 더 연결할 수 있다.
"""
from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse

from aria_core.db import auth_identities as identities
from aria_core.db import device_auth as store

from .auth_scopes import USER_SCOPES
from .device_auth import bearer_token
from .oidc import PROVIDER_SPECS, TokenError, VerifiedIdentity, available_providers, verify_id_token
from .rate_limit import LOGIN_LIMITER, NONCE_LIMITER

logger = logging.getLogger("aria.auth")

router = APIRouter(tags=["social-login"])


def _error(status: int, error: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": message, "error": error})


def _env_set(name: str, *, lower: bool = False) -> set[str]:
    values = {value.strip() for value in os.getenv(name, "").split(",") if value.strip()}
    return {value.lower() for value in values} if lower else values


def owner_user_id() -> str:
    return os.getenv("ARIA_OWNER_USER_ID", "").strip() or "default"


def is_owner(verified: VerifiedIdentity) -> bool:
    """서버 설정이 이 신원을 주인으로 정했는가. 처음 연결할 때만 본다 (그 뒤로는 sub로 찾는다)."""
    if f"{verified.provider}:{verified.subject}" in _env_set("ARIA_OWNER_IDENTITIES"):
        return True
    emails = _env_set("ARIA_OWNER_EMAILS", lower=True)
    spec = PROVIDER_SPECS[verified.provider]
    return bool(
        emails and spec.trusts_verified_email and verified.email_verified
        and verified.email and verified.email.strip().lower() in emails
    )


def _verify(payload: dict) -> VerifiedIdentity | JSONResponse:
    """nonce를 먼저 써 버리고(실패해도 재사용 불가) ID 토큰을 검증한다."""
    provider = str(payload.get("provider") or "").strip().lower()
    spec = PROVIDER_SPECS.get(provider)
    if spec is None or not any(item["id"] == provider for item in available_providers()):
        return _error(404, "provider_unavailable", "이 서버에서 쓸 수 없는 로그인 방식이에요.")
    nonce = str(payload.get("nonce") or "")
    if not identities.consume_nonce(nonce):
        logger.warning("auth login refused: nonce_invalid provider=%s", provider)
        return _error(400, "nonce_invalid", "로그인 시간이 지났거나 이미 쓴 요청이에요. 다시 로그인해 주세요.")
    try:
        return verify_id_token(provider, str(payload.get("id_token") or ""), nonce)
    except TokenError as error:
        logger.warning("auth login refused: id_token_invalid provider=%s reason=%s", provider, error.reason)
        return _error(401, "id_token_invalid", str(error))


def _public_identity(identity: dict) -> dict:
    return {"id": identity["id"], "provider": identity["provider"], "user_id": identity["user_id"],
            "linked_via": identity["linked_via"]}


@router.get("/api/auth/providers")
def list_providers() -> dict:
    """설정된 공급자만 알려 준다. 클라이언트 ID를 안 넣은 공급자는 앱에 버튼이 안 보인다."""
    return {"providers": available_providers(), "invite_code": True}


@router.post("/api/auth/nonce")
def create_nonce(request: Request):
    if (limited := NONCE_LIMITER.check(request, "nonce")) is not None:
        return limited
    return identities.issue_nonce()


@router.post("/api/auth/login")
def login(request: Request, payload: dict = Body(...)):
    if (limited := LOGIN_LIMITER.check(request, "login")) is not None:
        return limited
    device_name = str(payload.get("device_name") or "").strip()[:80]
    if not device_name:
        return _error(400, "device_name_required", "기기 이름을 정해 주세요.")
    verified = _verify(payload)
    if isinstance(verified, JSONResponse):
        return verified

    existing = identities.find_identity(verified.provider, verified.subject)
    try:
        if existing is not None:
            result = {**identities.login_existing(existing, device_name), "identity": existing}
            created = False
        elif is_owner(verified):
            result = identities.link_owner_and_login(
                verified.provider, verified.subject, user_id=owner_user_id(), scopes=USER_SCOPES,
                device_name=device_name)
            created = True
            logger.warning("auth owner linked provider=%s user=%s", verified.provider, result["user_id"])
        elif str(payload.get("invite_code") or "").strip():
            result = identities.signup_with_invite(verified.provider, verified.subject,
                                                   str(payload["invite_code"]), device_name)
            created = True
            logger.warning("auth signup provider=%s user=%s", verified.provider, result["user_id"])
        else:
            # 주인 설정(ARIA_OWNER_IDENTITIES)에 쓸 수 있게 sub를 이 Mac의 로그에만 남긴다.
            logger.warning("auth login refused: signup_requires_invite provider=%s sub=%s",
                           verified.provider, verified.subject)
            return _error(403, "signup_requires_invite",
                          "처음 로그인하는 계정이에요. 관리자에게 받은 초대 코드를 같이 넣어 주세요.")
    except store.InviteError as error:
        logger.warning("auth signup refused: invite_%s provider=%s", error.reason, verified.provider)
        return _error(400, "invite_invalid", str(error))
    except identities.IdentityError as error:
        status = 403 if error.reason == "disabled" else 409
        return _error(status, f"identity_{error.reason}", str(error))
    result["identity"] = _public_identity(result["identity"])
    return {**result, "created": created}


@router.get("/api/auth/identities")
def my_identities(request: Request) -> dict:
    """이 기기 사용자에게 연결된 로그인 계정. 토큰이 있어야 한다."""
    device, _ = store.authenticate(bearer_token(request.headers))
    if device is None:
        raise HTTPException(401, "유효한 기기 토큰이 필요해요.")
    return {"identities": [
        {key: row[key] for key in ("id", "provider", "linked_via", "created_at", "last_login_at")}
        for row in identities.list_identities(device.user_id) if not row["disabled_at"]
    ]}


@router.post("/api/auth/identities", status_code=201)
def link_identity(request: Request, payload: dict = Body(...)):
    """이미 로그인한 기기가 다른 공급자 계정을 더 연결한다 (구글로 들어온 주인이 카카오도 쓰게)."""
    if (limited := LOGIN_LIMITER.check(request, "link")) is not None:
        return limited
    device, _ = store.authenticate(bearer_token(request.headers))
    if device is None:
        return _error(401, "device_token_invalid", "유효한 기기 토큰이 필요해요.")
    verified = _verify(payload)
    if isinstance(verified, JSONResponse):
        return verified
    existing = identities.find_identity(verified.provider, verified.subject)
    if existing is not None:
        if existing["user_id"] == device.user_id:
            return JSONResponse(status_code=200, content={"identity": _public_identity(existing), "created": False})
        return _error(409, "identity_already_linked", "이 계정은 다른 ARIA 사용자에 연결돼 있어요.")
    identity = identities.link_to_device_user(verified.provider, verified.subject, user_id=device.user_id,
                                              role=device.role, scopes=device.scopes)
    logger.warning("auth identity linked provider=%s user=%s device=%s", verified.provider, device.user_id,
                   device.device_id)
    return {"identity": _public_identity(identity), "created": True}


# ── 관리 (이 Mac에서만) ──

@router.get("/server/admin/auth/identities")
def admin_list_identities(user_id: str | None = None) -> dict:
    return {"identities": identities.list_identities(user_id)}


@router.delete("/server/admin/auth/identities/{identity_id}")
def admin_disable_identity(identity_id: str) -> dict:
    """이 신원으로 더는 로그인하지 못하게 한다. 이미 받은 기기 토큰은 /server/admin/auth/devices에서 폐기한다."""
    if not identities.disable_identity(identity_id):
        raise HTTPException(404, "그 신원이 없거나 이미 막혀 있어요.")
    return {"disabled": identity_id}
