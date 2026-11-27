from datetime import datetime
import json
import unittest
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths

from fastapi.testclient import TestClient
from apps.server.main import app
from aria_core.integrations import my_website


def snapshot():
    return {
        "mode": "live", "generatedAt": "2026-10-18T00:00:00Z",
        "sources": [
            {"name": "정상 출처", "state": "정상", "lastChecked": "10. 18. 09:00", "itemCount": 4},
            {"name": "설정할 출처", "state": "설정 필요", "itemCount": 0},
        ],
        "events": [
            {"name": "지난 행사", "dateLabel": "2026.10.17"},
            {"name": "AI 개발 행사", "dateLabel": "2026.10.20", "officialUrl": "https://example.org/event"},
            {"name": "날짜 미확인 행사"},
        ],
        "signals": [{"title": "AI 개발 소식", "summary": "확인한 내용", "updatedAt": "10.18", "internal": "do-not-forward"}],
        "accounts": [{"secret": "do-not-forward"}], "internalUrl": "http://private-host/",
    }


class ConnectedSitesTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        clock = patch.object(my_website, "now_local", return_value=datetime(2026, 10, 18, 9))
        clock.start(); self.addCleanup(clock.stop)
        enabled = patch.dict("os.environ", {"MY_WEBSITE_ENABLED": "true"})
        enabled.start(); self.addCleanup(enabled.stop)

    def test_mobile_contract_limits_fields_and_keeps_unknown_dates_out_of_upcoming(self):
        with patch.object(my_website, "_read", return_value=snapshot()) as read:
            response = self.client.get("/api/sites")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        read.assert_called_once_with("/api/dashboard")
        site = response.json()["sites"][0]
        self.assertEqual(site["status"], "partial")
        self.assertEqual(site["counts"], {"sources_total": 2, "sources_healthy": 1, "events_total": 3,
                                           "upcoming_events": 1, "signals_total": 1})
        self.assertEqual(site["sources"][0]["name"], "설정할 출처")
        self.assertEqual(site["events"][0]["name"], "AI 개발 행사")
        self.assertEqual(site["events"][0]["official_url"], "https://example.org/event")
        self.assertEqual(site["checked_at"], "2026-10-18T09:00:00+09:00")
        self.assertEqual(site["source_updated_at"], "2026-10-18T00:00:00+00:00")
        self.assertNotIn("do-not-forward", response.text)
        self.assertNotIn("private-host", response.text)

    def test_personal_feed_excludes_weddings_and_unrelated_items_before_limit(self):
        data = snapshot()
        data["events"] = [
            {"name": name, "dateLabel": "2026.10.20", "source": "AI 금융 소식"}
            for name in ["웨딩박람회", "AI 웨딩 박람회", "가구 전시회"] * 20
            + ["AI 개발 컨퍼런스", "청년 주거 지원 설명회", "금융 세미나"]
        ]
        data["signals"] = [{"title": title} for title in ["웨딩 할인", "가구 할인", "AI 기술 소식"]]
        with patch.object(my_website, "_read", return_value=data):
            site = self.client.get("/api/sites").json()["sites"][0]
        self.assertEqual([e["name"] for e in site["events"]],
                         ["AI 개발 컨퍼런스", "청년 주거 지원 설명회", "금융 세미나"])
        self.assertEqual(site["counts"]["upcoming_events"], 3)
        self.assertEqual([s["title"] for s in site["signals"]], ["AI 기술 소식"])
        self.assertEqual(site["counts"]["signals_total"], 1)
        self.assertNotIn("출처", site["message"])

    def test_upstream_outage_never_looks_like_zero_results_or_live_cached_content(self):
        for dashboard, status in [(None, "unavailable"), ({**snapshot(), "mode": "offline"}, "offline"),
                                  ({**snapshot(), "mode": "unrecognized"}, "unavailable")]:
            with self.subTest(status=status), patch.object(my_website, "_read", return_value=dashboard):
                site = self.client.get("/api/sites").json()["sites"][0]
                self.assertEqual(site["status"], status)
                self.assertIsNone(site["counts"])
                self.assertEqual(site["events"], [])
                self.assertEqual(site["signals"], [])

    def test_disabled_integration_does_not_contact_upstream(self):
        with patch.dict("os.environ", {"MY_WEBSITE_ENABLED": "false"}), patch.object(my_website, "_read") as read:
            site = self.client.get("/api/sites").json()["sites"][0]
        read.assert_not_called()
        self.assertEqual(site["status"], "disabled")
        self.assertIsNone(site["counts"])

    def test_malformed_optional_fields_do_not_break_app_or_forward_unsafe_links(self):
        data = snapshot()
        data["generatedAt"] = "not-a-date"
        data["sources"] = [None, {"name": 42, "itemCount": True}, {"itemCount": -1}]
        data["signals"] = {"unexpected": "shape"}
        data["events"] = [{"name": "수상한 링크", "dateLabel": "2026.10.20", "officialUrl": value}
                          for value in ["javascript:alert(1)", "https://user:password@example.org", "https://["]]
        with patch.object(my_website, "_read", return_value=data):
            site = self.client.get("/api/sites").json()["sites"][0]
        self.assertIsNone(site["source_updated_at"])
        self.assertTrue(all(row["item_count"] is None for row in site["sources"]))
        self.assertTrue(all(row["official_url"] is None for row in site["events"]))
        self.assertEqual(site["signals"], [])
        self.assertEqual(site["counts"]["signals_total"], 0)

    def test_empty_live_data_is_distinct_from_unavailable(self):
        with patch.object(my_website, "_read", return_value={"mode": "live"}):
            site = self.client.get("/api/sites").json()["sites"][0]
        self.assertEqual(site["status"], "connected")
        self.assertEqual(site["counts"]["upcoming_events"], 0)

    def test_response_is_bounded_and_endpoint_never_runs_mutations(self):
        data = snapshot()
        data["sources"] = [{"name": "출처", "state": "정상"}] * 150
        data["events"] = [{"name": "AI 개발 행사", "dateLabel": "2026.10.20"}] * 50
        data["signals"] = [{"title": "AI 소식"}] * 50
        with patch.object(my_website, "_read", return_value=data):
            site = self.client.get("/api/sites").json()["sites"][0]
        self.assertEqual((len(site["sources"]), len(site["events"]), len(site["signals"])), (100, 20, 8))
        self.assertEqual(len({row["id"] for row in site["sources"]}), 100)
        with patch.object(my_website, "_read") as read:
            self.assertEqual(self.client.post("/api/sites", json={}).status_code, 405)
        read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
