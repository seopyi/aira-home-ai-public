from __future__ import annotations

from datetime import datetime

from fastapi import FastAPI

from .bootstrap import ensure_pc_assistant_on_path

ensure_pc_assistant_on_path()

from api_router import api_router  # noqa: E402
from time_utils import APP_TIMEZONE_NAME, now_iso  # noqa: E402


app = FastAPI(
    title="ARIA Server",
    description="Central ARIA backend running on the home server.",
    version="0.1.0",
)

app.include_router(api_router)


@app.get("/")
def root() -> dict[str, object]:
    return {
        "name": "ARIA Server",
        "role": "home-ai-backend",
        "time": now_iso(),
        "timezone": APP_TIMEZONE_NAME,
    }


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "ok": True,
        "service": "aria-server",
        "checked_at": now_iso(),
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
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
