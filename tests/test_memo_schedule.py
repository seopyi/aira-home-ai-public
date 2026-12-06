"""메모 → 일정·할 일 변환, 받은 메모, 대화로 메모 찾기."""
import unittest
from datetime import datetime
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database
ensure_test_import_paths()

from fastapi.testclient import TestClient

from apps.server import memo_schedule, tool_permissions
from apps.server.auth_scopes import PRESETS, required_scope
from apps.server.main import app
from apps.server.tool_permissions import Caller
from aria_core.db import desk_sync
from aria_core.db.calendar import list_events, list_tasks

NOW = datetime(2026, 12, 7, 10, 0)


class InterpretTests(unittest.TestCase):
    """aria-sync.md 5장 '해석기 고칠 것' 표."""

    def check(self, line, kind, title, start):
        found = memo_schedule.interpret(line, NOW)
        self.assertIsNotNone(found, line)
        self.assertEqual((found["kind"], found["title"], found["start_at"]), (kind, title, start), line)

    def test_design_table(self):
        self.check("내일 3시 병원", "event", "병원", "2026-12-08T15:00:00")
        self.check("12월 24일 저녁 7시 민지랑 약속", "event", "민지랑 약속", "2026-12-24T19:00:00")
        self.check("14일 회의", "task", "회의", "2026-12-14T09:00:00")
        self.check("내일까지 보고서 제출", "task", "보고서 제출", "2026-12-08T09:00:00")
        self.assertIsNone(memo_schedule.interpret("병원 예약 전화하기", NOW))
        self.assertIsNone(memo_schedule.interpret("우유 사기", NOW))

    def test_memo_writing_habits(self):
        self.check("- [ ] 12/20 엄마 생신", "task", "엄마 생신", "2026-12-20T09:00:00")
        found = memo_schedule.interpret("• 금요일 2시~4시 스터디", NOW)
        self.assertEqual((found["start_at"], found["end_at"]), ("2026-12-11T14:00:00", "2026-12-11T16:00:00"))
        # 오전·새벽이라고 쓰면 그대로, 7시 이후는 그대로.
        self.check("오전 3시 비행기", "event", "비행기", "2026-12-07T03:00:00")
        self.check("8시 회의", "event", "회의", "2026-12-07T08:00:00")


