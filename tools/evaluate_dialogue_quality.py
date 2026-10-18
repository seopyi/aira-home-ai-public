"""State-based tests for free-form dialogue using a real local model and disposable DBs."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import statistics
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_support import temporary_sqlite_database
from apps.server import assistant_service as service, local_actions, local_language, schedule_commands, usage_service
from apps.server import command_plan
from apps.server.nlp import date_parser
from aria_core.db.calendar import add_event, add_task, list_events, list_tasks, list_alarms
from aria_core.db.finance import summary as finance_summary

NOW = datetime(2026, 10, 4, 14)
CASES = [
    ("future_query", ["앞으로 잡힌 약속 좀 보여 줘"], "query_future"),
    ("named_query", ["도서관 일정 언제야?"], "query_named"),
    ("negative_then_move", ["도서관 일정 삭제하지 말고 내일 오후 3시로 옮겨줘"], "moved_15"),
    ("natural_confirm", ["도서관 가는 건 없던 걸로 하자", "그래 그렇게 해"], "deleted_library"),
    ("correct_registration", ["모레 오전 9시에 병원 가야 돼. 챙겨 둬", "아니 오전 10시로", "응"], "added_hospital_10"),
    ("correct_alarm", ["모레 오전 7시에 물 마시라고 알려 줄래", "아니 오전 8시로", "응"], "alarm_8"),
    ("choice_by_name", ["세탁 할일은 목록에서 내려 줘", "이불 세탁"], "deleted_duvet"),
    ("task_pointer", ["남은 할일 좀 알려줘", "첫 번째 거 완료해 줘", "응"], "completed_first"),
    ("task_delete_undo", ["이불 세탁 할일 삭제해줘", "방금 삭제한 거 되돌려줘"], "restored_duvet"),
    ("switch_topic", ["모레 병원 가야 하니까 기억해 둬", "오늘 남은 할일 뭐야?"], "query_tasks"),
    ("quoted_command", ["도서관 일정 지워줘라고 말하면 되는 거야?"], "unchanged"),
    ("hypothetical", ["도서관 약속 없애는 게 좋을까 고민 중이야"], "unchanged"),
    ("ai_expense", ["오늘 유료 AI 구독료 2만원 썼어"], "finance_20000"),
    ("spoken_range", ["모레 오후 두 시부터 네 시까지 병원에 가야 해. 캘린더에 남겨 둬", "응"], "hospital_2_hours"),
    ("relative_shift", ["도서관 가는 시간 한 시간 늦춰 줘", "응"], "moved_10"),
    ("pending_other_topic", ["도서관 가는 건 없던 걸로 해", "오늘 할일 좀 알려줘", "응"], "unchanged"),
    ("narrow_day", ["이번 주 일요일 도서관 일정 알려줘"], "query_sunday"),
    ("missed_subject", ["모레 오전 9시쯤 약속 하나 잡아 줄래?"], "no_invented_title"),
    ("typo_ordinal", ["세탁 할일은 목록에서 내려 줘", "두번째꺼"], "deleted_second"),
    ("no_extra_memo", ["치과 약속 취소했으면 어떻게 되냐고 물어본 거야"], "unchanged"),
]


def check(kind, replies, events, tasks, alarms, expense):
    answer = str(replies[-1].get("answer") or "")
    library = [e for e in events if e["title"] == "도서관"]
    hospital = [e for e in events if e["title"] == "병원"]
    if kind == "query_future": return "도서관" in answer and "치과" in answer and not any(r.get("mutated") for r in replies)
    if kind == "query_named": return "도서관" in answer and "10월 5일" in answer and not any(r.get("mutated") for r in replies)
    if kind in {"moved_15", "moved_10"}: return bool(library) and library[0]["start_at"] == f"2026-10-05T{'15' if kind == 'moved_15' else '10'}:00:00"
    if kind == "deleted_library": return not library and len(events) == 1
    if kind == "added_hospital_10": return bool(hospital) and hospital[0]["start_at"] == "2026-10-06T10:00:00"
    if kind == "alarm_8": return any(a["trigger_at"] == "2026-10-06T08:00:00" for a in alarms) and not any(a["trigger_at"] == "2026-10-06T07:00:00" for a in alarms)
    if kind == "deleted_duvet": return not any(t["title"] == "이불 세탁" for t in tasks) and any(t["title"] == "수건 세탁" for t in tasks)
    if kind == "completed_first": return not any(t["title"] == "수건 세탁" and not t["is_completed"] for t in tasks)
    if kind == "restored_duvet": return all(r.get("mutated") for r in replies) and any(t["title"] == "이불 세탁" for t in tasks) and sum(t["title"] == "이불 세탁" for t in tasks) == 1
    if kind == "query_tasks": return "세탁" in answer and not hospital and not any(r.get("mutated") for r in replies)
    if kind == "unchanged": return len(events) == 2 and len(tasks) == 2 and not any(r.get("mutated") for r in replies)
    if kind == "finance_20000": return expense == 20000
    if kind == "hospital_2_hours": return bool(hospital) and hospital[0]["start_at"] == "2026-10-06T14:00:00" and hospital[0]["end_at"] == "2026-10-06T16:00:00"
    if kind == "query_sunday": return "10月" not in answer and "도서관" not in answer and not any(r.get("mutated") for r in replies) and "10월 4일" in answer
    if kind == "no_invented_title": return len(events) == 2 and len(tasks) == 2 and not any(r.get("mutated") for r in replies)
    if kind == "deleted_second": return not any(t["title"] == "이불 세탁" for t in tasks)
    return False


def main():
    parser = argparse.ArgumentParser(); parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(); results = []
    for name, turns, expectation in CASES:
        with temporary_sqlite_database(), patch.object(service, "ensure_proactive_alarms", return_value={}):
            mocks = [patch.object(module, "now_local", return_value=NOW) for module in (service, local_actions, local_language, schedule_commands, date_parser, command_plan)]
            for mock in mocks: mock.start()
            try:
                usage_service._SCHEMA_READY = False
                for store in (local_actions._pending, local_actions._recent_tasks, local_actions._task_undo, local_actions._recent_alarms, schedule_commands._pending, schedule_commands._recent, schedule_commands._undo, service._session_pending, service._pending_schedule_decision, service._session_last_entity): store.clear()
                for title, day, hour in (("도서관", 5, 9), ("치과", 6, 11)):
                    start = NOW.replace(day=day, hour=hour)
                    add_event("quality", title, start.isoformat(), (start + timedelta(hours=1)).isoformat())
                add_task("quality", "수건 세탁", due_at="2026-10-04T18:00:00")
                add_task("quality", "이불 세탁", due_at="2026-10-05T18:00:00")
                replies = []
                for text in turns:
                    begun = time.monotonic()
                    reply = service.respond_to_user_text(text, user_id="quality", session_id=f"voice-{len(replies)}")
                    replies.append({"text": text, "seconds": round(time.monotonic()-begun, 3), **{key:reply.get(key) for key in ("intent", "answer", "mutated", "handled", "error")}})
                events = list_events(user_id="quality"); tasks = list_tasks(user_id="quality", include_completed=True)
                expense = finance_summary(user_id="quality")["expense_krw"]
                passed = check(expectation, replies, events, tasks, list_alarms(user_id="quality"), expense)
                results.append({"case": name, "passed": passed, "replies": replies,
                                "events": [{k:e.get(k) for k in ("title", "start_at", "end_at")} for e in events],
                                "tasks": [{k:t.get(k) for k in ("title", "is_completed")} for t in tasks]})
                print(f"{'PASS' if passed else 'FAIL'} {name}: " + json.dumps(replies[-1], ensure_ascii=False), flush=True)
            finally:
                for mock in reversed(mocks): mock.stop()
    report={"total":len(results), "passed":sum(r["passed"] for r in results), "results":results}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")
    print(json.dumps({"total":report["total"],"passed":report["passed"]}))
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__": raise SystemExit(main())
