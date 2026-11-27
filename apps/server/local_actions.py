"""Validate local-language proposals and execute existing, owner-scoped actions."""
from __future__ import annotations

import re
import time
import json
from datetime import datetime
from threading import RLock

from aria_core.db.calendar import add_task, complete_task, delete_task, list_alarms, list_events, list_tasks, update_alarm, update_task
from aria_core.time_utils import now_local
from aria_core.db.connection import transactional
from .local_language import Proposal, interpret
from .nlp.date_parser import has_date_expression, has_time_expression, parse_datetime, parse_time_range
from .nlp.entity_extractor import _DATE_TIME_PATTERNS, extract_duration_minutes
from .nlp.parser import ParseResult
from . import schedule_commands as calendar

_pending: dict[str, dict] = {}
_recent_tasks: dict[str, dict] = {}
_recent_alarms: dict[str, dict] = {}
_task_undo: dict[str, dict] = {}
_lock = RLock()
_YES = re.compile(r"^(?:(?:응|어|네|예|그래|좋아|맞아|오케이)[,\s]*)?(?:응|어|네|예|그래|좋아|맞아|맞아요|좋습니다|알겠어|알았어|오케이|(?:그렇게|그대로|그걸로)\s*해|해\s*줘|진행해)(?:\s*(?:줘|요|주세요))?[.!?\s]*$")
_NO = re.compile(r"^(?:아니(?:야|요)?(?:[,\s]*취소(?:해\s*줘|해|했죠)?)?|취소(?:해\s*줘)?|됐어|그만|하지\s*마)[.!?\s]*$")
_POINTER = re.compile(r"^(?:그거|그걸|이거|이걸|그것|그\s*일정|그\s*할\s*일)$")
NEGATIVE_ACTION = re.compile(r"(?:추가|등록|저장|삭제|취소|변경|수정|완료)\s*(?:하지\s*마|하지\s*말|하지\s*않|안\s*해|말아)|(?:지우|옮기|빼|없애|바꾸)지\s*(?:마|말|않)")
EXPLANATION_ONLY = re.compile(r"(?:대답|답변|설명)만|(?:어떻게|방법|가능한가|할\s*수\s*있)\s*.*(?:삭제|추가|취소)|(?:삭제|취소|추가|등록|변경|지우|지워|없애|옮기).*(?:하면\s*.*(?:\?|되나)|했으면|했다면|할\s*경우|물어본|하는\s*방법|해도\s*될까|좋을까|괜찮을까|고민|할\s*수\s*있|라고\s*(?:말|하))")
_FALSE_SUCCESS = re.compile(r"(?:저장|등록|추가|삭제|변경|수정|취소|완료|복구|복원|예약)(?:해\s*드렸|했|됐|되었|해\s*뒀)|설정해\s*(?:뒀|놨)|발송했")


def clear_pending(user_id: str) -> None:
    with _lock:
        _pending.pop(user_id, None)


def _version(row: dict) -> tuple:
    return tuple(row.get(key) for key in ("id", "title", "description", "priority", "start_at", "end_at", "due_at", "is_completed", "trigger_at", "is_triggered", "delivery_mode", "payload_json", "updated_at"))


def temporal_followup(text: str) -> bool:
    """A slot reply must contain only a date/time and conversational particles."""
    if not (has_date_expression(text) or has_time_expression(text)):
        return False
    rest = text
    for pattern in _DATE_TIME_PATTERNS:
        rest = re.sub(pattern, " ", rest)
    rest = re.sub(r"아니(?:요|야)?|그럼|그러면|대신|으로|로|에|쯤|정도|바꿔\s*줘|해\s*줘|맞춰\s*줘|하세요|해요|요", "", rest)
    return not rest.strip(" ,.!?")


def positive_alternative(text: str) -> str:
    # Retain the noun and destination, removing only the explicitly prohibited
    # operation. A plain prohibition still returns unchanged and cancels.
    pattern = r"(?:추가|등록|저장|삭제|취소|변경|수정|완료)\s*하지\s*말고|(?:지우|옮기|빼|없애|바꾸)지\s*말고"
    match = re.search(pattern, text)
    if match and re.search(r"옮겨|바꿔|미뤄|당겨|추가|등록|저장|삭제|지워|완료", text[match.end():]):
        return text[:match.start()] + " " + text[match.end():]
    return text


