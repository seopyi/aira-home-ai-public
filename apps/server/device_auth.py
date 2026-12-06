"""기기 토큰 인증: 미들웨어와 등록·폐기 API.

`ARIA_AUTH_MODE`
- `off`: 아무것도 보지 않는다.
- `log` (기본): 토큰을 읽어 `request.state.auth`에 두고, 문제가 있으면 기록만 하고 통과시킨다.
  기록하는 것: 토큰 없음, 잘못된·폐기된·만료된 토큰, 범위 밖, 쿼리·본문 `user_id`와 토큰 사용자 불일치,
  범위 표에 없는 경로.
- `enforce`: 아직 구현 전이다. 지금은 log처럼 동작하고 그 사실을 오류 로그로 남긴다.

이 Mac에서 직접 온 요청(`is_direct_local_request`)은 지금처럼 믿고 기록하지 않는다.
돈 관리 전용 토큰(`ARIA_FINANCE_API_TOKEN`)은 `finance_service`가 따로 검사하므로 기기 토큰으로 보지 않는다.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import timedelta

from fastapi import APIRouter, Body, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from aria_core.db import device_auth as store

from .auth_scopes import PRESETS, PUBLIC, SELF, UNMAPPED, required_scope, validate_scopes
from .security import is_direct_local_request

logger = logging.getLogger("aria.auth")

AUTH_MODES = ("off", "log", "enforce")
DEFAULT_AUTH_MODE = "log"
MAX_INSPECTED_BODY = 256 * 1024
_MISSING = object()
_warned_enforce = False


def auth_mode() -> str:
    """요청마다 환경 변수를 읽어 재시작 없이 테스트·전환할 수 있게 한다."""
    value = os.getenv("ARIA_AUTH_MODE", DEFAULT_AUTH_MODE).strip().lower()
    if value not in AUTH_MODES:
        logger.error("ARIA_AUTH_MODE=%r 은 알 수 없는 값이라 %s 모드로 동작합니다.", value, DEFAULT_AUTH_MODE)
        return DEFAULT_AUTH_MODE
    return value


@dataclass(frozen=True)
class AuthProblem:
    kind: str  # missing_token | invalid_token | scope_denied | user_mismatch | unmapped_route
    detail: str = ""


@dataclass
class AuthContext:
    mode: str
    principal: str = "anonymous"  # device | local | finance-token | anonymous
    required_scope: str = UNMAPPED
    device: store.DeviceIdentity | None = None
    problems: list[AuthProblem] = field(default_factory=list)

    @property
    def user_id(self) -> str | None:
        return self.device.user_id if self.device else None


def bearer_token(headers) -> str:
    value = headers.get("authorization", "")
    scheme, _, token = value.partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def _is_finance_token(token: str) -> bool:
    expected = os.getenv("ARIA_FINANCE_API_TOKEN", "").strip()
    return bool(expected) and hmac.compare_digest(expected, token)


def build_context(request: Request, mode: str, body_user=_MISSING) -> AuthContext:
    """요청 하나를 보고 누가·무엇을 하려는지, 무엇이 문제인지 정리한다. 막지는 않는다."""
    context = AuthContext(mode=mode, required_scope=required_scope(request.method, request.url.path))
    token = bearer_token(request.headers)
    if token and _is_finance_token(token):
        context.principal = "finance-token"
        return context
    if token:
        device, reason = store.authenticate(token)
        if device is None:
            context.problems.append(AuthProblem("invalid_token", reason or "unknown"))
        else:
            context.principal = "device"
            context.device = device
    elif is_direct_local_request(request):
        context.principal = "local"
        return context

    required = context.required_scope
    if required == UNMAPPED:
        context.problems.append(AuthProblem("unmapped_route"))
    elif required == PUBLIC:
        pass
    elif context.device is None:
        if not token:
            context.problems.append(AuthProblem("missing_token", required))
    elif required != SELF and not context.device.allows(required):
        context.problems.append(AuthProblem("scope_denied", required))

    if context.device is not None:
        claimed = list(request.query_params.getlist("user_id"))
        if body_user is not _MISSING:
            claimed.append(body_user)
        for user_id in claimed:
            if str(user_id) != context.device.user_id:
                context.problems.append(AuthProblem("user_mismatch", f"claimed={user_id} token={context.device.user_id}"))
    return context


def _log(context: AuthContext, method: str, path: str) -> None:
    label = "enforce(미구현→log)" if context.mode == "enforce" else context.mode
    who = f"device={context.device.device_id}" if context.device else f"principal={context.principal}"
    for problem in context.problems:
        logger.warning("auth[%s] %s %s %s %s %s", label, problem.kind, method, path, who, problem.detail)


def _is_json(headers) -> bool:
    return "json" in headers.get("content-type", "").lower()


async def _buffer_body(receive):
    """본문을 다 읽고, 아래 앱이 같은 본문을 다시 받을 수 있게 돌려준다."""
    messages = []
    while True:
        message = await receive()
        messages.append(message)
        if message["type"] != "http.request" or not message.get("more_body", False):
            break
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.request")

    async def replay():
        if messages:
            return messages.pop(0)
        # 본문을 다 넘긴 뒤에는 원래 receive로 연결 끊김 등을 기다린다 (스트리밍 응답).
        return await receive()

    return body, replay


def _body_user_id(body: bytes):
    if not body or len(body) > MAX_INSPECTED_BODY:
        return _MISSING
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return _MISSING
    if isinstance(payload, dict) and "user_id" in payload:
        return payload["user_id"]
    return _MISSING


class DeviceAuthMiddleware:
    """순수 ASGI 미들웨어. 스트리밍 응답을 감싸지 않으므로 SSE도 그대로 흐른다."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        mode = auth_mode()
        if mode == "off":
            return await self.app(scope, receive, send)
        global _warned_enforce
        if mode == "enforce" and not _warned_enforce:
            _warned_enforce = True
            logger.error("ARIA_AUTH_MODE=enforce 는 아직 구현 전이라 요청을 막지 않고 log 모드처럼 기록만 합니다.")
        request = Request(scope)
        body_user = _MISSING
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and _is_json(request.headers):
            body, receive = await _buffer_body(receive)
            body_user = _body_user_id(body)
        context = await run_in_threadpool(build_context, request, mode, body_user)
        scope.setdefault("state", {})["auth"] = context
        _log(context, request.method, request.url.path)
        await self.app(scope, receive, send)


