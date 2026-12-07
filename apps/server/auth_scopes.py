"""경로 + 메서드 → 필요한 범위(scope) 표.

규칙은 단순하게 둔다.
1. `OVERRIDES`에 맞으면 그 범위 (예: 목표 체크는 쓰기 전체가 아니라 `goals:checkin`).
2. `FIXED_PREFIXES`에 맞으면 메서드와 상관없이 그 범위 (대화, 관리).
3. `RESOURCE_PREFIXES`에 맞으면 GET/HEAD는 `<자원>:read`, 나머지는 `<자원>:write`.
4. `PUBLIC`은 토큰 없이 열고, `SELF`는 토큰만 있으면 되는 경로다.
5. 어디에도 없으면 `UNMAPPED`. 새 경로를 만들면 이 표에도 넣어야 한다
   (`tests/test_device_auth.py`가 모든 경로가 표에 있는지 확인한다).

접두어는 경로 조각 단위로 맞춘다. `/api/health`는 `/api/healthz`에 맞지 않는다.
"""
from __future__ import annotations

import re

PUBLIC = "public"
SELF = "self"
UNMAPPED = "unmapped"
ADMIN = "admin"

PUBLIC_PATHS = frozenset({
    "/", "/health", "/capabilities", "/topology", "/web",
    # 기기 등록·로그인: 토큰을 받기 전이라 열어 두고, 각 경로가 IP별 횟수 제한을 한다 (rate_limit.py).
    "/api/auth/register", "/api/auth/providers", "/api/auth/nonce", "/api/auth/login",
})
PUBLIC_PREFIXES = ("/web-assets",)
SELF_PATHS = frozenset({"/api/auth/devices/current", "/api/auth/identities"})

OVERRIDES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("POST", re.compile(r"^/api/goals/[^/]+/checkins$"), "goals:checkin"),
    ("POST", re.compile(r"^/api/device/test-push$"), ADMIN),
)

FIXED_PREFIXES: dict[str, str] = {
    "/server/assistant": "assistant:use",
    "/server/maintenance": ADMIN,
    "/server/admin": ADMIN,
    "/docs": ADMIN,
    "/redoc": ADMIN,
    "/openapi.json": ADMIN,
}

RESOURCE_PREFIXES: dict[str, str] = {
    # 일정·할 일·목표·알람
    "/api/events": "events",
    "/api/tasks": "tasks",
    "/api/goals": "goals",
    "/api/alarms": "alarms",
    "/api/mobile/reminders": "alarms",
    "/api/changes": "changes",  # 변경 알림(SSE), 아직 경로 없음
    # 바탕화면 메모·구독 (desk-sync)
    "/api/notes": "desk",
    "/api/subscriptions": "desk",
    # 하루 계획·브리핑
    "/api/day-plan": "plan",
    "/api/today": "plan",
    "/api/quotes": "plan",
    "/server/agenda": "plan",
    "/server/briefing": "plan",
    "/server/planning": "plan",
    "/server/proactive": "plan",
    "/server/routines": "routines",
    # 기억·대화 기록
    "/api/memory": "memory",
    "/api/chat": "chat",
    "/server/chat": "chat",
    # 생활 기록
    "/api/condition": "health",
    "/api/health": "health",
    "/api/sleep": "sleep",
    "/api/lifelog": "lifelog",
    "/server/capture": "lifelog",
    "/api/reflections": "reflections",
    "/api/report": "reports",
    "/api/shopping": "shopping",
    "/api/sites": "sites",
    # 돈·집·기기·서버
    "/api/finance": "finance",
    "/api/home-mode": "home",
    "/api/device": "push",
    "/server/profile": "profile",
    "/server/location": "location",
    "/server/weather": "weather",
    "/server/runtime": "server",
}

ALL_SCOPES: frozenset[str] = frozenset(
    {f"{resource}:{action}" for resource in RESOURCE_PREFIXES.values() for action in ("read", "write")}
    | set(FIXED_PREFIXES.values())
    | {scope for _, _, scope in OVERRIDES}
)
USER_SCOPES: frozenset[str] = ALL_SCOPES - {ADMIN}

# ACCESS_SCOPES_KO.md "목표 구조": PC = 일정·할 일 읽기/쓰기, 목표 체크, 알람 읽기, 변경 알림.
# 기억·지출·집 기기·관리는 없다. 메모·구독은 같은 문서 B안 허용 목록에 PC용으로 올라 있어 넣었다.
PC_SCOPES: frozenset[str] = frozenset({
    "events:read", "events:write",
    "tasks:read", "tasks:write",
    "goals:read", "goals:checkin",
    "alarms:read",
    "changes:read",
    "desk:read", "desk:write",
})

PRESETS: dict[str, frozenset[str]] = {
    "pc": PC_SCOPES,
    "iphone": USER_SCOPES,
}


def _matches(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def _longest(path: str, table: dict[str, str]) -> str | None:
    best = None
    for prefix in table:
        if _matches(path, prefix) and (best is None or len(prefix) > len(best)):
            best = prefix
    return best


def required_scope(method: str, path: str) -> str:
    """이 요청에 필요한 범위. PUBLIC / SELF / UNMAPPED 이거나 범위 이름."""
    method = method.upper()
    path = path.rstrip("/") or "/"
    if path in PUBLIC_PATHS or any(_matches(path, prefix) for prefix in PUBLIC_PREFIXES):
        return PUBLIC
    if path in SELF_PATHS:
        return SELF
    for override_method, pattern, scope in OVERRIDES:
        if method == override_method and pattern.match(path):
            return scope
    fixed = _longest(path, FIXED_PREFIXES)
    resource = _longest(path, RESOURCE_PREFIXES)
    if fixed and (resource is None or len(fixed) >= len(resource)):
        return FIXED_PREFIXES[fixed]
    if resource:
        action = "read" if method in {"GET", "HEAD"} else "write"
        return f"{RESOURCE_PREFIXES[resource]}:{action}"
    return UNMAPPED


def validate_scopes(scopes) -> list[str]:
    """초대 코드에 넣을 범위를 검사한다. 모르는 범위나 admin이 있으면 ValueError."""
    cleaned = sorted({str(scope).strip() for scope in scopes or [] if str(scope).strip()})
    unknown = [scope for scope in cleaned if scope not in ALL_SCOPES]
    if unknown:
        raise ValueError(f"모르는 범위예요: {', '.join(unknown)}")
    if ADMIN in cleaned:
        raise ValueError("관리자 범위는 초대 코드로 발급할 수 없어요.")
    return cleaned
