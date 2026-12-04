"""Notes and subscriptions kept in step between the desktop wallpaper and the phone."""
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from aria_core.db import desk_sync

router = APIRouter(prefix="/api")


class NoteIn(BaseModel):
    user_id: str = "default"
    body: str = Field(max_length=desk_sync.NOTE_LIMIT)
    # The version this device last saw; 0 when it has never seen the note.
    base_version: int = Field(ge=0)


class SubscriptionIn(BaseModel):
    user_id: str = "default"
    name: Optional[str] = Field(default=None, max_length=60)
    amount: Optional[float] = Field(default=None, ge=0, le=1_000_000_000)
    currency: Optional[Literal["KRW", "USD", "EUR", "JPY"]] = None
    cycle: Optional[Literal["month", "year"]] = None
    anchor: Optional[str] = Field(default=None, pattern=r"^(?:\d{4}-\d{2}-\d{2})?$")
    billing_day: Optional[int] = Field(default=None, ge=1, le=31)
    active: Optional[bool] = None
    note: Optional[str] = Field(default=None, max_length=200)


@router.get("/notes")
def notes(user_id: str = "default"):
    return {"notes": desk_sync.list_notes(user_id)}


@router.put("/notes/{key}")
def save_note(key: str, body: NoteIn):
    try:
        return desk_sync.save_note(body.user_id, key, body.body, body.base_version)
    except desk_sync.NoteConflict as conflict:
        # The caller merges with what is stored and saves again on top of it.
        return JSONResponse(status_code=409, content={"detail": "다른 기기에서 먼저 바뀌었어요.", "current": conflict.current})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/subscriptions")
def subscriptions(user_id: str = "default"):
    return {"items": desk_sync.list_subscriptions(user_id)}


@router.put("/subscriptions/{identity}")
def save_subscription(identity: str, body: SubscriptionIn):
    # Only fields the client actually sent count as changes, so an explicit
    # null ("no billing day") is told apart from a field the client left out.
    changes = body.model_dump(exclude_unset=True, exclude={"user_id"})
    try:
        return desk_sync.save_subscription(body.user_id, identity, changes)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.delete("/subscriptions/{identity}")
def delete_subscription(identity: str, user_id: str = "default"):
    # Deleting twice is fine: the second device to delete should not see an error.
    desk_sync.delete_subscription(user_id, identity)
    return {"ok": True}
