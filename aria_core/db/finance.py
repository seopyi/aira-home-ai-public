"""User-entered KRW ledger. A card bill is a payable, not another expense."""
from __future__ import annotations

import csv
from datetime import date, timedelta
import hashlib
import io
import uuid

from .connection import get_conn, Q, fetchall, now_iso
from aria_core.time_utils import now_local


def _amount(value: object, *, allow_zero: bool = False) -> int:
    try:
        amount = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("amount_krw must be an integer") from exc
    if isinstance(value, bool) or str(value).strip() != str(amount):
        raise ValueError("amount_krw must be an integer")
    if amount < (0 if allow_zero else 1) or amount > 10**12:
        raise ValueError("amount_krw is outside the supported range")
    return amount


def _entry(user_id: str, amount_krw: object, description: str, occurred_on: str | None, kind: str, payment_method: str, source_ref: str | None):
    amount = _amount(amount_krw)
    day = date.fromisoformat(occurred_on) if occurred_on else now_local().date()
    title = str(description or "").strip()
    if kind not in {"expense", "income"} or not title or len(title) > 300:
        raise ValueError("invalid kind or description")
    return (str(uuid.uuid4()), user_id, day.isoformat(), kind, amount, title, payment_method, source_ref, now_iso())


_INSERT_ENTRY = """INSERT INTO finance_entries
    (id,user_id,occurred_on,kind,amount_krw,description,payment_method,source_ref,created_at)
    VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id,source_ref) DO NOTHING"""


def add_entry(*, user_id: str, amount_krw: int, description: str, occurred_on: str | None = None, kind: str = "expense", payment_method: str = "unspecified") -> str:
    row = _entry(user_id, amount_krw, description, occurred_on, kind, payment_method, None)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q(_INSERT_ENTRY), row)
        conn.commit()
        return row[0]
    finally:
        conn.close()


def save_card_bill(*, user_id: str, card_name: str, due_on: str, amount_krw: int) -> str:
    name = str(card_name or "").strip()
    if not name or len(name) > 60:
        raise ValueError("invalid card name")
    day = date.fromisoformat(due_on).isoformat()
    amount = _amount(amount_krw, allow_zero=True)
    bill_id = str(uuid.uuid4())
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("""INSERT INTO finance_card_bills(id,user_id,card_name,due_on,amount_krw,created_at)
            VALUES(?,?,?,?,?,?) ON CONFLICT(user_id,card_name,due_on) DO UPDATE SET amount_krw=excluded.amount_krw"""),
            (bill_id, user_id, name, day, amount, now_iso()))
        cur.execute(Q("SELECT id FROM finance_card_bills WHERE user_id=? AND card_name=? AND due_on=?"), (user_id, name, day))
        saved_id = cur.fetchone()[0]
        conn.commit()
        return saved_id
    finally:
        conn.close()


def summary(*, user_id: str, start: str | None = None, end: str | None = None) -> dict:
    today = now_local().date()
    first = date.fromisoformat(start) if start else today.replace(day=1)
    last = date.fromisoformat(end) if end else (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    if last < first:
        raise ValueError("end precedes start")
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q("SELECT * FROM finance_entries WHERE user_id=? AND occurred_on>=? AND occurred_on<=? ORDER BY occurred_on,id"), (user_id, first.isoformat(), last.isoformat()))
        entries = fetchall(cur)
        cur.execute(Q("SELECT * FROM finance_card_bills WHERE user_id=? AND due_on>=? AND due_on<=? ORDER BY due_on,card_name"), (user_id, first.isoformat(), last.isoformat()))
        bills = fetchall(cur)
        return {
            "start": first.isoformat(), "end": last.isoformat(), "basis": "recorded_only",
            "expense_krw": sum(row["amount_krw"] for row in entries if row["kind"] == "expense"),
            "income_krw": sum(row["amount_krw"] for row in entries if row["kind"] == "income"),
            "card_bill_krw": sum(row["amount_krw"] for row in bills),
            "entries": entries, "card_bills": bills,
        }
    finally:
        conn.close()


def import_csv(*, user_id: str, content: str) -> dict:
    """Validate the entire file first. Reimporting the same file is idempotent."""
    if len(content.encode("utf-8")) > 256_000:
        raise ValueError("CSV is too large")
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    if not {"date", "amount_krw", "description"}.issubset(reader.fieldnames or []):
        raise ValueError("CSV requires date,amount_krw,description columns")
    fingerprint = hashlib.sha256(content.encode("utf-8")).hexdigest()
    rows = []
    for index, item in enumerate(reader):
        if index >= 1000:
            raise ValueError("CSV exceeds 1000 rows")
        if not item.get("date") or item.get(None) is not None:
            raise ValueError("CSV has a missing date or malformed row")
        ref = f"csv:{fingerprint}:{index}"
        rows.append(_entry(user_id, item["amount_krw"], item["description"], item["date"], item.get("kind") or "expense", item.get("payment_method") or "unspecified", ref))
    inserted = 0
    conn = get_conn()
    try:
        cur = conn.cursor()
        for row in rows:
            cur.execute(Q(_INSERT_ENTRY), row)
            inserted += cur.rowcount
        conn.commit()
        return {"inserted": inserted, "skipped": len(rows) - inserted, "basis": "recorded_only"}
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
