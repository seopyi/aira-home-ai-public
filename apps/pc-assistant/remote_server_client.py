from __future__ import annotations

import json
import uuid
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from config import ARIA_SERVER_TIMEOUT_SEC, ARIA_SERVER_URL


class RemoteServerClient:
    def __init__(self, base_url: str | None = None, timeout: float | None = None):
        self.base_url = (base_url or ARIA_SERVER_URL).rstrip("/")
        self.timeout = timeout or ARIA_SERVER_TIMEOUT_SEC

    def _request(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        method: str = "GET",
        body: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urlencode(params)}"

        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")

        req = Request(url, headers=headers, method=method, data=data)
        with urlopen(req, timeout=self.timeout if timeout is None else timeout) as resp:
            raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}

    def health(self) -> dict[str, Any]:
        return self._request("/health")

    def capabilities(self) -> dict[str, Any]:
        return self._request("/capabilities")

    def topology(self) -> dict[str, Any]:
        return self._request("/topology")

    def runtime(self) -> dict[str, Any]:
        return self._request("/server/runtime")

    def assistant_respond(
        self,
        user_text: str,
        *,
        user_id: str = "default",
        history: list[dict[str, Any]] | None = None,
        session_id: str | None = None,
        request_id: str | None = None,
        voice: bool = False,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "user_text": user_text,
            "user_id": user_id,
            "request_id": request_id or str(uuid.uuid4()),
        }
        if history is not None:
            body["history"] = history
        if session_id is not None:
            body["session_id"] = session_id
        # Local model generation can exceed the old five-second health timeout.
        # Keep one request in flight: retrying a mutation could execute it twice.
        path = "/server/assistant/voice" if voice else "/server/assistant/respond"
        return self._request(path, method="POST", body=body,
                             timeout=max(self.timeout, 30.0))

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

    def backups(self, limit: int = 20) -> dict[str, Any]:
        return self._request("/server/maintenance/backups", params={"limit": limit})

    def backup_now(self, tag: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] | None = None
        if tag is not None:
            body = {"tag": tag}
        return self._request("/server/maintenance/backup", method="POST", body=body)

    def diagnostics(self) -> dict[str, Any]:
        return self._request("/server/maintenance/diagnostics")

    def safe_health(self) -> dict[str, Any] | None:
        try:
            return self.health()
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            return None

    def safe_runtime(self) -> dict[str, Any] | None:
        try:
            return self.runtime()
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            return None

    def safe_diagnostics(self) -> dict[str, Any] | None:
        try:
            return self.diagnostics()
        except (HTTPError, URLError, TimeoutError, OSError, ValueError):
            return None
