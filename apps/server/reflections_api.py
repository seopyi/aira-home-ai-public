"""Dated journal editor shared by the web and future native clients."""
from datetime import date as Date

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from aria_core.db import reflections
from aria_core.time_utils import now_local

router = APIRouter(prefix="/api/reflections")


class ReflectionIn(BaseModel):
    user_id: str = Field(default="default", min_length=1, max_length=128, pattern=r"\S")
    content: str = Field(max_length=100_000)
    english_content: str | None = Field(default=None, max_length=100_000)
    revision: int = Field(ge=0, strict=True)


@router.get("/history")
def history(user_id: str = "default", before: Date | None = None, limit: int = Query(default=30, ge=1, le=100)):
    return {"entries": reflections.list_entries(user_id, before.isoformat() if before else None, limit)}


@router.get("/{day}/context")
def context(day: Date, user_id: str = "default"):
    return {"date": day.isoformat(), "activity": reflections.day_context(user_id, day.isoformat())}


@router.get("")
def today(user_id: str = "default"):
    day = now_local().date().isoformat()
    return {"date": day, "entry": reflections.get_entry(user_id, day)}


@router.get("/{day}")
def read(day: Date, user_id: str = "default"):
    return {"date": day.isoformat(), "entry": reflections.get_entry(user_id, day.isoformat())}


@router.put("/{day}")
def save(day: Date, body: ReflectionIn):
    try:
        return {"entry": reflections.save_entry(
            body.user_id, day.isoformat(), body.content, body.revision, english_content=body.english_content,
        )}
    except reflections.RevisionConflict as exc:
        raise HTTPException(409, detail={"message": "다른 화면에서 글이 바뀌었어요. 내용을 확인해 주세요.", "entry": exc.entry}) from exc
