from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from apps.server.main import app
from aria_core.db.routines import add_routine, list_routines
from aria_core.db.user_memory import fetch_memories, save_memory
from aria_core.notifications.fcm import get_user_tokens, register_token, unregister_token


class MobileSecurityTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_routine_delete_is_scoped_to_owner_and_does_not_leak_existence(self):
        with temporary_sqlite_database():
            routine_id = add_routine("owner", "아침 운동", "09:00")
            for params in ({}, {"user_id": "other"}):
                response = self.client.delete(f"/server/routines/{routine_id}", params=params)
                self.assertEqual(response.status_code, 404)
                self.assertEqual(len(list_routines("owner")), 1)
            self.assertEqual(self.client.delete(f"/server/routines/{routine_id}", params={"user_id": "owner"}).json(), {"ok": True})
            self.assertEqual(list_routines("owner"), [])
            self.assertEqual(self.client.delete(f"/server/routines/{routine_id}", params={"user_id": "owner"}).status_code, 404)

    def test_device_unregister_cannot_disable_another_users_notifications(self):
        with temporary_sqlite_database():
            register_token("owner-token", user_id="owner", platform="ios")
            for params in ({"token": "owner-token"}, {"token": "owner-token", "user_id": "other"}):
                self.assertEqual(self.client.delete("/api/device/unregister", params=params).status_code, 404)
                self.assertEqual(get_user_tokens("owner"), ["owner-token"])
            self.assertEqual(self.client.delete("/api/device/unregister", params={"token": "owner-token", "user_id": "owner"}).status_code, 200)
            self.assertEqual(get_user_tokens("owner"), [])

    def test_internal_invalid_token_cleanup_still_works(self):
        with temporary_sqlite_database():
            register_token("invalid-token", user_id="owner")
            self.assertTrue(unregister_token("invalid-token"))
            self.assertEqual(get_user_tokens("owner"), [])

    def test_device_registration_validates_inputs_and_hides_internal_failures(self):
        for body in ({"token": ""}, {"token": "a\nb"}, {"token": "x" * 4097},
                     {"token": "valid", "platform": "unknown"}, {"token": "valid", "user_id": ""}):
            with self.subTest(body_keys=list(body)):
                self.assertEqual(self.client.post("/api/device/register", json=body).status_code, 422)
        with patch("aria_core.notifications.fcm.register_token", side_effect=RuntimeError("/private/credentials.json")):
            response = self.client.post("/api/device/register", json={"token": "valid", "platform": "ios"})
            self.assertEqual(response.status_code, 500)
            self.assertNotIn("credentials", response.text)

    def test_test_push_requires_direct_local_access(self):
        local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
        with patch("aria_core.notifications.fcm.send_push_to_user", return_value=1) as send:
            self.assertEqual(self.client.post("/api/device/test-push").status_code, 403)
            self.assertEqual(local.post("/api/device/test-push", headers={"CF-Access-Jwt-Assertion": "test"}).status_code, 403)
            send.assert_not_called()
            self.assertEqual(local.post("/api/device/test-push").status_code, 200)
            send.assert_called_once()

    def test_external_webpages_cannot_invoke_local_management_or_finance(self):
        local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
        for headers in ({"Origin": "https://untrusted.example"}, {"Origin": "null"},
                        {"Origin": "http://127.0.0.1:8001"}, {"Sec-Fetch-Site": "cross-site"}):
            with self.subTest(headers=headers):
                self.assertEqual(local.post("/server/maintenance/backup", headers=headers).status_code, 403)
                self.assertEqual(local.get("/api/finance/summary", headers=headers).status_code, 403)
        self.assertEqual(local.get("/docs", headers={"Origin": "http://127.0.0.1"}).status_code, 200)

    def test_memory_query_deletes_only_exact_key_even_with_path_and_query_characters(self):
        keys = ["테스트 키/한글", ".", "..", "a?user_id=other&key=keep#part", "percent%2Fkey", "keep"]
        with temporary_sqlite_database():
            for key in keys:
                save_memory("owner", "fact", key, "기억")
                save_memory("other", "fact", key, "다른 사용자")
            for key in keys[:-1]:
                response = self.client.delete("/api/memory/entry/by-key", params={"user_id": "owner", "key": key})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"deleted": True, "key": key})
                self.assertIn("keep", {row["key"] for row in fetch_memories("owner")})
            self.assertEqual([row["key"] for row in fetch_memories("owner")], ["keep"])
            self.assertEqual(len(fetch_memories("other")), len(keys))
            self.assertEqual(self.client.delete("/api/memory/entry/by-key", params={"user_id": "owner", "key": ""}).status_code, 422)
            self.assertEqual(self.client.delete("/api/memory/entry/by-key", params={"user_id": "owner", "key": "missing"}).status_code, 404)
            self.assertEqual(len(fetch_memories("owner")), 1)
            self.assertEqual(self.client.delete("/api/memory", params={"user_id": "owner"}).json(), {"deleted_count": 1})
            self.assertEqual(len(fetch_memories("other")), len(keys))

    def test_new_memory_request_cannot_clear_all_on_an_older_server(self):
        from apps.server.api_router import api_forget_all_memory, api_forget_memory

        legacy = FastAPI()
        legacy.delete("/api/memory")(api_forget_all_memory)
        legacy.delete("/api/memory/{key}")(api_forget_memory)
        with temporary_sqlite_database():
            save_memory("owner", "fact", "keep", "기억")
            response = TestClient(legacy).delete("/api/memory/entry/by-key", params={"user_id": "owner", "key": "keep"})
            self.assertEqual(response.status_code, 404)
            self.assertEqual(len(fetch_memories("owner")), 1)

    def test_legacy_memory_delete_path_keeps_its_contract(self):
        with temporary_sqlite_database():
            save_memory("owner", "fact", "simple-key", "기억")
            self.assertEqual(self.client.delete("/api/memory/simple-key", params={"user_id": "owner"}).status_code, 200)
            self.assertEqual(fetch_memories("owner"), [])


if __name__ == "__main__":
    unittest.main()
