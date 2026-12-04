"""Loopback-only Ollama transport; never follows proxies, redirects or cloud models."""
from __future__ import annotations

import json
import os
import threading
import urllib.request

from aria_core.ai_policy import require_local_model, require_local_url, rules_only

_generation_lock = threading.Lock()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def model_name() -> str:
    if rules_only():
        return ""
    name = (os.getenv("LOCAL_LLM_CHAT_MODEL") or "").strip()
    return require_local_model(name) if name else ""


def base_url() -> str:
    url = require_local_url(os.getenv("LOCAL_LLM_URL") or "http://127.0.0.1:11434")
    return url.removesuffix("/v1")


def keep_alive() -> str:
    """Release the local model after idle time on shared-memory home machines."""
    return (os.getenv("LOCAL_LLM_KEEP_ALIVE") or "2m").strip() or "2m"


def request(path: str, payload: dict | None = None, timeout: float = 20) -> dict:
    if rules_only():
        raise RuntimeError("음성 명령은 규칙으로 처리해요.")
    if path not in {"/api/chat", "/api/tags", "/api/show", "/api/version"}:
        raise ValueError("Unsupported local AI endpoint")
    if path == "/api/chat":
        name = require_local_model(str((payload or {}).get("model") or ""))
        details = request("/api/show", {"model": name}, timeout=2)
        if details.get("remote_host") or details.get("remote_model"):
            raise ValueError("Cloud model aliases are disabled")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    req = urllib.request.Request(base_url() + path,
        data=json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None,
        headers={"Content-Type": "application/json"})
    with opener.open(req, timeout=timeout) as response:
        return json.load(response)


def generate(messages: list[dict], schema: dict | None = None, *, max_tokens: int = 320,
             presence_penalty: float | None = None, model_override: str | None = None,
             timeout: float = 20) -> dict:
    model = require_local_model(model_override) if model_override is not None else model_name()
    if not model:
        raise RuntimeError("로컬 모델이 설정되지 않았어요.")
    # Check actual installed model metadata on every call. Renamed cloud aliases
    # are blocked too, even when another Ollama service is already running.
    details = request("/api/show", {"model": model}, timeout=2)
    if details.get("remote_host") or details.get("remote_model"):
        raise ValueError("클라우드 모델은 무료 전용 정책으로 차단돼요.")
    if not _generation_lock.acquire(timeout=2):
        raise RuntimeError("로컬 모델이 다른 요청을 처리 중이에요. 잠시 후 다시 말씀해 주세요.")
    try:
        payload = {"model": model, "messages": messages, "stream": False, "think": False,
                   "keep_alive": keep_alive(), "options": {"temperature": 0, "num_ctx": 4096,
                   "num_predict": max_tokens}}
        if presence_penalty is not None:
            payload["options"]["presence_penalty"] = presence_penalty
        if schema:
            payload["format"] = schema
        return request("/api/chat", payload, timeout=timeout)
    finally:
        _generation_lock.release()


def status() -> dict:
    try:
        model = model_name()
        if not model:
            return {"configured": False, "ready": False}
        details = request("/api/show", {"model": model}, timeout=0.5)
        return {"configured": True, "ready": not bool(details.get("remote_host") or details.get("remote_model")), "model": model}
    except Exception:
        return {"configured": True, "ready": False}
