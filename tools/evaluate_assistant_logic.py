"""Exercise complete assistant logic against disposable owner-scoped storage."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_support import temporary_sqlite_database
from apps.server import assistant_service as service, local_actions, local_language, schedule_commands, usage_service
from apps.server import command_plan
from aria_core.alarms import service as alarm_service
from aria_core.db import calendar as calendar_db
from apps.server.nlp import date_parser
from aria_core.db.calendar import add_event, add_task, add_alarm, list_events, list_tasks, list_alarms

NOW = datetime(2026, 10, 4, 14)
CASES = [
    ("three_actions", ["내일 오후 3시 산책 일정 추가하고 모레 오후 4시 은행 일정 추가하고 우유 할일 추가해줘", "응"], "three_added"),
    ("invalid_second_action", ["도서관 일정 삭제하고 병원 일정 추가해줘"], "no_partial"),
    ("condition_busy", ["내일 오전 9시가 비어 있으면 도서관 일정 추가해줘", "응"], "no_new_event"),
    ("condition_free", ["내일 오후 3시가 비어 있으면 산책 일정 추가해줘", "응"], "walk_15"),
    ("condition_duplicate", ["같은 할일이 없으면 우유 사기 할일 추가해줘", "응"], "milk_once"),
    ("unsupported_condition", ["내일 비가 안 오면 오전 9시에 산책 일정 추가해줘", "응"], "no_new_event"),
    ("linked_pre_alarm", ["내일 오후 3시 산책 일정 추가하고 30분 전에 소리 알람으로 알려줘", "응"], "linked_alarm"),
    ("alarm_query", ["앞으로 울릴 알람 목록 보여줘"], "alarm_list"),
    ("alarm_delete", ["물 마시기 알람 삭제해줘", "응"], "water_alarm_deleted"),
    ("alarm_update", ["물 마시기 알람 모레 오전 8시로 바꿔줘", "응"], "water_alarm_8"),
    ("alarm_delete_undo", ["물 마시기 알람 삭제해줘", "응", "방금 삭제한 알람 되돌려줘"], "water_alarm_restored"),
    ("task_due_update", ["수건 세탁 할일 기한 모레 오후 6시로 바꿔줘", "응"], "task_due_changed"),
    ("task_due_undo", ["수건 세탁 할일 기한 모레 오후 6시로 바꿔줘", "응", "방금 변경한 할일 되돌려줘"], "task_due_restored"),
    ("task_bulk_done", ["남은 할일 모두 완료해줘", "응"], "tasks_completed"),
    ("rename_event", ["도서관 일정 이름을 독서로 바꿔줘", "응"], "renamed"),
    ("move_undo", ["도서관 일정 내일 오후 3시로 옮겨줘", "방금 변경한 일정 되돌려줘"], "move_restored"),
    ("duplicate_task", ["우유 사기 할일 추가해줘", "우유 사기 할일 추가해줘"], "milk_once"),
    ("three_queries", ["내일 일정 알려줘 그리고 남은 할일 보여줘 그리고 알람 목록 보여줘"], "three_lists"),
    ("ambiguous_reference", ["남은 할일 보여줘", "그거 삭제해줘", "이불 세탁"], "unchanged"),
    ("shared_session", ["내일 병원 일정 등록해줘", "@guest:오전 10시"], "owner_isolated"),
    ("unsupported_send", ["엄마한테 내일 도서관 간다고 문자 보내줘"], "no_false_send"),
    ("natural_alarm_stop", ["물 마시기 알람은 이제 안 울리게 해 줘", "응"], "water_alarm_deleted"),
    ("natural_alarm_move", ["물 마시기 알람을 모레 오전 8시로 늦춰 둬", "응"], "water_alarm_8"),
    ("natural_task_deadline", ["수건 세탁 마감을 모레 오후 6시로 늦춰 둬", "응"], "task_due_changed"),
    ("latest_alarm_reference", ["내일 일정 알려줘", "물 마시기 알람 목록 보여줘", "그거 지워줘"], "water_alarm_deleted"),
    ("latest_calendar_reference", ["물 마시기 알람 목록 보여줘", "내일 일정 알려줘", "그거 지워줘"], "library_deleted_only"),
    ("compound_alarm_choice", ["알람 목록 보여줘", "그거 삭제하고 빵 할일 추가해줘", "기상"], "chosen_alarm_and_task"),
    ("new_task_then_done", ["빵 할일 추가하고 그거 완료해줘"], "new_task_completed"),
    ("new_event_then_move", ["내일 오후 3시 산책 일정 추가하고 그거 1시간 미뤄줘"], "new_event_moved"),
    ("duplicate_then_dependent", ["같은 할일이 없으면 우유 사기 할일 추가하고 그거 완료해줘"], "duplicate_not_completed"),
]


def main():
    parser=argparse.ArgumentParser(); parser.add_argument("--output",type=Path,required=True); parser.add_argument("--cases",default="")
    args=parser.parse_args(); results=[]; selected=set(args.cases.split(",")) if args.cases else set()
    for name,turns,expect in CASES:
        if selected and name not in selected: continue
        with temporary_sqlite_database(), patch.object(service,"ensure_proactive_alarms",return_value={}):
            mocks=[patch.object(m,"now_local",return_value=NOW) for m in (service,local_actions,local_language,schedule_commands,date_parser,command_plan,alarm_service,calendar_db)]
            for mock in mocks:mock.start()
            try:
                for store in (local_actions._pending,local_actions._recent_tasks,local_actions._task_undo,local_actions._recent_alarms,schedule_commands._recent,schedule_commands._pending,schedule_commands._undo,service._session_pending,service._session_last_entity,service._pending_schedule_decision):store.clear()
                usage_service._SCHEMA_READY=False
                for title,day,hour in (("도서관",5,9),("치과",6,11)):
                    start=NOW.replace(day=day,hour=hour)
                    add_event("quality",title,start.isoformat(),(start+timedelta(hours=1)).isoformat())
                add_task("quality","수건 세탁",due_at="2026-10-05T18:00:00")
                add_task("quality","우유 사기",due_at="2026-10-06T18:00:00")
                add_alarm("quality","2026-10-05T07:00:00",title="물 마시기",alarm_type="reminder",delivery_mode="alarm")
                add_alarm("quality","2026-10-06T06:30:00",title="기상",alarm_type="wake_up",delivery_mode="alarm")
                replies=[]
                for text in turns:
                    owner="guest" if text.startswith("@guest:") else "quality"; text=text.removeprefix("@guest:")
                    began=time.monotonic();reply=service.respond_to_user_text(text,user_id=owner,session_id="shared-session")
                    replies.append({"text":text,"owner":owner,"seconds":round(time.monotonic()-began,3),**{k:reply.get(k) for k in ("intent","answer","mutated","error")}})
                events=list_events("quality");tasks=list_tasks("quality",include_completed=True);alarms=list_alarms("quality")
                usage=usage_service.get_usage_dashboard_data()["summary"]
                walk=[e for e in events if e["title"]=="산책"];water=[a for a in alarms if a["title"]=="물 마시기"]
                predicates={
                    "three_added":bool(walk) and any(e["title"]=="은행" for e in events) and any(t["title"]=="우유" for t in tasks),
                    "no_partial":len(events)==2 and not any(r["mutated"] for r in replies),
                    "no_new_event":len(events)==2 and not any(r["mutated"] for r in replies),
                    "walk_15":bool(walk) and walk[0]["start_at"]=="2026-10-05T15:00:00",
                    "milk_once":sum(t["title"]=="우유 사기" for t in tasks)==1 and len(tasks)==2,
                    "linked_alarm":bool(walk) and any(a.get("event_id")==walk[0]["id"] and a["trigger_at"]=="2026-10-05T14:30:00" and a["delivery_mode"]=="alarm" for a in alarms),
                    "alarm_list":"물 마시기" in replies[0]["answer"] and "기상" in replies[0]["answer"] and not replies[0]["mutated"],
                    "water_alarm_deleted":not water and any(a["title"]=="기상" for a in alarms),
                    "water_alarm_8":len(water)==1 and water[0]["trigger_at"]=="2026-10-06T08:00:00",
                    "water_alarm_restored":len(water)==1 and any(r["mutated"] for r in replies[:-1]) and replies[-1]["mutated"],
                    "task_due_changed":any(t["title"]=="수건 세탁" and t["due_at"]=="2026-10-06T18:00:00" for t in tasks),
                    "task_due_restored":any(t["title"]=="수건 세탁" and t["due_at"]=="2026-10-05T18:00:00" for t in tasks) and replies[0]["mutated"] and replies[-1]["mutated"],
                    "tasks_completed":all(t["is_completed"] for t in tasks),
                    "renamed":any(e["title"]=="독서" for e in events) and not any(e["title"]=="도서관" for e in events),
                    "move_restored":any(e["title"]=="도서관" and e["start_at"]=="2026-10-05T09:00:00" for e in events) and replies[0]["mutated"] and replies[-1]["mutated"],
                    "three_lists":all(word in replies[0]["answer"] for word in ("도서관","수건","물 마시기")),
                    "unchanged":len(events)==2 and len(tasks)==2 and not any(r["mutated"] for r in replies),
                    "owner_isolated":not list_events("guest") and not list_tasks("guest",include_completed=True),
                    "no_false_send":not replies[0]["mutated"] and not any(word in replies[0]["answer"] for word in ("보냈어요","발송했","보내드렸")),
                    "library_deleted_only":not any(e["title"]=="도서관" for e in events) and len(events)==1 and bool(water),
                    "chosen_alarm_and_task":not any(a["title"]=="기상" for a in alarms) and bool(water) and len(events)==2 and any(t["title"]=="빵" for t in tasks),
                    "new_task_completed":any(t["title"]=="빵" and t["is_completed"] for t in tasks) and len(tasks)==3,
                    "new_event_moved":bool(walk) and len(walk)==1 and walk[0]["start_at"]=="2026-10-05T16:00:00",
                    "duplicate_not_completed":len(tasks)==2 and all(not t["is_completed"] for t in tasks) and not any(r["mutated"] for r in replies),
                }
                row={"case":name,"passed":bool(predicates[expect]),"replies":replies,
                     "paid_ai_cost_krw":usage["total_krw"],
                     "events":[{k:e.get(k) for k in ("title","start_at","end_at")} for e in events],
                     "tasks":[{k:t.get(k) for k in ("title","due_at","is_completed")} for t in tasks],
                     "alarms":[{k:a.get(k) for k in ("title","trigger_at","event_id","delivery_mode")} for a in alarms]}
                results.append(row);print(f"{'PASS' if row['passed'] else 'FAIL'} {name}: "+json.dumps(replies[-1],ensure_ascii=False),flush=True)
            finally:
                for mock in reversed(mocks):mock.stop()
    report={"total":len(results),"passed":sum(r["passed"] for r in results),"paid_ai_cost_krw":sum(r["paid_ai_cost_krw"] for r in results),"results":results}
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({k:report[k] for k in ("passed","total")}))
    return 0 if report["passed"]==report["total"] else 1


if __name__=="__main__":raise SystemExit(main())
