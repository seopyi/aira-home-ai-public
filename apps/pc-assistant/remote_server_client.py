from __future__ import annotations

import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from config import ARIA_SERVER_TIMEOUT_SEC, ARIA_SERVER_URL


class RemoteServerClient:
    def __init__(self, base_url: str | None = None, timeout: float | None = None):
        self.base_url = (base_url or ARIA_SERVER_URL).rstrip("/")
        self.timeout = timeout or ARIA_SERVER_TIMEOUT_SEC

    def _request(self, path: str, params: dict[str, Any] | None = None, method: str = "GET") -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urlencode(params)}"
        req = Request(url, headers={"Accept": "application/json"}, method=method)
        with urlopen(req, timeout=self.timeout) as resp:
            body = resp.read().decode("utf-8")
        return json.loads(body) if body else {}

    def health(self) -> dict[str, Any]:
        return self._request("/health")

    def capabilities(self) -> dict[str, Any]:
        return self._request("/capabilities")

    def today(self, user_id: str = "default") -> dict[str, Any]:
        return self._request("/api/today", params={"user_id": user_id})

    def agenda_today(self, user_id: str = "default") -> dict[str, Any]:
        return self._request("/server/agenda/today", params={"user_id": user_id})

    def planning_today(self, user_id: str = "default") -> dict[str, Any]:
        return self._request("/server/planning/today", params={"user_id": user_id})

    def replan_summary(self, user_id: str = "default") -> dict[str, Any]:
        return self._request("/server/planning/replan", params={"user_id": user_id})

    def home_location(self) -> dict[str, Any]:
        return self._request("/server/location/home")

    def briefing_today(self, user_id: str = "default") -> dict[str, Any]:
        return self._request("/server/briefing/today", params={"user_id": user_id})

    def briefing_leave(self, user_id: str = "default") -> dict[str, Any]:
        return self._request("/server/briefing/leave", params={"user_id": user_id})

    def briefing_sleep(self, user_id: str = "default") -> dict[str, Any]:
        return self._request("/server/briefing/sleep", params={"user_id": user_id})

    def proactive_signals(self, user_id: str = "default") -> dict[str, Any]:
        return self._request("/server/proactive/signals", params={"user_id": user_id})

    def proactive_sync(self, user_id: str = "default") -> dict[str, Any]:
        return self._request("/server/proactive/sync", params={"user_id": user_id}, method="POST")

    def weather(self, hours_ahead: int = 0, address: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"hours_ahead": hours_ahead}
        if address:
            params["address"] = address
        return self._request("/server/weather", params=params)

    def safe_health(self) -> dict[str, Any] | None:
        try:
            return self.health()
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            return None
