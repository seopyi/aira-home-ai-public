"""기기 토큰 인증 기반(기록 모드) 계약 테스트."""
from __future__ import annotations

import os
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database
ensure_test_import_paths()

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from apps.server import auth_scopes
from apps.server.auth_scopes import PC_SCOPES, PUBLIC, SELF, UNMAPPED, required_scope
from apps.server.device_auth import DeviceAuthMiddleware
from apps.server.main import app
from aria_core.db import device_auth as store

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)


def local_client() -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 45678))


class DeviceAuthTestCase(unittest.TestCase):
    def setUp(self):
        db = temporary_sqlite_database()
        self.db_path = db.__enter__()
        self.addCleanup(db.__exit__, None, None, None)
        mode = patch.dict(os.environ, {"ARIA_AUTH_MODE": "log"})
        mode.start()
        self.addCleanup(mode.stop)
        self.client = TestClient(app)

    def register(self, user_id="alice", scopes=PC_SCOPES, name="바탕화면 PC") -> dict:
        invite = store.create_invite(user_id, scopes)
        return store.redeem_invite(invite["code"], name)

    def rows(self, sql: str) -> list[tuple]:
        with sqlite3.connect(self.db_path) as conn:
            return conn.execute(sql).fetchall()


class InviteCodeTests(DeviceAuthTestCase):
    def test_invite_code_works_only_once(self):
        invite = store.create_invite("alice", ["tasks:read"])
        first = store.redeem_invite(invite["code"], "아이폰")
        self.assertEqual(first["user_id"], "alice")
        with self.assertRaises(store.InviteError) as reused:
            store.redeem_invite(invite["code"], "다른 기기")
        self.assertEqual(reused.exception.reason, "used")
        self.assertEqual(len(self.rows("SELECT id FROM auth_devices")), 1)

    def test_invite_code_is_forgiving_about_case_and_dashes_but_not_reusable_that_way(self):
        invite = store.create_invite("alice", ["tasks:read"])
        store.redeem_invite(invite["code"].lower().replace("-", " "), "아이폰")
        with self.assertRaises(store.InviteError):
            store.redeem_invite(invite["code"].replace("-", ""), "아이폰")

    def test_expired_invite_is_refused(self):
        invite = store.create_invite("alice", ["tasks:read"], ttl=timedelta(minutes=10), now=NOW)
        with self.assertRaises(store.InviteError) as expired:
            store.redeem_invite(invite["code"], "아이폰", now=NOW + timedelta(minutes=10))
        self.assertEqual(expired.exception.reason, "expired")
        self.assertEqual(self.rows("SELECT used_at FROM auth_invites"), [(None,)])
        # 만료 직전에는 된다
        fresh = store.create_invite("alice", ["tasks:read"], ttl=timedelta(minutes=10), now=NOW)
        store.redeem_invite(fresh["code"], "아이폰", now=NOW + timedelta(minutes=9))

    def test_admin_role_and_admin_scope_cannot_be_issued(self):
        with self.assertRaises(store.InviteError) as role:
            store.create_invite("alice", ["tasks:read"], role="admin")
        self.assertEqual(role.exception.reason, "admin_not_issuable")
        with self.assertRaises(store.InviteError) as scope:
            store.create_invite("alice", ["tasks:read", "admin"])
        self.assertEqual(scope.exception.reason, "admin_not_issuable")
        # DB 스키마도 관리자 초대를 받지 않는다 (코드를 우회해도)
        with self.assertRaises(sqlite3.IntegrityError), sqlite3.connect(self.db_path) as conn:
            conn.execute("INSERT INTO auth_invites (id, code_hash, user_id, scopes, role, created_at, expires_at)"
                         " VALUES ('x', 'h', 'alice', '[]', 'admin', 'now', 'later')")

    def test_unknown_code_is_refused_with_the_same_message(self):
        invite = store.create_invite("alice", ["tasks:read"], ttl=timedelta(minutes=1), now=NOW)
        messages = set()
        for code, when in (("AAAA-BBBB-CCCC-DDDD", NOW), (invite["code"], NOW + timedelta(hours=1))):
            with self.assertRaises(store.InviteError) as failure:
                store.redeem_invite(code, "아이폰", now=when)
            messages.add(str(failure.exception))
        self.assertEqual(len(messages), 1)


