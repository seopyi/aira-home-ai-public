"""Run real model -> server -> disposable storage workflows; never user data."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.test_support import temporary_sqlite_database
from apps.server import assistant_service as service, local_actions, schedule_commands, usage_service
from aria_core.alarms.service import create_or_update_alarm
from aria_core.db.calendar import list_events, list_tasks, list_alarms, get_event


def main() -> int:
    replies = []
    with temporary_sqlite_database(), patch.object(service, "ensure_proactive_alarms", return_value={}):
        usage_service._SCHEMA_READY = False
        for store in (local_actions._pending, local_actions._recent_tasks, schedule_commands._pending,
                      schedule_commands._recent, schedule_commands._undo, service._session_pending,
                      service._pending_schedule_decision, service._session_last_entity):
            store.clear()

        def ask(text):
            started = time.monotonic()
            result = service.respond_to_user_text(text, user_id="workflow", session_id=f"voice-{len(replies)}")
            assert result.get("handled"), result
            replies.append({"text": text, "seconds": round(time.monotonic() - started, 3),
                           "intent": result.get("intent"), "answer": result.get("answer"), "mutated": result.get("mutated")})
            print(json.dumps(replies[-1], ensure_ascii=False), flush=True)
            return result

        # A conversational appointment must not become an unrelated task.
        assert not ask("내일 아홉 시쯤 도서관 가야 돼. 기억해 둘래?")["mutated"]
        assert list_events(user_id="workflow") == []
        assert ask("응")["mutated"]
        event = list_events(user_id="workflow")[0]
        assert event["title"] == "도서관" and event["start_at"][11:16] == "09:00"
        assert list_tasks(user_id="workflow") == []
        original_day = event["start_at"][:10]
        create_or_update_alarm(user_id="workflow", event_id=event["id"], trigger_at=event["start_at"],
            title="도서관", alarm_type="reminder", delivery_mode="alarm", dedupe_key=f"event_start_alarm:{event['id']}")
        assert "도서관" in ask("내일 일정 알려줘")["answer"]
        assert not ask("도서관은 오후 3시가 낫겠어. 그 시간으로 변경 부탁해")["mutated"]
        assert ask("응")["mutated"]
        moved = get_event(event["id"])
        assert moved["start_at"] == original_day + "T15:00:00"
        assert any(a["trigger_at"] == moved["start_at"] and a["delivery_mode"] == "alarm" for a in list_alarms(user_id="workflow", event_id=event["id"]))
        assert not ask("치과 일정 삭제하면 알람도 없어져? 설명만 해 줘")["mutated"]
        assert not ask("도서관 가는 건 없던 걸로 해")["mutated"]
        assert ask("응")["mutated"]
        assert get_event(event["id"]) is None
        assert list_alarms(user_id="workflow", event_id=event["id"]) == []
        assert ask("방금 지운 거 다시 살려 줘")["mutated"]
        assert len(list_events(user_id="workflow")) == 1

        assert not ask("택배 보내야 되는 것도 할일 목록에 같이 올려 둬")["mutated"]
        assert ask("응")["mutated"]
        assert list_tasks(user_id="workflow")[0]["title"] == "택배"
        assert not ask("택배 보냈으니까 완료로 바꿔 둬")["mutated"]
        assert ask("응")["mutated"]
        assert list_tasks(user_id="workflow") == []

        # Missing time remains pending across separate voice session IDs.
        assert not ask("내일 병원 가는 거 잊어버릴까 봐 그러는데 챙겨 둬")["mutated"]
        assert ask("오전 11시")["mutated"]
        assert any(e["title"] == "병원" and e["start_at"].endswith("T11:00:00") for e in list_events(user_id="workflow"))
        assert ask("내일 오전 7시에 깨워 줬으면 좋겠어")["mutated"]
        assert any(a["trigger_at"].endswith("T07:00:00") and a["delivery_mode"] == "alarm" for a in list_alarms(user_id="workflow"))
        usage = usage_service.get_usage_dashboard_data()["summary"]
        assert usage["total_krw"] == 0 and usage["gpt_krw"] == 0, usage
    print(json.dumps({"passed": True, "turns": len(replies), "paid_ai_cost_krw": 0, "results": replies}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
