"""기기 토큰 인증: 미들웨어와 등록·폐기 API.

`ARIA_AUTH_MODE`
- `off`: 아무것도 보지 않는다.
- `log` (기본): 토큰을 읽어 `request.state.auth`에 두고, 문제가 있으면 기록만 하고 통과시킨다.
  기록하는 것: 토큰 없음, 잘못된·폐기된·만료된 토큰, 범위 밖, 쿼리·본문 `user_id`와 토큰 사용자 불일치,
  범위 표에 없는 경로.
  log 모드는 동작을 바꾸지 않는다. 요청의 `user_id`도 그대로 둔다 (불일치는 기록만).
- `enforce`: 같은 검사를 하고 막는다.
  - 토큰 없음·모르는·폐기된·만료된 토큰 → 401, 범위 밖·범위 표에 없는 경로 → 403.
  - 유효한 토큰이면 쿼리·JSON 본문의 `user_id`를 토큰 사용자로 덮어쓴다. 그래서 남의 자원은
    "내 것 중에 없음"이 되어 각 API가 404를 돌려준다.
  - 401·403 응답에는 `error`(기계용 코드)와 `X-ARIA-Auth-Error` 헤더를 붙여
    Cloudflare 외부 연결 키 문제와 구분할 수 있게 한다.

이 Mac에서 직접 온 요청(`is_direct_local_request`)은 어느 모드에서나 믿고 통과시킨다.
돈 관리 전용 토큰(`ARIA_FINANCE_API_TOKEN`)은 `finance_service`가 따로 검사하므로 기기 토큰으로 보지 않는다.
enforce에서는 돈 관리 경로(`finance:*`)에서만 통한다.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import timedelta

from urllib.parse import parse_qsl, urlencode

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from aria_core.db import device_auth as store

from .auth_scopes import ADMIN, PRESETS, PUBLIC, SELF, UNMAPPED, required_scope, validate_scopes
from .rate_limit import LOGIN_LIMITER
from .security import is_direct_local_request
from .tool_permissions import caller_from_auth, reset_caller, set_caller

logger = logging.getLogger("aria.auth")

AUTH_MODES = ("off", "log", "enforce")
DEFAULT_AUTH_MODE = "log"
MAX_INSPECTED_BODY = 1024 * 1024
_MISSING = object()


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
    who = f"device={context.device.device_id}" if context.device else f"principal={context.principal}"
    for problem in context.problems:
        logger.warning("auth[%s] %s %s %s %s %s", context.mode, problem.kind, method, path, who, problem.detail)


# ── 강제 모드 판정 ──

@dataclass(frozen=True)
class Denial:
    status: int
    error: str  # 기계가 읽는 코드. 클라이언트는 이걸로 Cloudflare 문제와 구분한다.
    message: str


_NOT_CLOUDFLARE = " 외부 연결 키(Cloudflare) 문제가 아니라 ARIA 기기 토큰 문제예요."
_TOKEN_DENIALS = {
    "missing": Denial(401, "device_token_missing",
                      "이 기기는 ARIA에 등록되지 않았어요. 설정에서 초대 코드로 기기를 등록해 주세요." + _NOT_CLOUDFLARE),
    "unknown": Denial(401, "device_token_invalid",
                      "알 수 없는 기기 토큰이에요. 초대 코드로 기기를 다시 등록해 주세요." + _NOT_CLOUDFLARE),
    "revoked": Denial(401, "device_token_revoked",
                      "이 기기의 토큰은 폐기됐어요. 새 초대 코드로 다시 등록해 주세요." + _NOT_CLOUDFLARE),
    "expired": Denial(401, "device_token_expired",
                      "이 기기의 토큰이 만료됐어요. 새 초대 코드로 다시 등록해 주세요." + _NOT_CLOUDFLARE),
}


def _scope_denial(scope: str) -> Denial:
    if scope == UNMAPPED:
        return Denial(403, "route_not_mapped", "권한 표에 없는 경로라 기기 토큰으로는 열 수 없어요.")
    if scope == ADMIN:
        return Denial(403, "admin_required", "관리 기능은 이 Mac이나 관리자 기기에서만 쓸 수 있어요.")
    return Denial(403, "scope_denied", f"이 기기에는 '{scope}' 권한이 없어요.")


def enforcement(context: AuthContext) -> Denial | None:
    """enforce 모드에서 이 요청을 막아야 하면 이유를, 통과면 None을 돌려준다."""
    required = context.required_scope
    if context.mode != "enforce" or context.principal == "local" or required == PUBLIC:
        return None
    if context.principal == "finance-token":
        # 돈 관리 토큰은 돈 관리 경로 전용이다. 다른 경로에서는 토큰이 없는 것과 같다.
        return None if required.startswith("finance:") else _TOKEN_DENIALS["missing"]
    for problem in context.problems:
        if problem.kind == "invalid_token":
            return _TOKEN_DENIALS.get(problem.detail, _TOKEN_DENIALS["unknown"])
    if context.device is None:
        return _TOKEN_DENIALS["missing"]
    if required == SELF:
        return None
    if required == UNMAPPED:
        return None if context.device.role == "admin" else _scope_denial(UNMAPPED)
    if not context.device.allows(required):
        return _scope_denial(required)
    return None


def denial_response(denial: Denial) -> JSONResponse:
    headers = {"X-ARIA-Auth-Error": denial.error}
    if denial.status == 401:
        headers["WWW-Authenticate"] = f'Bearer realm="aria-device", error="{denial.error}"'
    return JSONResponse(status_code=denial.status, headers=headers,
                        content={"detail": denial.message, "error": denial.error, "auth": "device_token"})


# ── 요청 본문·쿼리 ──

def _is_json(headers) -> bool:
    return "json" in headers.get("content-type", "").lower()


async def _buffer_body(receive):
    """본문을 다 읽는다. 아래 앱에 넘길 receive는 `_replay`로 만든다."""
    messages = []
    while True:
        message = await receive()
        messages.append(message)
        if message["type"] != "http.request" or not message.get("more_body", False):
            break
    body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.request")
    return body, messages


def _replay(body: bytes, messages: list, receive):
    """아래 앱이 (바뀌었을 수도 있는) 본문을 한 번에 받게 하고, 그 뒤로는 원래 receive를 쓴다."""
    tail = [m for m in messages if m["type"] != "http.request"]
    pending = [{"type": "http.request", "body": body, "more_body": False}, *tail]

    async def replay():
        if pending:
            return pending.pop(0)
        # 본문을 다 넘긴 뒤에는 원래 receive로 연결 끊김 등을 기다린다 (스트리밍 응답).
        return await receive()

    return replay


def _json_payload(body: bytes):
    """JSON 본문을 읽는다. 비었거나 JSON이 아니면 _MISSING, 너무 크면 None."""
    if not body:
        return _MISSING
    if len(body) > MAX_INSPECTED_BODY:
        return None
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return _MISSING


def _pinned_query(query_string: bytes, user_id: str) -> bytes:
    pairs = [(k, v) for k, v in parse_qsl(query_string.decode("latin-1"), keep_blank_values=True) if k != "user_id"]
    pairs.append(("user_id", user_id))
    return urlencode(pairs).encode("latin-1")


def _with_header(headers: list, name: bytes, value: bytes) -> list:
    return [(k, v) for k, v in headers if k.lower() != name] + [(name, value)]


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
        request = Request(scope)
        body = None
        payload = _MISSING
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and _is_json(request.headers):
            body, messages = await _buffer_body(receive)
            payload = _json_payload(body)
        body_user = payload["user_id"] if isinstance(payload, dict) and "user_id" in payload else _MISSING
        context = await run_in_threadpool(build_context, request, mode, body_user)
        scope.setdefault("state", {})["auth"] = context
        _log(context, request.method, request.url.path)

        denial = enforcement(context)
        if denial is None and mode == "enforce" and context.device is not None and payload is None:
            denial = Denial(413, "body_too_large", "본문이 너무 커서 사용자 확인을 할 수 없어요.")
        if denial is not None:
            logger.warning("auth[enforce] denied %s %s %s %s", denial.error, request.method, request.url.path,
                           f"device={context.device.device_id}" if context.device else f"principal={context.principal}")
            return await denial_response(denial)(scope, receive, send)

        if mode == "enforce" and context.device is not None and context.required_scope != ADMIN:
            # 사용자는 토큰이 정한다. 클라이언트가 보낸 user_id는 버리고 토큰 사용자로 덮어쓴다.
            user_id = context.device.user_id
            scope = dict(scope)
            scope["query_string"] = _pinned_query(scope.get("query_string", b""), user_id)
            if isinstance(payload, dict):
                payload = {**payload, "user_id": user_id}
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                scope["headers"] = _with_header(list(scope["headers"]), b"content-length", str(len(body)).encode())
        if body is not None:
            receive = _replay(body, messages, receive)
        # 대화가 부르는 도구가 이 요청자의 권한으로 실행되게 한다 (tool_permissions).
        caller = set_caller(caller_from_auth(context))
        try:
            await self.app(scope, receive, send)
        finally:
            reset_caller(caller)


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


@router.put("/server/admin/auth/devices/{device_id}/role")
def change_device_role(device_id: str, payload: dict = Body(...)) -> dict:
    """등록된 기기를 관리자로 올리거나 내린다. `/server/admin` 아래라 이 Mac에서 직접 온 요청만 닿는다."""
    role = str(payload.get("role") or "")
    try:
        changed = store.set_device_role(device_id, role)
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    if not changed:
        raise HTTPException(404, "그 기기가 없거나 이미 폐기됐어요.")
    logger.warning("auth role changed device=%s role=%s", device_id, role)
    return {"device_id": device_id, "role": role}


@router.post("/api/auth/register", status_code=201)
def register_device(request: Request, payload: dict = Body(...)):
    """초대 코드로 기기를 등록하고 토큰을 한 번만 돌려준다. 초대 코드 맞히기를 막으려고 IP별 횟수를 제한한다."""
    if (limited := LOGIN_LIMITER.check(request, "register")) is not None:
        return limited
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
