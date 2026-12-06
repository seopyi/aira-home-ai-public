from __future__ import annotations

from datetime import datetime, timedelta
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database
from fastapi.testclient import TestClient

from apps.server.main import app
from apps.server import assistant_service as service
from apps.server.nlp import parse
from apps.server.nlp import intent_classifier as classifier
from apps.server.nlp.date_parser import parse_datetime
from aria_core.db.calendar import add_event, delete_event, list_events, update_event
from aria_core.db.connection import get_sqlite_db_path
from aria_core.planning.day import is_day_plan
from aria_core.time_utils import now_local
import voice_assistant as voice


class VoiceRegistrationTests(unittest.TestCase):
    def setUp(self):
        service._session_pending.clear()
        service._pending_schedule_decision.clear()
        service._session_last_entity.clear()
        self.env = patch.dict(os.environ, {
            "OPENAI_API_KEY": "", "ARIA_ALLOW_PAID_AI": "false",
            "LOCAL_LLM_CHAT_MODEL": "", "LOCAL_LLM_CONVERSATION_MODEL": "", "KAKAO_REST_API_KEY": "",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = TestClient(app)

    def ask(self, text, session="voice-test", user="default"):
        response = self.client.post("/server/assistant/respond", json={
            "user_text": text, "user_id": user, "session_id": session,
        })
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload.get("handled"), payload)
        return payload

    def test_voice_text_is_stored_and_visible_to_mobile_api_without_ml(self):
        with temporary_sqlite_database() as path, patch.object(classifier, "_ml_load_attempted", True), patch.object(classifier, "_ml_model", None):
            schedule = self.ask("아리아 내일 오후 세 시부터 네 시 반까지 병원 일정 등록 해줘")
            task = self.ask("우유 사기 할 일 추가해줘")
            memo = self.ask("메모해줘 우산 챙기기")
            alarm = self.ask("모레 오전 일곱 시에 알람 맞춰줘")
            for result in (schedule, task, memo, alarm):
                self.assertTrue(result["mutated"], result)
            events = self.client.get("/api/events").json()
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["title"], "병원")
            start = datetime.fromisoformat(events[0]["start_at"])
            end = datetime.fromisoformat(events[0]["end_at"])
            self.assertEqual(start.date(), (now_local() + timedelta(days=1)).date())
            self.assertEqual((start.hour, start.minute), (15, 0))
            self.assertEqual(end - start, timedelta(minutes=90))
            titles = [row["title"] for row in self.client.get("/api/tasks").json()]
            self.assertIn("우유 사기", titles)
            self.assertTrue(any("우산 챙기기" in title for title in titles))
            self.assertTrue(any(datetime.fromisoformat(row["trigger_at"]).hour == 7 for row in self.client.get("/api/alarms").json()))
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 2)
            self.assertEqual(self.client.get("/api/events?user_id=guest").json(), [])

    def test_missing_clock_asks_and_keeps_date_across_new_sessions(self):
        with temporary_sqlite_database():
            pending = self.ask("내일 병원 일정 등록해줘", session="first")
            self.assertFalse(pending["mutated"])
            self.assertEqual(list_events(), [])
            result = self.ask("오후 세 시", session="second")
            self.assertTrue(result["mutated"])
            event = list_events()[0]
            start = datetime.fromisoformat(event["start_at"])
            self.assertEqual(start.date(), (now_local() + timedelta(days=1)).date())
            self.assertEqual(start.hour, 15)
            self.assertEqual(service._session_pending, {})

    def test_date_only_followup_still_asks_for_clock(self):
        with temporary_sqlite_database():
            self.ask("병원 일정 등록해줘")
            result = self.ask("내일")
            self.assertFalse(result["mutated"])
            self.assertEqual(list_events(), [])
            self.assertTrue(self.ask("오후 세 시")["mutated"])

    def test_pending_event_checks_conflict_and_can_cancel_next_session(self):
        with temporary_sqlite_database():
            tomorrow = (now_local() + timedelta(days=1)).replace(hour=15, minute=0, second=0, microsecond=0)
            add_event("default", "회의", tomorrow.isoformat(), (tomorrow + timedelta(hours=1)).isoformat())
            self.ask("병원 일정 등록해줘", session="one")
            result = self.ask("내일 오후 세 시", session="two")
            self.assertFalse(result["mutated"])
            self.assertEqual(len(list_events()), 1)
            canceled = self.ask("취소", session="three")
            self.assertFalse(canceled["mutated"])
            self.assertEqual(service._pending_schedule_decision, {})

    def test_alarm_time_followup_keeps_wake_metadata(self):
        with temporary_sqlite_database():
            pending = self.ask("내일 깨우는 알람 맞춰줘")
            self.assertFalse(pending["mutated"])
            self.assertTrue(self.ask("오전 일곱 시")["mutated"])
            alarms = self.client.get("/api/alarms").json()
            self.assertTrue(any(row["alarm_type"] == "wake_up" and row["delivery_mode"] == "alarm" for row in alarms), alarms)

    def test_logged_library_request_saves_event_and_start_alarm_then_reads_it(self):
        with temporary_sqlite_database(), patch.object(service, "_handle_general_chat", side_effect=AssertionError("explicit registration must stay local")):
            result = self.ask("나 내일, 오전 9시에 도서관 가야 되거든? 알람, 그 일정 좀 잡아줘")
            self.assertEqual(result["intent"], "nlp_event_add")
            self.assertTrue(result["mutated"])
            events = self.client.get("/api/events").json()
            self.assertEqual(len(events), 1)
            event = events[0]
            self.assertEqual(event["title"], "도서관")
            start = datetime.fromisoformat(event["start_at"])
            self.assertEqual(start.date(), (now_local() + timedelta(days=1)).date())
            self.assertEqual((start.hour, start.minute), (9, 0))
            alarms = self.client.get("/api/alarms").json()
            self.assertTrue(any(a["event_id"] == event["id"] and a["trigger_at"] == event["start_at"] and a["delivery_mode"] == "alarm" for a in alarms), alarms)
            query = self.ask("내일 일정 알려줘")
            self.assertFalse(query["mutated"])
            self.assertIn("도서관", query["answer"])
            self.assertIn("9시", query["answer"])

    def test_morning_clock_registration_is_not_a_weight_record(self):
        with temporary_sqlite_database() as path:
            result = self.ask("내일 아침 9시에 도서관 일정 좀 잡아줘")
            self.assertEqual(result["intent"], "nlp_event_add")
            self.assertEqual(list_events()[0]["title"], "도서관")
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM weight_logs").fetchone()[0], 0)
            for hour in (9, 12):
                alarm = self.ask(f"아침 {hour} 시에 알람 맞춰줘")
                self.assertEqual(alarm["intent"], "explicit_alarm")
            weight = self.ask("아침 70.5 기록해줘")
            self.assertEqual(weight["intent"], "weight_record")
            self.assertTrue(weight["mutated"])

    def test_event_alarm_keeps_shared_time_when_joined_by_and(self):
        with temporary_sqlite_database():
            result = self.ask("내일 오전 9시에 도서관 일정 등록하고 알람도 맞춰줘")
            self.assertTrue(result["mutated"])
            event = list_events()[0]
            self.assertEqual(event["title"], "도서관")
            self.assertTrue(any(a["event_id"] == event["id"] and a["trigger_at"] == event["start_at"] and a["delivery_mode"] == "alarm" for a in self.client.get("/api/alarms").json()))

    def test_event_alarm_request_survives_missing_time_and_conflict_followups(self):
        with temporary_sqlite_database():
            tomorrow = (now_local() + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
            add_event("default", "회의", tomorrow.isoformat(), (tomorrow + timedelta(hours=1)).isoformat())
            pending = self.ask("내일 도서관 일정 등록해줘 알람도 맞춰줘", session="one")
            self.assertFalse(pending["mutated"])
            conflict = self.ask("오전 9시", session="two")
            self.assertFalse(conflict["mutated"])
            self.assertEqual(len(list_events()), 1)
            saved = self.ask("응", session="three")
            self.assertTrue(saved["mutated"])
            event = next(e for e in list_events() if e["title"] == "도서관")
            self.assertTrue(any(a["event_id"] == event["id"] and a["trigger_at"] == event["start_at"] and a["delivery_mode"] == "alarm" for a in self.client.get("/api/alarms").json()))

    def test_event_without_requested_alarm_does_not_add_start_alarm(self):
        for text in ("내일 오전 9시에 도서관 일정 등록해줘", "내일 오전 9시에 도서관 일정 등록해줘 알람은 필요 없어"):
            with self.subTest(text=text), temporary_sqlite_database():
                self.assertTrue(self.ask(text)["mutated"])
                event = list_events()[0]
                self.assertEqual(event["title"], "도서관")
                self.assertFalse(any(a["trigger_at"] == event["start_at"] for a in self.client.get("/api/alarms").json()))

    def test_requested_start_alarm_follows_event_edits_and_deletion(self):
        with temporary_sqlite_database():
            self.ask("내일 오전 9시에 도서관 일정 등록하고 알람도 맞춰줘")
            event = list_events()[0]
            shifted = datetime.fromisoformat(event["start_at"]) + timedelta(hours=1)
            update_event(event["id"], title="시립 도서관", start_at=shifted.isoformat(timespec="seconds"), end_at=(shifted + timedelta(hours=1)).isoformat(timespec="seconds"))
            alarms = self.client.get("/api/alarms").json()
            start_alarms = [a for a in alarms if a.get("dedupe_key") == f"event_start_alarm:{event['id']}"]
            self.assertEqual(len(start_alarms), 1)
            self.assertEqual(start_alarms[0]["title"], "시립 도서관")
            self.assertEqual(start_alarms[0]["trigger_at"], shifted.isoformat(timespec="seconds"))
            self.assertEqual(start_alarms[0]["delivery_mode"], "alarm")
            delete_event(event["id"])
            self.assertFalse(any(a["event_id"] == event["id"] for a in self.client.get("/api/alarms").json()))

    def test_ml_import_failure_falls_back_to_rules(self):
        with patch.object(classifier, "_ml_model", None), patch.object(classifier, "_ml_load_attempted", False), patch.object(classifier.pickle, "load", side_effect=ModuleNotFoundError("sklearn")):
            intent, _ = classifier.classify("보고서 제출해야 해")
            self.assertEqual(intent, classifier.Intent.TASK_ADD)

    def test_single_exercise_registration_is_not_a_day_plan(self):
        self.assertFalse(is_day_plan("내일 오후 6시에 운동 일정 등록해줘"))
        self.assertTrue(is_day_plan("내일 하루 계획 짜줘"))
        with temporary_sqlite_database():
            result = self.ask("내일 오후 6시에 운동 일정 등록해줘")
            self.assertEqual(result["intent"], "nlp_event_add")
            self.assertTrue(result["mutated"])

    def test_clock_range_minutes_and_next_week_date(self):
        base = datetime(2026, 9, 30, 11)
        result = parse("내일 오후 3시 10분부터 4시 40분까지 병원 예약해줘", now=base)
        self.assertEqual(result.datetime_, datetime(2026, 10, 1, 15, 10))
        self.assertEqual(result.duration_minutes, 90)
        self.assertEqual(result.title, "병원")
        self.assertIsNone(parse("내일 오후 3시 10분에 병원 예약해줘", now=base).duration_minutes)
        self.assertEqual(parse_datetime("다음주 월요일 오전 12시", now=base), datetime(2026, 10, 5, 0))
        spoken = parse("아리아 내일 오후 3시의 병원 일정 등록해줘.", now=base)
        self.assertEqual(spoken.title, "병원")
        self.assertFalse(spoken.needs_gpt)

    def test_capture_unknown_text_survives_in_db_and_errors_are_not_success(self):
        with temporary_sqlite_database():
            result = self.client.post("/server/capture", json={"text": "아이디어: 파란색 현관 선반"}).json()
            self.assertTrue(result["saved"])
            notes = self.client.get("/api/notes").json()["notes"]
            self.assertTrue(any(n["key"] == "inbox" and "파란색 현관 선반" in n["body"] for n in notes))
            with patch("apps.server.main.respond_to_user_text", return_value={"handled": False, "reason": "server_fast_error"}):
                failed = self.client.post("/server/capture", json={"text": "실패 캡처"})
                self.assertEqual(failed.status_code, 500)

    def test_remote_failure_never_falls_back_to_legacy_query(self):
        for response in ({"handled": False, "reason": "server_fast_error"}, {"handled": False, "reason": "no_server_fast_rule"}):
            with patch.object(voice, "USE_REMOTE_SERVER", True), patch.object(voice.RemoteServerClient, "assistant_respond", return_value=response), patch.object(voice, "_local_fast_response", side_effect=AssertionError("wrong fallback")):
                answer, _ = voice.get_gpt_response_streaming(None, [], "내일 병원 일정 등록해줘")
                self.assertNotIn("일정이 없", answer)
        with patch.object(voice, "USE_REMOTE_SERVER", True), patch.object(voice.RemoteServerClient, "assistant_respond", side_effect=TimeoutError), patch.object(voice, "_local_fast_response", side_effect=AssertionError("wrong fallback")):
            answer, _ = voice.get_gpt_response(None, [], "우유 사기 할 일 추가해줘")
            self.assertIn("저장 여부", answer)

    def test_primary_owner_and_guest_data_keys(self):
        with patch.dict(os.environ, {"ARIA_PRIMARY_USER_ID": "default"}):
            self.assertEqual(voice._data_user_id_for_speaker("owner"), "default")
            self.assertEqual(voice._data_user_id_for_speaker("sibling"), "sibling")

    def test_relative_sqlite_path_is_independent_of_working_directory(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"ARIA_PC_ASSISTANT_HOME": home, "DB_PATH": "data/calendar.db"}):
            expected = (Path(home) / "data" / "calendar.db").resolve()
            self.assertEqual(get_sqlite_db_path(), expected)
            previous = Path.cwd()
            try:
                os.chdir(home)
                self.assertEqual(get_sqlite_db_path(), expected)
            finally:
                os.chdir(previous)

    def test_web_and_manifest_are_served_by_same_server(self):
        page = self.client.get("/web")
        self.assertEqual(page.status_code, 200)
        self.assertIn('src="/web-assets/app.js"', page.text)
        script = self.client.get("/web-assets/app.js")
        self.assertEqual(script.status_code, 200)
        self.assertIn("/server/assistant/respond", script.text)
        self.assertIn("textContent", script.text)
        self.assertEqual(self.client.get("/web-assets/manifest.json").json()["start_url"], "/web")


if __name__ == "__main__":
    unittest.main()