class MemoScheduleApiTests(unittest.TestCase):
    def setUp(self):
        db = temporary_sqlite_database()
        db.__enter__(); self.addCleanup(db.__exit__, None, None, None)
        self.client = TestClient(app)

    def write(self, body, key="memo", user="alice"):
        current = desk_sync.get_note(user, key)
        return desk_sync.save_note(user, key, body, current["version"] if current else 0)

    def preview(self, key="memo", user="alice", **params):
        response = self.client.get(f"/api/notes/{key}/schedule", params={"user_id": user, **params})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def apply(self, items, key="memo", user="alice"):
        return self.client.post(f"/api/notes/{key}/schedule", json={"user_id": user, "items": items})

    @staticmethod
    def pick(candidate, **changes):
        return {field: candidate[field] for field in ("line", "text", "kind", "title", "start_at", "end_at", "due_at")} | changes

    def test_preview_lists_dated_lines_and_saves_nothing(self):
        self.write("장보기\n2027년 1월 5일 오후 3시 치과\n\n1월 9일까지 서류 내기\n우유 사기")
        result = self.preview()
        self.assertEqual([(c["line"], c["kind"], c["title"], c["status"]) for c in result["candidates"]],
                         [(2, "event", "치과", "new"), (4, "task", "서류 내기", "new")])
        self.assertEqual(list_events("alice"), [])
        self.assertEqual(list_tasks("alice"), [])
        self.assertEqual(self.preview(key="inbox")["candidates"], [])

    def test_chosen_lines_include_undated_ones_as_plain_tasks(self):
        self.write("장보기\n병원 예약 전화하기")
        found = self.preview(lines="2")["candidates"]
        self.assertEqual([(c["line"], c["kind"], c["title"], c["due_at"]) for c in found], [(2, "task", "병원 예약 전화하기", None)])

    def test_apply_registers_only_confirmed_lines_once_and_keeps_the_note(self):
        note = self.write("2027년 1월 5일 오후 3시 치과\n2027년 1월 9일까지 서류 내기")
        event, task = self.preview()["candidates"]
        first = self.apply([self.pick(event, title="치과 검진")])
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual([(c["kind"], c["title"]) for c in first.json()["created"]], [("event", "치과 검진")])
        [saved] = list_events("alice")
        self.assertEqual((saved["title"], saved["start_at"], saved["end_at"]),
                         ("치과 검진", "2027-01-05T15:00:00", "2027-01-05T16:00:00"))
        self.assertEqual(list_tasks("alice"), [])  # 고르지 않은 줄은 등록하지 않는다.

        from aria_core.alarms.service import list_schedule_reminders_for_event
        self.assertTrue(list_schedule_reminders_for_event(saved["id"], user_id="alice"), "기존 일정 알림 흐름을 타야 한다")

        again = self.apply([self.pick(event)]).json()
        self.assertEqual((again["created"], [s["reason"] for s in again["skipped"]]), ([], ["이미 등록한 줄이에요."]))
        self.assertEqual(len(list_events("alice")), 1)
        self.assertEqual(desk_sync.get_note("alice", "memo")["version"], note["version"])

        linked = self.preview()["candidates"][0]
        self.assertEqual((linked["status"], linked["linked"]["id"]), ("linked", saved["id"]))
        self.assertEqual(self.apply([self.pick(task)]).json()["created"][0]["kind"], "task")
        self.assertEqual([t["title"] for t in list_tasks("alice")], ["서류 내기"])

    def test_edited_line_is_offered_as_an_update_and_reapplied_in_place(self):
        self.write("2027년 1월 5일 오후 3시 치과")
        self.apply([self.pick(self.preview()["candidates"][0])])
        [original] = list_events("alice")
        self.write("2027년 1월 5일 오후 4시 치과")
        changed = self.preview()["candidates"][0]
        self.assertEqual(changed["status"], "changed")
        self.assertEqual((changed["linked"]["id"], changed["linked"]["line_text"]), (original["id"], "2027년 1월 5일 오후 3시 치과"))
        result = self.apply([self.pick(changed, replace=changed["linked"]["line_text"])]).json()
        self.assertEqual([u["id"] for u in result["updated"]], [original["id"]])
        [moved] = list_events("alice")
        self.assertEqual((moved["id"], moved["start_at"]), (original["id"], "2027-01-05T16:00:00"))
        self.assertEqual(self.preview()["candidates"][0]["status"], "linked")

    def test_shifted_lines_stay_linked_and_deleted_items_can_be_registered_again(self):
        self.write("2027년 1월 5일 오후 3시 치과")
        self.apply([self.pick(self.preview()["candidates"][0])])
        self.write("새로 적은 첫 줄\n2027년 1월 5일 오후 3시 치과")
        [candidate] = self.preview()["candidates"]
        self.assertEqual((candidate["line"], candidate["status"]), (2, "linked"))
        from aria_core.db.calendar import delete_event
        delete_event(candidate["linked"]["id"])
        self.assertEqual(self.preview()["candidates"][0]["status"], "new")
        self.assertEqual(len(self.apply([self.pick(candidate)]).json()["created"]), 1)

    def test_lines_gone_from_the_note_are_skipped(self):
        self.write("2027년 1월 5일 오후 3시 치과")
        candidate = self.preview()["candidates"][0]
        self.write("다 지웠음")
        result = self.apply([self.pick(candidate)]).json()
        self.assertEqual((result["created"], len(result["skipped"])), ([], 1))
        self.assertEqual(list_events("alice"), [])

    def test_overlaps_and_duplicates_are_warned_before_confirming(self):
        from aria_core.db.calendar import add_event
        add_event("alice", "치과", "2027-01-05T15:30:00", "2027-01-05T16:30:00")
        self.write("2027년 1월 5일 오후 3시 치과")
        candidate = self.preview()["candidates"][0]
        self.assertEqual([c["title"] for c in candidate["conflicts"]], ["치과"])
        self.assertTrue(candidate["duplicate"])

    def test_bad_input_is_refused(self):
        self.write("2027년 1월 5일 오후 3시 치과")
        candidate = self.preview()["candidates"][0]
        self.assertEqual(self.apply([self.pick(candidate, end_at="2027-01-05T14:00:00")]).status_code, 422)
        self.assertEqual(self.apply([self.pick(candidate, start_at="언젠가")]).status_code, 422)
        self.assertEqual(self.client.get("/api/notes/../schedule").status_code, 404)
        self.assertEqual(self.client.get("/api/notes/other/schedule").status_code, 422)

    def test_one_user_cannot_see_or_register_another_users_note(self):
        self.write("2027년 1월 5일 오후 3시 치과")
        self.assertEqual(self.preview(user="bob")["candidates"], [])
        candidate = self.preview()["candidates"][0]
        result = self.apply([self.pick(candidate)], user="bob").json()
        self.assertEqual(result["created"], [])
        self.assertEqual(list_events("bob"), [])


class ScopeTests(unittest.TestCase):
    def test_new_paths_are_in_the_desk_scope(self):
        self.assertEqual(required_scope("GET", "/api/notes/memo/schedule"), "desk:read")
        self.assertEqual(required_scope("POST", "/api/notes/memo/schedule"), "desk:write")
        self.assertEqual(required_scope("POST", "/api/notes/inbox/append"), "desk:write")

    def test_registering_needs_the_event_or_task_scope_too(self):
        from fastapi import HTTPException
        from apps.server.desk_sync_api import ScheduleApplyIn, schedule_apply

        desk_only = Caller(mode="enforce", principal="device", scopes=frozenset({"desk:read", "desk:write"}), device_id="d")
        with temporary_sqlite_database():
            desk_sync.save_note("alice", "memo", "2027년 1월 5일 오후 3시 치과", 0)
            candidate = memo_schedule.preview("alice", "memo")["candidates"][0]
            item = {k: candidate[k] for k in ("line", "text", "kind", "title", "start_at", "end_at")}
            # 미들웨어가 요청마다 하는 일: 요청한 기기를 요청자로 둔다.
            token = tool_permissions.set_caller(desk_only)
            try:
                with self.assertRaises(HTTPException) as refused:
                    schedule_apply("memo", ScheduleApplyIn(user_id="alice", items=[item]))
            finally:
                tool_permissions.reset_caller(token)
            self.assertEqual(refused.exception.status_code, 403)
            self.assertEqual(list_events("alice"), [])


