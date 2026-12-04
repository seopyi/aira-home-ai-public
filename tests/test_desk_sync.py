import unittest
from datetime import datetime
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths, temporary_sqlite_database
ensure_test_import_paths()

from fastapi.testclient import TestClient
from apps.server.main import app
from aria_core.db import desk_sync

NOW = datetime(2026, 12, 4, 22, 30)
ID = "11111111-2222-3333-4444-555555555555"
OTHER = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


class DeskSyncTests(unittest.TestCase):
    def setUp(self):
        db = temporary_sqlite_database()
        db.__enter__(); self.addCleanup(db.__exit__, None, None, None)
        mocked = patch.object(desk_sync, "now_local", return_value=NOW)
        mocked.start(); self.addCleanup(mocked.stop)
        self.client = TestClient(app)

    def put_note(self, key, body, base, user="alice"):
        return self.client.put(f"/api/notes/{key}", json={"user_id": user, "body": body, "base_version": base})

    def put_sub(self, identity=ID, user="alice", **fields):
        return self.client.put(f"/api/subscriptions/{identity}", json={"user_id": user, **fields})

    # ── notes ──

    def test_note_is_saved_and_listed_with_a_growing_version(self):
        first = self.put_note("memo", "장 보기", 0)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json(), {"key": "memo", "body": "장 보기", "version": 1, "updated_at": "2026-12-04T22:30:00"})
        self.assertEqual(self.put_note("memo", "장 보기\n세탁", 1).json()["version"], 2)
        self.assertEqual(self.put_note("date:2026-12-25", "선물", 0).json()["version"], 1)
        listed = self.client.get("/api/notes", params={"user_id": "alice"}).json()["notes"]
        self.assertEqual([(n["key"], n["body"], n["version"]) for n in listed],
                         [("date:2026-12-25", "선물", 1), ("memo", "장 보기\n세탁", 2)])

    def test_saving_over_a_version_someone_else_replaced_is_refused_with_the_stored_note(self):
        self.put_note("memo", "PC에서 적음", 0)
        self.put_note("memo", "폰에서 고침", 1)
        late = self.put_note("memo", "PC에서 다시 적음", 1)
        self.assertEqual(late.status_code, 409)
        self.assertEqual(late.json()["current"]["body"], "폰에서 고침")
        self.assertEqual(late.json()["current"]["version"], 2)
        # The losing device merges and saves on top of what it was shown.
        self.assertEqual(self.put_note("memo", "폰에서 고침\nPC에서 다시 적음", 2).json()["version"], 3)

    def test_first_save_from_two_devices_cannot_both_win(self):
        self.assertEqual(self.put_note("memo", "PC", 0).status_code, 200)
        clash = self.put_note("memo", "폰", 0)
        self.assertEqual(clash.status_code, 409)
        self.assertEqual(clash.json()["current"]["body"], "PC")

    def test_resending_the_same_text_is_harmless_whatever_version_the_device_holds(self):
        self.put_note("memo", "같은 글", 0)
        again = self.put_note("memo", "같은 글", 0)
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()["version"], 1)

    def test_emptied_note_stays_listed_so_other_devices_clear_theirs(self):
        self.put_note("date:2026-12-25", "선물", 0)
        self.assertEqual(self.put_note("date:2026-12-25", "", 1).json()["version"], 2)
        self.assertEqual(self.client.get("/api/notes", params={"user_id": "alice"}).json()["notes"][0]["body"], "")

    def test_note_names_dates_and_sizes_are_checked(self):
        for key in ("other", "date:2026-13-40", "date:2026-12-4", "memo2", "date:"):
            with self.subTest(key=key):
                self.assertEqual(self.put_note(key, "x", 0).status_code, 422)
        self.assertEqual(self.put_note("memo", "가" * 10_000, 0).status_code, 200)
        self.assertEqual(self.put_note("memo", "가" * 10_001, 1).status_code, 422)
        self.assertEqual(self.client.put("/api/notes/memo", json={"user_id": "alice", "body": "x", "base_version": -1}).status_code, 422)
        self.assertEqual(self.client.put("/api/notes/memo", json={"user_id": "alice", "body": "x"}).status_code, 422)

    def test_notes_belong_to_one_user(self):
        self.put_note("memo", "앨리스 것", 0)
        self.assertEqual(self.client.get("/api/notes", params={"user_id": "bob"}).json()["notes"], [])
        self.assertEqual(self.put_note("memo", "밥 것", 0, user="bob").json()["version"], 1)
        self.assertEqual(self.client.get("/api/notes", params={"user_id": "alice"}).json()["notes"][0]["body"], "앨리스 것")

    # ── subscriptions ──

    def test_desktop_saves_a_full_subscription(self):
        saved = self.put_sub(name=" 넷플릭스 ", amount=17000, currency="KRW", cycle="month", anchor="2026-12-15", active=True)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json(), {
            "id": ID, "name": "넷플릭스", "amount": 17000.0, "currency": "KRW", "cycle": "month", "anchor": "2026-12-15",
            "billing_day": 15, "active": True, "note": "", "updated_at": "2026-12-04T22:30:00"})
        self.assertEqual(self.client.get("/api/subscriptions", params={"user_id": "alice"}).json()["items"], [saved.json()])

    def test_phone_saves_only_what_it_knows_and_keeps_what_the_desktop_wrote(self):
        self.put_sub(name="Claude", amount=20, currency="USD", cycle="year", anchor="2026-03-10", active=False)
        changed = self.put_sub(name="Claude Pro", amount=22, billing_day=10, note="회사 카드").json()
        self.assertEqual((changed["name"], changed["amount"], changed["note"]), ("Claude Pro", 22.0, "회사 카드"))
        self.assertEqual((changed["currency"], changed["cycle"], changed["anchor"], changed["active"]), ("USD", "year", "2026-03-10", False))

    def test_phone_billing_day_becomes_a_date_and_can_be_cleared(self):
        created = self.put_sub(name="유튜브", amount=14900, billing_day=31).json()
        self.assertEqual((created["anchor"], created["billing_day"], created["currency"], created["cycle"], created["active"]),
                         ("2026-12-31", 31, "KRW", "month", True))
        self.assertEqual(self.put_sub(billing_day=5).json()["anchor"], "2026-12-05")
        cleared = self.put_sub(billing_day=None).json()
        self.assertEqual((cleared["anchor"], cleared["billing_day"]), (None, None))
        self.put_sub(OTHER, name="연간", amount=1, cycle="year", anchor="2026-02-10")
        self.assertEqual(self.put_sub(OTHER, billing_day=31).json()["anchor"], "2026-02-28")

    def test_saving_twice_with_the_same_id_does_not_duplicate(self):
        for _ in range(2):
            self.put_sub(name="멜론", amount=10900)
        self.assertEqual(len(self.client.get("/api/subscriptions", params={"user_id": "alice"}).json()["items"]), 1)

    def test_capital_and_small_letter_ids_are_the_same_subscription(self):
        self.put_sub(OTHER, name="바탕화면에서 등록", amount=1000)
        renamed = self.put_sub(OTHER.upper(), name="폰에서 고침").json()
        self.assertEqual((renamed["id"], renamed["name"], renamed["amount"]), (OTHER, "폰에서 고침", 1000.0))
        self.assertEqual(len(self.client.get("/api/subscriptions", params={"user_id": "alice"}).json()["items"]), 1)
        self.client.delete(f"/api/subscriptions/{OTHER.upper()}", params={"user_id": "alice"})
        self.assertEqual(self.client.get("/api/subscriptions", params={"user_id": "alice"}).json()["items"], [])

    def test_subscription_values_are_checked(self):
        bad = [dict(amount=1), dict(name=" ", amount=1), dict(name="가" * 61, amount=1), dict(name="a", amount=-1),
               dict(name="a", amount=1_000_000_001), dict(name="a", amount=1, currency="BTC"), dict(name="a", amount=1, cycle="week"),
               dict(name="a", amount=1, anchor="2026-02-30"), dict(name="a", amount=1, anchor="내일"), dict(name="a", amount=1, billing_day=0),
               dict(name="a", amount=1, billing_day=32), dict(name="a", amount=1, note="가" * 201), dict(name="두\n줄", amount=1)]
        for fields in bad:
            with self.subTest(fields=fields):
                self.assertEqual(self.put_sub(**fields).status_code, 422)
        self.assertEqual(self.client.put("/api/subscriptions/not-a-uuid", json={"user_id": "alice", "name": "a", "amount": 1}).status_code, 422)
        self.assertEqual(self.client.get("/api/subscriptions", params={"user_id": "alice"}).json()["items"], [])

    def test_subscriptions_belong_to_one_user_and_delete_is_repeatable(self):
        self.put_sub(name="앨리스 것", amount=1)
        self.assertEqual(self.client.get("/api/subscriptions", params={"user_id": "bob"}).json()["items"], [])
        self.assertEqual(self.client.delete(f"/api/subscriptions/{ID}", params={"user_id": "bob"}).json(), {"ok": True})
        self.assertEqual(len(self.client.get("/api/subscriptions", params={"user_id": "alice"}).json()["items"]), 1)
        # The same id under another user is a separate row.
        self.assertEqual(self.put_sub(user="bob", name="밥 것", amount=2).json()["name"], "밥 것")
        self.assertEqual(self.client.get("/api/subscriptions", params={"user_id": "alice"}).json()["items"][0]["name"], "앨리스 것")
        for _ in range(2):
            self.assertEqual(self.client.delete(f"/api/subscriptions/{ID}", params={"user_id": "alice"}).json(), {"ok": True})
        self.assertEqual(self.client.get("/api/subscriptions", params={"user_id": "alice"}).json()["items"], [])

    def test_subscription_count_is_limited(self):
        with patch.object(desk_sync, "SUBSCRIPTION_LIMIT", 2):
            self.assertEqual(self.put_sub("00000000-0000-0000-0000-000000000001", name="a", amount=1).status_code, 200)
            self.assertEqual(self.put_sub("00000000-0000-0000-0000-000000000002", name="b", amount=1).status_code, 200)
            self.assertEqual(self.put_sub("00000000-0000-0000-0000-000000000003", name="c", amount=1).status_code, 422)
            self.assertEqual(self.put_sub("00000000-0000-0000-0000-000000000002", name="b2", amount=1).status_code, 200)


if __name__ == "__main__":
    unittest.main()
