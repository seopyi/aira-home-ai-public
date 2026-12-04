"""Notes and subscriptions shared by the desktop wallpaper and the phone.

Both clients keep a local copy and work offline, so every row carries what a
client needs to notice that someone else wrote first: notes a version counter,
subscriptions a client-chosen id that makes saving the same row twice harmless.
"""
from __future__ import annotations

import calendar
import re
from datetime import date

from aria_core.db.connection import Q, atomic, fetchall, fetchone, get_conn
from aria_core.time_utils import now_local

NOTE_KEY = re.compile(r"^(?:memo|date:\d{4}-\d{2}-\d{2})$")
NOTE_LIMIT = 10_000
CURRENCIES = {"KRW", "USD", "EUR", "JPY"}
CYCLES = {"month", "year"}
SUBSCRIPTION_LIMIT = 100
_ID = re.compile(r"^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$")

_TABLES_READY = False


class NoteConflict(Exception):
    """Another device saved this note after the caller last read it."""

    def __init__(self, current: dict):
        super().__init__("note changed elsewhere")
        self.current = current


def _ensure_tables() -> None:
    global _TABLES_READY
    if _TABLES_READY:
        return
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(Q("""
        CREATE TABLE IF NOT EXISTS desk_notes (
            user_id    TEXT NOT NULL,
            note_key   TEXT NOT NULL,
            body       TEXT NOT NULL,
            version    INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, note_key)
        )
    """))
    cur.execute(Q("""
        CREATE TABLE IF NOT EXISTS subscriptions (
            id         TEXT NOT NULL,
            user_id    TEXT NOT NULL,
            name       TEXT NOT NULL,
            amount     DOUBLE PRECISION NOT NULL,
            currency   TEXT NOT NULL,
            cycle      TEXT NOT NULL,
            anchor     TEXT,
            active     INTEGER NOT NULL DEFAULT 1,
            note       TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, id)
        )
    """))
    conn.commit()
    conn.close()
    _TABLES_READY = True


def _now() -> str:
    return now_local().isoformat(timespec="seconds")


# ── Notes ────────────────────────────────────────────────────────────────────

def _note(row: dict) -> dict:
    return {"key": row["note_key"], "body": row["body"], "version": row["version"], "updated_at": row["updated_at"]}


def list_notes(user_id: str) -> list[dict]:
    """Every note of this user, emptied ones included so other devices learn of the clearing."""
    _ensure_tables()
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT note_key, body, version, updated_at FROM desk_notes WHERE user_id=? ORDER BY note_key"), (user_id,))
        return [_note(row) for row in fetchall(cur)]
    finally:
        conn.close()


def save_note(user_id: str, key: str, body: str, base_version: int) -> dict:
    """Save a note the caller last saw at ``base_version`` (0 = never seen).

    Raises NoteConflict with the stored note when another device got there
    first, so the caller can merge instead of silently overwriting.
    """
    if not NOTE_KEY.match(key):
        raise ValueError("메모 이름을 확인해 주세요.")
    if key.startswith("date:"):
        try:
            date.fromisoformat(key[5:])
        except ValueError as exc:
            raise ValueError("메모 날짜를 확인해 주세요.") from exc
    if not isinstance(body, str) or len(body) > NOTE_LIMIT:
        raise ValueError(f"메모는 {NOTE_LIMIT:,}자까지 적을 수 있어요.")
    _ensure_tables()
    with atomic() as conn:
        cur = conn.cursor()
        cur.execute(Q("SELECT note_key, body, version, updated_at FROM desk_notes WHERE user_id=? AND note_key=?"), (user_id, key))
        row = fetchone(cur)
        current = row["version"] if row else 0
        if row and row["body"] == body:
            return _note(row)
        if base_version != current:
            raise NoteConflict(_note(row) if row else {"key": key, "body": "", "version": 0, "updated_at": None})
        saved = {"note_key": key, "body": body, "version": current + 1, "updated_at": _now()}
        if row:
            # The version in the WHERE clause makes two simultaneous saves unable to both win.
            cur.execute(Q("UPDATE desk_notes SET body=?, version=?, updated_at=? WHERE user_id=? AND note_key=? AND version=?"),
                        (body, saved["version"], saved["updated_at"], user_id, key, current))
            if cur.rowcount != 1:
                raise NoteConflict(_note(row))
        else:
            cur.execute(Q("INSERT INTO desk_notes (user_id, note_key, body, version, updated_at) VALUES (?,?,?,?,?)"),
                        (user_id, key, body, saved["version"], saved["updated_at"]))
        return _note(saved)


# ── Subscriptions ────────────────────────────────────────────────────────────

