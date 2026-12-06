"""기기 인증 5단계: 대화 도구 관리자 검사(confused deputy)와 사용자별 집·장소 기억."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database
ensure_test_import_paths()

from fastapi import FastAPI
from fastapi.testclient import TestClient

from apps.server import assistant_service, tool_permissions
from apps.server.auth_scopes import PRESETS
from apps.server.device_auth import DeviceAuthMiddleware
from apps.server.main import app
from apps.server.place_resolver import ResolvedPlace, _memory_records, remember_place
from apps.server.tool_permissions import ADMIN_TOOL_REFUSAL, Caller, current_caller
from aria_core import location
from aria_core.db import device_auth as store
from aria_core.db import user_places


def local_client() -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 45678))


class _DbCase(unittest.TestCase):
    mode = "enforce"

    def setUp(self):
        db = temporary_sqlite_database()
        db.__enter__()
        self.addCleanup(db.__exit__, None, None, None)
        env = patch.dict(os.environ, {"ARIA_AUTH_MODE": self.mode})
        env.start()
        self.addCleanup(env.stop)

    def register(self, user_id="friend", preset="iphone") -> dict:
        invite = store.create_invite(user_id, sorted(PRESETS[preset]))
        return store.redeem_invite(invite["code"], f"{preset} 기기")

    def acting_as(self, caller: Caller):
        token = tool_permissions.set_caller(caller)
        self.addCleanup(tool_permissions.reset_caller, token)


USER = Caller(mode="enforce", principal="device", scopes=frozenset(PRESETS["iphone"]), device_id="d-user")
PC = Caller(mode="enforce", principal="device", scopes=frozenset(PRESETS["pc"]), device_id="d-pc")
ADMIN = Caller(mode="enforce", principal="device", is_admin=True, device_id="d-admin")


class AdminToolTests(_DbCase):
    def test_home_device_and_server_tools_refuse_user_devices(self):
        self.acting_as(USER)
        with patch("aria_core.integrations.tapo.get_controller") as tapo, \
                patch.object(assistant_service, "create_backup") as backup, \
                patch.object(assistant_service, "build_server_diagnostics") as diagnostics:
            for handler in (assistant_service._handle_tapo_on, assistant_service._handle_tapo_off,
                            assistant_service._handle_tapo_status, assistant_service._handle_volume,
                            assistant_service._handle_music_play, assistant_service._handle_music_stop,
                            assistant_service._handle_backup_now, assistant_service._handle_backup_status,
                            assistant_service._handle_server_diagnostics,
                            assistant_service._handle_server_runtime_status):
                with self.subTest(handler=handler.__name__):
                    self.assertEqual(handler("불 켜줘", "friend"), (ADMIN_TOOL_REFUSAL, False))
            for tool, args in (("smart_plug", {"action": "on", "device_name": "선풍기"}),
                               ("set_volume", {"level": 80}), ("play_music", {"query": "아무 노래"})):
                with self.subTest(tool=tool):
                    self.assertEqual(assistant_service._execute_tool(tool, args, "friend"), (ADMIN_TOOL_REFUSAL, False))
        tapo.assert_not_called()
        backup.assert_not_called()
        diagnostics.assert_not_called()

    def test_admin_device_and_this_mac_can_use_them(self):
        for caller in (ADMIN, Caller(mode="enforce", principal="local", is_admin=True), tool_permissions.SYSTEM):
            with self.subTest(principal=caller.principal):
                self.acting_as(caller)
                with patch.object(assistant_service, "create_backup", return_value={"ok": True, "backup_name": "b.db"}) as backup:
                    answer, _ = assistant_service._handle_backup_now("백업 해줘", "default")
                backup.assert_called_once()
                self.assertIn("b.db", answer)

    def test_leaving_home_briefing_does_not_touch_plugs_for_user_devices(self):
        self.acting_as(USER)
        with patch("threading.Thread") as thread:
            assistant_service._tapo_trigger_async("away")
        thread.assert_not_called()
        self.acting_as(ADMIN)
        with patch("threading.Thread") as thread:
            assistant_service._tapo_trigger_async("away")
        thread.assert_called_once()

    def test_tools_run_with_the_senders_scopes(self):
        self.acting_as(PC)  # PC에는 알람 쓰기·장보기 범위가 없다
        answer, mutated = assistant_service._execute_tool("set_alarm", {"trigger_datetime": "2026-12-08T07:00:00"}, "friend")
        self.assertFalse(mutated)
        self.assertIn("alarms:write", answer)
        answer, _ = assistant_service._execute_tool("shopping_list", {"action": "list"}, "friend")
        self.assertIn("shopping:read", answer)
        answer, mutated = assistant_service._execute_tool("add_task", {"title": "PC 할 일"}, "friend")
        self.assertTrue(mutated, answer)

    def test_log_mode_records_but_does_not_refuse(self):
        self.acting_as(Caller(mode="log", principal="anonymous"))
        with self.assertLogs("aria.auth", "WARNING") as logs, \
                patch.object(assistant_service, "build_server_diagnostics", return_value={}), \
                patch.object(assistant_service, "build_server_diagnostics_summary", return_value="진단 결과"):
            answer, _ = assistant_service._handle_server_diagnostics("서버 진단", "default")
        self.assertEqual(answer, "진단 결과")
        self.assertIn("tool_admin_denied tool=server_diagnostics", "\n".join(logs.output))

    def test_conversation_over_http_runs_tools_as_the_sending_device(self):
        """미들웨어가 대화를 보낸 기기를 도구까지 넘기는지 실제 경로로 확인한다."""
        user = self.register("friend", "iphone")
        with patch.object(assistant_service, "create_backup") as backup:
            response = TestClient(app).post("/server/assistant/respond", json={"user_text": "지금 백업 해줘"},
                                            headers={"Authorization": f"Bearer {user['token']}"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn(ADMIN_TOOL_REFUSAL, json.dumps(response.json(), ensure_ascii=False))
        backup.assert_not_called()

    def test_middleware_hands_the_caller_to_sync_endpoints(self):
        probe = FastAPI()
        probe.add_middleware(DeviceAuthMiddleware)

        @probe.get("/api/tasks")
        def who():
            caller = current_caller()
            return {"principal": caller.principal, "admin": caller.is_admin, "device": caller.device_id}

        device = self.register("friend", "pc")
        seen = TestClient(probe).get("/api/tasks", headers={"Authorization": f"Bearer {device['token']}"}).json()
        self.assertEqual(seen, {"principal": "device", "admin": False, "device": device["device_id"]})
        self.assertEqual(current_caller(), tool_permissions.SYSTEM)  # 요청이 끝나면 되돌아간다


class AdminRoleTests(_DbCase):
    def test_invites_still_cannot_create_admins(self):
        with self.assertRaises(store.InviteError):
            store.create_invite("friend", ["tasks:read"], role="admin")
        response = local_client().post("/server/admin/auth/invites", json={"user_id": "friend", "preset": "iphone", "role": "admin"})
        self.assertEqual(response.status_code, 400)
        response = local_client().post("/server/admin/auth/invites", json={"user_id": "friend", "scopes": ["admin"]})
        self.assertEqual(response.status_code, 400)

    def test_only_this_mac_can_promote_a_registered_device(self):
        device = self.register("default", "iphone")
        headers = {"Authorization": f"Bearer {device['token']}"}
        outside = TestClient(app).put(f"/server/admin/auth/devices/{device['device_id']}/role", json={"role": "admin"}, headers=headers)
        self.assertEqual(outside.status_code, 403)
        self.assertEqual(store.authenticate(device["token"])[0].role, "user")

        promoted = local_client().put(f"/server/admin/auth/devices/{device['device_id']}/role", json={"role": "admin"})
        self.assertEqual(promoted.status_code, 200, promoted.text)
        self.assertEqual(store.authenticate(device["token"])[0].role, "admin")
        self.assertEqual(local_client().put("/server/admin/auth/devices/nope/role", json={"role": "admin"}).status_code, 404)
        self.assertEqual(local_client().put(f"/server/admin/auth/devices/{device['device_id']}/role", json={"role": "root"}).status_code, 400)

        store.revoke_device(device["device_id"])
        self.assertEqual(local_client().put(f"/server/admin/auth/devices/{device['device_id']}/role", json={"role": "user"}).status_code, 404)


SEOUL = location.HomeLocation(address="주인 집", lat=37.5, lon=127.0, nx=60, ny=127)
BUSAN = location.HomeLocation(address="친구 집", lat=35.1, lon=129.0, nx=98, ny=76)


class PerUserPlaceTests(_DbCase):
    mode = "log"

    def test_each_user_has_their_own_home(self):
        location.save_home_location(SEOUL, "default")
        with patch.object(location, "resolve_address_to_location", return_value=BUSAN):
            location.set_home_from_address("부산 어딘가", "friend")
        self.assertEqual(location.get_current_home_address("default"), "주인 집")
        self.assertEqual(location.get_current_home_address(), "주인 집")  # user_id 없으면 소유자
        self.assertEqual(location.get_current_home_address("friend"), "친구 집")

    def test_other_users_do_not_get_the_owners_env_address(self):
        with patch.object(location, "HOME_ADDRESS", "주인 동네"):
            self.assertEqual(location.get_current_home_address("default"), "주인 동네")
            self.assertEqual(location.get_current_home_address("stranger"), "")
            self.assertIsNone(location.describe_current_home_location("stranger"))

    def test_home_location_endpoint_is_per_user(self):
        location.save_home_location(SEOUL, "default")
        location.save_home_location(BUSAN, "friend")
        friend = self.register("friend", "iphone")
        with patch.dict(os.environ, {"ARIA_AUTH_MODE": "enforce"}):
            seen = TestClient(app).get("/server/location/home", params={"user_id": "default"},
                                       headers={"Authorization": f"Bearer {friend['token']}"})
        self.assertEqual(seen.status_code, 200, seen.text)
        self.assertEqual(seen.json()["location"]["address"], "친구 집")

    def test_place_memory_is_per_user(self):
        place = ResolvedPlace(name="스타벅스 강남점", address="서울 강남구", lat=37.49, lon=127.02)
        remember_place("default", "단골 카페", place)
        remember_place("default", "단골카페", place)  # 같은 별칭(공백 무시) → 사용 횟수만 오른다
        self.assertEqual([(r["alias"], r["use_count"]) for r in _memory_records("default")], [("단골카페", 2)])
        self.assertEqual(_memory_records("friend"), [])

    def test_legacy_files_move_to_the_owner_once_without_overwriting(self):
        with tempfile.TemporaryDirectory() as folder:
            home_file, place_file = Path(folder) / "home_location.json", Path(folder) / "place_memory.json"
            home_file.write_text(json.dumps(SEOUL.to_dict(), ensure_ascii=False), encoding="utf-8")
            place_file.write_text(json.dumps({
                "default": {"places": [{"alias": "회사", "name": "회사 빌딩", "address": "서울", "lat": 37.5, "lon": 127.0,
                                        "use_count": 3, "created_at": "2026-11-01T09:00:00", "last_used_at": "2026-11-02T09:00:00"}]},
                "broken": "x",
            }, ensure_ascii=False), encoding="utf-8")
            normalize = location.normalize_place_alias
            with patch.dict(os.environ, {"ARIA_OWNER_USER_ID": "owner"}):
                self.assertEqual(user_places.import_legacy_files(home_file, place_file, normalize), {"home": 1, "places": 1})
                self.assertEqual(location.get_current_home_address(), "주인 집")
                location.save_home_location(BUSAN, "owner")  # 이후 바꾼 값은 다시 가져와도 그대로
                self.assertEqual(user_places.import_legacy_files(home_file, place_file, normalize), {"home": 0, "places": 0})
                self.assertEqual(location.get_current_home_address(), "친구 집")
            self.assertTrue(home_file.exists() and place_file.exists())  # 파일은 백업으로 남긴다
        self.assertEqual([(r["alias"], r["use_count"]) for r in _memory_records("default")], [("회사", 3)])


if __name__ == "__main__":
    unittest.main()
