from __future__ import annotations

import unittest
import os
import subprocess
import sys
from pathlib import Path

from tests.test_support import ensure_test_import_paths


ensure_test_import_paths()

from apps.server.main import app  # noqa: E402
from apps.server.api_router import api_router as server_api_router  # noqa: E402
from api_router import api_router as desktop_api_router  # noqa: E402


class ServerStartupContractTests(unittest.TestCase):
    def test_server_import_does_not_add_pc_assistant_to_path(self) -> None:
        root = Path(__file__).resolve().parents[1]
        code = (
            "import sys; from apps.server.main import app; "
            "assert not any(p.replace('\\\\','/').endswith('apps/pc-assistant') for p in sys.path)"
        )
        env = os.environ.copy()
        env["PYTHONPATH"] = str(root)
        completed = subprocess.run(
            [sys.executable, "-c", code],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_required_routes_are_registered(self) -> None:
        openapi_paths = app.openapi()["paths"]
        route_methods = {
            (path, method.upper())
            for path, operations in openapi_paths.items()
            for method in operations
        }

        required_routes = {
            ("/health", "GET"),
            ("/api/today", "GET"),
            ("/api/events", "GET"),
            ("/api/tasks", "GET"),
            ("/api/tasks/{task_id}", "PATCH"),
            ("/api/alarms/{alarm_id}", "PATCH"),
            ("/api/home-mode", "GET"),
            ("/api/finance/entries", "POST"),
            ("/api/finance/card-bills", "POST"),
            ("/api/finance/import", "POST"),
            ("/api/finance/summary", "GET"),
            ("/api/goals", "GET"),
            ("/api/goals", "POST"),
            ("/api/goals/{goal_id}", "PATCH"),
            ("/api/goals/{goal_id}/checkins", "POST"),
            ("/api/goals/{goal_id}/complete", "POST"),
            ("/api/health/weight/today", "GET"),
            ("/api/health/condition", "POST"),
            ("/api/sleep/active", "GET"),
            ("/api/sleep/start", "POST"),
            ("/api/sleep/end", "POST"),
            ("/server/assistant/respond", "POST"),
            ("/server/assistant/stream", "POST"),
            ("/server/profile", "GET"),
            ("/server/profile", "PATCH"),
        }
        self.assertTrue(required_routes.issubset(route_methods))

    def test_route_paths_are_unique_per_http_method(self) -> None:
        operation_ids = [
            operation.get("operationId")
            for operations in app.openapi()["paths"].values()
            for operation in operations.values()
            if isinstance(operation, dict)
        ]
        self.assertNotIn(None, operation_ids)
        self.assertEqual(len(operation_ids), len(set(operation_ids)))

    def test_desktop_adapter_reuses_server_owned_api_router(self) -> None:
        self.assertIs(desktop_api_router, server_api_router)

    def test_connected_sites_route_is_registered(self) -> None:
        self.assertIn("get", app.openapi()["paths"]["/api/sites"])


if __name__ == "__main__":
    unittest.main()