def remember_tasks(user_id: str, rows: list[dict]) -> None:
    rows = [row for row in rows[:10] if row.get("user_id") == user_id]
    _recent_tasks[user_id] = {"ids": [row["id"] for row in rows], "versions": {row["id"]: _version(row) for row in rows}, "expires": time.monotonic() + 600}


def remember_alarm(user_id: str, alarm_id: str) -> None:
    row = next((row for row in list_alarms(user_id=user_id) if row["id"] == alarm_id), None)
    if row:
        _recent_alarms[user_id] = {"row": row, "expires": time.monotonic() + 600}


@transactional
def execute_task_change(user_id: str, target: dict, intent: str) -> tuple[str, bool]:
    current = next((row for row in list_tasks(user_id=user_id) if row["id"] == target["id"]), None)
    if not current or _version(current) != _version(target):
        return "해당 할일이 이미 변경됐어요. 다시 조회해 주세요.", False
    alarms = [row for row in list_alarms(user_id=user_id) if row.get("task_id") == target["id"]]
    if intent == "task_done":
        complete_task(target["id"])
    else:
        delete_task(target["id"])
    if any(row["id"] == target["id"] for row in list_tasks(user_id=user_id)):
        raise RuntimeError("할일 변경 결과를 확인하지 못했어요.")
    after = next((row for row in list_tasks(user_id=user_id, include_completed=True) if row["id"] == target["id"]), None)
    calendar._undo.pop(user_id, None)
    _task_undo[user_id] = {"row": dict(target), "after": after, "alarms": alarms, "intent": intent, "expires": time.monotonic() + 600}
    return f"'{target['title']}' 할일을 {'완료 처리' if intent == 'task_done' else '삭제'}했어요.", True


@transactional
def restore_task(user_id: str) -> tuple[str, bool]:
    item = _task_undo.pop(user_id, None)
    if not item or item["expires"] <= time.monotonic():
        return "최근에 변경한 할일이 없어요.", False
    row = item["row"]
    rows = list_tasks(user_id=user_id, include_completed=True)
    current = next((r for r in rows if r["id"] == row["id"]), None)
    if item["intent"] == "task_done":
        if not current or _version(current) != _version(item["after"]):
            return "할일이 이후에 변경됐어요. 현재 상태를 확인해 주세요.", False
        update_task(row["id"], is_completed=row["is_completed"], completed_at=row.get("completed_at"))
        restored_id = row["id"]
    else:
        if current:
            return "이미 복구된 할일이에요.", False
        restored_id = add_task(user_id, **{key: row.get(key) for key in ("title", "due_at", "description", "priority")})
    from aria_core.alarms.service import create_or_update_alarm
    for alarm in item.get("alarms", []):
        if datetime.fromisoformat(alarm["trigger_at"]) <= now_local():
            continue
        payload = json.loads(alarm.get("payload_json") or "{}")
        if payload.get("task_id") == row["id"]:
            payload["task_id"] = restored_id
        key = (alarm.get("dedupe_key") or f"restored_task_alarm:{alarm['id']}").replace(row["id"], restored_id)
        create_or_update_alarm(user_id=user_id, task_id=restored_id, trigger_at=alarm["trigger_at"],
            title=alarm["title"], alarm_type=alarm["alarm_type"], delivery_mode=alarm["delivery_mode"], priority=alarm["priority"],
            reason=alarm.get("reason"), source_text=alarm.get("source_text"), dedupe_key=key, payload=payload)
    remember_tasks(user_id, list_tasks(user_id=user_id))
    return f"'{row['title']}' 할일을 되돌렸어요.", True


