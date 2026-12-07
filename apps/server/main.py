from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .agenda_service import build_today_briefing_text, build_today_schedule_snapshot
from .assistant_service import MAX_UTTERANCE_CHARS, respond_to_user_text, stream_assistant_response
from .nlp import parse as nlp_parse
from .planning_service import (
    build_leave_briefing_text,
    build_replan_summary_text,
    build_sleep_briefing_text,
    build_today_intelligence,
    ensure_proactive_alarms,
)
from .maintenance_service import build_server_diagnostics
from .runtime import runtime_snapshot, start_runtime_services, stop_backup_worker
from .sqlite_backup import backup_runtime_config, create_backup, list_backups
from .usage_service import build_usage_dashboard_html, get_usage_dashboard_data
from .web_dashboard import WEB_DIR, dashboard_html
from .security import is_allowed_host, is_cross_site_write, is_direct_local_request, is_local_management_path
from .daily_plan_api import router as daily_plan_router
from .shopping_api import router as shopping_router
from .reflections_api import router as reflections_router
from .desk_sync_api import router as desk_sync_router
from .device_auth import DeviceAuthMiddleware, router as device_auth_router
from .social_login import router as social_login_router

from .api_router import api_router  # noqa: E402
from .finance_service import is_finance_request, require_finance_access, router as finance_router
from aria_core.location import describe_current_home_location, get_current_home_location  # noqa: E402
from aria_core.db.bootstrap import init_db  # noqa: E402
from aria_core.time_utils import APP_TIMEZONE_NAME, now_iso  # noqa: E402
from aria_core.user_profile import get_profile, profile_summary, update_preference  # noqa: E402
from aria_core.weather import get_weather_report  # noqa: E402


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    start_runtime_services()
    from .routine_scheduler import start as start_routine_scheduler
    start_routine_scheduler()
    try:
        yield
    finally:
        stop_backup_worker()


app = FastAPI(
    title="ARIA Server",
    description="Central ARIA backend running on the home server.",
    version="0.5.0",
    lifespan=lifespan,
)

# 먼저 등록한 미들웨어가 안쪽에 놓인다. 주소·관리 경로 검사(아래)를 통과한 요청만 토큰을 본다.
app.add_middleware(DeviceAuthMiddleware)


@app.middleware("http")
async def private_uncached_responses(request, call_next):
    if not is_allowed_host(request):
        response = JSONResponse(status_code=400, content={"detail": "이 서버 주소는 허용 목록에 없어요. ARIA_ALLOWED_HOSTS 설정을 확인해 주세요."})
    elif is_cross_site_write(request):
        response = JSONResponse(status_code=403, content={"detail": "다른 사이트에서 보낸 변경 요청은 받지 않아요."})
    elif is_local_management_path(request.url.path) and not is_direct_local_request(request):
        response = JSONResponse(status_code=403, content={"detail": "관리 기능은 이 Mac에서만 사용할 수 있어요."})
    else:
        response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


app.include_router(api_router)
app.include_router(daily_plan_router)
app.include_router(shopping_router)
app.include_router(reflections_router)
app.include_router(desk_sync_router)
app.include_router(finance_router)
app.include_router(device_auth_router)
app.include_router(social_login_router)
app.mount("/web-assets", StaticFiles(directory=WEB_DIR), name="web-assets")


@app.get("/web", response_class=HTMLResponse)
def web_dashboard() -> HTMLResponse:
    return HTMLResponse(dashboard_html(), headers={"Cache-Control": "no-store"})


@app.get("/")
def root() -> dict[str, object]:
    return {
        "name": "ARIA Server",
        "role": "home-ai-backend",
        "time": now_iso(),
        "timezone": APP_TIMEZONE_NAME,
        "runtime": runtime_snapshot(),
    }


@app.get("/health")
def health() -> dict[str, object]:
    from aria_core.ai_policy import policy_status
    from aria_core.local_ai import status as local_ai_status
    return {
        "ok": True,
        "service": "aria-server",
        "checked_at": now_iso(),
        "runtime": runtime_snapshot(),
        "ai_policy": policy_status(),
        "local_ai": local_ai_status(),
    }


