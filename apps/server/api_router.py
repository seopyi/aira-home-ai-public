"""
iOS/Android 및 웹 클라이언트 공용 REST API 라우터 (/api/*)

포함 엔드포인트:
  GET/POST   /api/events              일정 목록 조회 / 추가
  PATCH/DEL  /api/events/{id}         일정 수정 / 삭제
  GET/POST   /api/tasks               할일 목록 조회 / 추가
  PATCH      /api/tasks/{id}/done     할일 완료 처리
  DELETE     /api/tasks/{id}          할일 삭제
  GET/POST   /api/alarms              알람 목록 조회 / 추가
  DELETE     /api/alarms/{id}         알람 삭제
  GET        /api/memory              장기 기억 목록
  DELETE     /api/memory/{key}        특정 기억 삭제
  DELETE     /api/memory/entry/by-key 특수 문자를 포함하는 기억 key 삭제 (query)
  DELETE     /api/memory              전체 기억 초기화
  GET        /api/sleep               최근 수면 기록
  GET        /api/sleep/stats         수면 통계
  GET        /api/sleep/active        진행 중인 수면 상태
  POST       /api/sleep/start         취침 기록 시작
  POST       /api/sleep/end           기상 기록 완료
  GET        /api/condition/today     오늘 컨디션 점수
  POST       /api/lifelog/exercise    운동 기록 추가
  POST       /api/lifelog/meal        식사 기록 추가
  GET/POST   /api/lifelog/journal     일기 조회 / 추가
  GET        /api/lifelog/summary     오늘 라이프로그 텍스트 요약
  GET        /api/lifelog/timeline    선택 날짜의 취침·기상 기록
  POST       /api/health/weight       몸무게 기록
  GET        /api/health/weight/today 오늘 몸무게 기록
  POST       /api/health/water        mL 수분 기록 (기존 잔 단위 호환)
  POST       /api/health/condition    주관적 컨디션 기록
  GET        /api/today               오늘 전체 데이터 집계 (앱 홈 화면용)
  GET        /api/report/weekly       주간 리포트 텍스트
  GET        /api/report/summary      최근 N일 구조화 집계
  GET        /api/report/monthly      월간 리포트 텍스트

사용: web_app.py에 include_router(api_router)로 마운트
"""
from __future__ import annotations

from datetime import date as Date, datetime, timedelta
from aria_core.time_utils import now_local, now_iso
from aria_core.time_utils import APP_TIMEZONE
from typing import Optional, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from .home_mode_api import router as home_mode_router
from .mobile_reminders_api import router as mobile_reminders_router
from .sites_api import router as sites_router

from aria_core.db.calendar import (
    add_alarm,
    add_event,
    add_task,
    add_water_log,
    add_weight_log,
    complete_task,
    delete_event,
    get_event,
    delete_task,
    list_alarms,
    list_events,
    list_pending_alarms,
    list_tasks,
    mark_alarm_triggered,
    update_event,
    update_task,
    update_alarm,
    get_alarm,
    delete_alarm,
    get_today_water_count,
    get_today_water_summary,
    get_today_weight_logs,
)
from aria_core.db.lifelog import (
    add_exercise,
    add_journal,
    add_meal,
    get_daily_summary,
    get_journal,
    get_latest_condition_entry,
    list_exercise_logs,
    list_meal_logs,
)
from aria_core.db.sleep_log import (
    get_open_session,
    get_sleep_stats,
    list_sleep_logs,
    list_sleep_timeline,
    record_wake,
    start_sleep,
)
from aria_core.db.goals import (
    add_checkin,
    add_goal,
    get_goal,
    list_checkins,
    list_goals,
    update_goal,
)

from aria_core.db.chat_history import (
    load_history as _load_chat_history,
    load_recent_history as _load_recent_chat,
    get_history_stats as _chat_stats,
    clear_history as _clear_chat_history,
)

api_router = APIRouter(prefix="/api", tags=["app-api"])
api_router.include_router(home_mode_router)
api_router.include_router(mobile_reminders_router)
api_router.include_router(sites_router)

DEFAULT_USER = "default"


@api_router.get("/quotes/today")
def api_daily_quote(user_id: str = DEFAULT_USER):
    """한국 날짜별 명언. 하루 고정, 사용자별 재노출 금지, 소진 시 반복하지 않음."""
    from aria_core.db.daily_quotes import get_daily_quote
    return get_daily_quote(user_id)


# ─────────────────────────────────────────────────────────────────────────────
# Pydantic 요청 모델
# ─────────────────────────────────────────────────────────────────────────────

class EventIn(BaseModel):
    title: str
    start_at: str
    end_at: str
    description: Optional[str] = None
    location: Optional[str] = None
    category: Optional[str] = None
    priority: int = 1
    is_all_day: int = 0
    user_id: str = DEFAULT_USER
    request_id: Optional[str] = Field(default=None, min_length=1, max_length=160)


