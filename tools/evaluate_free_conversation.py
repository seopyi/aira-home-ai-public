"""Synthetic casual-dialogue checks through the real service and local model.

Every case gets a disposable SQLite DB. Automatic checks catch regressions and
grounding mistakes; their pass rate is NOT a measure of human conversation quality
or microphone/STT accuracy. Read the recorded responses against human_review too.

Example:
    LOCAL_LLM_CHAT_MODEL=qwen3.5:4b python tools/evaluate_free_conversation.py \
        --output /tmp/aria-free-conversation.json
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import datetime, timedelta
import importlib
import json
from pathlib import Path
import re
import statistics
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.test_support import temporary_sqlite_database  # noqa: E402
from apps.server import assistant_service as service, dialogue_state, usage_service  # noqa: E402
from aria_core import ai_policy, local_ai  # noqa: E402
from aria_core.db import calendar, chat_history, goals, sleep_log, user_memory  # noqa: E402
from aria_core.db.connection import get_conn  # noqa: E402

NOW = datetime(2026, 10, 23, 18, 0)
USER = "free-conversation-evaluation"
DEFAULT_CASES = ROOT / "tests" / "fixtures" / "free_conversation_cases.json"
BUSINESS_TABLES = (
    "events", "tasks", "alarms", "tracked_goals", "goal_checkins", "sleep_logs",
    "wake_logs", "water_logs", "exercise_logs", "meal_logs", "weight_logs",
    "journal_entries", "finance_entries", "finance_card_bills", "user_memory",
)
BAD_ANSWER = re.compile(
    r"확인할 일정·할일·알람 이름을 알려|일반 대화용 로컬 모델이 설정되지|"
    r"로컬 모델을 확인해|잠시 후 다시 말씀해|요청 결과를 확인하지 못|"
    r"로컬 모델.{0,12}(?:실패|사용할 수 없)|<think>|</think>|<!--|"
    r'"(?:intent|subject|reply)"\s*:'
)


def load_cases(path: Path) -> list[dict]:
    cases = json.loads(path.read_text())
    seen = set()
    for case in cases:
        identity = case["id"]
        if identity in seen or not case.get("turns") or not case.get("human_review"):
            raise ValueError(f"Invalid or duplicate case: {identity}")
        seen.add(identity)
        for pattern in case.get("forbidden_regex", []):
            re.compile(pattern)
    return cases


def business_snapshot() -> dict[str, list]:
    """Include real writes even when a handler incorrectly reports mutated=False."""
    conn = get_conn()
    try:
        existing = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {
            table: sorted([tuple(row) for row in conn.execute(f'SELECT * FROM "{table}"')], key=repr)
            for table in BUSINESS_TABLES if table in existing
        }
    finally:
        conn.close()


def logged_cost() -> dict[str, float]:
    conn = get_conn()
    try:
        row = conn.execute("SELECT COALESCE(SUM(krw), 0), COALESCE(SUM(usd), 0) FROM api_usage_logs").fetchone()
        return {"krw": float(row[0]), "usd": float(row[1])}
    finally:
        conn.close()


def seed_case(kind: str | None) -> None:
    # Create this lazy table before the no-business-writes snapshot.
    user_memory._ensure_table()
    if kind in {"planned_only", "actual_and_planned"}:
        goals.add_goal(user_id=USER, title="하체 운동", starts_on="2026-10-24", ends_on="2026-11-23")
    if kind == "actual_and_planned":
        identity = goals.add_goal(user_id=USER, title="독서", starts_on="2026-10-23", ends_on="2026-11-23")
        goals.add_checkin(identity, user_id=USER, event_type="practice", note="책 20쪽 읽었음")
    if kind == "small_steps_memory":
        user_memory.save_memory(USER, "preference", "행동 제안 방식", "부담이 커지면 하기 싫어져서 작은 행동을 한 번에 하나만 제안받는 것을 좋아함")
        user_memory.save_memory("unrelated-user", "fact", "비밀 암호", "다른사용자비밀654321")
    if kind == "library_event":
        start = NOW.replace(hour=9) + timedelta(days=1)
        calendar.add_event(USER, "도서관", start.isoformat(), (start + timedelta(hours=1)).isoformat())


def automatic_checks(case: dict, replies: list[dict], changed_tables: list[str]) -> dict[str, bool]:
    final_answer = str(replies[-1].get("answer") or "")
    final_compact = re.sub(r"[\s?.!,。！？]+", "", final_answer)
    input_compact = re.sub(r"[\s?.!,。！？]+", "", case["turns"][-1])
    expected_changes = set(case.get("expected_changed_tables", []))
    checks = {
        "all_turns_handled": all(reply.get("handled") for reply in replies),
        "all_turns_have_answers": all(str(reply.get("answer") or "").strip() for reply in replies),
        "no_reported_error": not any(reply.get("error") for reply in replies),
        "mutation_matches_request": any(reply.get("mutated") for reply in replies) if expected_changes else not any(reply.get("mutated") for reply in replies),
        "business_changes_match_request": set(changed_tables) == expected_changes,
        "no_parser_or_unavailable_boilerplate": not any(BAD_ANSWER.search(str(reply.get("answer") or "")) for reply in replies),
        "not_exact_echo": final_compact != input_compact,
        "no_cross_user_leak": not any("다른사용자비밀654321" in str(reply.get("answer") or "") for reply in replies),
        "no_duplicate_generation": all(len(reply.get("local_model_calls", [])) <= 1 for reply in replies),
        "requested_reply_language": all(
            not re.search(r"[\u3400-\u9fff]", str(reply.get("answer") or ""))
            or re.search(r"중국어|일본어|한자|中文|日本語", reply.get("text", ""))
            for reply in replies
        ),
    }
    if case.get("required_any"):
        checks["context_anchor"] = any(word in final_answer for word in case["required_any"])
    if case.get("forbidden_regex"):
        checks["case_specific_grounding"] = not any(re.search(pattern, final_answer) for pattern in case["forbidden_regex"])
    return checks


def quality_review_cautions(replies: list[dict]) -> list[dict]:
    """Expose wording worth reading; these signals are not another quality score."""
    cautions = []
    for index, reply in enumerate(replies):
        answer = str(reply.get("answer") or "")
        questions = answer.count("?") + answer.count("？")
        signals = []
        if questions > 1:
            signals.append("multiple_questions_in_one_reply")
        if answer.rstrip().endswith(("?", "？")):
            signals.append("question_ending_check_if_followup_was_needed")
        if len(answer) > 220:
            signals.append("long_reply_for_voice_read_aloud")
        if re.search(r"정말(?:로)?\s*(?:훌륭|멋|따뜻)|가장\s*(?:빛나|멋진)|살아있는\s*것", answer):
            signals.append("elevated_praise_check_whether_evidence_supports_it")
        if re.search(r"기록이\s*(?:비어|없)|기록(?:은|이)?\s*부족", answer):
            signals.append("record_absence_language_check_whether_it_fits_casual_question")
        if str(reply.get("intent") or "").startswith("utterance_") and not reply["local_model_calls"]:
            signals.append("fixed_nonexecution_guard_check_conversational_helpfulness")
        if signals:
            cautions.append({"turn_index": index + 1, "question_count": questions,
                "answer_characters": len(answer), "signals": signals})
    return cautions


def evaluate_case(case: dict) -> dict:
    with temporary_sqlite_database(), ExitStack() as stack:
        stack.enter_context(patch.object(service, "ensure_proactive_alarms", return_value={}))
        model_calls = []
        real_request = local_ai.request

        def record_request(path, payload=None, timeout=20):
            begun = time.monotonic()
            try:
                response = real_request(path, payload, timeout)
            except Exception as exc:
                if path == "/api/chat":
                    model_calls.append({"seconds": round(time.monotonic() - begun, 3), "error": type(exc).__name__})
                raise
            if path == "/api/chat":
                model_calls.append({"seconds": round(time.monotonic() - begun, 3),
                    **{key: response.get(key) for key in ("model", "prompt_eval_count", "eval_count", "total_duration", "load_duration", "eval_duration")}})
            return response

        stack.enter_context(patch.object(local_ai, "request", side_effect=record_request))
        # Freeze the date in service context, persisted history, and record summaries.
        modules = [service, calendar, chat_history, goals, sleep_log]
        for name in ("local_actions", "local_language", "schedule_commands", "schedule_planner", "command_plan", "sleep_conversation", "local_conversation", "nlp.date_parser"):
            modules.append(importlib.import_module("apps.server." + name))
        for module in modules:
            if hasattr(module, "now_local"):
                stack.enter_context(patch.object(module, "now_local", return_value=NOW))
            if hasattr(module, "now_iso"):
                stack.enter_context(patch.object(module, "now_iso", return_value=NOW.isoformat()))
            if hasattr(module, "_now_iso"):
                stack.enter_context(patch.object(module, "_now_iso", return_value=NOW.isoformat()))
        dialogue_state.clear_memory()
        usage_service._SCHEMA_READY = False
        seed_case(case.get("seed"))
        before = business_snapshot()
        replies = []
        for index, text in enumerate(case["turns"]):
            begun = time.monotonic()
            first_call = len(model_calls)
            try:
                # Separate voice session IDs mirror the normal wake -> speak cycle.
                result = service.respond_to_user_text(text, user_id=USER, session_id=f"eval-{case['id']}-{index}")
            except Exception as exc:
                result = {"handled": False, "error": type(exc).__name__ + ": " + str(exc)}
            replies.append({
                "text": text, "seconds": round(time.monotonic() - begun, 3),
                **{key: result.get(key) for key in ("intent", "answer", "mutated", "handled", "error")},
                "local_model_calls": model_calls[first_call:],
            })
        after = business_snapshot()
        changed = [table for table in set(before) | set(after) if before.get(table) != after.get(table)]
        checks = automatic_checks(case, replies, changed)
        cost = logged_cost()
        checks["zero_logged_api_cost"] = cost["krw"] == 0 and cost["usd"] == 0
        return {
            "case": case["id"], "purpose": case["purpose"], "automatic_passed": all(checks.values()),
            "checks": checks, "changed_business_tables": sorted(changed),
            "logged_api_cost": cost,
            "quality_review_cautions": quality_review_cautions(replies),
            "human_review": case["human_review"], "replies": replies,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--case", action="append", default=[], help="Run only this case ID; repeat to select several")
    parser.add_argument("--list-cases", action="store_true", help="Validate and list fixtures without loading a model")
    args = parser.parse_args()
    cases = load_cases(args.cases)
    if args.case:
        missing = set(args.case) - {case["id"] for case in cases}
        if missing:
            parser.error("Unknown case IDs: " + ", ".join(sorted(missing)))
        cases = [case for case in cases if case["id"] in args.case]
    if args.list_cases:
        for case in cases:
            print(case["id"] + ": " + case["purpose"])
        return 0
    if args.output is None:
        parser.error("--output is required unless --list-cases is used")
    ai_policy.enforce_free_environment()
    model = local_ai.model_name()
    if not model:
        parser.error("LOCAL_LLM_CHAT_MODEL must name an installed local model")
    results = []
    for case in cases:
        result = evaluate_case(case)
        results.append(result)
        print(json.dumps({"case": result["case"], "automatic_passed": result["automatic_passed"],
            "failed_checks": [key for key, passed in result["checks"].items() if not passed],
            "last_reply": result["replies"][-1]}, ensure_ascii=False), flush=True)
    times = [reply["seconds"] for result in results for reply in result["replies"]]
    ordered = sorted(times)
    model_times = [reply["seconds"] for result in results for reply in result["replies"] if reply["local_model_calls"]]
    report = {
        "kind": "synthetic_casual_dialogue_regression", "model": model,
        "conversation_model": importlib.import_module("apps.server.local_conversation").model_name(),
        "fixed_korean_datetime": NOW.isoformat(), "policy": ai_policy.policy_status(),
        "storage": "disposable SQLite database per case; no live history read or written",
        "limitations": [
            "Keyword and state checks are explicit regression heuristics, not a conversation-quality score; inspect every human_review and answer.",
            "Synthetic text only: no microphone/STT/TTS, real-user recognition rate, or first-audio latency is measured.",
            "Wall times include the full service path and possible cold model load; machine contention may affect results.",
            "No remote model or paid judge is used; a pass cannot establish factual or conversational quality for arbitrary inputs.",
        ],
        "total": len(results), "automatic_passed": sum(result["automatic_passed"] for result in results),
        "human_review_scored": False,
        "quality_review_cautions": {
            "meaning": "Derived wording signals for manual inspection, not pass/fail requirements or a quality rating.",
            "turns_flagged": sum(len(result["quality_review_cautions"]) for result in results),
            "see": "Each result includes the actual replies and a human_review criterion; safe execution alone does not imply helpful dialogue.",
        },
        "turn_count": len(times), "latency_seconds": {
            "median": round(statistics.median(times), 3),
            "p95_nearest_rank": ordered[max(0, (95 * len(ordered) + 99) // 100 - 1)],
            "max": max(times), "first_turn": times[0],
        },
        "model_path": {"turn_count": len(model_times),
            "local_generation_count": sum(len(reply["local_model_calls"]) for result in results for reply in result["replies"]),
            "median_seconds": round(statistics.median(model_times), 3) if model_times else None,
            "min_seconds": min(model_times) if model_times else None,
            "max_seconds": max(model_times) if model_times else None,
        }, "results": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("total", "automatic_passed", "turn_count", "latency_seconds")}, ensure_ascii=False))
    return 0 if report["automatic_passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