class InboxTests(unittest.TestCase):
    def setUp(self):
        db = temporary_sqlite_database()
        db.__enter__(); self.addCleanup(db.__exit__, None, None, None)
        self.client = TestClient(app)

    def test_unplaced_capture_goes_to_the_inbox_note_not_a_hidden_task(self):
        with patch("apps.server.main.respond_to_user_text", side_effect=lambda *_a, **_k: {"mutated": False, "answer": "?"}):
            first = self.client.post("/server/capture", json={"text": "생각난 것", "user_id": "alice"}).json()
            self.client.post("/server/capture", json={"text": "또 생각난 것", "user_id": "alice"})
        self.assertEqual((first["intent"], first["saved_to"]), ("capture_memo", "inbox"))
        self.assertEqual(desk_sync.get_note("alice", "inbox")["body"], "생각난 것\n또 생각난 것")
        self.assertEqual(list_tasks("alice"), [])

    def test_a_full_inbox_falls_back_to_a_task_so_nothing_is_lost(self):
        desk_sync.save_note("alice", "inbox", "가" * desk_sync.NOTE_LIMIT, 0)
        with patch("apps.server.main.respond_to_user_text", side_effect=lambda *_a, **_k: {"mutated": False, "answer": "?"}):
            result = self.client.post("/server/capture", json={"text": "넘친 메모", "user_id": "alice"}).json()
        self.assertEqual(result["saved_to"], "task")
        self.assertEqual([t["title"] for t in list_tasks("alice")], ["[캡처] 넘친 메모"])

    def test_append_endpoint_bumps_the_version_and_ignores_a_resend(self):
        desk_sync.save_note("alice", "inbox", "있던 줄", 0)
        body = {"user_id": "alice", "text": "새 줄", "request_id": "memo-1"}
        first = self.client.post("/api/notes/inbox/append", json=body)
        again = self.client.post("/api/notes/inbox/append", json=body)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(again.json(), first.json())
        self.assertEqual((first.json()["body"], first.json()["version"]), ("있던 줄\n새 줄", 2))
        # 옛 버전을 들고 있던 기기는 충돌을 받고 합친다.
        self.assertEqual(self.client.put("/api/notes/inbox", json={"user_id": "alice", "body": "폰", "base_version": 1}).status_code, 409)


class MemoSearchTests(unittest.TestCase):
    def setUp(self):
        db = temporary_sqlite_database()
        db.__enter__(); self.addCleanup(db.__exit__, None, None, None)
        desk_sync.save_note("alice", "memo", "내일 3시 병원\n우유 사기\n보고서 초안", 0)
        desk_sync.save_note("alice", "date:2026-12-20", "엄마 생신 병원 예약", 0)
        desk_sync.save_note("bob", "memo", "밥의 비밀 메모 병원", 0)

    def ask(self, text, user="alice"):
        from apps.server.assistant_service import respond_to_user_text
        return respond_to_user_text(text, user_id=user)

    def test_finds_lines_with_the_keyword_in_own_notes_only(self):
        result = self.ask("메모에서 병원 찾아줘")
        self.assertEqual(result["intent"], "memo_search")
        self.assertIn("[메모] 내일 3시 병원", result["answer"])
        self.assertIn("[12월 20일 메모] 엄마 생신 병원 예약", result["answer"])
        self.assertNotIn("비밀", result["answer"])
        self.assertFalse(result["mutated"])

    def test_summarises_when_no_keyword(self):
        result = self.ask("메모에 뭐 적었지?")
        self.assertEqual(result["intent"], "memo_search")
        self.assertIn("메모: 내일 3시 병원 / 우유 사기 / 보고서 초안", result["answer"])
        self.assertIn("바탕화면 메모가 비어 있어요.", self.ask("내 메모 뭐 있어", user="carol")["answer"])

    def test_saving_a_memo_is_not_a_search(self):
        self.assertNotEqual(self.ask("우유 사기 메모해줘").get("intent"), "memo_search")
        self.assertNotEqual(self.ask("메모리 사용량 알려줘").get("intent"), "memo_search")

    def test_device_without_desk_read_is_refused_in_enforce_mode(self):
        pc_like = Caller(mode="enforce", principal="device", scopes=frozenset(PRESETS["pc"]) - {"desk:read"}, device_id="d")
        token = tool_permissions.set_caller(pc_like)
        try:
            answer = self.ask("메모에서 병원 찾아줘")["answer"]
        finally:
            tool_permissions.reset_caller(token)
        self.assertIn("desk:read", answer)
        self.assertNotIn("병원 예약", answer)


if __name__ == "__main__":
    unittest.main()