class EventPatch(BaseModel):
    title: Optional[str] = None
    start_at: Optional[str] = None
    end_at: Optional[str] = None
    description: Optional[str] = None
    location: Optional[str] = None
    category: Optional[str] = None
    priority: Optional[int] = None
    is_completed: Optional[int] = None
    is_all_day: Optional[int] = None


class TaskIn(BaseModel):
    title: str
    due_at: Optional[str] = None
    description: Optional[str] = None
    priority: int = 1
    user_id: str = DEFAULT_USER


class TaskPatch(BaseModel):
    title: Optional[str] = None
    due_at: Optional[str] = None
    description: Optional[str] = None
    priority: Optional[int] = None


class AlarmPatch(BaseModel):
    title: Optional[str] = None
    trigger_at: Optional[str] = None
    delivery_mode: Optional[str] = None


class AlarmIn(BaseModel):
    trigger_at: str
    title: str
    alarm_type: str = "custom"
    delivery_mode: Literal["auto", "notification", "alarm"] = "auto"
    priority: int = 1
    reason: Optional[str] = None
    source_text: Optional[str] = None
    event_id: Optional[str] = None
    task_id: Optional[str] = None
    user_id: str = DEFAULT_USER


class ExerciseIn(BaseModel):
    exercise_type: str = "걷기"
    duration_minutes: int = 30
    note: Optional[str] = None
    recorded_at: Optional[str] = None
    user_id: str = DEFAULT_USER


class MealIn(BaseModel):
    meal_type: str = "lunch"
    description: str = ""
    note: Optional[str] = None
    user_id: str = DEFAULT_USER


class JournalIn(BaseModel):
    content: str
    mood: Optional[str] = None
    mood_score: Optional[int] = None
    tags: Optional[str] = None
    entry_date: Optional[str] = None
    user_id: str = DEFAULT_USER


class WeightIn(BaseModel):
    weight_kg: float
    recorded_at: Optional[str] = None
    note: Optional[str] = None
    user_id: str = DEFAULT_USER


class ConditionIn(BaseModel):
    score: int
    note: Optional[str] = None
    user_id: str = DEFAULT_USER
    # The night review at dawn rates the day the person has not slept on yet.
    date: Optional[Date] = None


class SleepIn(BaseModel):
    user_id: str = DEFAULT_USER
    recorded_at: Optional[str] = None
    note: Optional[str] = None


