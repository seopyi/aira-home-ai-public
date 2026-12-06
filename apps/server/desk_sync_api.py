"""Notes and subscriptions kept in step between the desktop wallpaper and the phone."""
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from aria_core.db import desk_sync

from .tool_permissions import tool_scope_refusal

router = APIRouter(prefix="/api")


class NoteIn(BaseModel):
    user_id: str = "default"
    body: str = Field(max_length=desk_sync.NOTE_LIMIT)
    # The version this device last saw; 0 when it has never seen the note.
    base_version: int = Field(ge=0)


class NoteAppendIn(BaseModel):
    user_id: str = "default"
    text: str = Field(min_length=1, max_length=desk_sync.NOTE_LIMIT)
    # The phone's queue id: a resend after a lost reply must not add the lines twice.
    request_id: Optional[str] = None


class ScheduleItemIn(BaseModel):
    line: int = Field(default=0, ge=0)
    # The line's words as the preview showed them; the server finds the line again by these.
    text: str = Field(min_length=1, max_length=desk_sync.NOTE_LIMIT)
    kind: Literal["event", "task"]
    title: str = Field(min_length=1, max_length=100)
    start_at: Optional[str] = None
    end_at: Optional[str] = None
    due_at: Optional[str] = None
    # [다시 반영]: the old line text whose event/task this line should now update.
    replace: Optional[str] = Field(default=None, max_length=desk_sync.NOTE_LIMIT)


class ScheduleApplyIn(BaseModel):
    user_id: str = "default"
    items: list[ScheduleItemIn] = Field(min_length=1, max_length=30)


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


@router.post("/notes/{key}/append")
def append_note(key: str, body: NoteAppendIn):
    """Add lines at the end of a note without knowing its version (the memo tab's 받은 메모)."""
    from .request_receipts import mobile_write

    def append():
        try:
            return desk_sync.append_to_note(body.user_id, key, body.text)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return mobile_write("note-append", body.user_id, body.request_id, {"key": key, "text": body.text}, append)


@router.get("/notes/{key}/schedule")
def schedule_preview(key: str, user_id: str = "default", lines: str = ""):
    """Lines of one note that read as events or tasks. Nothing is saved."""
    from .memo_schedule import preview

    if not desk_sync.NOTE_KEY.match(key):
        raise HTTPException(422, "메모 이름을 확인해 주세요.")
    try:
        wanted = [int(part) for part in lines.split(",") if part.strip()] or None
    except ValueError as exc:
        raise HTTPException(422, "줄 번호를 쉼표로 나눠 보내 주세요.") from exc
    return preview(user_id, key, wanted)


@router.post("/notes/{key}/schedule")
def schedule_apply(key: str, body: ScheduleApplyIn):
    """Register only the lines the person confirmed. The note itself is left as it is."""
    from .memo_schedule import apply

    if not desk_sync.NOTE_KEY.match(key):
        raise HTTPException(422, "메모 이름을 확인해 주세요.")
    # desk:write lets a device edit notes; making events and tasks needs those scopes too.
    for scope in sorted({"events:write" if item.kind == "event" else "tasks:write" for item in body.items}):
        refusal = tool_scope_refusal("memo_schedule", scope)
        if refusal:
            raise HTTPException(403, refusal)
    try:
        return apply(body.user_id, key, [item.model_dump() for item in body.items])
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
