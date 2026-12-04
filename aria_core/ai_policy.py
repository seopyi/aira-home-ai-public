"""ARIA's free-only policy. Environment flags and spoken requests cannot bypass it."""
from __future__ import annotations

import ipaddress
import os
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit


FREE_ONLY = True
_rules_only = ContextVar("aria_rules_only", default=False)


def rules_only() -> bool:
    return _rules_only.get()


@contextmanager
def rule_based_turn():
    """Scope voice routing to one turn, including nested command handlers."""
    token = _rules_only.set(True)
    try:
        yield
    finally:
        _rules_only.reset(token)


def paid_ai_allowed() -> bool:
    return False


def require_local_url(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("로컬 AI는 인증 정보 없는 loopback HTTP 주소만 사용할 수 있어요.")
    host = parsed.hostname or ""
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost"
    if not local:
        raise ValueError("무료 전용 설정에서 외부 AI 서버 주소는 사용할 수 없어요.")
    return url.rstrip("/")


def require_local_model(model: str) -> str:
    model = model.strip()
    if not model or "cloud" in model.lower() or "/" in model or ".." in model:
        raise ValueError("다운로드한 로컬 모델 이름을 지정해 주세요. 클라우드 모델은 차단돼요.")
    return model


def enforce_free_environment(env: dict[str, str] | None = None) -> dict[str, str]:
    target = os.environ if env is None else env
    target.update({
        "ARIA_ALLOW_PAID_AI": "false", "ARIA_FREE_ONLY": "true", "OPENAI_API_KEY": "",
        "USE_LOCAL_STT": "true", "USE_LOCAL_TTS": "true",
        "STT_API_FALLBACK_ON_WEAK_LOCAL": "false", "OLLAMA_NO_CLOUD": "1",
    })
    return target


def policy_status() -> dict:
    return {"free_only": True, "paid_ai_allowed": False, "cloud_fallback": False}