@app.get("/capabilities")
def capabilities() -> dict[str, object]:
    return {
        "server_owned": [
            "my-website-read-integration",
            "personal-finance-ledger",
            "csv-finance-import",
            "private-life-briefing",
            "schedule-crud",
            "task-crud",
            "opt-in-goal-tracking",
            "alarm-storage",
            "sleep-and-lifelog",
            "chat-history",
            "life-understanding",
            "life-record-correction",
            "personal-life-expressions",
            "usage-stats",
            "time-aware-planning",
            "background-alarm-runtime",
            "today-schedule-snapshot",
            "sqlite-backup-automation",
            "manual-backup-trigger",
            "maintenance-diagnostics",
            "weather-intelligence",
            "home-location-memory",
            "proactive-planning-signals",
            "departure-and-sleep-briefing",
            "watchdog-recovery",
            "assistant-fast-response",
            "server-general-chat-fallback",
            "day-plan-orchestration",
        ],
        "client_owned": [
            "wake-word-detection",
            "microphone-capture",
            "local-audio-playback",
            "device-specific-automation",
        ],
        "generated_at": now_iso(),
    }


@app.get("/topology")
def topology() -> dict[str, object]:
    return {
        "server": {
            "host_role": "mac-mini-home-server",
            "responsibility": "AI logic, database, automation decisions, APIs",
        },
        "clients": [
            {
                "type": "desktop-voice-client",
                "responsibility": "wake word, microphone, speaker, local device hooks",
            },
            {
                "type": "mobile-app",
                "responsibility": "schedule/task/alarm UI and notifications",
            },
        ],
        "runtime": runtime_snapshot(),
        "updated_at": now_iso(),
    }


@app.get("/server/runtime")
def server_runtime() -> dict[str, object]:
    return runtime_snapshot()


@app.get("/server/profile")
def server_profile() -> dict[str, object]:
    profile = get_profile()
    return {
        "ok": True,
        "profile": profile,
        "summary": profile_summary(),
        "checked_at": now_iso(),
    }


@app.patch("/server/profile")
def server_profile_update(payload: dict[str, object] = Body(...)) -> dict[str, object]:
    key = str(payload.get("key") or "").strip()
    value = str(payload.get("value") or "").strip()
    if key not in {"ai_name", "user_name", "speech_style", "add_instruction", "remove_instruction"}:
        return {
            "ok": False,
            "error": "unsupported_profile_key",
            "message": "지원하지 않는 프로필 설정이에요.",
            "checked_at": now_iso(),
        }

    message = update_preference(key, value)
    return {
        "ok": True,
        "message": message,
        "profile": get_profile(),
        "summary": profile_summary(),
        "checked_at": now_iso(),
    }


@app.get("/server/maintenance/backups")
def server_backups(limit: int = 20) -> dict[str, object]:
    safe_limit = max(1, min(limit, 100))
    return {
        "ok": True,
        "checked_at": now_iso(),
        "config": backup_runtime_config(),
        "backups": list_backups(limit=safe_limit),
    }


@app.post("/server/maintenance/backup")
def server_backup_now(tag: str | None = None) -> dict[str, object]:
    result = create_backup(tag=tag)
    if result.get("ok"):
        result["backups"] = list_backups(limit=10)
    return result


@app.get("/server/maintenance/diagnostics")
def server_diagnostics() -> dict[str, object]:
    return build_server_diagnostics()


@app.get("/server/admin/usage", response_class=HTMLResponse)
def server_admin_usage(period: str = Query(default="today")) -> str:
    return build_usage_dashboard_html(period=period)


@app.get("/server/admin/usage.json")
def server_admin_usage_json(period: str = Query(default="today")) -> dict[str, object]:
    return get_usage_dashboard_data(period=period)


MAX_CAPTURE_CHARS = 20_000


def _require_finance_access_for(request: Request, text: str) -> None:
    # Over-long text is refused or stored verbatim without being interpreted,
    # so it never reaches the ledger and must not reach the patterns either.
    if len(text) <= MAX_UTTERANCE_CHARS and is_finance_request(text):
        require_finance_access(request)


def _request_id(payload: dict) -> str | None:
    value=payload.get("request_id")
    if value is None:return None
    if not isinstance(value,str) or not value.strip() or len(value)>160:
        raise HTTPException(422,"요청 번호는 1~160자의 문자열이어야 해요.")
    return value