def handle_reference(text: str, user_id: str) -> tuple[str, str, bool] | None:
    if re.search(r"\s그리고\s|(?:삭제|취소|등록|추가|완료)하고\s", text):
        return None
    if calendar._UNDO.search(text):
        task = _task_undo.get(user_id)
        event = calendar._get(calendar._undo, user_id)
        if task and task["expires"] > time.monotonic() and not re.search(r"일정|약속|스케줄", text) and (re.search(r"할\s*일", text) or not event or task["expires"] > event["expires"]):
            return "task_undo", *restore_task(user_id)
    if re.search(r"할\s*일", text):
        intent = "task_done" if re.search(r"완료|끝냈|체크", text) else "task_delete" if calendar._DELETE.search(text) else None
        compact = re.sub(r"\s+", "", text)
        rows = [r for r in list_tasks(user_id=user_id) if re.sub(r"\s+", "", r["title"]) in compact]
        hint = rows[0]["title"] if rows else ""
        reference = calendar._ORDINAL.search(text) or calendar._POINTER.search(text)
        if intent and not rows and not reference:
            from .nlp.entity_extractor import extract_title
            hint = re.sub(r"\s*(?:줘|주세요)$", "", extract_title(text)).strip()
            rows = [r for r in list_tasks(user_id=user_id) if hint and re.sub(r"\s+", "", hint) in re.sub(r"\s+", "", r["title"])]
        if intent and len(rows) == 1:
            return "task_change", *execute_task_change(user_id, rows[0], intent)
        if intent and len(rows) > 1:
            remember_tasks(user_id, rows)
            _pending[user_id] = {"proposal": Proposal(intent, "그 할일", ""), "text": text, "candidates": rows, "expires": time.monotonic()+600}
            return "local_select", "어떤 할일인가요? 번호나 이름을 말씀해 주세요.\n" + "\n".join(f"{i}. {r['title']}" for i,r in enumerate(rows,1)), False
        if intent and not reference:
            return "local_missing", "맞는 할일을 찾지 못했어요. 할일 이름을 다시 말씀해 주세요.", False
        if intent and reference and not _recent_tasks.get(user_id):
            return "local_missing", "어떤 할일인지 이름을 말씀하거나 목록을 먼저 조회해 주세요.", False
    context = _recent_tasks.get(user_id)
    if not context or context["expires"] <= time.monotonic():
        return None
    intent = "task_done" if re.search(r"완료|끝냈|다\s*했|체크", text) else "task_delete" if calendar._DELETE.search(text) else None
    if not intent or not (calendar._ORDINAL.search(text) or calendar._POINTER.search(text)) or re.search(r"일정|약속|알람", text):
        if not re.search(r"할\s*일", text) and not _YES.fullmatch(text):
            _recent_tasks.pop(user_id, None)
        return None
    recent_events = calendar._get(calendar._recent, user_id)
    if recent_events and recent_events["ids"] and recent_events["expires"] > context["expires"] and not re.search(r"할\s*일", text):
        return None
    rows = {row["id"]: row for row in list_tasks(user_id=user_id)}
    selected_ids = context["ids"]
    ordinal = calendar._ORDINAL.search(text)
    if ordinal:
        compact = re.sub(r"\s+", "", ordinal[0])
        token = re.match(r"첫|두|세|네|다섯|마지막|\d+", compact)[0]
        index = {"첫": 0, "두": 1, "세": 2, "네": 3, "다섯": 4, "마지막": len(selected_ids)-1}.get(token, int(token)-1 if token.isdigit() else -1)
        selected_ids = selected_ids[index:index+1] if index >= 0 else []
    candidates = [rows[tid] for tid in selected_ids if tid in rows]
    if len(candidates) != len(selected_ids) or any(context.get("versions", {}).get(r["id"]) != _version(r) for r in candidates):
        _recent_tasks.pop(user_id, None)
        return "local_stale", "방금 조회한 할일이 변경됐어요. 다시 조회해 주세요.", False
    if len(candidates) == 1:
        return "task_reference", *execute_task_change(user_id, candidates[0], intent)
    if candidates:
        _pending[user_id] = {"proposal": Proposal(intent, "그 할일", ""), "text": text, "candidates": candidates, "expires": time.monotonic()+600}
        return "local_select", "어떤 할일인가요? 번호나 이름을 말씀해 주세요.\n" + "\n".join(f"{i}. {r['title']}" for i,r in enumerate(candidates,1)), False
    return "local_missing", "방금 조회한 할일에서 해당 항목을 찾지 못했어요. 다시 조회해 주세요.", False


def _owned_matches(proposal: Proposal, text: str, user_id: str) -> list[dict]:
    is_task = proposal.intent.startswith("task_")
    rows = list_alarms(user_id=user_id) if proposal.intent == "alarm_update" else list_tasks(user_id=user_id) if is_task else list_events(user_id=user_id)
    subject = proposal.subject
    if _POINTER.fullmatch(subject):
        context = _recent_tasks.get(user_id) if is_task else calendar._get(calendar._recent, user_id)
        ids = context.get("ids", []) if context and context["expires"] > time.monotonic() else []
        rows = [row for row in rows if row["id"] in ids]
    elif subject:
        hint = re.sub(r"\s+", "", subject)
        rows = [row for row in rows if hint in re.sub(r"\s+", "", row["title"])]
    else:
        return []
    # Moving dates specify a destination, not the original appointment's date.
    if not is_task and proposal.intent == "event_delete" and has_date_expression(text):
        dt = parse_datetime(text, now=now_local())
        if dt:
            rows = [row for row in rows if row["start_at"][:10] == dt.date().isoformat()]
    return rows[:10]


