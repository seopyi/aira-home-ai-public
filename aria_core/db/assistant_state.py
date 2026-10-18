"""Durable, owner-scoped dialogue state and retry receipts; JSON, never pickle."""
from __future__ import annotations

import hashlib
import json
import time
from .connection import get_conn, Q, fetchone


def load(user_id: str) -> dict | None:
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute(Q("SELECT state_json, expires_at FROM assistant_dialogue WHERE user_id = ?"), (user_id,))
        row = fetchone(cursor)
        if not row or row["expires_at"] <= time.time():
            return None
        try:
            state = json.loads(row["state_json"])
            return state if isinstance(state,dict) else None
        except (TypeError, ValueError):
            return None
    finally:
        conn.close()


def save(user_id: str, state: dict, ttl: int = 600) -> None:
    encoded = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    if len(encoded) > 1_000_000:
        raise ValueError("Dialogue state exceeds storage limit")
    conn = get_conn()
    try:
        cursor = conn.cursor()
        cursor.execute(Q("DELETE FROM assistant_dialogue WHERE expires_at <= ?"), (int(time.time()),))
        cursor.execute(Q("INSERT INTO assistant_dialogue (user_id, state_json, expires_at) VALUES (?, ?, ?) ON CONFLICT (user_id) DO UPDATE SET state_json = excluded.state_json, expires_at = excluded.expires_at"),
                       (user_id, encoded, int(time.time())+ttl))
        conn.commit()
    finally:
        conn.close()


def claim_request(user_id: str, request_id: str, text: str) -> tuple[str, dict | None]:
    """Reserve before any write so a timeout/restart cannot replay a mutation."""
    if not request_id or len(request_id) > 160:
        raise ValueError("Invalid request ID")
    digest = hashlib.sha256(text.encode()).hexdigest()
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("DELETE FROM assistant_requests WHERE expires_at <= ?"), (int(time.time()),))
        cur.execute(Q("INSERT INTO assistant_requests (user_id, request_id, input_hash, expires_at) VALUES (?, ?, ?, ?) ON CONFLICT (user_id, request_id) DO NOTHING"),
                    (user_id, request_id, digest, int(time.time())+86400))
        inserted = cur.rowcount == 1
        cur.execute(Q("SELECT input_hash, result_json FROM assistant_requests WHERE user_id = ? AND request_id = ?"), (user_id, request_id))
        row = fetchone(cur); conn.commit()
        if row["input_hash"] != digest:
            return "conflict", None
        if inserted:
            return "new", None
        if row["result_json"]:
            return "done", json.loads(row["result_json"])
        return "unknown", None
    finally:
        conn.close()


def finish_request(user_id: str, request_id: str, result: dict) -> None:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("UPDATE assistant_requests SET result_json = ? WHERE user_id = ? AND request_id = ?"),
                    (json.dumps(result, ensure_ascii=False), user_id, request_id))
        conn.commit()
    finally:
        conn.close()
