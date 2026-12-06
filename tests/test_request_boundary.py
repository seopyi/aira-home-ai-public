from __future__ import annotations

import os
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from apps.server.assistant_service import MAX_UTTERANCE_CHARS
from apps.server.main import MAX_CAPTURE_CHARS, app
from aria_core.db import desk_sync
from aria_core.db.calendar import list_tasks


def on_this_mac(base_url: str = "http://127.0.0.1:8000") -> TestClient:
    return TestClient(app, base_url=base_url, client=("127.0.0.1", 50000))


class HostBoundaryTests(unittest.TestCase):
    def test_rebound_dns_name_cannot_read_or_write_as_the_owner(self):
        rebound = on_this_mac("http://rebind.untrusted.example:8000")
        with temporary_sqlite_database():
            for response in (rebound.get("/api/tasks"), rebound.get("/api/chat/history/recent"),
                             rebound.get("/health"), rebound.get("/web"),
                             rebound.post("/api/tasks", json={"title": "심어진 할 일"}),
                             rebound.post("/server/assistant/respond", json={"user_text": "내일 일정 알려줘"})):
                self.assertEqual(response.status_code, 400, response.request.url)
            self.assertEqual(list_tasks(user_id="default", include_completed=True), [])

    def test_addresses_and_the_configured_public_name_still_work(self):
        with temporary_sqlite_database():
            for base_url in ("http://127.0.0.1:8000", "http://localhost:8000", "http://[::1]:8000",
                             "http://192.168.0.12:8000", "https://aria.hoseop.dev"):
                with self.subTest(base_url=base_url):
                    self.assertEqual(on_this_mac(base_url).get("/api/tasks").status_code, 200)

    def test_public_name_is_refused_until_it_is_configured(self):
        with temporary_sqlite_database(), patch.dict(os.environ, {"ARIA_ALLOWED_HOSTS": ""}):
            self.assertEqual(on_this_mac("https://aria.hoseop.dev").get("/api/tasks").status_code, 400)
            self.assertEqual(on_this_mac().get("/api/tasks").status_code, 200)
        with temporary_sqlite_database(), patch.dict(os.environ, {"ARIA_ALLOWED_HOSTS": " Other.example , ARIA.hoseop.dev. "}):
            self.assertEqual(on_this_mac("https://aria.hoseop.dev").get("/api/tasks").status_code, 200)


class CrossSiteWriteTests(unittest.TestCase):
    def test_other_sites_cannot_send_bodyless_writes(self):
        local = on_this_mac()
        with temporary_sqlite_database():
            for headers in ({"Sec-Fetch-Site": "cross-site"}, {"Origin": "https://untrusted.example"},
                            {"Origin": "null"}, {"Origin": "http://127.0.0.1:3000"}):
                with self.subTest(headers=headers):
                    self.assertEqual(local.post("/api/health/water", headers=headers).status_code, 403)
                    self.assertEqual(local.post("/server/proactive/sync", headers=headers).status_code, 403)
            self.assertEqual(local.get("/api/health/water/today").json()["today_cups"], 0)

    def test_the_apps_and_the_served_web_page_can_still_write(self):
        with temporary_sqlite_database():
            # Native clients send no Origin; the dashboard is same-origin.
            self.assertEqual(on_this_mac().post("/api/health/water").status_code, 201)
            self.assertEqual(on_this_mac().post("/api/health/water", headers={
                "Origin": "http://127.0.0.1:8000", "Sec-Fetch-Site": "same-origin"}).status_code, 201)
            # Behind the tunnel the page is HTTPS while the forwarded request is not.
            self.assertEqual(on_this_mac("http://aria.hoseop.dev").post("/api/health/water", headers={
                "Origin": "https://aria.hoseop.dev", "Sec-Fetch-Site": "same-origin"}).status_code, 201)
            self.assertEqual(on_this_mac().get("/api/tasks", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 200)


class InputLengthTests(unittest.TestCase):
    def test_overlong_utterance_is_refused_quickly_without_side_effects(self):
        local = on_this_mac()
        too_long = "가" * (MAX_UTTERANCE_CHARS + 1)
        with temporary_sqlite_database():
            started = time.monotonic()
            response = local.post("/server/assistant/respond", json={"user_text": too_long, "request_id": "long-1"})
            streamed = local.post("/server/assistant/stream", json={"user_text": "지출 " + too_long})
            self.assertLess(time.monotonic() - started, 2)
            self.assertEqual(response.json()["intent"], "input_too_long")
            self.assertFalse(response.json()["mutated"])
            self.assertIn("input_too_long", streamed.text)
            # An error event makes the phone keep the typed text instead of clearing it as answered.
            self.assertIn('"error"', streamed.text)
            self.assertNotIn('"delta"', streamed.text)
            self.assertEqual(local.get("/api/chat/history/recent").json()["messages"], [])
            self.assertEqual(list_tasks(user_id="default", include_completed=True), [])

    def test_utterance_at_the_limit_is_still_interpreted(self):
        text = ("내일 오후 3시에 치과 일정 추가해줘 " * 100)[:MAX_UTTERANCE_CHARS]
        with temporary_sqlite_database():
            response = on_this_mac().post("/server/assistant/respond", json={"user_text": text})
            self.assertNotEqual(response.json().get("intent"), "input_too_long")

    def test_long_capture_is_kept_verbatim_and_retries_do_not_duplicate_it(self):
        local = on_this_mac()
        note = "회의 메모 " * 400
        with temporary_sqlite_database():
            body = {"text": note, "user_id": "owner", "source": "ios", "request_id": "capture-long"}
            started = time.monotonic()
            first = local.post("/server/capture", json=body)
            again = local.post("/server/capture", json=body)
            self.assertLess(time.monotonic() - started, 2)
            self.assertEqual(first.status_code, 200)
            self.assertTrue(first.json()["saved"])
            self.assertEqual(first.json()["intent"], "capture_memo")
            self.assertEqual(again.json(), first.json())
            # 숨은 [캡처] 할 일이 아니라 바탕화면·아이폰이 같이 보는 받은 메모에 남는다.
            self.assertEqual(first.json()["saved_to"], "inbox")
            self.assertEqual(desk_sync.get_note("owner", "inbox")["body"], note.strip())
            self.assertEqual(list_tasks(user_id="owner", include_completed=True), [])

    def test_capture_and_recovery_have_hard_upper_bounds(self):
        local = on_this_mac()
        with temporary_sqlite_database():
            self.assertEqual(local.post("/server/capture", json={"text": "가" * (MAX_CAPTURE_CHARS + 1)}).status_code, 422)
            self.assertEqual(local.post("/server/capture/recover-life", json={
                "text": "가" * (MAX_UTTERANCE_CHARS + 1), "recorded_on": "2026-12-01"}).status_code, 422)
            self.assertEqual(list_tasks(user_id="default", include_completed=True), [])


if __name__ == "__main__":
    unittest.main()