def _time_words(text: str) -> str:
    spans = []
    for pattern in _DATE_TIME_PATTERNS:
        spans.extend((m.start(), m.end()) for m in re.finditer(pattern, text))
    selected = []
    end = -1
    for start, stop in sorted(spans, key=lambda span: (span[0], -span[1])):
        if start >= end:
            selected.append(text[start:stop]); end = stop
    return " ".join(selected)


def _execute(proposal: Proposal, text: str, user_id: str, target: dict | None = None) -> tuple[str, str, bool]:
    # Lazy import keeps the existing server handlers as the single registration
    # path (conflict checking, calendar/alarm linkage and verified replies).
    from . import assistant_service as service
    intent = proposal.intent
    subject = target["title"] if target else proposal.subject
    dt = parse_datetime(text, now=now_local())
    if intent in {"event_add", "reminder_set"} and not has_time_expression(text):
        dt = None
    interval = parse_time_range(text, now=now_local())
    duration = int((interval[1]-interval[0]).total_seconds()/60) if interval else extract_duration_minutes(text)
    parsed = ParseResult(raw_text=text, intent=intent, confidence=1.0, title=subject,
                         datetime_=dt, duration_minutes=duration, needs_gpt=False)
    if intent == "event_query":
        if subject and subject not in {"일정", "약속", "스케줄", "캘린더", "잡아 둔 거"} and not has_date_expression(text):
            rows = _owned_matches(proposal, text, user_id)
            calendar.remember_events(user_id, rows[:5])
            answer = "해당 일정이 없어요." if not rows else "\n".join(calendar._label(row) for row in rows[:5])
            changed = False
        else:
            answer, changed = service._handle_nlp_event_query(parsed, user_id)
    elif intent == "task_query":
        answer, changed = service._handle_nlp_task_query(parsed, user_id)
    elif intent == "event_add":
        answer, changed = service._handle_nlp_event_add(parsed, user_id, session_id=user_id)
    elif intent == "task_add":
        answer, changed = service._handle_nlp_task_add(parsed, user_id)
    elif intent == "reminder_set":
        answer, changed = service._handle_nlp_reminder_set(parsed, user_id)
    elif intent in {"task_done", "task_delete"} and target:
        answer, changed = execute_task_change(user_id, target, intent)
    elif intent == "alarm_update" and target and dt:
        if dt <= now_local():
            return "local_clarify", "알람은 앞으로 울릴 시간으로 말씀해 주세요.", False
        update_alarm(target["id"], trigger_at=dt.isoformat(timespec="seconds"),
                     dedupe_key=f"corrected:{target['id']}:{dt.isoformat(timespec='minutes')}", is_triggered=0)
        remember_alarm(user_id, target["id"])
        answer, changed = f"'{subject}' 알람을 {dt.month}월 {dt.day}일 {dt:%H:%M}로 바꿨어요.", True
    elif intent == "event_delete" and target:
        answer, changed = calendar._delete_events(user_id, [target])
    elif intent == "event_update" and target:
        # Pass the original request: relative shifts and date-only changes keep
        # duration/time and run the existing conflict checks.
        request = text
        if re.search(r"(\d+)\s*(분|시간).*?(늦|뒤|후)", text) and not re.search(r"미뤄|당겨", text):
            request += " 미뤄줘"
        if re.search(r"(\d+)\s*(분|시간).*?(일찍|앞|전)", text) and not re.search(r"미뤄|당겨", text):
            request += " 당겨줘"
        answer, changed = calendar._move_event(user_id, target, request)
    elif intent == "undo":
        task = _task_undo.get(user_id)
        if task and task["expires"] > time.monotonic() and not re.search(r"일정|약속|스케줄", text):
            answer, changed = restore_task(user_id)
        else:
            answer, changed = calendar._restore(user_id)
    else:
        return intent, "어떤 항목을 어떻게 바꿀지 조금 더 구체적으로 말씀해 주세요.", False
    return "local_" + intent, answer, changed


