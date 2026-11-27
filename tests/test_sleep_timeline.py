from __future__ import annotations

from datetime import date, datetime
import unittest
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database
from fastapi.testclient import TestClient
from apps.server import assistant_service as service
from apps.server.main import app
from aria_core.db.calendar import list_tasks
from aria_core.db.sleep_log import (
    get_open_session, get_sleep_stats, list_sleep_logs, list_sleep_timeline,
    record_wake, start_sleep,
)


class SleepTimelineTests(unittest.TestCase):
    def setUp(self):
        db = temporary_sqlite_database()
        db.__enter__()
        self.addCleanup(db.__exit__, None, None, None)
        for mock in (
            patch.object(service, "now_local", return_value=datetime(2026, 10, 18, 8, 35)),
            patch.object(service, "ensure_proactive_alarms", return_value={}),
            patch.object(service, "_handle_general_chat", side_effect=AssertionError("wake reports must be local")),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def test_wake_reports_save_without_bedtime_or_model(self):
        phrases = ("내가 지금일어났어", "지금 일어났어", "나 일어났어", "일어났어",
                   "방금 일어났어요", "잠 깼어", "잠에서 깼어", "기상했어",
                   "제가 방금 기상했습니다", "막 깨어났어!", "지금 일어났어 기록해줘",
                   "지금일어낫어 기록해줘", "지금 일어낫어", "내가 지금일어낫어",
                   "기상완", "기상 완", "기상완ㅋㅋ", "기상 완료", "기상완료요",
                   "기상 완료했어요", "기상 완료했습니다", "기상함", "일어남", "일어났음",
                   "오늘 기상완", "나 지금 기상완!", "제가 방금 기상 완료했습니다",
                   "기상완 기록해줘")
        for index, text in enumerate(phrases):
            with self.subTest(text=text):
                user = f"wake-{index}"
                result = service.respond_to_user_text(text, user_id=user)
                self.assertEqual(result["intent"], "sleep_manual")
                self.assertTrue(result["mutated"])
                self.assertIn("08:35 기상", result["answer"])
                entries = list_sleep_timeline(user, date(2026, 10, 18))
                self.assertEqual(len(entries), 1)
                self.assertEqual(entries[0]["title"], "기상")
                self.assertEqual(entries[0]["recorded_at"], "2026-10-18T08:35:00")
                self.assertIsNone(entries[0]["duration_minutes"])
                self.assertIsNone(get_open_session(user))
                self.assertEqual(list_sleep_logs(user), [])
                self.assertEqual(list_tasks(user_id=user), [])
                self.assertIsNone(get_sleep_stats(user)["avg_duration_h"])

    def test_non_reports_do_not_match_or_save_wake_records(self):
        phrases = ("아직 안 일어났어", "지금 일어났어?", "기상했어라고 보내면 돼?",
                   "동생이 지금 일어났어", "어제 지금 일어났다고 했어", "기상했지만 기록하지 마",
                   "내일 7시에 일어나야 해", "오늘 7시에 일어났어")
        for text in phrases:
            with self.subTest(text=text):
                self.assertIsNone(service._WAKE_REPORT_RE.fullmatch(text))
                intent, _ = service._match_rule(text, "guest")
                self.assertNotEqual(intent, "sleep_manual")
        self.assertEqual(list_sleep_timeline("guest", date(2026, 10, 18)), [])

    def test_existing_sleep_closes_and_appears_once_on_each_correct_day(self):
        start_sleep("owner", sleep_at="2026-10-17T23:15:00")
        result = service.respond_to_user_text("지금 일어났어", user_id="owner")
        self.assertTrue(result["mutated"])
        self.assertIn("9시간 20분", result["answer"])
        self.assertIsNone(get_open_session("owner"))
        yesterday = list_sleep_timeline("owner", date(2026, 10, 17))
        today = list_sleep_timeline("owner", date(2026, 10, 18))
        self.assertEqual([entry["kind"] for entry in yesterday], ["sleep"])
        self.assertEqual([entry["kind"] for entry in today], ["wake"])
        self.assertEqual(today[0]["duration_minutes"], 560)
        self.assertEqual(list_sleep_timeline("guest", date(2026, 10, 18)), [])

    def test_short_wake_report_closes_sleep_and_calculates_duration(self):
        start_sleep("owner", sleep_at="2026-10-17T23:15:00")
        result = service.respond_to_user_text("기상완", user_id="owner")
        self.assertEqual(result["intent"], "sleep_manual")
        self.assertTrue(result["mutated"])
        self.assertIn("9시간 20분", result["answer"])
        self.assertIsNone(get_open_session("owner"))
        self.assertEqual(list_sleep_timeline("owner", date(2026, 10, 18))[0]["duration_minutes"], 560)

    def test_short_wake_report_with_clock_uses_reported_time(self):
        for index, text in enumerate(("오늘 7시 10분 기상완", "오늘 오전 7시 10분 기상 완료", "오늘 7시 10분 기상함")):
            with self.subTest(text=text):
                user = f"clock-{index}"
                start_sleep(user, sleep_at="2026-10-17T23:15:00")
                result = service.respond_to_user_text(text, user_id=user)
                self.assertEqual(result["intent"], "sleep_record")
                self.assertTrue(result["mutated"])
                self.assertIsNone(get_open_session(user))
                entry, = list_sleep_timeline(user, date(2026, 10, 18))
                self.assertEqual(entry["recorded_at"], "2026-10-18T07:10:00")
                self.assertEqual(entry["duration_minutes"], 475)

    def test_short_wake_mentions_do_not_change_sleep_or_create_alarms(self):
        phrases = ("기상완?", "기상 완료했어?", "일어남?", "아직 기상완 아님",
                   "기상 완료 안 했어", "기상완 이런 말도 알아들어?",
                   "기상완 이런말은 지금 수면시간 재는거에 알아서 판단을 못하는거같네",
                   "기상완 기록하지 마", "기상완이라는 말의 뜻이 뭐야?",
                   "오늘 7시 기상완이라고 하면 기록돼?", "오늘 7시 기상완 아님",
                   "동생이 오늘 7시 기상완", "오늘 7시 기상완이면 몇 시간 잔 거야?",
                   "오늘 7시 기상 완료 예정", "오늘 7시 일어남?")
        for index, text in enumerate(phrases):
            with self.subTest(text=text):
                user = f"mention-{index}"
                start_sleep(user, sleep_at="2026-10-17T23:15:00")
                with patch.object(service, "_handle_general_chat", return_value=("표현을 확인했어요.", False)):
                    result = service.respond_to_user_text(text, user_id=user)
                self.assertFalse(result["mutated"])
                self.assertIsNotNone(get_open_session(user))
                self.assertEqual(list_sleep_timeline(user, date(2026, 10, 18)), [])
                self.assertEqual(service.list_alarms(user_id=user), [])

    def test_request_retry_replays_single_wake_and_later_sleep_still_works(self):
        args = {"user_id": "owner", "request_id": "wake-request"}
        first = service.respond_to_user_text("기상완", **args)
        second = service.respond_to_user_text("기상완", **args)
        self.assertTrue(first["mutated"])
        self.assertTrue(second["replayed"])
        self.assertEqual(len(list_sleep_timeline("owner", date(2026, 10, 18))), 1)
        start_sleep("owner", sleep_at="2026-10-18T23:00:00")
        recorded = record_wake("owner", wake_at="2026-10-19T07:00:00")
        self.assertEqual(recorded["duration_minutes"], 480)
        self.assertEqual([e["kind"] for e in list_sleep_timeline("owner", date(2026, 10, 18))], ["wake", "sleep"])

    def test_http_wake_and_date_filtered_timeline_normalize_korean_time(self):
        client = TestClient(app)
        response = client.post("/api/sleep/end", json={"user_id": "api-user", "recorded_at": "2026-10-17T15:00:00Z"})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["duration_minutes"])
        self.assertEqual(response.json()["wake_at"], "2026-10-18T00:00:00")
        record_wake("api-user", wake_at="2026-10-19T00:00:00")
        response = client.get("/api/lifelog/timeline", params={"user_id": "api-user", "date": "2026-10-18"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["date"], "2026-10-18")
        self.assertEqual(len(response.json()["entries"]), 1)
        self.assertEqual(response.json()["entries"][0]["recorded_at"], "2026-10-18T00:00:00")
        self.assertEqual(client.get("/api/lifelog/timeline", params={"user_id": "other", "date": "2026-10-18"}).json()["entries"], [])
        self.assertEqual(client.get("/api/lifelog/timeline?date=bad-date").status_code, 422)


if __name__ == "__main__":
    unittest.main()
