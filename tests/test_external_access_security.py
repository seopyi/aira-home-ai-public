from __future__ import annotations

from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from tests.test_support import temporary_sqlite_database
from apps.server.main import app
from tools import run_local, home_service


class ExternalAccessSecurityTests(unittest.TestCase):
    def test_management_is_unavailable_even_to_a_loopback_proxy(self):
        local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 45678))
        remote = TestClient(app, base_url="https://aria.hoseop.dev", client=("198.51.100.2", 45678))
        paths = ("/docs", "/docs/oauth2-redirect", "/redoc", "/openapi.json",
                 "/server/maintenance/backups", "/server/maintenance/diagnostics",
                 "/server/admin/usage", "/server/admin/usage.json")
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(remote.get(path).status_code, 403)
                self.assertEqual(local.get(path, headers={"Host": "aria.hoseop.dev"}).status_code, 403)
                self.assertEqual(local.get(path, headers={"CF-Access-Jwt-Assertion": "test"}).status_code, 403)
        self.assertEqual(remote.post("/server/maintenance/backup").status_code, 403)
        self.assertEqual(local.get("/docs").status_code, 200)

    def test_empty_forwarding_headers_cannot_claim_local_privileges(self):
        local = TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 45678))
        for name in ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "X-Real-IP", "CF-Connecting-IP", "CF-Access-Jwt-Assertion"):
            with self.subTest(header=name):
                self.assertEqual(local.get("/openapi.json", headers={name: ""}).status_code, 403)
                self.assertEqual(local.get("/api/finance/summary", headers={name: ""}).status_code, 403)

    def test_phone_calendar_contract_and_no_store_headers_survive(self):
        with temporary_sqlite_database():
            response = TestClient(app, base_url="https://aria.hoseop.dev").get("/api/events")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["cache-control"], "private, no-store")
            self.assertEqual(response.headers["x-content-type-options"], "nosniff")
            self.assertEqual(response.headers["referrer-policy"], "no-referrer")
            self.assertEqual(response.headers["x-frame-options"], "DENY")

    def test_tunnel_launch_rejects_lan_before_starting_any_process(self):
        for module, argv in ((run_local, ["run_local", "--lan", "--tunnel-token-file", "/missing"]),
                             (home_service, ["home_service", "install", "--lan", "--tunnel-token-file", "/missing"])):
            with self.subTest(module=module.__name__), patch("sys.argv", argv), patch.object(module.subprocess, "Popen") as start, redirect_stdout(io.StringIO()):
                with self.assertRaises(SystemExit) as failure:
                    module.main()
                self.assertEqual(failure.exception.code, 2)
                start.assert_not_called()

    def test_tunnel_never_reuses_an_existing_server_of_unknown_binding(self):
        with tempfile.TemporaryDirectory() as folder:
            token = Path(folder) / "token"
            token.write_text("test-only-token")
            with (patch("sys.argv", ["run_local", "--no-browser", "--no-voice", "--tunnel-token-file", str(token)]),
                  patch.object(run_local, "load_runtime_env"),
                  patch.object(run_local, "is_aria_server", return_value=True),
                  patch.object(run_local.shutil, "which", side_effect=lambda name: "/test/cloudflared" if name == "cloudflared" else None),
                  patch("aria_core.local_ai.request", return_value={}),
                  patch.object(run_local.signal, "signal"),
                  patch.object(run_local.subprocess, "Popen") as start,
                  redirect_stdout(io.StringIO())):
                self.assertEqual(run_local.main(), 1)
                start.assert_not_called()

    def test_service_replacement_waits_until_launchd_unloads_old_job(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            python = root / ".venv/bin/python"
            python.parent.mkdir(parents=True)
            python.touch()
            token = root / "token"
            token.write_text("test-only-token")
            with (patch("sys.argv", ["home_service", "install", "--tunnel-token-file", str(token)]),
                  patch.object(home_service, "ROOT", root),
                  patch.object(home_service.sys, "platform", "darwin"),
                  patch.object(home_service.Path, "home", return_value=root),
                  patch.object(home_service.time, "sleep") as pause,
                  patch.object(home_service.subprocess, "run", side_effect=[Mock(returncode=0), Mock(returncode=0), Mock(returncode=113), Mock(returncode=0)]) as launch,
                  redirect_stdout(io.StringIO())):
                self.assertEqual(home_service.main(), 0)
                self.assertEqual([call.args[0][1] for call in launch.call_args_list], ["bootout", "print", "print", "bootstrap"])
                pause.assert_called_once_with(0.25)


if __name__ == "__main__":
    unittest.main()