def handle_pending(text: str, user_id: str) -> tuple[str, str, bool] | None:
    with _lock:
        item = _pending.get(user_id)
        if not item:
            recent = _recent_alarms.get(user_id)
            intent = "alarm_update"
            if not recent:
                from . import command_plan
                context = command_plan._recent.get(user_id)
                if context and context.get("domain") == "event" and len(context.get("rows", [])) == 1:
                    recent = {"row": context["rows"][0], "expires": context["expires"]}
                    intent = "event_update"
            if not recent or recent["expires"] <= time.monotonic() or not re.match(r"아니(?:요|야)?[,\s]", text) or not temporal_followup(text):
                if not _YES.fullmatch(text):
                    _recent_alarms.pop(user_id, None)
                return None
            row = recent["row"]
            current_rows = list_events(user_id=user_id) if intent == "event_update" else list_alarms(user_id=user_id)
            current = next((candidate for candidate in current_rows if candidate["id"] == row["id"]), None)
            if not current or _version(current) != _version(row):
                return "local_stale", "해당 항목이 이미 변경됐어요. 이름과 시간을 다시 말씀해 주세요.", False
            stamp = row["start_at"] if intent == "event_update" else row["trigger_at"]
            item = {"proposal": Proposal(intent, row["title"], ""), "text": stamp[:10] + " " + stamp[11:16], "candidates": [row], "expires": time.monotonic()+600}
            _pending[user_id] = item
            # ISO dates are parsed separately below; subsequent preview uses a
            # Korean date which the ordinary parser already understands.
            old = datetime.fromisoformat(stamp)
            item["text"] = f"{old.month}월 {old.day}일 {old.hour}시 {old.minute}분"
        if item["expires"] <= time.monotonic():
            _pending.pop(user_id, None)
            return None
        if _NO.fullmatch(text):
            _pending.pop(user_id, None)
            return "local_cancel", "요청을 취소했어요.", False
        if temporal_followup(text):
            old = parse_datetime(item["text"], now=now_local())
            dt = parse_datetime(text, now=now_local())
            if old and dt:
                if not has_date_expression(text):
                    dt = dt.replace(year=old.year, month=old.month, day=old.day)
                if not has_time_expression(text):
                    dt = dt.replace(hour=old.hour, minute=old.minute)
                # Preserve the original title and duration while replacing only
                # the temporal slots. No write occurs until confirmation.
                rest = item["text"]
                for pattern in _DATE_TIME_PATTERNS:
                    rest = re.sub(pattern, " ", rest)
                interval = parse_time_range(item["text"], now=now_local())
                duration = f" {int((interval[1]-interval[0]).total_seconds()/60)}분 동안" if interval else ""
                item["text"] = f"{dt.month}월 {dt.day}일 {dt.hour}시 {dt.minute}분 {rest}{duration}"
                return "local_confirm", f"'{item['proposal'].subject}' 요청을 {dt.month}월 {dt.day}일 {dt:%H:%M}로 정정했어요. 진행할까요?", False
        selection = re.fullmatch(r"(첫|두|세|네|다섯|마지막|\d+)\s*(?:번째|번)?\s*(?:거|꺼|것|할일|일정)?[.!?]*", text.strip())
        if _YES.fullmatch(text):
            selection = None
        name = re.sub(r"\s+", "", text).strip(".!?")
        named = [i for i,row in enumerate(item["candidates"]) if re.sub(r"\s+", "", row["title"]) == name]
        if not _YES.fullmatch(text) and not selection and len(named) != 1:
            _pending.pop(user_id, None)
            return None
        candidates = item["candidates"]
        if len(candidates) > 1 and not selection and len(named) != 1:
            return "local_select", "번호나 이름으로 하나를 골라 주세요.", False
        index = named[0] if len(named) == 1 else 0
        if selection:
            word = selection[1]
            index = int(word) - 1 if word.isdigit() else {"첫": 0, "두": 1, "세": 2, "네": 3, "다섯": 4, "마지막": len(candidates)-1}[word]
            if not candidates or not 0 <= index < len(candidates):
                return "local_select", "목록에 있는 번호로 말씀해 주세요.", False
        target = candidates[index] if candidates else None
        if target:
            # The pending proposal already holds the exact candidate IDs. A
            # later choice must validate those rows, independent of which list
            # was most recently viewed or whether its reference cache expired.
            current = (list_alarms(user_id=user_id) if item["proposal"].intent == "alarm_update"
                       else list_tasks(user_id=user_id) if item["proposal"].intent.startswith("task_")
                       else list_events(user_id=user_id))
            current = next((row for row in current if row["id"] == target["id"]), None)
            if not current or _version(current) != _version(target):
                _pending.pop(user_id, None)
                return "local_stale", "해당 항목이 이미 변경되거나 삭제됐어요. 다시 조회해 주세요.", False
            target = current
        _pending.pop(user_id, None)
        return _execute(item["proposal"], item["text"], user_id, target)


