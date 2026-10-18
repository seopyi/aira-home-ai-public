"""Persist mobile write receipts before executing a retried request."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from fastapi import HTTPException
from aria_core.db import assistant_state
from .dialogue_state import turn


def mobile_write(namespace: str, user_id: str, request_id: str | None, payload: dict, operation: Callable[[], dict]) -> dict:
    if request_id is None:
        return operation()
    if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 160:
        raise HTTPException(422, "요청 번호는 1~160자의 문자열이어야 해요.")
    identity = namespace + ":" + hashlib.sha256(request_id.encode()).hexdigest()
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    with turn(user_id):
        status, saved = assistant_state.claim_request(user_id, identity, text)
        if status == "done":
            return saved
        if status in {"unknown", "conflict"}:
            raise HTTPException(409, "이미 접수된 요청의 결과를 확인해야 해요. 현재 목록을 확인해 주세요.")
        result = operation()
        assistant_state.finish_request(user_id, identity, result)
        return result