class TokenStorageTests(DeviceAuthTestCase):
    def test_only_hashes_are_stored(self):
        invite = store.create_invite("alice", ["tasks:read"])
        device = store.redeem_invite(invite["code"], "아이폰")
        token = device["token"]
        self.assertTrue(token.startswith(store.TOKEN_PREFIX))
        stored = self.rows("SELECT token_hash FROM auth_devices")[0][0]
        self.assertEqual(stored, store.hash_secret(token))
        code_hash = self.rows("SELECT code_hash FROM auth_invites")[0][0]
        self.assertEqual(code_hash, store.hash_secret(store.normalize_invite_code(invite["code"])))
        dump = "\n".join(sqlite3.connect(self.db_path).iterdump())
        self.assertNotIn(token, dump)
        self.assertNotIn(store.normalize_invite_code(invite["code"]), dump)

    def test_token_carries_user_scopes_and_role(self):
        device = self.register()
        identity, reason = store.authenticate(device["token"])
        self.assertIsNone(reason)
        self.assertEqual((identity.user_id, identity.role, identity.scopes), ("alice", "user", PC_SCOPES))
        self.assertTrue(identity.allows("tasks:write"))
        self.assertFalse(identity.allows("memory:read"))

    def test_revoked_and_expired_tokens_are_not_accepted(self):
        device = self.register()
        self.assertTrue(store.revoke_device(device["device_id"]))
        self.assertEqual(store.authenticate(device["token"]), (None, "revoked"))
        self.assertFalse(store.revoke_device(device["device_id"]))
        invite = store.create_invite("alice", ["tasks:read"], now=NOW)
        short = store.redeem_invite(invite["code"], "아이폰", token_ttl=timedelta(days=1), now=NOW)
        self.assertEqual(store.authenticate(short["token"], now=NOW + timedelta(days=2)), (None, "expired"))
        self.assertEqual(store.authenticate("aria_dev_not-a-real-token"), (None, "unknown"))


class AuthApiTests(DeviceAuthTestCase):
    def test_admin_issues_invite_locally_and_device_registers_once(self):
        issued = local_client().post("/server/admin/auth/invites", json={"user_id": "alice", "preset": "pc"})
        self.assertEqual(issued.status_code, 201, issued.text)
        self.assertEqual(set(issued.json()["scopes"]), PC_SCOPES)
        body = {"invite_code": issued.json()["code"], "device_name": "바탕화면 PC"}
        registered = self.client.post("/api/auth/register", json=body)
        self.assertEqual(registered.status_code, 201, registered.text)
        self.assertEqual(registered.json()["user_id"], "alice")
        self.assertIn("token", registered.json())
        self.assertEqual(self.client.post("/api/auth/register", json=body).status_code, 400)

    def test_invite_endpoint_is_local_only_and_refuses_admin(self):
        remote = TestClient(app, base_url="https://aria.hoseop.dev", client=("198.51.100.2", 45678))
        self.assertEqual(remote.post("/server/admin/auth/invites", json={"user_id": "alice", "preset": "pc"}).status_code, 403)
        local = local_client()
        for payload in ({"user_id": "alice", "preset": "pc", "role": "admin"},
                        {"user_id": "alice", "scopes": ["admin"]},
                        {"user_id": "alice", "scopes": ["no-such:scope"]},
                        {"user_id": "", "preset": "pc"}):
            with self.subTest(payload=payload):
                self.assertEqual(local.post("/server/admin/auth/invites", json=payload).status_code, 400)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM auth_invites"), [(0,)])

    def test_device_revokes_itself_and_admin_revokes_by_id(self):
        mine = self.register()
        headers = {"Authorization": f"Bearer {mine['token']}"}
        self.assertEqual(self.client.delete("/api/auth/devices/current", headers=headers).status_code, 200)
        self.assertEqual(self.client.delete("/api/auth/devices/current", headers=headers).status_code, 401)
        other = self.register(name="아이폰")
        self.assertEqual(local_client().delete(f"/server/admin/auth/devices/{other['device_id']}").status_code, 200)
        self.assertEqual(store.authenticate(other["token"]), (None, "revoked"))
        listed = local_client().get("/server/admin/auth/devices").json()["devices"]
        self.assertTrue(all(row["revoked_at"] for row in listed))
        self.assertNotIn("token_hash", listed[0])