class GoalIn(BaseModel):
    title: str
    description: Optional[str] = None
    supplement_names: Optional[list[str]] = Field(default=None, max_length=30)
    source: str = "api"
    source_ref: Optional[str] = None
    target_at: Optional[str] = None
    reminder_enabled: bool = False
    reminder_interval_days: int = Field(default=3,ge=1,le=30)
    preferred_time: str = Field(default="19:00",pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    reminder_delivery_mode: Literal["auto","notification","home_voice","both"] = "notification"
    reminder_weekdays: list[int] = Field(default_factory=list, max_length=7)
    next_reminder_at: Optional[str] = None
    starts_on: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    ends_on: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    reminder_kind: Literal["gentle", "scheduled"] = "gentle"
    user_id: str = DEFAULT_USER


class GoalPatch(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    supplement_names: Optional[list[str]] = Field(default=None, max_length=30)
    source_ref: Optional[str] = None
    target_at: Optional[str] = None
    status: Optional[str] = None
    progress_percent: Optional[int] = None
    reminder_enabled: Optional[bool] = None
    reminder_interval_days: Optional[int] = Field(default=None,ge=1,le=30)
    preferred_time: Optional[str] = Field(default=None,pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    reminder_delivery_mode: Optional[Literal["auto","notification","home_voice","both"]] = None
    reminder_weekdays: Optional[list[int]] = Field(default=None, max_length=7)
    next_reminder_at: Optional[str] = None
    paused_until: Optional[str] = None
    starts_on: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    ends_on: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    reminder_kind: Optional[Literal["gentle", "scheduled"]] = None


class GoalCheckinIn(BaseModel):
    note: Optional[str] = Field(default=None, max_length=1000)
    progress_percent: Optional[int] = None
    event_type: Literal["practice", "rest", "checkin", "completed"] = "checkin"
    recorded_on: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    user_id: str = DEFAULT_USER


# ─────────────────────────────────────────────────────────────────────────────
# 일정 (Events)
# ─────────────────────────────────────────────────────────────────────────────

def _validated_event_values(values: dict) -> dict:
    """Keep mobile edits and voice queries on the same KST storage format."""
    title = str(values.get("title") or "").strip()
    if not title:
        raise HTTPException(422, "일정 제목을 입력해 주세요.")
    dates = {}
    for key in ("start_at", "end_at"):
        try:
            value = datetime.fromisoformat(str(values[key]).replace("Z", "+00:00"))
            if value.tzinfo is not None:
                value = value.astimezone(APP_TIMEZONE).replace(tzinfo=None)
            dates[key] = value
        except (KeyError, TypeError, ValueError):
            raise HTTPException(422, "일정 날짜와 시간을 확인해 주세요.")
    if dates["end_at"] <= dates["start_at"]:
        raise HTTPException(422, "종료 시각은 시작 시각보다 늦어야 해요.")
    return {"title": title, **{key: value.isoformat(timespec="seconds") for key, value in dates.items()}}


def _owned_event(event_id: str, user_id: str) -> dict:
    event = get_event(event_id)
    if not event or event["user_id"] != user_id:
        raise HTTPException(404, "일정을 찾을 수 없어요. 목록을 새로고침해 주세요.")
    return event

@api_router.get("/events")
def api_list_events(
    user_id: str = DEFAULT_USER,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    days: int = 7,
):
    """
    일정 목록 조회.
    - start_date / end_date를 명시하면 해당 범위 조회
    - 없으면 오늘부터 `days`일 이내
    """
    if not start_date:
        now = now_local()
        start_date = now.strftime("%Y-%m-%dT00:00:00")
        end_date = (now + timedelta(days=days)).strftime("%Y-%m-%dT23:59:59")
    return list_events(user_id=user_id, start_date=start_date, end_date=end_date)


@api_router.post("/events", status_code=201)
def api_create_event(body: EventIn):
    """일정 추가"""
    values = _validated_event_values(body.model_dump())
    from .request_receipts import mobile_write
    return mobile_write("event", body.user_id, body.request_id,
                        body.model_dump(exclude={"request_id"}),
                        lambda: _create_event_once(body, values))


def _create_event_once(body: EventIn, values: dict) -> dict:
    eid = add_event(
        user_id=body.user_id,
        title=values["title"],
        start_at=values["start_at"],
        end_at=values["end_at"],
        description=body.description,
        location=body.location,
        category=body.category,
        priority=body.priority,
        is_all_day=body.is_all_day,
    )
    return {"id": eid}


@api_router.patch("/events/{event_id}")
def api_update_event(event_id: str, body: EventPatch, user_id: str = DEFAULT_USER):
    """일정 수정"""
    existing = _owned_event(event_id, user_id)
    changes = body.model_dump(exclude_none=True)
    changes.update(_validated_event_values({**existing, **changes}))
    update_event(event_id, **changes)
    return {"ok": True}


@api_router.delete("/events/{event_id}")
def api_delete_event(event_id: str, user_id: str = DEFAULT_USER):
    """일정 삭제"""
    _owned_event(event_id, user_id)
    delete_event(event_id)
    return {"ok": True}


# ─────────────────────────────────────────────────────────────────────────────
# 할일 (Tasks)
# ─────────────────────────────────────────────────────────────────────────────

@api_router.get("/tasks")
def api_list_tasks(
    user_id: str = DEFAULT_USER,
    include_completed: bool = False,
):
    """할일 목록 조회"""
    return list_tasks(user_id=user_id, include_completed=include_completed)


@api_router.post("/tasks", status_code=201)
def api_create_task(body: TaskIn):
    """할일 추가"""
    tid = add_task(
        user_id=body.user_id,
        title=body.title,
        due_at=body.due_at,
        description=body.description,
        priority=body.priority,
    )
    return {"id": tid}


@api_router.patch("/tasks/{task_id}/done")
def api_complete_task(task_id: str, user_id: str = DEFAULT_USER):
    """할일 완료 처리"""
    _owned_task(task_id,user_id)
    complete_task(task_id)
    return {"ok": True}


@api_router.delete("/tasks/{task_id}")
def api_delete_task(task_id: str, user_id: str = DEFAULT_USER):
    """할일 삭제"""
    _owned_task(task_id,user_id)
    delete_task(task_id)
    return {"ok": True}


def _owned_task(task_id: str,user_id: str):
    task = next((r for r in list_tasks(user_id=user_id,include_completed=True) if r["id"]==task_id),None)
    if not task:raise HTTPException(404,"할일을 찾을 수 없어요.")
    return task


def _local_datetime(value: str) -> str:
    try:
        dt=datetime.fromisoformat(value.replace("Z","+00:00"))
        if dt.tzinfo is not None:dt=dt.astimezone(APP_TIMEZONE).replace(tzinfo=None)
        return dt.isoformat(timespec="seconds")
    except (TypeError,ValueError):raise HTTPException(422,"날짜와 시간을 확인해 주세요.")


@api_router.patch("/tasks/{task_id}")
def api_update_task(task_id: str,body: TaskPatch,user_id: str = DEFAULT_USER):
    _owned_task(task_id,user_id)
    changes=body.model_dump(exclude_unset=True)
    if "title" in changes:
        if not str(changes["title"] or "").strip():raise HTTPException(422,"할일 제목을 입력해 주세요.")
        changes["title"]=changes["title"].strip()
    if changes.get("due_at"):changes["due_at"]=_local_datetime(changes["due_at"])
    if "priority" in changes and (changes["priority"] is None or not 1<=changes["priority"]<=5):raise HTTPException(422,"중요도는 1~5여야 해요.")
    from aria_core.db.connection import atomic
    with atomic():update_task(task_id,**changes)
    return {"ok":True}


# ─────────────────────────────────────────────────────────────────────────────
# 명시적 목표 추적 (Goals)
# ─────────────────────────────────────────────────────────────────────────────

@api_router.get("/goals")
def api_list_goals(
    user_id: str = DEFAULT_USER,
    status: Optional[str] = "active",
    include_archived: bool = False,
):
    """웹·앱·음성이 공유하는 목표 목록. 상기는 각 목표에서 별도로 동의한다."""
    return list_goals(user_id=user_id, status=status or None, include_archived=include_archived)


@api_router.post("/goals", status_code=201)
def api_create_goal(body: GoalIn):
    try:
        goal_id = add_goal(**body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_goal(goal_id, user_id=body.user_id)


@api_router.patch("/goals/{goal_id}")
def api_update_goal(goal_id: str, body: GoalPatch, user_id: str = DEFAULT_USER):
    try:
        goal = update_goal(goal_id, user_id=user_id, **body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not goal:
        raise HTTPException(status_code=404, detail="목표를 찾을 수 없어요.")
    return goal


@api_router.post("/goals/{goal_id}/checkins", status_code=201)
def api_goal_checkin(goal_id: str, body: GoalCheckinIn):
    try:
        goal = add_checkin(
            goal_id, user_id=body.user_id, note=body.note,
            progress_percent=body.progress_percent, event_type=body.event_type,
            recorded_on=body.recorded_on,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not goal:
        raise HTTPException(status_code=404, detail="목표를 찾을 수 없어요.")
    if body.event_type == "practice" and goal.get("source_ref") == "daily-check:wake":
        from .morning_tabs import open_after_wake
        open_after_wake(body.user_id)
    return goal


@api_router.get("/goals/{goal_id}/checkins")
def api_goal_checkins(goal_id: str, user_id: str = DEFAULT_USER, limit: int = 30):
    if not get_goal(goal_id, user_id=user_id):
        raise HTTPException(status_code=404, detail="목표를 찾을 수 없어요.")
    return list_checkins(goal_id, user_id=user_id, limit=limit)


@api_router.post("/goals/{goal_id}/complete")
def api_complete_goal(goal_id: str, user_id: str = DEFAULT_USER):
    goal = add_checkin(
        goal_id,
        user_id=user_id,
        progress_percent=100,
        event_type="completed",
    )
    if not goal:
        raise HTTPException(status_code=404, detail="목표를 찾을 수 없어요.")
    return goal


@api_router.delete("/goals/{goal_id}")
def api_archive_goal(goal_id: str, user_id: str = DEFAULT_USER):
    goal = update_goal(goal_id, user_id=user_id, status="archived", reminder_enabled=False)
    if not goal:
        raise HTTPException(status_code=404, detail="목표를 찾을 수 없어요.")
    return {"ok": True, "id": goal_id}


# ─────────────────────────────────────────────────────────────────────────────
# 알람 (Alarms)
# ─────────────────────────────────────────────────────────────────────────────

@api_router.get("/alarms")
def api_list_alarms(user_id: str = DEFAULT_USER, days: int = 7):
    """
    앱 표시용 예정 알람 목록.
    실제 울릴 시간이 된 알람 폴링은 alarm_worker가 list_pending_alarms를 직접 사용한다.
    """
    now = now_local()
    start = now.isoformat(timespec="seconds")
    end = (now + timedelta(days=max(1, min(days, 30)))).isoformat(timespec="seconds")
    return list_alarms(user_id=user_id, start_date=start, end_date=end)


@api_router.post("/alarms", status_code=201)
def api_create_alarm(body: AlarmIn):
    """알람 추가"""
    aid = add_alarm(
        user_id=body.user_id,
        trigger_at=_local_datetime(body.trigger_at),
        title=body.title,
        alarm_type=body.alarm_type,
        delivery_mode=body.delivery_mode,
        priority=body.priority,
        reason=body.reason,
        source_text=body.source_text,
        event_id=body.event_id,
        task_id=body.task_id,
    )
    return {"id": aid}


@api_router.patch("/alarms/{alarm_id}/triggered")
def api_trigger_alarm(alarm_id: str,user_id: str = DEFAULT_USER):
    """앱에서 알람을 울렸음을 서버에 알림 (is_triggered=1)"""
    _owned_alarm(alarm_id,user_id)
    mark_alarm_triggered(alarm_id)
    return {"ok": True}


@api_router.delete("/alarms/{alarm_id}")
def api_delete_alarm(alarm_id: str,user_id: str = DEFAULT_USER):
    """예정 알람을 취소하고 자동 일정 알람의 취소 상태를 보존한다."""
    _owned_alarm(alarm_id,user_id)
    delete_alarm(alarm_id)
    return {"ok": True}


def _owned_alarm(alarm_id: str,user_id: str):
    alarm=get_alarm(alarm_id)
    if not alarm or alarm["user_id"]!=user_id:raise HTTPException(404,"알람을 찾을 수 없어요.")
    return alarm


@api_router.patch("/alarms/{alarm_id}")
def api_update_alarm(alarm_id: str,body: AlarmPatch,user_id: str = DEFAULT_USER):
    _owned_alarm(alarm_id,user_id)
    changes=body.model_dump(exclude_none=True)
    if "title" in changes:
        if not changes["title"].strip():raise HTTPException(422,"알람 제목을 입력해 주세요.")
        changes["title"]=changes["title"].strip()
    if "delivery_mode" in changes and changes["delivery_mode"] not in ("auto","notification","alarm"):raise HTTPException(422,"자동 전환, 알림 또는 소리 알람을 선택해 주세요.")
    if "trigger_at" in changes:
        changes["trigger_at"]=_local_datetime(changes["trigger_at"])
        if datetime.fromisoformat(changes["trigger_at"])<=now_local():raise HTTPException(422,"앞으로 울릴 시각을 입력해 주세요.")
        changes.update(is_triggered=0,escalation_count=0,last_escalation_at=None)
    update_alarm(alarm_id,**changes)
    return {"ok":True}


# ─────────────────────────────────────────────────────────────────────────────
# 수면 (Sleep)
# ─────────────────────────────────────────────────────────────────────────────

@api_router.get("/sleep")
def api_list_sleep(user_id: str = DEFAULT_USER, days: int = 7):
    """최근 N일 수면 기록"""
    return list_sleep_logs(user_id=user_id, days=days)


@api_router.get("/sleep/stats")
def api_sleep_stats(user_id: str = DEFAULT_USER, days: int = 7):
    """수면 통계 (평균 수면 시간, 취침/기상 시각 등)"""
    return get_sleep_stats(user_id=user_id, days=days)


@api_router.get("/sleep/active")
def api_active_sleep(user_id: str = DEFAULT_USER):
    """현재 진행 중인 수면 세션. 모바일의 취침/기상 버튼 상태에 사용한다."""
    session = get_open_session(user_id=user_id)
    return {"active": session is not None, "session": session}


@api_router.post("/sleep/start")
def api_start_sleep(body: SleepIn):
    """취침 기록을 시작한다. 중복 요청은 기존 세션을 그대로 반환한다."""
    active = get_open_session(user_id=body.user_id)
    if active:
        return {"ok": True, "already_active": True, "session": active}
    log_id = start_sleep(
        user_id=body.user_id,
        sleep_at=_local_datetime(body.recorded_at) if body.recorded_at else now_local().isoformat(timespec="seconds"),
        note=body.note or "모바일 수동 기록",
    )
    return {"ok": True, "already_active": False, "id": log_id}


@api_router.post("/sleep/end")
def api_end_sleep(body: SleepIn):
    """기상을 기록한다. 취침 기록이 있으면 수면 시간도 계산한다."""
    try:
        recorded = record_wake(
            user_id=body.user_id,
            wake_at=_local_datetime(body.recorded_at) if body.recorded_at else now_local().isoformat(timespec="seconds"),
            note=body.note or "모바일 수동 기록",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if body.recorded_at is None:
        from .morning_tabs import open_after_wake
        open_after_wake(body.user_id)
    return {"ok": True, **recorded}


@api_router.get("/lifelog/timeline")
def api_lifelog_timeline(user_id: str = DEFAULT_USER, date: Optional[Date] = None):
    day = date or now_local().date()
    from aria_core.db.life_observations import timeline
    entries = list_sleep_timeline(user_id=user_id, day=day) + timeline(user_id, day.isoformat())
    return {"date": day.isoformat(), "entries": sorted(entries, key=lambda row: (row['recorded_at'], row['id']))}


# ─────────────────────────────────────────────────────────────────────────────
# 컨디션 (Condition)
# ─────────────────────────────────────────────────────────────────────────────

@api_router.get("/condition/today")
def api_condition_today(user_id: str = DEFAULT_USER):
    """
    수면 기록 기반 추정 (0~100 또는 기록 없음 null). 7시간과의 차이는 분 단위.
    """
    try:
        from aria_core.insights.condition import get_today_score
        score = get_today_score(user_id=user_id)
        return {
            **score.as_dict(),
            "sleep_score": score.sleep_score,
            "load_score": score.load_score,
            "water_score": score.water_score,
            "stability_score": score.stability_score,
            "sleep_hours": score.sleep_hours if score.total is not None else None,
            "water_cups": score.water_cups,
            "focus_hours": score.focus_hours,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ─────────────────────────────────────────────────────────────────────────────
# 라이프로그 (Lifelog)
# ─────────────────────────────────────────────────────────────────────────────

@api_router.post("/lifelog/exercise", status_code=201)
def api_add_exercise(body: ExerciseIn):
    """운동 기록 추가"""
    log_id = add_exercise(
        user_id=body.user_id,
        exercise_type=body.exercise_type,
        duration_minutes=body.duration_minutes,
        note=body.note,
        recorded_at=body.recorded_at,
    )
    return {"id": log_id}


@api_router.get("/lifelog/exercise")
def api_list_exercise(user_id: str = DEFAULT_USER, days: int = 7):
    """최근 N일 운동 기록"""
    return list_exercise_logs(user_id=user_id, days=days)


@api_router.post("/lifelog/meal", status_code=201)
def api_add_meal(body: MealIn):
    """식사 기록 추가"""
    log_id = add_meal(
        user_id=body.user_id,
        meal_type=body.meal_type,
        description=body.description,
        note=body.note,
    )
    return {"id": log_id}


@api_router.get("/lifelog/meal")
def api_list_meal(user_id: str = DEFAULT_USER, days: int = 7):
    """최근 N일 식사 기록"""
    return list_meal_logs(user_id=user_id, days=days)


@api_router.get("/lifelog/journal")
def api_get_journal(user_id: str = DEFAULT_USER, date: Optional[str] = None):
    """특정 날 일기 조회 (date=YYYY-MM-DD, 없으면 오늘)"""
    target = date or now_local().strftime("%Y-%m-%d")
    entry = get_journal(user_id=user_id, entry_date=target)
    if not entry:
        return {"entry": None}
    return {"entry": entry}


@api_router.post("/lifelog/journal", status_code=201)
def api_add_journal(body: JournalIn):
    """일기 추가"""
    entry_id = add_journal(
        user_id=body.user_id,
        content=body.content,
        mood=body.mood,
        mood_score=body.mood_score,
        tags=body.tags,
        entry_date=body.entry_date,
    )
    return {"id": entry_id}


@api_router.get("/lifelog/summary")
def api_lifelog_summary(user_id: str = DEFAULT_USER, date: Optional[str] = None):
    """오늘 라이프로그 텍스트 요약 (GPT 컨텍스트 포맷)"""
    target = date or now_local().strftime("%Y-%m-%d")
    summary = get_daily_summary(user_id=user_id, date=target)
    return {"date": target, "summary": summary}


# ─────────────────────────────────────────────────────────────────────────────
# 건강 기록 (Weight / Water)
# ─────────────────────────────────────────────────────────────────────────────

@api_router.post("/health/weight", status_code=201)
def api_add_weight(body: WeightIn):
    """몸무게 기록"""
    if not 20 <= body.weight_kg <= 300:
        raise HTTPException(status_code=422, detail="몸무게는 20kg부터 300kg 사이로 입력해 주세요.")
    wid = add_weight_log(
        user_id=body.user_id,
        weight_kg=body.weight_kg,
        recorded_at=body.recorded_at,
        note=body.note,
    )
    return {"id": wid}


@api_router.get("/health/weight/today")
def api_today_weight(user_id: str = DEFAULT_USER):
    """오늘 몸무게 기록과 가장 최근 값을 반환한다."""
    logs = get_today_weight_logs(user_id=user_id)
    return {"logs": logs, "latest": logs[0] if logs else None}


class WaterIn(BaseModel):
    amount_ml: Optional[int] = Field(default=None, ge=1, le=5000, strict=True)


@api_router.post("/health/water", status_code=201)
def api_add_water(user_id: str = DEFAULT_USER, body: Optional[WaterIn] = None):
    """mL 수분 기록. 본문이 없는 기존 클라이언트는 잔 단위를 유지한다."""
    wid = add_water_log(user_id=user_id, amount_ml=body.amount_ml if body else None)
    cups = get_today_water_count(user_id=user_id)
    water = get_today_water_summary(user_id)
    return {"id": wid, "today_cups": cups, "today_ml": water["total_ml"], "legacy_cups": water["legacy_cups"]}


@api_router.get("/health/water/today")
def api_today_water(user_id: str = DEFAULT_USER):
    """오늘 물 섭취 잔 수"""
    cups = get_today_water_count(user_id=user_id)
    water = get_today_water_summary(user_id)
    return {"today_cups": cups, "today_ml": water["total_ml"], "legacy_cups": water["legacy_cups"]}


@api_router.post("/health/condition", status_code=201)
def api_add_condition(body: ConditionIn):
    """사용자가 체감한 오늘 컨디션을 1~10점으로 기록한다."""
    if not 1 <= body.score <= 10:
        raise HTTPException(status_code=422, detail="컨디션은 1점부터 10점 사이로 입력해 주세요.")
    today = now_local().date()
    if body.date is not None and body.date not in {today, today - timedelta(days=1)}:
        raise HTTPException(status_code=422, detail="컨디션은 오늘이나 어제 날짜로만 기록할 수 있어요.")
    mood = "happy" if body.score >= 8 else "neutral" if body.score >= 5 else "tired"
    content = f"컨디션 {body.score}점 (모바일 입력)"
    if body.note and body.note.strip():
        content += f" · {body.note.strip()}"
    entry_id = add_journal(
        user_id=body.user_id,
        content=content,
        mood=mood,
        mood_score=body.score,
        tags="condition",
        entry_date=body.date.isoformat() if body.date else None,
    )
    return {"id": entry_id, "score": body.score, "mood": mood}


@api_router.get("/health/condition")
def api_condition_on(date: Date, user_id: str = DEFAULT_USER):
    """그날 사용자가 직접 남긴 가장 최근 컨디션 (없으면 score null)."""
    entry = get_latest_condition_entry(user_id=user_id, entry_date=date.isoformat())
    return {"date": date.isoformat(), "score": entry.get("mood_score") if entry else None}


# ─────────────────────────────────────────────────────────────────────────────
# 오늘 집계 (Today — 앱 홈 화면)
# ─────────────────────────────────────────────────────────────────────────────

@api_router.get("/today")
def api_today(user_id: str = DEFAULT_USER):
    """
    앱 홈 화면용 오늘 전체 데이터 집계.
    한 번의 요청으로 일정·할일·수면·컨디션·물·알람을 모두 반환.
    """
    now = now_local()
    today_start = now.strftime("%Y-%m-%dT00:00:00")
    today_end = now.strftime("%Y-%m-%dT23:59:59")

    # 오늘 일정
    events = list_events(user_id=user_id, start_date=today_start, end_date=today_end)

    # 미완료 할일
    tasks = list_tasks(user_id=user_id, include_completed=False)

    # 오늘 남은 알람/리마인더
    current_iso = now.isoformat(timespec="seconds")
    alarms = list_alarms(user_id=user_id, start_date=current_iso, end_date=today_end)

    # 최근 수면
    last_sleep = None

    # 컨디션
    condition = None
    try:
        from aria_core.insights.condition import get_today_score
        score = get_today_score(user_id=user_id)
        condition = score.as_dict()
        # The four home metrics and the summary use the same completed sleep.
        last_sleep = score.sleep_record
    except Exception:
        pass

    condition_entry = get_latest_condition_entry(
        user_id=user_id,
        entry_date=now.strftime("%Y-%m-%d"),
    )
    self_reported_condition = None
    if condition_entry and condition_entry.get("mood_score") is not None:
        self_reported_condition = {
            "score": int(condition_entry["mood_score"]),
            "note": condition_entry.get("content"),
            "recorded_at": condition_entry.get("created_at"),
        }

    # 물 섭취
    water_cups = get_today_water_count(user_id=user_id)
    water = get_today_water_summary(user_id)

    # 오늘 가장 최근 몸무게
    weight_logs = get_today_weight_logs(user_id=user_id)
    latest_weight = weight_logs[0] if weight_logs else None

    return {
        "date": now.strftime("%Y-%m-%d"),
        "events": events,
        "tasks": tasks,
        "alarms": alarms,
        "last_sleep": last_sleep,
        "wake_at": next((row["recorded_at"] for row in list_sleep_timeline(user_id, now.date()) if row["kind"] == "wake" and row["recorded_at"] <= current_iso), None),
        "condition": condition,
        "self_reported_condition": self_reported_condition,
        "water_cups": water_cups,
        "water_ml": water["total_ml"],
        "legacy_water_cups": water["legacy_cups"],
        "latest_weight": latest_weight,
    }


# ─────────────────────────────────────────────────────────────────────────────
# FCM 디바이스 토큰 관리
# ─────────────────────────────────────────────────────────────────────────────

class DeviceTokenIn(BaseModel):
    token: str = Field(min_length=1, max_length=4096, pattern=r"^\S+$")
    platform: Literal["android", "ios"] = "android"
    device_name: Optional[str] = Field(default=None, max_length=120)
    user_id: str = Field(default=DEFAULT_USER, min_length=1, max_length=128)


@api_router.post("/device/register", status_code=201)
def api_register_device(body: DeviceTokenIn):
    """
    FCM 디바이스 토큰 등록.
    앱 시작 시 또는 토큰 갱신 시 호출.
    React Native: messaging().getToken() 값을 여기로 전송.
    """
    try:
        from aria_core.notifications.fcm import register_token
        rid = register_token(
            token=body.token,
            user_id=body.user_id,
            platform=body.platform,
            device_name=body.device_name,
        )
        return {"ok": True, "id": rid}
    except Exception:
        raise HTTPException(status_code=500, detail="기기 등록을 완료하지 못했어요.") from None


@api_router.delete("/device/unregister")
def api_unregister_device(
    token: str = Query(min_length=1, max_length=4096),
    user_id: str = DEFAULT_USER,
):
    """FCM 토큰 비활성화 (로그아웃 / 앱 삭제 시 호출)."""
    from aria_core.notifications.fcm import unregister_token
    if not unregister_token(token, user_id=user_id):
        raise HTTPException(404, "등록된 기기를 찾을 수 없어요.")
    return {"ok": True}


@api_router.post("/device/test-push")
def api_test_push(user_id: str = DEFAULT_USER):
    """테스트 푸시 발송 (개발 시 확인용)."""
    try:
        from aria_core.notifications.fcm import send_push_to_user
        count = send_push_to_user(
            title="JARVIS 테스트",
            body="푸시 알림이 정상적으로 작동하고 있어요!",
            user_id=user_id,
        )
        return {"ok": True, "sent_to": count}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ─────────────────────────────────────────────────────────────────────────────
# 대화 기록 (Chat History)
# ─────────────────────────────────────────────────────────────────────────────

@api_router.get("/chat/history")
def api_chat_history(
    user_id: str = DEFAULT_USER,
    date: Optional[str] = None,
    max_pairs: int = 30,
):
    """
    특정 날짜(기본: 오늘) 대화 기록 조회.
    앱에서 JARVIS와 나눈 음성 대화 내역을 텍스트로 확인할 때 사용.
    """
    msgs = _load_chat_history(user_id=user_id, session_date=date, max_pairs=max_pairs)
    return {"date": date or "today", "messages": msgs, "count": len(msgs)}


@api_router.get("/chat/history/recent")
def api_chat_recent(user_id: str = DEFAULT_USER, days: int = 3, max_pairs: int = 50):
    """최근 N일치 대화 기록 (세션 경계 무관)."""
    msgs = _load_recent_chat(user_id=user_id, days=days, max_pairs=max_pairs)
    return {"days": days, "messages": msgs, "count": len(msgs)}


@api_router.get("/chat/stats")
def api_chat_stats(user_id: str = DEFAULT_USER):
    """대화 기록 통계 (총 턴 수, 첫 대화 날짜 등)."""
    return _chat_stats(user_id=user_id)


@api_router.delete("/chat/history")
def api_clear_chat(user_id: str = DEFAULT_USER, date: Optional[str] = None):
    """특정 날짜(기본: 오늘) 대화 기록 삭제."""
    _clear_chat_history(user_id=user_id, session_date=date)
    return {"ok": True}


# ─────────────────────────────────────────────────────────────────────────────
# 리포트 (Report)
# ─────────────────────────────────────────────────────────────────────────────

@api_router.get("/report/summary")
def api_insight_summary(user_id: str = DEFAULT_USER, days: int = 7):
    """한국 날짜 기준 오늘을 포함한 최근 N일의 구조화된 인사이트."""
    if not 1 <= days <= 90:
        raise HTTPException(status_code=422, detail="기간은 1일부터 90일 사이로 선택해 주세요.")
    from aria_core.reports.insights import get_insight_summary
    return get_insight_summary(user_id=user_id, days=days)


@api_router.get("/report/weekly")
def api_weekly_report(user_id: str = DEFAULT_USER, weeks_ago: int = 0):
    """
    주간 리포트 텍스트.
    weeks_ago=0 : 이번 주
    weeks_ago=1 : 지난 주
    """
    try:
        from weekly_report import get_weekly_report_text
        text = get_weekly_report_text(user_id=user_id, weeks_ago=weeks_ago)
        return {"weeks_ago": weeks_ago, "report": text}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@api_router.get("/report/monthly")
def api_monthly_report(user_id: str = DEFAULT_USER, months_ago: int = 0):
    """
    월간 리포트 텍스트.
    months_ago=0 : 이번 달
    months_ago=1 : 지난 달
    """
    try:
        from weekly_report import get_monthly_report_text
        text = get_monthly_report_text(user_id=user_id, months_ago=months_ago)
        return {"months_ago": months_ago, "report": text}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))




# ─────────────────────────────────────────────────────────────────────────────
# 장기 기억 (User Memory)
# ─────────────────────────────────────────────────────────────────────────────

@api_router.get("/memory")
def api_list_memory(user_id: str = DEFAULT_USER, category: Optional[str] = None):
    """장기 기억 목록 반환."""
    from aria_core.db.user_memory import fetch_memories
    return fetch_memories(user_id=user_id, limit=100, category=category or None)


@api_router.delete("/memory/{key}")
def api_forget_memory(key: str, user_id: str = DEFAULT_USER):
    """특정 키의 기억 삭제."""
    from aria_core.db.user_memory import forget_memory
    deleted = forget_memory(user_id=user_id, key=key)
    if not deleted:
        raise HTTPException(status_code=404, detail="기억을 찾을 수 없어요.")
    return {"deleted": True, "key": key}


@api_router.delete("/memory/entry/by-key")
def api_forget_memory_by_key(
    key: str = Query(min_length=1),
    user_id: str = DEFAULT_USER,
):
    """Query encoding preserves slash/dot keys; old servers return 404 safely."""
    return api_forget_memory(key=key, user_id=user_id)


@api_router.delete("/memory")
def api_forget_all_memory(user_id: str = DEFAULT_USER):
    """해당 사용자의 모든 기억 초기화."""
    from aria_core.db.user_memory import forget_all
    count = forget_all(user_id=user_id)
    return {"deleted_count": count}
