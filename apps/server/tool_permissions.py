"""대화가 부르는 도구를 "대화를 보낸 기기"의 권한으로 실행한다 (confused deputy 방지).

서버는 대화를 받으면 스마트플러그·음악·볼륨·백업·진단 같은 도구를 대신 실행한다.
서버 자신은 모든 권한을 가지므로, 확인 없이 실행하면 권한 없는 기기가 대화를 통해
서버의 권한을 빌려 쓰게 된다. 그래서 HTTP 요청마다 `DeviceAuthMiddleware`가 요청자(`Caller`)를
컨텍스트 변수에 두고, 도구는 실행 전에 그 요청자의 권한을 본다.

- 관리자 도구(집 기기·서버 명령): 이 Mac 직접 요청 또는 관리자 역할 기기만.
- 일반 도구(일정·할 일·알람·루틴 추가): 그 기기의 범위(`events:write` 등)가 있어야 한다.
- HTTP 요청 밖(알람 워커·스케줄러 같은 서버 자신의 작업)은 `SYSTEM`으로 본다.
- 모드는 `ARIA_AUTH_MODE`를 따른다. log는 기록만, enforce는 거절한다.
"""
from __future__ import annotations

import functools
import logging
from contextvars import ContextVar
from dataclasses import dataclass

logger = logging.getLogger("aria.auth")

ADMIN_TOOL_REFUSAL = "집 기기와 서버 명령은 관리자 기기나 이 Mac에서만 쓸 수 있어요."


@dataclass(frozen=True)
class Caller:
    mode: str  # system | off | log | enforce
    principal: str  # system | local | device | finance-token | anonymous
    is_admin: bool = False
    scopes: frozenset[str] = frozenset()
    device_id: str | None = None

    @property
    def label(self) -> str:
        return f"device={self.device_id}" if self.device_id else f"principal={self.principal}"

    def allows(self, scope: str) -> bool:
        return self.is_admin or scope in self.scopes


SYSTEM = Caller(mode="system", principal="system", is_admin=True)
_current: ContextVar[Caller] = ContextVar("aria_tool_caller", default=SYSTEM)


def caller_from_auth(context) -> Caller:
    """`device_auth.AuthContext`에서 요청자를 만든다."""
    device = context.device
    if context.principal == "local":
        return Caller(mode=context.mode, principal="local", is_admin=True)
    if device is not None:
        return Caller(mode=context.mode, principal="device", is_admin=device.role == "admin",
                      scopes=frozenset(device.scopes), device_id=device.device_id)
    return Caller(mode=context.mode, principal=context.principal)


def set_caller(caller: Caller):
    return _current.set(caller)


def reset_caller(token) -> None:
    _current.reset(token)


def current_caller() -> Caller:
    return _current.get()


def _refuse(kind: str, tool: str, needed: str) -> bool:
    """막아야 하면 True. log 모드는 기록만 하고 False."""
    caller = current_caller()
    if caller.mode in {"system", "off"}:
        return False
    logger.warning("auth[%s] %s tool=%s needs=%s %s", caller.mode, kind, tool, needed, caller.label)
    return caller.mode == "enforce"


def admin_tool_refusal(tool: str) -> str | None:
    """관리자 도구를 실행해도 되면 None, 아니면 거절 문장."""
    if current_caller().is_admin:
        return None
    return ADMIN_TOOL_REFUSAL if _refuse("tool_admin_denied", tool, "admin") else None


def tool_scope_refusal(tool: str, scope: str) -> str | None:
    """이 기기의 범위로 도구를 실행해도 되면 None, 아니면 거절 문장."""
    if current_caller().allows(scope):
        return None
    if _refuse("tool_scope_denied", tool, scope):
        return f"이 기기에는 '{scope}' 권한이 없어서 그 일은 할 수 없어요."
    return None


def admin_tool(name: str):
    """`(text, user_id) -> (답변, mutated)` 모양의 대화 핸들러를 관리자 전용으로 감싼다."""
    def decorate(handler):
        @functools.wraps(handler)
        def wrapper(*args, **kwargs):
            refusal = admin_tool_refusal(name)
            if refusal:
                return refusal, False
            return handler(*args, **kwargs)
        return wrapper
    return decorate