def handle(text: str, user_id: str, session_id: str | None = None) -> tuple[str, str, bool] | None:
    list_removal = re.fullmatch(
        r"(.+?)\s*할\s*일(?:은|는|을|를)?\s*(?:목록에서)\s*(?:좀\s*)?(?:내려|빼)\s*(?:줘|주세요|줄래)[.!?]*", text,
    )
    # This explicit, bounded phrase supplies both operation and literal subject.
    # Keep the ordinary candidate selection/confirmation and version validation.
    proposal = Proposal("task_delete", list_removal[1], "") if list_removal else interpret(text, user_id, session_id)
    if not proposal:
        return None
    # A copied clause can still contain conversational filler. Keep its literal
    # title prefix ("택배 보내야 되는 것" -> "택배"), without inventing words.
    if proposal.subject:
        subject = re.split(r"\s+(?:가야|가는|갈|보내야|해야|하는|할|끝내야|끝낸)(?:\s|$)", proposal.subject, maxsplit=1)[0].strip()
        proposal = Proposal(proposal.intent, subject, proposal.reply)
    if proposal.intent == "chat":
        answer = proposal.reply or "어떤 도움을 원하시는지 조금 더 구체적으로 말씀해 주세요."
        if _FALSE_SUCCESS.search(answer):
            answer = "실제로 변경한 항목은 없어요. 원하시는 작업을 구체적으로 말씀해 주세요."
        return "local_chat", answer, False
    if proposal.intent in {"task_update", "alarm_query", "alarm_delete", "alarm_update"}:
        from . import command_plan
        command = {"task_update":"할일 기한 바꿔줘", "alarm_query":"알람 목록 보여줘",
                   "alarm_delete":"알람 삭제해줘", "alarm_update":"알람 시간 바꿔줘"}[proposal.intent]
        # Preserve the user's literal date/time and grounded subject, while
        # passing a canonical operation into the shared validator.
        result = command_plan.handle(f"{proposal.subject} {text} {command}", user_id)
        return result["intent"], result["answer"], result["mutated"]
    if proposal.intent in {"event_query", "task_query", "undo"}:
        return _execute(proposal, text, user_id)
    if (not proposal.subject and proposal.intent != "reminder_set") or _POINTER.fullmatch(proposal.subject) and proposal.intent.endswith("add"):
        return "local_clarify", "어떤 일정이나 할일인지 이름을 말씀해 주세요.", False
    candidates = []
    if proposal.intent in {"event_delete", "event_update", "task_done", "task_delete"}:
        candidates = _owned_matches(proposal, text, user_id)
        if not candidates:
            return "local_missing", f"'{proposal.subject}'에 맞는 항목을 찾지 못했어요. 이름이나 날짜를 다시 말씀해 주세요.", False
    if proposal.intent in {"event_add", "reminder_set"} and not has_time_expression(text):
        # Existing slot filling stores a grounded title/date and asks for time.
        return _execute(proposal, text, user_id)
    actions = {"event_add": "일정에 추가", "task_add": "할일에 추가", "reminder_set": "알람으로 등록",
               "event_delete": "일정에서 삭제", "event_update": "일정 시간 변경", "task_done": "완료 처리", "task_delete": "할일에서 삭제"}
    label = actions[proposal.intent]
    date_hint = _time_words(text)
    if proposal.intent in {"event_add", "reminder_set", "task_add"}:
        parsed_time = parse_datetime(text, now=now_local())
        if parsed_time:
            date_hint = parsed_time.strftime("%m월 %d일 %H:%M")
    with _lock:
        _pending[user_id] = {"proposal": proposal, "text": text, "candidates": candidates, "expires": time.monotonic() + 600}
    if len(candidates) > 1:
        choices = "\n".join(f"{i}. {row['title']} {row.get('start_at') or row.get('due_at') or ''}" for i, row in enumerate(candidates, 1))
        return "local_select", f"어떤 항목을 {label}할까요? 번호로 말씀해 주세요.\n" + choices, False
    title = candidates[0]["title"] if candidates else proposal.subject or ("기상" if re.search(r"깨워|일어나", text) else "알림")
    return "local_confirm", f"'{title}'{(' ' + date_hint) if date_hint else ''} 요청을 '{label}'로 이해했어요. 진행할까요?", False