def _subscription(row: dict) -> dict:
    anchor = row["anchor"]
    return {
        "id": row["id"], "name": row["name"], "amount": row["amount"], "currency": row["currency"],
        "cycle": row["cycle"], "anchor": anchor, "billing_day": int(anchor[8:10]) if anchor else None,
        "active": bool(row["active"]), "note": row["note"], "updated_at": row["updated_at"],
    }


def list_subscriptions(user_id: str) -> list[dict]:
    _ensure_tables()
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT * FROM subscriptions WHERE user_id=? ORDER BY name, id"), (user_id,))
        return [_subscription(row) for row in fetchall(cur)]
    finally:
        conn.close()


def _anchor_for_day(existing: str | None, day: int, today: date) -> str:
    """Turn a phone's "bills on the Nth" into a concrete date, keeping the month a yearly plan already had."""
    if existing and int(existing[8:10]) == day:
        return existing
    base = date.fromisoformat(existing) if existing else today
    return base.replace(day=min(day, calendar.monthrange(base.year, base.month)[1])).isoformat()


def save_subscription(user_id: str, identity: str, changes: dict) -> dict:
    """Create or update one subscription. Fields left out keep their stored value.

    The phone knows only name, amount, billing day and note; the desktop also
    knows currency, cycle and the exact anchor date. Partial updates let either
    one save without wiping what the other wrote.
    """
    if not _ID.match(identity):
        raise ValueError("구독 번호를 확인해 주세요.")
    # The phone writes UUIDs in capitals and the desktop in small letters; one row must stay one row.
    identity = identity.lower()
    _ensure_tables()
    with atomic() as conn:
        cur = conn.cursor()
        cur.execute(Q("SELECT * FROM subscriptions WHERE user_id=? AND id=?"), (user_id, identity))
        row = fetchone(cur)
        if not row:
            cur.execute(Q("SELECT COUNT(*) AS total FROM subscriptions WHERE user_id=?"), (user_id,))
            if fetchone(cur)["total"] >= SUBSCRIPTION_LIMIT:
                raise ValueError(f"구독은 {SUBSCRIPTION_LIMIT}개까지 등록할 수 있어요.")
        value = dict(row) if row else {"id": identity, "name": "", "amount": 0, "currency": "KRW", "cycle": "month",
                                       "anchor": None, "active": 1, "note": ""}
        for field in ("name", "amount", "currency", "cycle", "active", "note"):
            if changes.get(field) is not None:
                value[field] = changes[field]
        if "anchor" in changes:
            value["anchor"] = changes["anchor"] or None
        elif "billing_day" in changes:
            day = changes["billing_day"]
            value["anchor"] = None if day is None else _anchor_for_day(value["anchor"], day, now_local().date())

        value["name"] = str(value["name"]).strip()
        if not value["name"] or len(value["name"]) > 60 or "\n" in value["name"] or "\r" in value["name"]:
            raise ValueError("구독 이름은 한 줄로 1~60자까지 적어 주세요.")
        if isinstance(value["amount"], bool) or not isinstance(value["amount"], (int, float)) or not 0 <= value["amount"] <= 1_000_000_000:
            raise ValueError("금액은 0 이상 10억 이하의 숫자로 적어 주세요.")
        if value["currency"] not in CURRENCIES or value["cycle"] not in CYCLES:
            raise ValueError("통화나 결제 주기를 확인해 주세요.")
        if value["anchor"] is not None:
            try:
                value["anchor"] = date.fromisoformat(str(value["anchor"])).isoformat()
            except ValueError as exc:
                raise ValueError("결제일을 확인해 주세요.") from exc
        value["note"] = str(value["note"])
        if len(value["note"]) > 200:
            raise ValueError("메모는 200자까지 적을 수 있어요.")
        value["active"] = int(bool(value["active"]))
        value["updated_at"] = _now()

        fields = (value["name"], float(value["amount"]), value["currency"], value["cycle"], value["anchor"],
                  value["active"], value["note"], value["updated_at"])
        if row:
            cur.execute(Q("UPDATE subscriptions SET name=?, amount=?, currency=?, cycle=?, anchor=?, active=?, note=?, updated_at=? "
                          "WHERE user_id=? AND id=?"), fields + (user_id, identity))
        else:
            cur.execute(Q("INSERT INTO subscriptions (name, amount, currency, cycle, anchor, active, note, updated_at, user_id, id) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?)"), fields + (user_id, identity))
        return _subscription({**value, "id": identity, "amount": float(value["amount"])})


def delete_subscription(user_id: str, identity: str) -> bool:
    identity = identity.lower()
    _ensure_tables()
    with atomic() as conn:
        cur = conn.cursor()
        cur.execute(Q("DELETE FROM subscriptions WHERE user_id=? AND id=?"), (user_id, identity))
        return cur.rowcount > 0
