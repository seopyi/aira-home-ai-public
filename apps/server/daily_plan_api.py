"""Dated checklists and an optional wake-up briefing for that date."""
from datetime import date as Date, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from aria_core.db import daily_plan
from aria_core.db.calendar import list_events, list_alarms, delete_alarms
from aria_core.alarms.service import create_or_update_alarm
from aria_core.time_utils import now_local

router = APIRouter(prefix="/api/day-plan")


class ItemIn(BaseModel):
    user_id: str = "default"
    date: Date
    title: str = Field(min_length=1, max_length=200)
    request_id: UUID | None = None


class OwnerIn(BaseModel):
    user_id: str = "default"


class WakeIn(OwnerIn):
    date: Date
    time: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    enabled: bool
    delivery_mode: Literal["auto", "alarm", "notification"] = "auto"


@router.get("")
def day_plan(date: Date, user_id: str = "default"):
    day = date.isoformat()
    alarms = list_alarms(user_id=user_id, start_date=day + "T00:00:00", end_date=day + "T23:59:59", alarm_type="wake_up")
    key = f"day-plan:wake:{day}"
    wake = next((row for row in alarms if row.get("dedupe_key") == key), None)
    return {"date": day, "items": daily_plan.list_items(user_id, day),
            "events": list_events(user_id=user_id, start_date=day + "T00:00:00", end_date=day + "T23:59:59"),
            "wake_time": wake["trigger_at"][11:16] if wake else None}


@router.post("/items", status_code=201)
def add_item(body: ItemIn):
    try:
        return daily_plan.add_item(body.user_id, body.date.isoformat(), body.title,
                                   str(body.request_id) if body.request_id else None)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/items/{identity}/check")
def check_item(identity: str, body: OwnerIn):
    try:
        row = daily_plan.complete_item(body.user_id, identity)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not row:
        raise HTTPException(404, "할 일을 찾을 수 없어요.")
    return row


@router.delete("/items/{identity}")
def delete_item(identity: str, user_id: str = "default"):
    if not daily_plan.delete_item(user_id, identity):
        raise HTTPException(404, "할 일을 찾을 수 없어요.")
    return {"ok": True}


@router.put("/wake")
def save_wake(body: WakeIn):
    key = f"day-plan:wake:{body.date.isoformat()}"
    if not body.enabled:
        from aria_core.goals.wake import stop
        stop(body.user_id, body.date.isoformat())
        delete_alarms(user_id=body.user_id, dedupe_key=key)
        return {"ok": True}
    stamp = datetime.fromisoformat(f"{body.date.isoformat()}T{body.time}:00")
    if stamp <= now_local():
        raise HTTPException(400, "앞으로 깨울 시각을 선택해 주세요.")
    from .life_conversation import set_wake_plan
    set_wake_plan(body.user_id, stamp, now_local(), delivery=body.delivery_mode)
    return {"ok": True}


@router.post("/simplify")
def simplify(body: OwnerIn):
    return daily_plan.simplify_practices(body.user_id)
