from __future__ import annotations

from datetime import datetime
import io
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from apps.server import agenda_service, assistant_service
from apps.server.main import app
from aria_core.integrations import my_website


def dashboard():
    return {
        "mode": "partial", "generatedAt": "2026-10-01T00:00:00Z",
        "sources": [{"state": "정상"}, {"state": "설정 필요"}],
        "signals": [{"title": "관측된 뉴스"}],
        "events": [
            {"name": "무료 금융 세미나", "source": "자본시장연구원", "dateLabel": "2026.10.02", "price": "무료", "place": "서울", "officialUrl": "https://example.org/seminar"},
            {"name": "로봇 전시회", "dateLabel": "2026.10.01 - 2026.10.03", "price": "원문 확인", "place": "COEX"},
            {"name": "지난 세미나", "dateLabel": "2026.09.30", "price": "무료"},
            {"name": "비용 미확인 세미나", "dateLabel": "2026.10.02", "price": "무료 여부 미확인"},
            {"name": "다음 주 세미나", "dateLabel": "2026.10.06", "price": "30,000원"},
        ],
    }


class MyWebsiteIntegrationTests(unittest.TestCase):
    def setUp(self):
        my_website._cache.clear()
        clock = patch.object(my_website, "now_local", return_value=datetime(2026, 10, 1, 9))
        clock.start()
        self.addCleanup(clock.stop)
        self.addCleanup(my_website._cache.clear)

    def test_live_status_uses_real_snapshot_and_labels_paper_trading(self):
        def read(endpoint):
            if endpoint == "/api/dashboard":
                return dashboard()
            return {"mode": "market-paper", "accounts": [{"id": "main", "status": "running", "positions": [{"symbol": "TEST"}]}]}
        with temporary_sqlite_database(), patch.object(my_website, "_read", side_effect=read), patch.object(
            assistant_service, "_handle_general_chat", side_effect=AssertionError("no paid or general AI"),
        ):
            result = TestClient(app).post("/server/assistant/respond", json={
                "user_text": "My website 지금 현황 알려줘", "user_id": "website-reader",
            }).json()
        self.assertEqual(result["intent"], "my_website_status")
        self.assertFalse(result["mutated"])
        self.assertIn("1개가 정상", result["answer"])
        self.assertIn("설정 필요 1개", result["answer"])
        self.assertIn("모의매매는 실행 중", result["answer"])
        self.assertIn("실제 통장 잔액과는 별개", result["answer"])
        self.assertIn("10월 1일 9시 0분", result["answer"])

    def test_semnar_query_filters_time_topic_and_unknown_admission(self):
        with patch.object(my_website, "_read", return_value=dashboard()):
            answer = my_website.events_text("이번 주 무료 세미나 추천해줘")
        self.assertIn("무료 금융 세미나", answer)
        self.assertIn("https://example.org/seminar", answer)
        self.assertNotIn("지난 세미나", answer)
        self.assertNotIn("다음 주 세미나", answer)
        self.assertNotIn("비용 미확인", answer)
        self.assertNotIn("로봇 전시회", answer)

    def test_named_website_event_question_uses_event_query(self):
        with patch.object(my_website, "events_text", return_value="seminars") as read:
            intent, response = assistant_service._match_rule("My website 이번 주 세미나 뭐 있는지 알려줘", "reader")
        self.assertEqual(intent, "my_website_events")
        self.assertEqual(response, ("seminars", False))
        read.assert_called_once()

    def test_event_mutations_and_own_calendar_do_not_become_external_queries(self):
        with temporary_sqlite_database(), patch.object(my_website, "events_text") as read:
            for phrase in ("내일 세미나 오후 3시에 등록해줘", "세미나 6시간 뒤에 알려줘", "내 세미나 일정 알려줘"):
                intent, _ = assistant_service._match_rule(phrase, "reader")
                self.assertNotEqual(intent, "my_website_events")
        read.assert_not_called()

    def test_next_week_excludes_this_week(self):
        with patch.object(my_website, "_read", return_value=dashboard()):
            answer = my_website.events_text("다음 주 세미나 알려줘")
        self.assertIn("다음 주 세미나", answer)
        self.assertNotIn("무료 금융 세미나", answer)

    def test_offline_or_unavailable_data_does_not_invent_results(self):
        for data in (None, {"mode": "offline", "events": dashboard()["events"]}):
            with self.subTest(data=data), patch.object(my_website, "_read", return_value=data):
                self.assertNotIn("무료 금융 세미나", my_website.events_text("세미나 추천해줘"))
                self.assertEqual(my_website.briefing_addition(), "")

    def test_read_api_is_get_only_and_unavailable_cache_is_not_relabelled_as_live(self):
        response = io.BytesIO(json.dumps(dashboard()).encode())
        with patch.object(my_website, "urlopen", return_value=response) as open_url:
            self.assertIsNotNone(my_website._read("/api/dashboard"))
            self.assertIsNotNone(my_website._read("/api/dashboard"))
        open_url.assert_called_once()
        self.assertEqual(open_url.call_args.args[0].get_method(), "GET")
        with patch.object(my_website.time, "monotonic", return_value=10**12), patch.object(my_website, "urlopen", side_effect=TimeoutError):
            self.assertIsNone(my_website._read("/api/dashboard"))

    def test_briefing_reuses_external_information_without_adding_attendance(self):
        with patch.object(my_website, "_read", return_value=dashboard()):
            answer = my_website.briefing_addition()
        self.assertIn("무료 금융 세미나", answer)
        self.assertIn("참석 일정으로 등록된 것은 아니", answer)

    def test_briefing_does_not_count_notes_as_unfinished_tasks(self):
        with (
            patch.object(agenda_service, "daily_plan_briefing", return_value=""),
            patch.object(agenda_service, "list_events", return_value=[]),
            patch.object(agenda_service, "list_alarms", return_value=[]),
            patch.object(agenda_service, "get_sleep_stats", return_value={}),
            patch.object(agenda_service, "get_weather_report", return_value=None),
            patch.object(agenda_service, "describe_current_home_location", return_value="집"),
            patch.object(agenda_service, "list_tasks", return_value=[{"title": "[메모] 피부약 복용"}, {"title": "[캡처] 생각"}, {"title": "보고서 제출"}]),
        ):
            snapshot = agenda_service.build_today_schedule_snapshot("reader")
        self.assertEqual(snapshot["task_count"], 1)


if __name__ == "__main__":
    unittest.main()
