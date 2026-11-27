"""Source-backed daily quotations with durable, per-user non-repetition."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from aria_core.time_utils import now_local
from .connection import Q, atomic, fetchone, get_conn, is_postgres, now_iso


CATALOG_PATH = Path(__file__).parents[1] / "content" / "daily_quotes.json"


def seed_quotes() -> int:
    """Import the versioned catalog without resetting any delivery history."""
    entries = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    fields = ("id", "text", "author", "work", "reference", "source_url", "original_text", "translation_note")
    with atomic():
        conn = get_conn()
        try:
            conn.cursor().executemany(Q("""
                INSERT INTO daily_quotes
                    (id, text, author, work, reference, source_url, original_text, translation_note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO NOTHING
            """), [tuple(entry[key] for key in fields) for entry in entries])
        finally:
            conn.close()
    return len(entries)


def get_daily_quote(user_id: str = "default") -> dict:
    """Assign only on a day the home is opened, using Korea's date boundary.

    One date cannot claim multiple quotes, and one quote cannot be assigned on
    two dates for the same user. Exhaustion never resets the history. PostgreSQL
    serializes each user's claims with a transaction-scoped advisory lock;
    SQLite's BEGIN IMMEDIATE provides equivalent write serialization.
    """
    today = now_local().date().isoformat()
    with atomic():
        conn = get_conn()
        try:
            cur = conn.cursor()
            if is_postgres():
                key = int.from_bytes(hashlib.sha256(("daily-quote:" + user_id).encode()).digest()[:8], "big", signed=True)
                cur.execute("SELECT pg_advisory_xact_lock(%s)", (key,))
            cur.execute(Q("""
                SELECT q.* FROM daily_quotes q JOIN daily_quote_deliveries d ON q.id = d.quote_id
                WHERE d.user_id = ? AND d.delivery_date = ?
            """), (user_id, today))
            quote = fetchone(cur)
            if quote is None:
                cur.execute(Q("""
                    SELECT q.* FROM daily_quotes q
                    WHERE NOT EXISTS (
                        SELECT 1 FROM daily_quote_deliveries d WHERE d.user_id = ? AND d.quote_id = q.id
                    )
                    ORDER BY RANDOM() LIMIT 1
                """), (user_id,))
                quote = fetchone(cur)
                if quote is not None:
                    cur.execute(Q("""
                        INSERT INTO daily_quote_deliveries (user_id, delivery_date, quote_id, delivered_at)
                        VALUES (?, ?, ?, ?)
                    """), (user_id, today, quote["id"], now_iso()))
            return {"date": today, "status": "available" if quote else "exhausted", "quote": quote}
        finally:
            conn.close()
