import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi.testclient import TestClient

from tests.test_support import temporary_sqlite_database
from apps.server.main import app
from apps.server import request_receipts


class MobileRetryReceiptTests(unittest.TestCase):
    def test_event_retry_returns_same_event_after_lost_response(self):
        client = TestClient(app)
        body = {"title": "도서관", "start_at": "2026-10-06T09:00:00", "end_at": "2026-10-06T10:00:00", "user_id": "retry-owner", "request_id": "event-retry"}
        with temporary_sqlite_database():
            first = client.post("/api/events", json=body)
            second = client.post("/api/events", json=body)
            self.assertEqual(first.status_code, 201)
            self.assertEqual(first.json(), second.json())
            self.assertEqual(len(client.get("/api/events?user_id=retry-owner&start_date=2026-10-06&end_date=2026-10-07").json()), 1)
            self.assertEqual(client.post("/api/events", json={**body, "title": "다른 내용"}).status_code, 409)
            self.assertEqual(client.post("/api/events", json={**body, "user_id": "another-owner"}).status_code, 201)

    def test_capture_retry_does_not_duplicate_fallback_memo(self):
        client = TestClient(app)
        body = {"text": "단순히 보관할 원문", "user_id": "capture-retry", "request_id": "capture-retry-id"}
        with temporary_sqlite_database(), patch("apps.server.main.respond_to_user_text", return_value={"mutated": False, "answer": "보관"}):
            first = client.post("/server/capture", json=body)
            second = client.post("/server/capture", json=body)
            self.assertEqual(first.status_code, 200)
            self.assertEqual(first.json(), second.json())
            # 다시 보내도 받은 메모에 한 줄만 남는다.
            notes = client.get("/api/notes?user_id=capture-retry").json()["notes"]
            self.assertEqual([(n["key"], n["body"]) for n in notes], [("inbox", "단순히 보관할 원문")])
            self.assertEqual(client.post("/server/capture", json={**body, "text": "다른 내용"}).status_code, 409)

    def test_concurrent_retry_executes_write_once(self):
        with temporary_sqlite_database():
            calls = []
            def save():
                calls.append(True)
                return {"id": "same-result"}
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: request_receipts.mobile_write("event", "owner", "concurrent", {"title": "same"}, save), range(4)))
            self.assertEqual(len(calls), 1)
            self.assertEqual(results, [{"id": "same-result"}] * 4)

    def test_uncertain_write_is_not_executed_again(self):
        with temporary_sqlite_database():
            calls = []
            def fail_after_write():
                calls.append(True)
                raise RuntimeError("response lost")
            with self.assertRaises(RuntimeError):
                request_receipts.mobile_write("capture", "owner", "uncertain", {"text": "same"}, fail_after_write)
            with self.assertRaises(Exception) as failure:
                request_receipts.mobile_write("capture", "owner", "uncertain", {"text": "same"}, fail_after_write)
            self.assertEqual(failure.exception.status_code, 409)
            self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
