from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from .agenda_service import build_today_schedule_snapshot
from .bootstrap import ensure_pc_assistant_on_path
from .runtime import runtime_snapshot, start_alarm_worker_if_enabled

ensure_pc_assistant_on_path()

from api_router import api_router  # noqa: E402
from time_utils import APP_TIMEZONE_NAME, now_iso  # noqa: E402


@asynccontextmanager
async def lifespan(_: FastAPI):
    start_alarm_worker_if_enabled()
    yield


app = FastAPI(
    title="ARIA Server",
    description="Central ARIA backend running on the home server.",
    version="0.2.0",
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
                "type": "pc-assistant",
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


@app.get("/server/agenda/today")
def server_agenda_today(user_id: str = "default") -> dict[str, object]:
    return build_today_schedule_snapshot(user_id=user_id)
