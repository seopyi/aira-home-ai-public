from datetime import datetime, timedelta
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from tests.test_support import temporary_sqlite_database, ROOT
from apps.server import assistant_service as service, command_plan as plan, dialogue_state, local_actions, schedule_commands, local_language
from apps.server.nlp import date_parser
from aria_core.alarms import service as alarms
from aria_core.db import calendar as db, assistant_state
from aria_core.db.connection import atomic, get_conn
from fastapi.testclient import TestClient
from apps.server.main import app
from apps.server import api_router

NOW=datetime(2026,10,4,14)


class AssistantPlanTests(unittest.TestCase):
    def setUp(self):
        manager=temporary_sqlite_database();self.path=manager.__enter__();self.addCleanup(manager.__exit__,None,None,None)
        for module in (service,plan,local_actions,schedule_commands,local_language,date_parser,alarms,db,api_router):
            mock=patch.object(module,"now_local",return_value=NOW);mock.start();self.addCleanup(mock.stop)
        for mock in (patch.dict(os.environ,{"LOCAL_LLM_CHAT_MODEL":"","ARIA_ALLOW_PAID_AI":"false"}),patch.object(service,"ensure_proactive_alarms",return_value={})):
            mock.start();self.addCleanup(mock.stop)
        self.client=TestClient(app)

    def ask(self,text,**kwargs):return service.respond_to_user_text(text,**kwargs)
    def event(self,title="도서관",hour=9,user="default"):
        start=NOW.replace(day=5,hour=hour)
        return db.add_event(user,title,start.isoformat(),(start+timedelta(hours=1)).isoformat())
    def alarm(self,title="물 마시기",user="default",**kwargs):return db.add_alarm(user,"2026-10-05T07:00:00",title=title,delivery_mode="alarm",**kwargs)

    def test_three_actions_execute_all_and_undo_all(self):
        result=self.ask("내일 오후 3시 산책 일정 추가하고 모레 오후 4시 은행 일정 추가하고 우유 할일 추가해줘")
        self.assertTrue(result["mutated"],result)
        self.assertEqual({r["title"] for r in db.list_events()}, {"산책","은행"})
        self.assertEqual(len(db.list_tasks()),1)
        self.assertTrue(self.ask("방금 한 거 되돌려줘")["mutated"])
        self.assertEqual(db.list_events(),[]);self.assertEqual(db.list_tasks(),[]);self.assertEqual(db.list_alarms(),[])

    def test_missing_second_time_does_not_delete_first(self):
        identity=self.event()
        result=self.ask("도서관 일정 삭제하고 병원 일정 추가해줘")
        self.assertFalse(result["mutated"]);self.assertIsNotNone(db.get_event(identity))
        result=self.ask("모레 오후 3시")
        self.assertTrue(result["mutated"],result);self.assertIsNone(db.get_event(identity))
        self.assertEqual(db.list_events()[0]["title"],"병원")

    def test_second_write_error_rolls_back_first_and_context(self):
        identity=self.event()
        with patch.object(db,"add_task",side_effect=RuntimeError("injected storage error")):
            result=self.ask("도서관 일정 삭제하고 우유 할일 추가해줘")
        self.assertFalse(result["mutated"]);self.assertIsNotNone(db.get_event(identity))
        self.assertNotIn("default",plan._undo)
        self.assertEqual(len(db.list_alarms(event_id=identity)),2)

    def test_leaf_commits_rollback_in_shared_transaction(self):
        with self.assertRaises(RuntimeError):
            with atomic():
                db.add_task("default","앞 작업");self.event();raise RuntimeError("fail")
        self.assertEqual(db.list_events(),[]);self.assertEqual(db.list_tasks(),[]);self.assertEqual(db.list_alarms(),[])

    def test_caught_nested_failure_cannot_commit_outer_changes(self):
        with self.assertRaises(RuntimeError):
            with atomic():
                db.add_task("default","앞 작업")
                try:
                    with atomic():raise ValueError("nested failure")
                except ValueError:pass
        self.assertEqual(db.list_tasks(),[])

    def test_calendar_reminder_failure_rolls_back_parent_event(self):
        with patch.object(alarms,"create_or_update_alarm",side_effect=RuntimeError("alarm write failed")):
            with self.assertRaises(RuntimeError):self.event()
        self.assertEqual(db.list_events(),[]);self.assertEqual(db.list_alarms(),[])

    def test_free_condition_never_overridden_by_confirmation(self):
        self.event();self.assertFalse(self.ask("내일 오전 9시가 비어 있으면 산책 일정 추가해줘")["mutated"])
        self.ask("응");self.assertEqual(len(db.list_events()),1)

    def test_unknown_weather_condition_does_not_create(self):
        for phrase in ("내일 비가 안 오면 오전 9시 산책 일정 추가해줘","날씨가 좋으면 내일 9시 산책 일정 추가해줘"):
            self.assertFalse(self.ask(phrase)["mutated"])
        self.assertEqual(db.list_events(),[])

    def test_duplicate_tasks_in_one_plan_are_not_added_twice(self):
        result=self.ask("우유 사기 할일 추가하고 우유 사기 할일 추가해줘")
        self.assertTrue(result["mutated"]);self.assertEqual(len(db.list_tasks()),1)

    def test_absent_condition_does_not_duplicate_different_due_date(self):
        db.add_task("default","우유 사기",due_at="2026-10-05T18:00:00")
        result=self.ask("같은 할일이 없으면 모레 오후 6시 우유 사기 할일 추가해줘")
        self.assertFalse(result["mutated"],result);self.assertEqual(len(db.list_tasks()),1)

    def test_alarm_update_and_undo_keep_id_and_metadata(self):
        identity=self.alarm(reason="마셔야 함",priority=4)
        original=db.get_alarm(identity)
        self.assertTrue(self.ask("물 마시기 알람 모레 오전 8시로 바꿔줘")["mutated"])
        self.assertEqual(db.get_alarm(identity)["trigger_at"],"2026-10-06T08:00:00")
        self.assertTrue(self.ask("방금 바꾼 알람 되돌려줘")["mutated"])
        self.assertEqual(db.get_alarm(identity),original)

    def test_alarm_query_reference_survives_restart(self):
        identity=self.alarm();self.ask("알람 목록 보여줘");dialogue_state.clear_memory()
        self.assertTrue(self.ask("첫 번째 알람 삭제해줘")["mutated"]);self.assertIsNone(db.get_alarm(identity))

    def test_untyped_pointer_uses_latest_alarm_query_instead_of_calendar(self):
        event=self.event();alarm=self.alarm()
        self.ask("내일 일정 알려줘");self.ask("물 마시기 알람 목록 보여줘")
        self.assertTrue(self.ask("그거 지워줘")["mutated"])
        self.assertIsNone(db.get_alarm(alarm));self.assertIsNotNone(db.get_event(event))

    def test_latest_calendar_query_supersedes_alarm_pointer(self):
        event=self.event();alarm=self.alarm()
        self.ask("물 마시기 알람 목록 보여줘");self.ask("내일 일정 알려줘")
        self.assertTrue(self.ask("그거 지워줘")["mutated"])
        self.assertIsNone(db.get_event(event));self.assertIsNotNone(db.get_alarm(alarm))

    def test_new_task_can_be_deleted_by_pointer_after_alarm_query(self):
        alarm=self.alarm();self.ask("알람 목록 보여줘");self.ask("우유 사기 할일 추가해줘")
        self.assertTrue(self.ask("그거 지워줘")["mutated"])
        self.assertEqual(db.list_tasks(),[]);self.assertIsNotNone(db.get_alarm(alarm))

    def test_compound_pointer_choice_keeps_alarm_domain_after_restart(self):
        event=self.event();first=self.alarm();second=self.alarm("기상")
        self.ask("알람 목록 보여줘")
        result=self.ask("그거 삭제하고 우유 할일 추가해줘")
        self.assertFalse(result["mutated"],result)
        self.assertEqual(db.list_tasks(),[])
        dialogue_state.clear_memory()
        self.assertTrue(self.ask("기상")["mutated"])
        self.assertIsNone(db.get_alarm(second));self.assertIsNotNone(db.get_alarm(first))
        self.assertIsNotNone(db.get_event(event));self.assertEqual(db.list_tasks()[0]["title"],"우유")

    def test_completed_task_choice_can_reopen_one_after_restart(self):
        first=db.add_task("default","수건 세탁");second=db.add_task("default","이불 세탁")
        db.complete_task(first);db.complete_task(second)
        self.assertFalse(self.ask("세탁 할일 완료 취소해줘")["mutated"])
        dialogue_state.clear_memory()
        self.assertTrue(self.ask("이불 세탁")["mutated"])
        self.assertEqual([r["id"] for r in db.list_tasks()],[second])

    def test_unsupported_external_step_prevents_partial_changes(self):
        event=self.event()
        result=self.ask("도서관 일정 삭제하고 엄마한테 문자 보내줘")
        self.assertFalse(result["mutated"],result)
        self.assertIsNotNone(db.get_event(event))
        self.assertEqual(result["intent"],"unsupported_external_action")

    def test_sending_email_can_still_be_recorded_as_a_task(self):
        result=self.ask("이메일 보내기 할일 추가해줘")
        self.assertTrue(result["mutated"],result)
        self.assertEqual(len(db.list_tasks()),1)

    def test_one_character_task_title_survives_add_and_dependent_completion(self):
        result=self.ask("빵 할일 추가하고 그거 완료해줘")
        self.assertTrue(result["mutated"],result)
        rows=db.list_tasks(include_completed=True)
        self.assertEqual([(r["title"],r["is_completed"]) for r in rows],[("빵",1)])

    def test_empty_title_does_not_register_command_words_or_default_titles(self):
        for text in ("할일 추가해줘","내일 오후 3시 일정 추가해줘","할일 추가하고 내일 오후 3시 산책 일정 추가해줘"):
            with self.subTest(text=text):self.assertFalse(self.ask(text)["mutated"])
        self.assertEqual(db.list_tasks(),[]);self.assertEqual(db.list_events(),[])

    def test_last_entity_string_is_persisted(self):
        service._ctx_set(service._session_last_entity,"old","default","도서관")
        assistant_state.save("default",dialogue_state.snapshot("default"));dialogue_state.clear_memory()
        with dialogue_state.turn("default"):
            self.assertEqual(service._ctx_get(service._session_last_entity,"new","default"),"도서관")

    def test_deleted_last_reference_never_falls_back_to_older_domain(self):
        event=self.event();alarm=self.alarm()
        self.ask("물 마시기 알람 목록 보여줘");self.ask("내일 일정 알려줘");self.ask("그거 지워줘")
        self.assertFalse(self.ask("그거 지워줘")["mutated"])
        self.assertIsNotNone(db.get_alarm(alarm));self.assertIsNone(db.get_event(event))

    def test_unrelated_topic_requires_new_reference_query(self):
        event=self.event();self.ask("내일 일정 알려줘");self.ask("AI 토큰 비용 들어?")
        self.assertFalse(self.ask("그거 지워줘")["mutated"]);self.assertIsNotNone(db.get_event(event))

    def test_compound_pointer_uses_alarm_domain_before_another_task(self):
        event=self.event();alarm=self.alarm();self.ask("내일 일정 알려줘");self.ask("물 마시기 알람 목록 보여줘")
        result=self.ask("그거 지워줘 그리고 우유 할일 추가해줘")
        self.assertTrue(result["mutated"],result)
        self.assertIsNone(db.get_alarm(alarm));self.assertIsNotNone(db.get_event(event));self.assertEqual(len(db.list_tasks()),1)

    def test_task_add_then_complete_resolves_new_id_in_same_plan(self):
        self.event();self.alarm()
        result=self.ask("우유 할일 추가하고 그거 완료해줘")
        self.assertTrue(result["mutated"],result)
        tasks=db.list_tasks(include_completed=True)
        self.assertEqual(len(tasks),1);self.assertTrue(tasks[0]["is_completed"])
        self.assertEqual(len(db.list_events()),1)

    def test_event_add_then_move_resolves_new_id_in_same_plan(self):
        result=self.ask("내일 오후 3시 산책 일정 추가하고 그거 한 시간 미뤄줘")
        self.assertTrue(result["mutated"],result)
        self.assertEqual(db.list_events()[0]["start_at"],"2026-10-05T16:00:00")

    def test_failed_conditional_add_skips_dependent_completion(self):
        original=db.add_task("default","우유")
        result=self.ask("같은 할일이 없으면 우유 할일 추가하고 그거 완료해줘")
        self.assertFalse(result["mutated"],result)
        self.assertEqual(db.list_tasks()[0]["id"],original)

    def test_bulk_confirmation_checks_changed_versions(self):
        first=db.add_task("default","세탁");db.add_task("default","우유")
        self.assertFalse(self.ask("남은 할일 모두 완료해줘")["mutated"])
        db.update_task(first,title="수건 세탁")
        self.assertFalse(self.ask("응")["mutated"])
        self.assertFalse(any(r["is_completed"] for r in db.list_tasks(include_completed=True)))

    def test_same_target_twice_rejected_before_any_write(self):
        identity=self.event()
        self.assertFalse(self.ask("도서관 일정 삭제하고 도서관 일정 삭제해줘")["mutated"])
        self.assertIsNotNone(db.get_event(identity))

    def test_pending_selection_cannot_retarget_modified_row(self):
        first=self.alarm();self.alarm()
        self.ask("물 마시기 알람 삭제해줘");db.update_alarm(first,priority=5)
        self.assertFalse(self.ask("첫 번째 거")["mutated"]);self.assertEqual(len(db.list_alarms()),2)

    def test_undo_rejects_intervening_mobile_edit(self):
        identity=self.event();self.ask("도서관 일정 내일 오후 3시로 옮겨줘");db.update_event(identity,title="시립 도서관")
        self.assertFalse(self.ask("방금 바꾼 일정 되돌려줘")["mutated"])
        self.assertEqual(db.get_event(identity)["title"],"시립 도서관")

    def test_calendar_reference_rejects_mobile_edit_after_query(self):
        event=self.event();self.ask("내일 일정 알려줘");db.update_event(event,title="시립 도서관")
        self.assertFalse(self.ask("그거 삭제해줘")["mutated"])
        self.assertIsNotNone(db.get_event(event))

    def test_completed_task_query_reopen_and_delete(self):
        task=db.add_task("default","수건 세탁");db.complete_task(task)
        result=self.ask("완료한 할일 목록 보여줘")
        self.assertIn("수건 세탁",result["answer"]);self.assertFalse(result["mutated"])
        self.assertTrue(self.ask("수건 세탁 할일 완료 취소해줘")["mutated"])
        self.assertEqual(db.list_tasks()[0]["id"],task)
        db.complete_task(task)
        self.assertTrue(self.ask("완료한 수건 세탁 할일 삭제해줘")["mutated"])
        self.assertEqual(db.list_tasks(include_completed=True),[])

    def test_calendar_registration_does_not_duplicate_same_title_and_time(self):
        self.event()
        result=self.ask("내일 오전 9시 도서관 일정 추가해줘")
        self.assertFalse(result["mutated"]);self.assertEqual(len(db.list_events()),1)

    def test_polite_save_wish_keeps_local_semantic_path(self):
        proposal=local_language.Proposal("event_add","회식","")
        with patch.object(local_actions,"interpret",return_value=proposal):
            result=self.ask("금요일 오후 6시 회식이야. 일정에 남겨 놓으면 좋겠어")
        self.assertNotEqual(result["intent"],"plan_unsupported")

    def test_alarm_late_update_and_bulk_synonyms(self):
        alarm=self.alarm()
        self.assertTrue(self.ask("물 마시기 알람 모레 오전 8시로 늦춰줘")["mutated"])
        self.assertEqual(db.get_alarm(alarm)["trigger_at"],"2026-10-06T08:00:00")
        self.assertFalse(self.ask("모든 알람 싹 지워줘")["mutated"])
        self.assertTrue(self.ask("응")["mutated"]);self.assertEqual(db.list_alarms(),[])

    def test_linked_sound_alarm_stays_sound_after_event_edit(self):
        self.ask("내일 오후 3시 산책 일정 추가하고 30분 전에 소리 알람으로 알려줘")
        event=db.list_events()[0];db.update_event(event["id"],title="공원 산책",start_at="2026-10-05T16:00:00",end_at="2026-10-05T17:00:00")
        linked=next(a for a in db.list_alarms() if a["dedupe_key"]==f"schedule_reminder:{event['id']}:30m")
        self.assertEqual((linked["trigger_at"],linked["delivery_mode"]),("2026-10-05T15:30:00","alarm"))

    def test_custom_pre_alarm_is_preserved_after_event_edit(self):
        self.ask("내일 오후 3시 산책 일정 추가하고 15분 전에 소리 알람으로 알려줘")
        event=db.list_events()[0];db.update_event(event["id"],start_at="2026-10-05T16:00:00",end_at="2026-10-05T17:00:00")
        linked=[a for a in db.list_alarms() if a["dedupe_key"]==f"schedule_reminder:{event['id']}:15m"]
        self.assertEqual(len(linked),1);self.assertEqual((linked[0]["trigger_at"],linked[0]["delivery_mode"]),("2026-10-05T15:45:00","alarm"))

    def test_deleted_auto_alarm_does_not_reappear_on_sync_and_undo_restores(self):
        event=self.event();alarm=next(a for a in db.list_alarms() if a["dedupe_key"]==f"schedule_reminder:{event}:30m")
        self.assertTrue(self.ask("도서관 30분 전 알람 삭제해줘")["mutated"])
        alarms.sync_schedule_reminders_for_event(event)
        self.assertFalse(any(a["id"]==alarm["id"] for a in db.list_alarms()))
        self.assertTrue(self.ask("방금 삭제한 알람 되돌려줘")["mutated"])
        self.assertTrue(any(a["id"]==alarm["id"] for a in db.list_alarms()))

    def test_polite_alarm_wish_is_not_an_unsupported_condition(self):
        result=self.ask("내일 오전 7시에 깨워 줬으면 좋겠어")
        self.assertTrue(result["mutated"],result)

    def test_email_sending_todo_can_be_added_without_sending_email(self):
        result=self.ask("이메일 보내기 할일 추가해줘")
        self.assertTrue(result["mutated"],result);self.assertEqual(len(db.list_tasks()),1)

    def test_task_due_moves_linked_alarm_and_undo(self):
        task=db.add_task("default","세탁",due_at="2026-10-05T18:00:00")
        alarm=db.add_alarm("default","2026-10-05T17:30:00",title="세탁",task_id=task)
        self.ask("세탁 할일 기한 모레 오후 6시로 바꿔줘")
        self.assertEqual(db.get_alarm(alarm)["trigger_at"],"2026-10-06T17:30:00")
        self.ask("방금 변경한 할일 되돌려줘")
        self.assertEqual(db.get_alarm(alarm)["trigger_at"],"2026-10-05T17:30:00")

    def test_shared_session_does_not_leak_owner_pending(self):
        self.ask("내일 병원 일정 추가해줘",session_id="same")
        self.ask("오전 10시",user_id="guest",session_id="same")
        self.assertEqual(db.list_events(user_id="guest"),[])
        self.assertTrue(self.ask("오전 10시",session_id="new")["mutated"])

    def test_newer_owner_context_supersedes_old_session_alias(self):
        self.ask("내일 병원 일정 추가해줘",session_id="first")
        self.ask("모레 은행 일정 추가해줘",session_id="second")
        result=self.ask("오전 10시",session_id="first")
        self.assertTrue(result["mutated"],result)
        self.assertEqual(db.list_events()[0]["title"],"은행")
        self.assertEqual(db.list_events()[0]["start_at"],"2026-10-06T10:00:00")

    def test_place_confirmation_is_durable_and_owner_scoped(self):
        from aria_core.location import HomeLocation
        service._ctx_set(service._pending_place_resolution,"shared","default",{"origin_location":HomeLocation("집",37.5,127.,60,127),"candidates":[{"name":"도서관"}]})
        assistant_state.save("default",dialogue_state.snapshot("default"));dialogue_state.clear_memory()
        with dialogue_state.turn("guest"):
            self.assertIsNone(service._ctx_get(service._pending_place_resolution,"shared","guest"))
        with dialogue_state.turn("default"):
            restored=service._ctx_get(service._pending_place_resolution,"new","default")
            self.assertEqual(restored["origin_location"].address,"집")

    def test_new_process_restores_bulk_confirmation_and_undo(self):
        self.alarm();self.alarm("기상");self.assertFalse(self.ask("알람 모두 삭제해줘")["mutated"])
        code="""from tests.test_support import ROOT
from apps.server import assistant_service as service, command_plan
from datetime import datetime
from unittest.mock import patch
import json
with patch.object(command_plan,'now_local',return_value=datetime(2026,10,4,14)), patch.object(service,'ensure_proactive_alarms',return_value={}):
 print(json.dumps(service.respond_to_user_text('응'),ensure_ascii=False))
"""
        result=subprocess.run([sys.executable,"-c",code],cwd=ROOT,env=dict(os.environ),capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr);self.assertTrue(json.loads(result.stdout.splitlines()[-1])["mutated"])
        self.assertEqual(db.list_alarms(),[])
        dialogue_state.clear_memory();self.assertTrue(self.ask("방금 삭제한 알람 되돌려줘")["mutated"]);self.assertEqual(len(db.list_alarms()),2)

    def test_request_retry_after_restart_does_not_duplicate(self):
        first=self.ask("우유 할일 추가해줘",request_id="retry-1")
        dialogue_state.clear_memory();second=self.ask("우유 할일 추가해줘",request_id="retry-1")
        self.assertTrue(first["mutated"]);self.assertTrue(second["replayed"]);self.assertEqual(len(db.list_tasks()),1)
        conflict=self.ask("세탁 할일 추가해줘",request_id="retry-1")
        self.assertFalse(conflict["mutated"]);self.assertEqual(len(db.list_tasks()),1)

    def test_unfinished_request_is_not_reexecuted(self):
        assistant_state.claim_request("default","crash-1","우유 할일 추가해줘")
        result=self.ask("우유 할일 추가해줘",request_id="crash-1")
        self.assertFalse(result["mutated"]);self.assertEqual(db.list_tasks(),[])

    def test_invalid_request_ids_return_validation_error(self):
        for request_id in ("", "x"*161, {"invalid":True}):
            result=self.client.post("/server/assistant/respond",json={"user_text":"우유 할일 추가해줘","request_id":request_id})
            self.assertEqual(result.status_code,422)
        self.assertEqual(db.list_tasks(),[])

    def test_schedule_tool_error_is_reported_without_partial_delete(self):
        event=self.event()
        with patch.object(db,"_delete_event_reminders_safely",side_effect=RuntimeError("alarm delete failed")):
            result=self.ask("도서관 일정 삭제해줘")
        self.assertFalse(result["mutated"]);self.assertEqual(result["intent"],"local_tool_error")
        self.assertIsNotNone(db.get_event(event));self.assertEqual(len(db.list_alarms()),2)

    def test_expired_durable_confirmation_is_not_executed(self):
        self.alarm();self.ask("알람 모두 삭제해줘");dialogue_state.clear_memory()
        conn=get_conn();conn.execute("UPDATE assistant_dialogue SET expires_at = 0");conn.commit();conn.close()
        self.ask("응");self.assertEqual(len(db.list_alarms()),1)

    def test_malformed_saved_state_does_not_break_requests(self):
        assistant_state.save("default",{"plan._pending":{"nonsense":True}})
        self.assertFalse(self.ask("알람 목록 보여줘")["mutated"])

    def test_task_alarm_api_rejects_other_owner_and_updates_kst(self):
        task=db.add_task("guest","세탁");alarm=self.alarm(user="guest")
        for method,path,body in (("patch",f"/api/tasks/{task}/done",{}),("delete",f"/api/tasks/{task}",None),("patch",f"/api/alarms/{alarm}/triggered",{}),("delete",f"/api/alarms/{alarm}",None)):
            response=getattr(self.client,method)(path,**({"json":body} if body is not None else {}));self.assertEqual(response.status_code,404)
        response=self.client.patch(f"/api/alarms/{alarm}?user_id=guest",json={"trigger_at":"2026-10-06T00:00:00Z"})
        self.assertEqual(response.status_code,200);self.assertEqual(db.get_alarm(alarm)["trigger_at"],"2026-10-06T09:00:00")

    def test_explicit_year_colon_and_weekend(self):
        self.assertEqual(date_parser.parse_datetime("2027년 1월 2일 09:30",NOW),datetime(2027,1,2,9,30))
        self.assertEqual(date_parser.parse_datetime("2026-10-05T15:30",NOW),datetime(2026,10,5,15,30))
        start,end=date_parser.parse_date_range("이번 주말",NOW)
        self.assertEqual((start.isoformat(),end.isoformat()),("2026-10-03","2026-10-04"))
        self.assertEqual(date_parser.parse_date_range("다음 주말",NOW)[0].isoformat(),"2026-10-10")

    def test_destination_time_wins_over_mentioned_old_time(self):
        event=self.event()
        self.assertTrue(self.ask("도서관 일정 내일 오전 9시 대신 오전 10시로 바꿔줘")["mutated"])
        self.assertEqual(db.get_event(event)["start_at"],"2026-10-05T10:00:00")
        alarm=self.alarm()
        self.assertTrue(self.ask("물 마시기 알람 모레 오전 7시 말고 오전 8시로 바꿔줘")["mutated"])
        self.assertEqual(db.get_alarm(alarm)["trigger_at"],"2026-10-06T08:00:00")

    def test_two_unspecified_destination_clocks_need_clarification(self):
        event=self.event()
        self.assertFalse(self.ask("도서관 일정 내일 9시 10시 변경해줘")["mutated"])
        self.assertEqual(db.get_event(event)["start_at"],"2026-10-05T09:00:00")

    def test_paid_cloud_request_cannot_execute_plan(self):
        result=self.ask("유료 GPT로 내일 3시 산책 일정 추가하고 우유 할일 추가해줘")
        self.assertFalse(result["mutated"]);self.assertEqual(db.list_events(),[]);self.assertEqual(db.list_tasks(),[])


if __name__=="__main__":unittest.main()