# ── API ──

router = APIRouter(tags=["device-auth"])


@router.post("/server/admin/auth/invites", status_code=201)
def create_invite(payload: dict = Body(...)) -> dict:
    """초대 코드 발급. `/server/admin` 아래라 이 Mac에서 직접 온 요청만 닿는다."""
    if str(payload.get("role") or "user") != "user":
        raise HTTPException(400, "관리자 역할은 초대 코드로 발급할 수 없어요.")
    preset = payload.get("preset")
    if preset is not None and str(preset) not in PRESETS:
        raise HTTPException(400, f"모르는 범위 묶음이에요. 가능한 값: {', '.join(sorted(PRESETS))}")
    try:
        scopes = validate_scopes(list(PRESETS[str(preset)]) if preset else payload.get("scopes") or [])
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    try:
        ttl = timedelta(minutes=int(payload.get("ttl_minutes") or 30))
        return store.create_invite(str(payload.get("user_id") or ""), scopes, ttl=ttl,
                                   note=str(payload["note"])[:200] if payload.get("note") else None)
    except (TypeError, ValueError) as error:
        raise HTTPException(400, str(error)) from None


@router.get("/server/admin/auth/devices")
def list_devices(user_id: str | None = None) -> dict:
    return {"devices": store.list_devices(user_id)}


@router.delete("/server/admin/auth/devices/{device_id}")
def revoke_device(device_id: str) -> dict:
    if not store.revoke_device(device_id):
        raise HTTPException(404, "그 기기가 없거나 이미 폐기됐어요.")
    return {"revoked": device_id}


@router.post("/api/auth/register", status_code=201)
def register_device(payload: dict = Body(...)) -> dict:
    """초대 코드로 기기를 등록하고 토큰을 한 번만 돌려준다."""
    try:
        return store.redeem_invite(str(payload.get("invite_code") or ""), str(payload.get("device_name") or ""))
    except store.InviteError as error:
        logger.warning("auth register refused: %s", error.reason)
        raise HTTPException(400, str(error)) from None


@router.delete("/api/auth/devices/current")
def revoke_current_device(request: Request) -> dict:
    """이 기기 스스로 토큰을 폐기한다 (로그아웃). 인증 모드와 상관없이 유효한 토큰이 필요하다."""
    device, _ = store.authenticate(bearer_token(request.headers))
    if device is None:
        raise HTTPException(401, "유효한 기기 토큰이 필요해요.")
    store.revoke_device(device.device_id)
    return {"revoked": device.device_id}