@app.post("/server/assistant/voice")
def server_voice_respond(request: Request, payload: dict[str, object] = Body(...)) -> dict[str, object]:
    from aria_core.ai_policy import rule_based_turn
    with rule_based_turn():
        return server_assistant_respond(request, payload)


@app.post("/server/assistant/respond")
def server_assistant_respond(request: Request, payload: dict[str, object] = Body(...)) -> dict[str, object]:
    user_text = str(payload.get("user_text") or "").strip()
    _require_finance_access_for(request, user_text)
    user_id = str(payload.get("user_id") or "default")
    session_id = payload.get("session_id")
    safe_session = str(session_id) if session_id is not None else None

    # caller가 history를 직접 보내면 그걸 쓰고, 없으면 DB에서 자동 로드
    history = payload.get("history")
    if not isinstance(history, list):
        try:
            from aria_core.db.chat_history import load_recent_history
            history = load_recent_history(user_id=user_id, days=2, max_pairs=12)
        except Exception:
            history = None

    return respond_to_user_text(
        user_text,
        user_id=user_id,
        history=history,
        session_id=safe_session,
        request_id=_request_id(payload),
    )


@app.post("/server/assistant/stream")
def server_assistant_stream(request: Request, payload: dict[str, object] = Body(...)):
    """
    스트리밍 SSE 엔드포인트. GPT 토큰을 실시간으로 클라이언트에 흘려보냄.
    이벤트 형식: data: <chunk>\\n\\n  /  data: [DONE]\\n\\n
    """
    user_text = str(payload.get("user_text") or "").strip()
    _require_finance_access_for(request, user_text)
    user_id = str(payload.get("user_id") or "default")
    session_id = payload.get("session_id")
    safe_session = str(session_id) if session_id is not None else None

    history = payload.get("history")
    if not isinstance(history, list):
        try:
            from aria_core.db.chat_history import load_recent_history
            history = load_recent_history(user_id=user_id, days=2, max_pairs=12)
        except Exception:
            history = None

    return StreamingResponse(
        stream_assistant_response(user_text, user_id=user_id, history=history, session_id=safe_session,
                                  request_id=_request_id(payload)),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/server/agenda/today")
def server_agenda_today(user_id: str = "default") -> dict[str, object]:
    return build_today_schedule_snapshot(user_id=user_id)


@app.get("/server/planning/today")
def server_planning_today(user_id: str = "default") -> dict[str, object]:
    return build_today_intelligence(user_id=user_id)


@app.get("/server/planning/replan")
def server_replan_summary(user_id: str = "default") -> dict[str, object]:
    intelligence = build_today_intelligence(user_id=user_id)
    return {
        "ok": True,
        "checked_at": now_iso(),
        "summary": build_replan_summary_text(user_id=user_id),
        "intelligence": intelligence,
    }


@app.get("/server/location/home")
def server_home_location(user_id: str = "default") -> dict[str, object]:
    location = get_current_home_location(user_id)
    return {
        "ok": bool(location),
        "checked_at": now_iso(),
        "description": describe_current_home_location(user_id),
        "location": location.to_dict() if location else None,
    }


@app.get("/server/weather")
def server_weather(hours_ahead: int = 0, address: str | None = None, user_id: str = "default") -> dict[str, object]:
    report = get_weather_report(hours_ahead=hours_ahead, address=address, user_id=user_id)
    return {
        "ok": bool(report),
        "checked_at": now_iso(),
        "requested_address": address,
        "requested_hours_ahead": hours_ahead,
        "report": report,
    }


@app.get("/server/briefing/today")
def server_today_briefing(user_id: str = "default") -> dict[str, object]:
    return {
        "ok": True,
        "checked_at": now_iso(),
        "briefing": build_today_briefing_text(user_id=user_id),
        "snapshot": build_today_schedule_snapshot(user_id=user_id),
    }


@app.get("/server/briefing/leave")
def server_leave_briefing(user_id: str = "default") -> dict[str, object]:
    return {
        "ok": True,
        "checked_at": now_iso(),
        "briefing": build_leave_briefing_text(user_id=user_id),
        "intelligence": build_today_intelligence(user_id=user_id),
    }


@app.get("/server/briefing/sleep")
def server_sleep_briefing(user_id: str = "default") -> dict[str, object]:
    return {
        "ok": True,
        "checked_at": now_iso(),
        "briefing": build_sleep_briefing_text(user_id=user_id),
        "intelligence": build_today_intelligence(user_id=user_id),
    }


@app.get("/server/proactive/signals")
def server_proactive_signals(user_id: str = "default") -> dict[str, object]:
    intelligence = build_today_intelligence(user_id=user_id)
    return {
        "ok": True,
        "checked_at": now_iso(),
        "signals": intelligence.get("signals") or [],
        "intelligence": intelligence,
    }


@app.post("/server/proactive/sync")
def server_proactive_sync(user_id: str = "default") -> dict[str, object]:
    result = ensure_proactive_alarms(user_id=user_id)
    return {
        **result,
        "runtime": runtime_snapshot(),
    }


@app.get("/server/chat/history")
def server_chat_history(user_id: str = "default", days: int = 3) -> list[dict[str, object]]:
    try:
        from aria_core.db.chat_history import load_recent_with_timestamps
        return load_recent_with_timestamps(user_id=user_id, days=days, max_rows=60)
    except Exception:
        return []


@app.post("/server/capture")
def server_capture(request: Request, payload: dict[str, object] = Body(...)) -> dict[str, object]:
    """
    모바일/외부에서 던진 텍스트를 받아 즉시 처리한다.
    - NLP로 의도 파악 → 높은 신뢰도면 직접 저장
    - 처리하지 못한 내용이나 추가 확인이 필요한 내용은 원문 메모로 보존
    - DB/처리 오류는 실패 응답으로 반환하여 클라이언트의 재시도 목록 유지
    """
    text = str(payload.get("text") or "").strip()
    if len(text) > MAX_CAPTURE_CHARS:
        raise HTTPException(422, f"캡처는 한 번에 {MAX_CAPTURE_CHARS:,}자까지 저장할 수 있어요.")
    _require_finance_access_for(request, text)
    user_id = str(payload.get("user_id") or "default")
    source = str(payload.get("source") or "mobile")
    # The memo tab asks this: unplaced text comes back for the person to place,
    # instead of being kept as a hidden memo.
    ask_destination = payload.get("ask_destination") is True

    if not text:
        return {"ok": False, "reason": "empty_text"}

    from .request_receipts import mobile_write
    if len(text) > MAX_UTTERANCE_CHARS:
        capture = lambda: _capture_long_memo(text, user_id, source)
    else:
        capture = lambda: _capture_once(text, user_id, source, ask_destination=ask_destination)
    return mobile_write("capture", user_id, _request_id(payload),
                        {"text": text, "source": source}, capture)


@app.post("/server/capture/recover-life")
def server_recover_life_capture(payload: dict[str, object] = Body(...)) -> dict[str, object]:
    from .life_recovery import recover_capture

    try:
        recorded_on = date.fromisoformat(str(payload.get("recorded_on") or ""))
    except ValueError as exc:
        raise HTTPException(422, "원래 입력 날짜를 YYYY-MM-DD로 보내 주세요.") from exc
    text = str(payload.get("text") or "").strip()
    if len(text) > MAX_UTTERANCE_CHARS:
        raise HTTPException(422, f"생활 기록으로 복구할 문장은 {MAX_UTTERANCE_CHARS}자까지 보낼 수 있어요.")
    return recover_capture(str(payload.get("user_id") or "default"), text, recorded_on)


def _keep_as_memo(text: str, user_id: str) -> dict:
    """Keep text nobody could place in the inbox note the phone and desktop both show.

    Before, it became a hidden `[캡처]` task that no screen listed. A task is
    still the fallback when the inbox is full, so nothing captured is lost.
    """
    from aria_core.db import desk_sync

    try:
        note = desk_sync.append_to_note(user_id, desk_sync.INBOX, text)
        return {"saved_to": "inbox", "note_version": note["version"]}
    except ValueError:
        from aria_core.db.calendar import add_task

        return {"saved_to": "task", "memo_id": add_task(user_id=user_id, title=f"[캡처] {text}")}


def _capture_long_memo(text: str, user_id: str, source: str) -> dict:
    """Keep a long paste verbatim; it is a note, never a command to interpret."""
    kept = _keep_as_memo(text, user_id)
    where = "받은 메모에" if kept["saved_to"] == "inbox" else "받은 메모가 가득 차서 캡처 할 일로"
    return {
        "ok": True,
        "saved": True,
        "source": source,
        "text": text,
        "intent": "capture_memo",
        "answer": f"긴 글이라 해석하지 않고 원문 그대로 {where} 저장했어요.",
        "mutated": True,
        **kept,
    }


def _capture_once(text: str, user_id: str, source: str, *, ask_destination: bool = False) -> dict:
    nlp = nlp_parse(text)
    if ask_destination:
        from .memo_capture import shopping_items

        if items := shopping_items(text):
            from aria_core.db.shopping import add_items

            added = add_items(user_id, items)
            return {
                "ok": True, "saved": True, "source": source, "text": text, "intent": "shopping_add",
                "answer": f"{', '.join(items)} 담았어요." if added else "이미 장보기에 있어요.",
                "mutated": bool(added), "confidence": nlp.confidence, "parsed": nlp.to_dict(),
            }
    # A memo is never a question for the local model: its free-form answer is not
    # grounded and read as ARIA making facts up. Rules only, as for voice commands.
    from aria_core.ai_policy import rule_based_turn

    with rule_based_turn():
        result = respond_to_user_text(text, user_id=user_id)
    if result.get("reason") == "server_fast_error":
        raise HTTPException(status_code=500, detail="캡처를 저장하지 못했어요. 다시 시도해 주세요.")
    intent = result.get("intent")
    if intent in {"life_clarify", "sleep_clarify", "sleep_select", "life_error", "wake_day_clarify"}:
        return {"ok": True, "saved": False, "intent": intent, "answer": result.get("answer")}
    if not result.get("mutated") and intent in {"goal_add", "wake_day_plan"}:
        # Understood and answered (already there, time already past): the sentence is not a note to keep.
        return {"ok": True, "saved": False, "intent": intent, "answer": result.get("answer")}
    if not result.get("mutated") and intent != "sleep_record":
        if ask_destination:
            from .memo_capture import ASK_ANSWER

            return {"ok": True, "saved": False, "intent": "capture_choose", "answer": ASK_ANSWER, "text": text}
        kept = _keep_as_memo(text, user_id)
        result.update({
            "intent": "capture_memo",
            "answer": "원문을 받은 메모에 적어 뒀어요." if kept["saved_to"] == "inbox" else "받은 메모가 가득 차서 원문을 캡처 할 일로 저장했어요.",
            "mutated": True,
            **kept,
        })
    return {
        "ok": True,
        "saved": True,
        "source": source,
        "text": text,
        "intent": result.get("intent"),
        "answer": result.get("answer"),
        "mutated": result.get("mutated", False),
        "confidence": nlp.confidence,
        "parsed": nlp.to_dict(),
        **{field: result[field] for field in ("saved_to", "memo_id", "note_version") if field in result},
    }


# ── 루틴 API ────────────────────────────────────────────────────────────────

@app.get("/server/routines")
def get_routines(user_id: str = "default") -> list[dict[str, object]]:
    try:
        from aria_core.db.routines import list_routines
        return list_routines(user_id)
    except Exception:
        return []


@app.post("/server/routines")
def add_routine(payload: dict[str, object] = Body(...)) -> dict[str, object]:
    user_id = str(payload.get("user_id") or "default")
    title = str(payload.get("title") or "").strip()
    scheduled_time = str(payload.get("scheduled_time") or "").strip()
    days_of_week = str(payload.get("days_of_week") or "all")
    if not title or not scheduled_time:
        return {"ok": False, "reason": "title and scheduled_time required"}
    try:
        from aria_core.db.routines import add_routine as _add
        rid = _add(user_id=user_id, title=title, scheduled_time=scheduled_time, days_of_week=days_of_week)
        return {"ok": True, "id": rid}
    except Exception as e:
        return {"ok": False, "error": str(e)}


@app.delete("/server/routines/{routine_id}")
def delete_routine(routine_id: str, user_id: str = "default") -> dict[str, object]:
    from aria_core.db.routines import delete_routine as delete_owned_routine

    if not delete_owned_routine(routine_id, user_id):
        raise HTTPException(404, "루틴을 찾을 수 없어요.")
    return {"ok": True}


@app.get("/server/routines/scheduler/status")
def routine_scheduler_status() -> dict[str, object]:
    from .routine_scheduler import is_alive
    return {"alive": is_alive(), "checked_at": now_iso()}