class LogModeTests(DeviceAuthTestCase):
    def test_existing_requests_without_token_still_pass_and_are_logged(self):
        with self.assertLogs("aria.auth", "WARNING") as logs:
            listed = self.client.get("/api/events")
            created = self.client.post("/api/tasks", json={"user_id": "default", "title": "우유 사기"})
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(created.status_code, 201, created.text)
        self.assertEqual(sum("missing_token" in line for line in logs.output), 2)
        titles = [task["title"] for task in self.client.get("/api/tasks").json()]
        self.assertIn("우유 사기", titles)

    def test_revoked_token_is_logged_but_not_blocked(self):
        device = self.register()
        store.revoke_device(device["device_id"])
        with self.assertLogs("aria.auth", "WARNING") as logs:
            response = self.client.get("/api/tasks", params={"user_id": "alice"},
                                       headers={"Authorization": f"Bearer {device['token']}"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any("invalid_token" in line and "revoked" in line for line in logs.output), logs.output)

    def test_out_of_scope_and_user_mismatch_are_logged_but_not_blocked(self):
        device = self.register()
        headers = {"Authorization": f"Bearer {device['token']}"}
        with self.assertLogs("aria.auth", "WARNING") as logs:
            memory = self.client.get("/api/memory", params={"user_id": "alice"}, headers=headers)
            swapped = self.client.post("/api/tasks", headers=headers, json={"user_id": "bob", "title": "남의 할 일"})
            query_swap = self.client.get("/api/tasks", params={"user_id": "bob"}, headers=headers)
        self.assertEqual(memory.status_code, 200)
        self.assertEqual(swapped.status_code, 201)
        self.assertEqual(query_swap.status_code, 200)
        output = "\n".join(logs.output)
        self.assertIn("scope_denied GET /api/memory", output)
        self.assertIn("user_mismatch POST /api/tasks", output)
        self.assertIn("user_mismatch GET /api/tasks", output)
        self.assertNotIn(device["token"], output)

    def test_matching_in_scope_request_logs_nothing(self):
        device = self.register()
        with self.assertNoLogs("aria.auth", "WARNING"):
            response = self.client.post("/api/tasks", headers={"Authorization": f"Bearer {device['token']}"},
                                        json={"user_id": "alice", "title": "내 할 일"})
        self.assertEqual(response.status_code, 201)

    def test_local_requests_and_finance_token_are_not_treated_as_missing_device_tokens(self):
        with patch.dict(os.environ, {"ARIA_FINANCE_API_TOKEN": "finance-secret"}), \
                self.assertNoLogs("aria.auth", "WARNING"):
            self.assertEqual(local_client().get("/api/events").status_code, 200)
            self.client.get("/api/finance/summary", headers={"Authorization": "Bearer finance-secret"})

    def test_off_mode_skips_inspection(self):
        with patch.dict(os.environ, {"ARIA_AUTH_MODE": "off"}), self.assertNoLogs("aria.auth", "WARNING"):
            self.assertEqual(self.client.get("/api/events").status_code, 200)

    def test_log_mode_does_not_rewrite_user_id(self):
        """log는 동작을 바꾸지 않는다. 불일치는 기록만 하고 enforce 전에 설정 실수를 찾는 데 쓴다."""
        device = self.register()
        with self.assertLogs("aria.auth", "WARNING"):
            self.client.post("/api/tasks", headers={"Authorization": f"Bearer {device['token']}"},
                             json={"user_id": "bob", "title": "로그 모드"})
        self.assertIn("로그 모드", [t["title"] for t in local_client().get("/api/tasks", params={"user_id": "bob"}).json()])


class EnforceModeTests(DeviceAuthTestCase):
    def setUp(self):
        super().setUp()
        mode = patch.dict(os.environ, {"ARIA_AUTH_MODE": "enforce"})
        mode.start()
        self.addCleanup(mode.stop)

    def bearer(self, device: dict) -> dict:
        return {"Authorization": f"Bearer {device['token']}"}

    def assertDenied(self, response, status: int, error: str):
        self.assertEqual(response.status_code, status, response.text)
        self.assertEqual(response.json()["error"], error)
        self.assertEqual(response.headers["X-ARIA-Auth-Error"], error)
        self.assertIn("Cache-Control", response.headers)  # 바깥 보안 미들웨어를 그대로 거친다

    def test_missing_unknown_revoked_and_expired_tokens_get_distinct_401s(self):
        self.assertDenied(self.client.get("/api/tasks"), 401, "device_token_missing")
        unknown = self.client.get("/api/tasks", headers={"Authorization": "Bearer aria_dev_nope"})
        self.assertDenied(unknown, 401, "device_token_invalid")
        revoked = self.register()
        store.revoke_device(revoked["device_id"])
        self.assertDenied(self.client.get("/api/tasks", headers=self.bearer(revoked)), 401, "device_token_revoked")
        expired = self.register()
        with patch.object(store, "utcnow", return_value=datetime.now(timezone.utc) + timedelta(days=400)):
            response = self.client.get("/api/tasks", headers=self.bearer(expired))
        self.assertDenied(response, 401, "device_token_expired")
        missing = self.client.get("/api/tasks")
        self.assertIn("Cloudflare", missing.json()["detail"])
        self.assertIn('realm="aria-device"', missing.headers["WWW-Authenticate"])

    def test_out_of_scope_is_403_and_admin_routes_say_so(self):
        device = self.register()
        self.assertDenied(self.client.get("/api/memory", headers=self.bearer(device)), 403, "scope_denied")
        self.assertDenied(self.client.post("/server/assistant/respond", headers=self.bearer(device),
                                           json={"text": "안녕"}), 403, "scope_denied")
        self.assertDenied(self.client.get("/server/runtime", headers=self.bearer(device)), 403, "scope_denied")

    def test_unmapped_route_is_closed_for_devices(self):
        device = self.register()
        self.assertDenied(self.client.get("/api/healthz", headers=self.bearer(device)), 403, "route_not_mapped")
        self.assertDenied(self.client.get("/api/healthz"), 401, "device_token_missing")

    def test_public_local_and_self_routes(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(local_client().get("/api/tasks").status_code, 200)
        device = self.register()
        self.assertEqual(self.client.delete("/api/auth/devices/current", headers=self.bearer(device)).status_code, 200)
        self.assertDenied(self.client.delete("/api/auth/devices/current", headers=self.bearer(device)),
                          401, "device_token_revoked")

    def test_register_stays_public_and_new_token_works(self):
        invite = local_client().post("/server/admin/auth/invites", json={"user_id": "alice", "preset": "pc"}).json()
        registered = self.client.post("/api/auth/register", json={"invite_code": invite["code"], "device_name": "PC"})
        self.assertEqual(registered.status_code, 201, registered.text)
        self.assertEqual(self.client.get("/api/tasks", headers=self.bearer(registered.json())).status_code, 200)

    def test_token_user_replaces_query_and_body_user_id(self):
        alice = self.register("alice")
        created = self.client.post("/api/tasks", headers=self.bearer(alice), json={"user_id": "bob", "title": "끼워 넣기"})
        self.assertEqual(created.status_code, 201, created.text)
        no_user = self.client.post("/api/tasks", headers=self.bearer(alice), json={"title": "user_id 없이"})
        self.assertEqual(no_user.status_code, 201, no_user.text)
        local = local_client()
        bob_titles = [t["title"] for t in local.get("/api/tasks", params={"user_id": "bob"}).json()]
        alice_titles = [t["title"] for t in local.get("/api/tasks", params={"user_id": "alice"}).json()]
        default_titles = [t["title"] for t in local.get("/api/tasks").json()]
        self.assertEqual(bob_titles, [])
        self.assertEqual(default_titles, [])
        self.assertCountEqual(alice_titles, ["끼워 넣기", "user_id 없이"])
        listed = self.client.get("/api/tasks", params={"user_id": "bob"}, headers=self.bearer(alice))
        self.assertCountEqual([t["title"] for t in listed.json()], ["끼워 넣기", "user_id 없이"])

    def test_other_users_resources_are_404(self):
        from aria_core.db import calendar
        victim_task = calendar.add_task(user_id="bob", title="bob 할 일")
        alice = self.register("alice")
        done = self.client.patch(f"/api/tasks/{victim_task}/done", params={"user_id": "bob"}, headers=self.bearer(alice))
        deleted = self.client.delete(f"/api/tasks/{victim_task}", params={"user_id": "bob"}, headers=self.bearer(alice))
        self.assertEqual(done.status_code, 404, done.text)
        self.assertEqual(deleted.status_code, 404, deleted.text)
        remaining = calendar.list_tasks(user_id="bob")
        self.assertEqual([(t["title"], bool(t.get("completed"))) for t in remaining], [("bob 할 일", False)])

    def test_finance_token_only_opens_finance_routes(self):
        headers = {"Authorization": "Bearer finance-secret"}
        with patch.dict(os.environ, {"ARIA_FINANCE_API_TOKEN": "finance-secret"}):
            self.assertNotEqual(self.client.get("/api/finance/summary", headers=headers).status_code, 401)
            self.assertDenied(self.client.get("/api/tasks", headers=headers), 401, "device_token_missing")


class MiddlewareStateTests(DeviceAuthTestCase):
    def test_request_state_carries_token_user_and_body_reaches_the_handler(self):
        probe = FastAPI()
        probe.add_middleware(DeviceAuthMiddleware)

        @probe.post("/api/tasks")
        async def echo(request: Request):
            auth = request.state.auth
            return {"user": auth.user_id, "scope": auth.required_scope,
                    "scopes": sorted(auth.device.scopes), "body": await request.json()}

        device = self.register()
        response = TestClient(probe).post("/api/tasks", headers={"Authorization": f"Bearer {device['token']}"},
                                          json={"user_id": "alice", "title": "x"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), {"user": "alice", "scope": "tasks:write", "scopes": sorted(PC_SCOPES),
                                           "body": {"user_id": "alice", "title": "x"}})


class ScopeTableTests(unittest.TestCase):
    def test_every_server_route_is_in_the_scope_table(self):
        missing = []
        for path, operations in app.openapi()["paths"].items():
            for method in operations:
                if required_scope(method, path) == UNMAPPED:
                    missing.append(f"{method.upper()} {path}")
        self.assertEqual(missing, [], "새 경로는 apps/server/auth_scopes.py 표에도 넣어 주세요.")

    def test_rules(self):
        cases = {
            ("GET", "/health"): PUBLIC,
            ("POST", "/api/auth/register"): PUBLIC,
            ("DELETE", "/api/auth/devices/current"): SELF,
            ("GET", "/api/tasks"): "tasks:read",
            ("DELETE", "/api/tasks/abc"): "tasks:write",
            ("POST", "/api/goals/g1/checkins"): "goals:checkin",
            ("GET", "/api/goals/g1/checkins"): "goals:read",
            ("PATCH", "/api/goals/g1"): "goals:write",
            ("GET", "/api/health/water/today"): "health:read",
            ("GET", "/api/healthz"): UNMAPPED,
            ("POST", "/server/assistant/respond"): "assistant:use",
            ("GET", "/server/admin/usage"): "admin",
            ("POST", "/api/device/test-push"): "admin",
            ("POST", "/api/device/register"): "push:write",
            ("GET", "/api/mobile/reminders"): "alarms:read",
        }
        for (method, path), scope in cases.items():
            with self.subTest(method=method, path=path):
                self.assertEqual(required_scope(method, path), scope)

    def test_pc_preset_follows_the_target_structure(self):
        self.assertTrue(PC_SCOPES <= auth_scopes.ALL_SCOPES)
        for forbidden in ("memory:read", "finance:read", "home:write", "assistant:use", "admin", "tasks:delete"):
            self.assertNotIn(forbidden, PC_SCOPES)
        self.assertNotIn("admin", auth_scopes.PRESETS["iphone"])


if __name__ == "__main__":
    unittest.main()
