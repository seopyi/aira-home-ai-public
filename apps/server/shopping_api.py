"""Shopping checklist shared with ARIA's voice commands."""
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from aria_core.db import shopping
from .request_receipts import mobile_write


router = APIRouter(prefix="/api/shopping")


class OwnerIn(BaseModel):
    user_id: str = "default"


class AddIn(OwnerIn):
    item: str = Field(min_length=1, max_length=200)
    request_id: UUID | None = None


class CheckIn(OwnerIn):
    done: bool


@router.get("")
def items(user_id: str = "default"):
    return {"items": shopping.list_items(user_id, include_completed=True)}


@router.post("/items", status_code=201)
def add(body: AddIn):
    item = body.item.strip()
    if not item:
        raise HTTPException(422, "장보기 항목을 적어 주세요.")
    request_id = str(body.request_id) if body.request_id else None
    return mobile_write("shopping", body.user_id, request_id, {"item": item},
                        lambda: {"added": shopping.add_items(body.user_id, [item])})


@router.put("/items/{identity}/check")
def check(identity: str, body: CheckIn):
    try:
        found = shopping.set_done(body.user_id, identity, body.done)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not found:
        raise HTTPException(404, "장보기 목록에서 항목을 찾을 수 없어요.")
    return {"ok": True}


@router.delete("/items/{identity}")
def delete(identity: str, user_id: str = "default"):
    shopping.delete_item(user_id, identity)
    return {"ok": True}
