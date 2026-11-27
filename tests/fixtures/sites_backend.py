"""Disposable iOS sites UI fixture. Run with PYTHONPATH=. .venv/bin/python tests/fixtures/sites_backend.py.

Uses no production database, upstream website, workers, or credentials.
"""
from datetime import timedelta
from typing import Literal

from fastapi import FastAPI, HTTPException
import uvicorn

from apps.server.sites_api import router
from aria_core.integrations import my_website
from aria_core.time_utils import now_local

app = FastAPI()
app.include_router(router, prefix="/api")
fixture_state = {"mode": "live"}


def read_fixture(_endpoint):
    if fixture_state["mode"] == "error":
        raise HTTPException(status_code=503, detail="Fixture network failure")
    return {
        "mode": "offline" if fixture_state["mode"] == "offline" else "partial",
        "generatedAt": now_local().isoformat(timespec="seconds"),
        "sources": [
            {"name": "개발 소식", "state": "정상", "lastChecked": "오늘 09:00", "itemCount": 12},
            {"name": "행사 수집", "state": "설정 필요", "lastChecked": "오늘 08:30", "itemCount": 0},
        ],
        "events": [{"name": "앱 연동 확인 세미나", "source": "테스트 행사 안내", "category": "개발 세미나",
                    "dateLabel": (now_local().date() + timedelta(days=2)).strftime("%Y.%m.%d"),
                    "place": "온라인", "price": "무료", "officialUrl": "https://example.org/event"}],
        "signals": [{"title": "사이트 연동 테스트 소식", "summary": "사이트에서 모은 개발 소식을 아리아 앱에서도 확인할 수 있어요.",
                     "updatedAt": "오늘 09:00"}],
    }


my_website._read = read_fixture


@app.get("/test/site-mode")
def set_mode(mode: Literal["live", "offline", "error"] = "live"):
    fixture_state["mode"] = mode
    return {"mode": mode}


@app.get("/health")
def health():
    return {"ok": True, "service": "aria-server"}


@app.get("/api/today")
def today():
    return {"date": now_local().date().isoformat(), "events": [], "tasks": [], "alarms": [], "water_cups": 0}


@app.get("/server/chat/history")
def history():
    return []


@app.get("/api/home-mode")
def home_mode():
    return {"mode": "home", "home_audio_enabled": True}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8768, log_level="warning")
