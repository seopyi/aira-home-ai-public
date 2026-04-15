from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import Body, FastAPI

from .agenda_service import build_today_briefing_text, build_today_schedule_snapshot
from .assistant_service import respond_to_user_text
from .bootstrap import ensure_pc_assistant_on_path
from .planning_service import (
    build_leave_briefing_text,
    build_replan_summary_text,
    build_sleep_briefing_text,
    build_today_intelligence,
    ensure_proactive_alarms,
)
from .maintenance_service import build_server_diagnostics
from .runtime import runtime_snapshot, start_runtime_services
from .sqlite_backup import backup_runtime_config, create_backup, list_backups

ensure_pc_assistant_on_path()

from api_router import api_router  # noqa: E402
from home_location import describe_current_home_location, get_current_home_location  # noqa: E402
from time_utils import APP_TIMEZONE_NAME, now_iso  # noqa: E402
from weather_client import get_weather_report  # noqa: E402


@asynccontextmanager
async def lifespan(_: FastAPI):
    start_runtime_services()
    yield


app = FastAPI(
    title="ARIA Server",
    description="Central ARIA backend running on the home server.",
    version="0.5.0",
    lifespan=lifespan,
)

app.include_router(api_router)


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
    return {
        "ok": True,
        "service": "aria-server",
        "checked_at": now_iso(),
        "runtime": runtime_snapshot(),
    }


@app.get("/capabilities")
def capabilities() -> dict[str, object]:
    return {
        "server_owned": [
            "schedule-crud",
            "task-crud",
            "alarm-storage",
            "sleep-and-lifelog",
            "chat-history",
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
            "general-chat-fallback",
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


@app.post("/server/assistant/respond")
def server_assistant_respond(payload: dict[str, object] = Body(...)) -> dict[str, object]:
    user_text = str(payload.get("user_text") or "").strip()
    user_id = str(payload.get("user_id") or "default")
    history = payload.get("history")
    session_id = payload.get("session_id")
    safe_history = history if isinstance(history, list) else None
    safe_session = str(session_id) if session_id is not None else None
    return respond_to_user_text(
        user_text,
        user_id=user_id,
        history=safe_history,
        session_id=safe_session,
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
def server_home_location() -> dict[str, object]:
    location = get_current_home_location()
    return {
        "ok": bool(location),
        "checked_at": now_iso(),
        "description": describe_current_home_location(),
        "location": location.to_dict() if location else None,
    }


@app.get("/server/weather")
def server_weather(hours_ahead: int = 0, address: str | None = None) -> dict[str, object]:
    report = get_weather_report(hours_ahead=hours_ahead, address=address)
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
