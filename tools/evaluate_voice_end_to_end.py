"""Synthetic local STT -> voice text gate -> real assistant -> disposable DB.

No microphone, speaker, host control, live records or paid service is used.
Pass counts apply to these fixtures, not the owner's actual voice accuracy.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch

import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "apps/pc-assistant"), str(ROOT)]
from tests.test_support import temporary_sqlite_database
import local_stt
import local_tts
import voice_assistant as voice
from apps.server import assistant_service as service, local_actions, local_language, schedule_commands, command_plan, daily_plan_conversation
from apps.server.nlp import date_parser
from aria_core import local_ai
from aria_core.db import daily_plan
from aria_core.db.calendar import add_event, add_task, list_events, list_tasks, list_alarms
from audio_input import resample_audio

NOW = datetime(2026, 11, 5, 18)
USER = "synthetic-voice-audit"
CASES = [
    ("event", ["아리아 내일 오전 아홉 시에 도서관 일정 등록해 줘"], "event_9"),
    ("missing_time", ["아리아 내일 병원 일정 등록해 줘", "오전 열 시"], "hospital_10"),
    ("conflict_confirmation", ["아리아 내일 도서관 일정 등록해 줘", "오전 아홉 시", "응"], "conflict"),
    ("cancel_pending", ["아리아 내일 병원 일정 등록해 줘", "취소"], "cancel"),
    ("correct_time", ["아리아 내일 오전 아홉 시에 도서관 일정 등록해 줘", "아니 오전 열 시로", "응"], "event_10"),
    ("tomorrow_checklist", ["아리아 내일 할 일로 책 반납이랑 과제 제출 적어 줘", "내일 할 일로 책 반납 그리고 과제 제출 적어줘", "내일 할 일 좀 알려 줘"], "checklist"),
    ("spoken_choice", ["아리아 세탁 할일은 목록에서 내려 줘", "두 번째 거"], "choice"),
    ("wake_alarm", ["아리아 내일 아침 일곱 시에 깨워 줘"], "alarm"),
    ("listening_complaint", ["아리아 대답 안 하잖아"], "listening"),
]


def check(kind, replies):
    events = list_events(user_id=USER)
    tasks = list_tasks(user_id=USER)
    alarms = list_alarms(user_id=USER)
    if kind.startswith("event_"):
        return len(events) == 1 and events[0]["title"] == "도서관" and events[0]["start_at"] == f"2026-11-06T{kind[-2:] if kind.endswith('10') else '09'}:00:00"
    if kind == "hospital_10":
        return len(events) == 1 and events[0]["title"] == "병원" and events[0]["start_at"] == "2026-11-06T10:00:00"
    if kind == "conflict":
        return len(events) == 2 and any(row["title"] == "도서관" for row in events) and replies[-1].get("mutated")
    if kind == "cancel":
        return not events and not alarms and not replies[-1].get("mutated")
    if kind == "checklist":
        rows = daily_plan.list_items(USER, "2026-11-06")
        return not replies[0].get("mutated") and "아직 저장하지 않았" in replies[0].get("answer", "") and [row["title"] for row in rows] == ["책 반납", "과제 제출"] and "과제 제출" in replies[-1].get("answer", "")
    if kind == "choice":
        return [row["title"] for row in tasks] == ["수건 세탁"] and len(list_tasks(user_id="isolated-guest")) == 1
    if kind == "alarm":
        return len(alarms) == 1 and alarms[0]["trigger_at"] == "2026-11-06T07:00:00"
    return kind == "listening" and replies[-1].get("intent") == "conversation_listening" and not events and not tasks and not alarms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not local_ai.model_name():
        parser.error("Set LOCAL_LLM_CHAT_MODEL to the installed runtime command model")
    local_stt.preload()
    results = []
    with tempfile.TemporaryDirectory(prefix="aria-synthetic-voice-audit-") as folder:
        for name, phrases, expectation in CASES:
            with temporary_sqlite_database(), ExitStack() as stack:
                for module in (service, local_actions, local_language, schedule_commands, command_plan, daily_plan_conversation, daily_plan, date_parser):
                    stack.enter_context(patch.object(module, "now_local", return_value=NOW))
                stack.enter_context(patch.object(service, "ensure_proactive_alarms", return_value={}))
                if name == "conflict_confirmation":
                    add_event(USER, "회의", "2026-11-06T09:00:00", "2026-11-06T10:00:00")
                if name == "spoken_choice":
                    add_task(USER, "수건 세탁")
                    add_task(USER, "이불 세탁")
                    add_task("isolated-guest", "이불 세탁")
                replies = []
                for index, phrase in enumerate(phrases):
                    pcm, rate = local_tts._synth_macos_pcm(phrase)
                    path = Path(folder) / f"{name}-{index}.wav"
                    sf.write(path, resample_audio(pcm, rate, 16000), 16000)
                    started = time.monotonic()
                    transcript = local_stt.transcribe(path) or ""
                    text = voice._normalize_domain_text(transcript)
                    stt_seconds = time.monotonic() - started
                    reply = service.respond_to_user_text(transcript, user_id=USER, session_id=f"{name}-{index}") if voice._is_valid_user_text(text) else {"handled": False, "intent": "voice_text_rejected"}
                    replies.append({"spoken": phrase, "transcript": transcript, "stt_seconds": round(stt_seconds, 3),
                                    "total_seconds": round(time.monotonic() - started, 3),
                                    **{key: reply.get(key) for key in ("intent", "answer", "mutated", "handled")}})
                result = {"case": name, "passed": bool(check(expectation, replies)), "turns": replies}
                results.append(result)
                print(json.dumps(result, ensure_ascii=False), flush=True)
    report = {"fixture": "macOS Yuna synthetic Korean, real local STT and assistant, temporary SQLite per case",
              "command_model": local_ai.model_name(), "physical_voice_verified": False,
              "total": len(results), "passed": sum(row["passed"] for row in results), "results": results}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0 if report["total"] == report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
