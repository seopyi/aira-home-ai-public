from __future__ import annotations

from datetime import timedelta
import os
import unittest
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database
from fastapi.testclient import TestClient
from apps.server.main import app
from apps.server import assistant_service
from apps.server.nlp import intent_classifier
from aria_core.db.calendar import list_events
from aria_core.time_utils import now_local


class MobileVoiceSyncTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        assistant_service._session_pending.clear()
        assistant_service._pending_schedule_decision.clear()
        self.env = patch.dict(os.environ, {
            "ARIA_ALLOW_PAID_AI": "false", "OPENAI_API_KEY": "",
            "LOCAL_LLM_CHAT_MODEL": "", "KAKAO_REST_API_KEY": "",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def event_body(self, title="밖에서 등록한 병원", user="default", offset=1):
        start = (now_local() + timedelta(days=offset)).replace(hour=15, minute=0, second=0, microsecond=0)
        return {"title": title, "start_at": start.isoformat(),
                "end_at": (start + timedelta(hours=1)).isoformat(), "user_id": user}

    def brief(self, text="내일 일정 브리핑해줘", user="default"):
        response = self.client.post("/server/assistant/respond", json={"user_text": text, "user_id": user})
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertTrue(result["handled"], result)
        self.assertFalse(result["mutated"])
        return result["answer"]

    def test_phone_create_edit_delete_immediately_changes_tomorrow_voice_briefing(self):
        with temporary_sqlite_database():
            response = self.client.post("/api/events", json=self.event_body())
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.headers["cache-control"], "private, no-store")
            event_id = response.json()["id"]
            self.client.post("/api/events", json=self.event_body("오늘만 있는 회의", offset=0))
            answer = self.brief()
            self.assertIn("내일", answer)
            self.assertIn("밖에서 등록한 병원", answer)
            self.assertNotIn("오늘만 있는 회의", answer)
            edit = self.event_body("밖에서 수정한 치과")
            edit.pop("user_id")
            edit["start_at"] = edit["start_at"].replace("T15:", "T17:")
            edit["end_at"] = edit["end_at"].replace("T16:", "T18:")
            self.assertEqual(self.client.patch(f"/api/events/{event_id}?user_id=default", json=edit).status_code, 200)
            answer = self.brief()
            self.assertIn("밖에서 수정한 치과", answer)
            self.assertIn("오후 5시", answer)
            self.assertNotIn("밖에서 등록한 병원", answer)
            self.assertEqual(self.client.delete(f"/api/events/{event_id}?user_id=default").status_code, 200)
            self.assertIn("등록된 일정은 없", self.brief())

    def test_home_voice_registration_is_visible_to_phone_event_api(self):
        with temporary_sqlite_database(), patch.object(intent_classifier, "_ml_load_attempted", True), patch.object(intent_classifier, "_ml_model", None):
            response = self.client.post("/server/assistant/respond", json={
                "user_text": "아리아 모레 오전 열 시에 운동 일정 등록해줘", "user_id": "default"})
            self.assertTrue(response.json()["mutated"], response.json())
            events = self.client.get("/api/events?user_id=default").json()
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["title"], "운동")
            self.assertIn("운동", self.brief("모레 일정 브리핑해줘"))

    def test_edit_cannot_mutate_another_user_or_a_missing_event(self):
        with temporary_sqlite_database():
            event_id = self.client.post("/api/events", json=self.event_body(user="other")).json()["id"]
            self.assertEqual(self.client.patch(f"/api/events/{event_id}", json={"title": "잘못된 수정"}).status_code, 404)
            self.assertEqual(self.client.delete(f"/api/events/{event_id}").status_code, 404)
            self.assertEqual(self.client.patch("/api/events/missing", json={"title": "없음"}).status_code, 404)
            self.assertEqual(self.client.delete("/api/events/missing").status_code, 404)
            self.assertEqual(list_events(user_id="other")[0]["title"], "밖에서 등록한 병원")

    def test_invalid_mobile_edit_preserves_saved_event(self):
        with temporary_sqlite_database():
            body = self.event_body()
            event_id = self.client.post("/api/events", json=body).json()["id"]
            for changes in ({"title": "   "}, {"start_at": "잘못된 날짜"}, {"end_at": body["start_at"]}):
                self.assertEqual(self.client.patch(f"/api/events/{event_id}", json=changes).status_code, 422)
            self.assertEqual(list_events()[0]["title"], body["title"])

    def test_timezone_input_is_normalized_to_the_same_kst_day(self):
        with temporary_sqlite_database():
            body = self.event_body()
            body.update(start_at="2026-10-03T00:30:00Z", end_at="2026-10-03T01:30:00Z")
            self.assertEqual(self.client.post("/api/events", json=body).status_code, 201)
            events = self.client.get("/api/events?start_date=2026-10-03T00:00:00&end_date=2026-10-03T23:59:59").json()
            self.assertEqual(events[0]["start_at"], "2026-10-03T09:30:00")


if __name__ == "__main__":
    unittest.main()
