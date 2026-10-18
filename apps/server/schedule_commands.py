"""Local calendar commands with short-lived, user-scoped conversational context."""
from __future__ import annotations

import json
import re
import time
from threading import RLock
from datetime import datetime, timedelta
from typing import Any

from aria_core.alarms.service import create_or_update_alarm
from aria_core.db.calendar import add_event, delete_event, get_event, list_alarms, list_events, update_event, update_alarm
from aria_core.time_utils import now_local
from aria_core.db.connection import transactional
from .nlp.date_parser import has_date_expression, has_time_expression, parse_date_range, parse_datetime, parse_change_datetime
from .nlp.entity_extractor import _DATE_TIME_PATTERNS

CONTEXT_SECONDS = 600
_recent: dict[str, dict[str, Any]] = {}
_pending: dict[str, dict[str, Any]] = {}
_undo: dict[str, dict[str, Any]] = {}
_lock = RLock()

_DELETE = re.compile(
    r"(?:취소|삭제|제외)\s*(?:해\s*(?:줘|주세요|줄래)?|할게|하고\s*싶어)"
    r"|지워\s*(?:줘|주세요|줄래)?|빼\s*(?:줘|주세요)|없애\s*(?:줘|주세요)?"
    r"|(?:안\s*갈|못\s*가)(?:래|게|겠어)|(?:취소|삭제|제외)\s*[.!?]*$"
)
_MOVE = re.compile(r"바꿔(?:줘|주세요)?|옮겨(?:줘|주세요)?|미뤄(?:줘|주세요)?|늦춰(?:줘|주세요)?|앞당겨(?:줘|주세요)?|당겨줘|변경해(?:줘|주세요)?|수정해(?:줘|주세요)?")
_POINTER = re.compile(r"그거|이거|그것|이것|그걸|이걸|그\s*일정|방금\s*(?:말한|추가한|등록한)\s*(?:거|일정)")
_ORDINAL = re.compile(r"(?:첫|두|세|네|다섯|마지막|\d+)\s*(?:번째|번)\s*(?:거|꺼|것|일정)?")
_UNDO = re.compile(r"되돌려(?:줘|주세요)?|복구해(?:줘|주세요)?|복원해(?:줘|주세요)?|살려\s*(?:줘|주세요)|원상태로\s*돌려\s*(?:줘|주세요)?|삭제\s*취소|취소\s*취소")
_BULK = re.compile(r"전부|모두|모든|싹|몽땅|전체|(?:^|\s)다\s*(?:지워|삭제|취소|빼|없애)")
_OTHER_DOMAIN = re.compile(r"할\s*일|메모|알람|알림|기억|목표|몸무게|서버|음악")
_YES = re.compile(r"^(?:(?:응|어|네|예|그래|좋아|맞아|오케이)[,\s]*)?(?:응|어|네|예|그래|좋아|맞아|맞아요|좋습니다|알겠어|알았어|오케이|삭제해|지워|취소해|(?:그렇게|그대로|그걸로)\s*해|진행해)(?:\s*(?:줘|요|주세요|도\s*돼))?[.!?\s]*$")
_NO = re.compile(r"^(?:아니(?:야|요)?(?:[,\s]*취소(?:해\s*줘|해|했죠)?)?|취소(?:해\s*줘)?|됐어|그만|하지\s*마|삭제하지\s*마)[.!?\s]*$")


def _put(store: dict, user_id: str, **value: Any) -> None:
    if store is _pending or store is _recent:
        value["versions"] = {event_id: _version(event) for event_id in value.get("ids", []) if (event := get_event(event_id))}
    store[user_id] = {**value, "expires": time.monotonic() + CONTEXT_SECONDS}


def _version(event: dict) -> tuple:
    return tuple(event.get(key) for key in ("title", "description", "start_at", "end_at", "location", "category", "priority", "is_all_day", "recurrence_rule", "is_completed", "updated_at"))


def _get(store: dict, user_id: str) -> dict | None:
    for key in list(store):
        if store[key]["expires"] <= time.monotonic():
            store.pop(key, None)
    return store.get(user_id)


def remember_events(user_id: str, events: list[dict]) -> None:
    with _lock:
        _put(_recent, user_id, ids=[e["id"] for e in events if e.get("user_id") == user_id])


def _owned_events(user_id: str, ids: list[str]) -> list[dict]:
    events = [get_event(event_id) for event_id in ids]
    return [e for e in events if e and e.get("user_id") == user_id and not e.get("is_completed")]


def _label(event: dict) -> str:
    dt = datetime.fromisoformat(event["start_at"])
    day = "오늘" if dt.date() == now_local().date() else f"{dt.month}월 {dt.day}일"
    clock = "종일" if event.get("is_all_day") else f"{'오전' if dt.hour < 12 else '오후'} {dt.hour % 12 or 12}시" + (f" {dt.minute}분" if dt.minute else "")
    return f"{day} {clock} {event['title']}"


def _choices(events: list[dict]) -> str:
    lines = [f"{i}. {_label(e)}" for i, e in enumerate(events[:5], 1)]
    if len(events) > 5:
        lines.append(f"외 {len(events) - 5}개. 날짜나 일정 이름으로 좁혀 주세요.")
    return "\n".join(lines)


def _hint(text: str) -> str:
    text = _POINTER.sub(" ", text)
    text = _DELETE.sub(" ", text)
    text = _MOVE.sub(" ", text)
    text = re.sub(r"\d+\s*(?:분|시간)\s*(?:뒤로|앞으로|뒤|전|늦게|일찍)?", " ", text)
    text = re.sub(r"(?:이번|다음|지난)\s*달|전부|모두|모든|싹|몽땅|전체|(?:^|\s)다(?=\s|$)", " ", text)
    # Unlike registration, a date-only selection has no title. Do not use the
    # registration extractor's fallback, which turns "내일" back into a title.
    title = text
    for pattern in _DATE_TIME_PATTERNS:
        title = re.sub(pattern, " ", title)
    title = re.sub(r"(?:^|\s)(?:대신|말고|인데|였는데|이었다가)(?=\s|$)"," ",title)
    title = re.sub(r"(?:일정|스케줄)(?:은|는|을|를|에서)?|(?:^|\s)(?:좀|그|이|꺼|거|것)(?=\s|$)", " ", title)
    title = re.sub(r"^(?:나|나는|내가|저|저는|제가|아까|방금|그럼|그러면)\s+", "", title.strip())
    title = re.sub(r"\s+가(?:는|기로\s*한)\s*(?:거|것)?\s*$", "", title)
    title = re.sub(r"(?:으로|로|은|는|을|를|에)\s*$", "", title.strip(" ,.!?"))
    return re.sub(r"\s+", "", title).strip(" ,.!?")


def _filter(events: list[dict], text: str, *, by_date: bool = True, by_time: bool = True) -> list[dict]:
    hint = _hint(text)
    if hint:
        events = [e for e in events if hint in re.sub(r"\s+", "", e["title"])]
    dt = parse_datetime(text, now=now_local())
    date_range = parse_date_range(text, now=now_local()) if by_date else None
    if date_range:
        events = [e for e in events if date_range[0] <= datetime.fromisoformat(e["start_at"]).date() <= date_range[1]]
    elif by_date and dt and has_date_expression(text):
        events = [e for e in events if datetime.fromisoformat(e["start_at"]).date() == dt.date()]
    if by_time and dt and re.search(r"\d+\s*시(?!간)", text):
        events = [e for e in events if (datetime.fromisoformat(e["start_at"]).hour, datetime.fromisoformat(e["start_at"]).minute) == (dt.hour, dt.minute)]
    return events


@transactional
def _delete_events(user_id: str, events: list[dict]) -> tuple[str, bool]:
    from .local_actions import _task_undo
    _task_undo.pop(user_id, None)
    snapshots = []
    for event in events:
        alarms = list_alarms(user_id=user_id, event_id=event["id"], include_triggered=True)
        delete_event(event["id"])
        snapshots.append({"event": event, "alarms": alarms})
        _put(_undo, user_id, snapshots=list(snapshots))
    _pending.pop(user_id, None)
    remember_events(user_id, [])
    names = f"'{events[0]['title']}' 일정" if len(events) == 1 else f"일정 {len(events)}개"
    return f"{names}과 연결된 알람을 삭제했어요. 되돌리려면 '방금 삭제한 거 되돌려줘'라고 말해 주세요.", True


@transactional
def _restore(user_id: str) -> tuple[str, bool]:
    snapshot = _get(_undo, user_id)
    if not snapshot:
        return "최근 10분 안에 음성이나 대화로 삭제한 일정이 없어요.", False
    restored = []
    for item in list(snapshot["snapshots"]):
        event = item["event"]
        fields = {key: event.get(key) for key in ("title", "start_at", "end_at", "description", "location", "category", "priority", "is_all_day", "recurrence_rule")}
        new_id = add_event(user_id=user_id, **fields)
        for alarm in item["alarms"]:
            cancelled=alarm.get("source_text")=="cancelled_by_user"
            if alarm.get("is_triggered") and not cancelled:
                continue
            if datetime.fromisoformat(alarm["trigger_at"]) <= now_local():
                continue
            payload = json.loads(alarm.get("payload_json") or "{}")
            if payload.get("event_id") == event["id"]:
                payload["event_id"] = new_id
            key = (alarm.get("dedupe_key") or f"restored_alarm:{alarm['id']}:{new_id}").replace(event["id"], new_id)
            alarm_id=create_or_update_alarm(
                user_id=user_id, event_id=new_id, trigger_at=alarm["trigger_at"], title=alarm["title"],
                alarm_type=alarm["alarm_type"], delivery_mode=alarm["delivery_mode"], priority=alarm["priority"],
                reason=alarm.get("reason"), source_text=alarm.get("source_text"), dedupe_key=key, payload=payload,
            )
            if cancelled:update_alarm(alarm_id,is_triggered=1)
        restored.append(get_event(new_id))
        snapshot["snapshots"].remove(item)
    _undo.pop(user_id, None)
    _pending.pop(user_id, None)
    remember_events(user_id, restored)
    return f"삭제했던 일정 {len(restored)}개와 예정된 알람을 복구했어요.", True


@transactional
def _move_event(user_id: str, event: dict, request: str, *, confirmed: bool = False) -> tuple[str, bool]:
    old_start = datetime.fromisoformat(event["start_at"])
    old_end = datetime.fromisoformat(event["end_at"])
    relative = re.search(r"(\d+)\s*(분|시간)", request)
    if relative and re.search(r"미뤄|당겨", request):
        delta = timedelta(**{"minutes" if relative[2] == "분" else "hours": int(relative[1])})
        new_start = old_start - delta if "당겨" in request else old_start + delta
    else:
        new_start = parse_change_datetime(request, now=old_start)
        if not new_start or not (has_time_expression(request) or has_date_expression(request)):
            _put(_pending, user_id, kind="move_time", ids=[event["id"]], request=request)
            return f"'{event['title']}' 일정을 언제로 옮길까요?", False
        if not has_date_expression(request):
            new_start = new_start.replace(year=old_start.year, month=old_start.month, day=old_start.day)
        else:
            # Relative dates refer to today, rather than to the existing event.
            target = parse_datetime(request, now=now_local())
            if target:
                new_start = new_start.replace(year=target.year, month=target.month, day=target.day)
        if not has_time_expression(request):
            new_start = new_start.replace(hour=old_start.hour, minute=old_start.minute)
    new_end = new_start + (old_end - old_start)
    conflicts = [e for e in list_events(user_id=user_id) if e["id"] != event["id"] and datetime.fromisoformat(e["start_at"]) < new_end and datetime.fromisoformat(e["end_at"]) > new_start]
    if conflicts and not confirmed:
        _put(_pending, user_id, kind="move_conflict", ids=[event["id"]], request=request)
        return f"옮기려는 시간에 '{conflicts[0]['title']}' 일정이 겹쳐요. 그래도 옮길까요?", False
    update_event(event["id"], start_at=new_start.isoformat(timespec="seconds"), end_at=new_end.isoformat(timespec="seconds"))
    _pending.pop(user_id, None)
    updated = get_event(event["id"])
    remember_events(user_id, [updated])
    return f"{_label(updated)}로 옮겼어요. 일정 길이는 그대로 유지했어요.", True


def _select(events: list[dict], text: str) -> list[dict]:
    compact = re.sub(r"\s+", "", text).strip(".!?")
    ordinal = re.fullmatch(r"(첫|두|세|네|다섯|마지막|\d+)(?:번째|번)?(?:거|꺼|것|일정)?(?:를|을|만)?(?:지워줘|삭제해줘|취소해줘)?", compact)
    if ordinal:
        token = ordinal[1]
        index = {"첫": 0, "두": 1, "세": 2, "네": 3, "다섯": 4, "마지막": len(events) - 1}.get(token, int(token) - 1 if token.isdigit() else -1)
        return [events[index]] if 0 <= index < min(len(events), 5) else []
    return _filter(events, text)


def handle_schedule_command(text: str, user_id: str) -> tuple[str, str, bool] | None:
    with _lock:
        if re.search(r"\s그리고\s|(?:삭제|취소|등록|추가)하고\s", text):
            return None
        if _OTHER_DOMAIN.search(text):
            _recent.pop(user_id, None)
            _pending.pop(user_id, None)
            return None
        if _UNDO.search(text) and not _OTHER_DOMAIN.search(text) and (re.search(r"삭제|취소|일정|방금|아까|되돌", text)):
            return "schedule_undo", *_restore(user_id)
        pending = _get(_pending, user_id)
        if not pending and _NO.fullmatch(text.strip()):
            return None
        if pending:
            events = _owned_events(user_id, pending["ids"])
            if _NO.fullmatch(text.strip()):
                _pending.pop(user_id, None)
                return "schedule_cancel", "진행 중인 일정 변경을 취소했어요.", False
            if len(events) != len(pending["ids"]) or any(pending["versions"].get(e["id"]) != _version(e) for e in events):
                _pending.pop(user_id, None)
                return "schedule_missing", "해당 일정이 이미 변경되거나 삭제됐어요. 다시 조회해 주세요.", False
            kind = pending["kind"]
            if kind in ("delete_all", "move_conflict") and _YES.fullmatch(text.strip()):
                answer, mutated = _delete_events(user_id, events) if kind == "delete_all" else _move_event(user_id, events[0], pending["request"], confirmed=True)
                return "schedule_delete" if kind == "delete_all" else "schedule_update", answer, mutated
            if kind == "move_time" and (has_time_expression(text) or has_date_expression(text)) and not _hint(text) and not _DELETE.search(text):
                return "schedule_update", *_move_event(user_id, events[0], text)
            if (kind in ("delete_select", "delete_all") and not _MOVE.search(text)) or (kind == "move_select" and not _DELETE.search(text)):
                selected = _select(events, text)
                if len(selected) == 1:
                    return ("schedule_delete", *_delete_events(user_id, selected)) if kind.startswith("delete") else ("schedule_update", *_move_event(user_id, selected[0], pending["request"]))
                if selected and len(selected) < len(events):
                    _put(_pending, user_id, **{k: v for k, v in pending.items() if k not in ("expires", "ids")}, ids=[e["id"] for e in selected])
                    return "schedule_select", "어떤 일정인가요? '첫 번째 거'처럼 말해 주세요.\n" + _choices(selected), False
                if re.search(r"번째|^\d+\s*번|거|꺼", text):
                    return "schedule_select", "하나로 찾지 못했어요. 번호나 날짜를 말해 주세요.\n" + _choices(events), False
            # A new request changes the subject; a previous confirmation cannot
            # execute against a later, unrelated "yes".
            _pending.pop(user_id, None)
        action = "delete" if _DELETE.search(text) else "move" if _MOVE.search(text) else None
        if not action:
            if not re.search(r"일정|스케줄|약속|회의|미팅|예약", text) and not _YES.fullmatch(text.strip()):
                _recent.pop(user_id, None)
            return None
        all_events = list_events(user_id=user_id)
        reference = bool(_POINTER.search(text) or _ORDINAL.search(text))
        scoped = bool(re.search(r"일정|스케줄|약속", text) or reference)
        if reference:
            recent = _get(_recent, user_id)
            events = _owned_events(user_id, recent["ids"]) if recent else []
            if not events:
                return "schedule_missing", "어떤 일정인지 이름이나 날짜를 말씀해 주세요.", False
            if len(events)!=len(recent["ids"]) or any(recent.get("versions",{}).get(e["id"])!=_version(e) for e in events):
                _recent.pop(user_id,None)
                return "schedule_stale","방금 조회한 일정이 변경됐어요. 다시 조회해 주세요.",False
        else:
            events = all_events
            if not has_date_expression(text) and not parse_date_range(text, now=now_local()):
                today = now_local().date()
                events = [e for e in events if datetime.fromisoformat(e["end_at"]).date() >= today]
        matches = _select(events, text) if _ORDINAL.search(text) else _filter(events, text, by_date=action == "delete", by_time=action == "delete")
        if not scoped and not matches:
            return None
        if not _hint(text) and not has_date_expression(text) and not reference and not _BULK.search(text):
            return "schedule_missing", "어떤 일정을 바꿀까요? 이름이나 날짜를 말씀해 주세요.", False
        if not matches:
            return "schedule_missing", "조건에 맞는 일정을 찾지 못했어요. 이름이나 날짜를 다시 말씀해 주세요.", False
        if action == "delete" and _BULK.search(text):
            remember_events(user_id, matches[:5])
            _put(_pending, user_id, kind="delete_all", ids=[e["id"] for e in matches], request=text)
            return "schedule_delete_confirm", f"아래 일정 {len(matches)}개와 연결된 알람을 모두 삭제할까요?\n" + _choices(matches), False
        if len(matches) > 1:
            remember_events(user_id, matches[:5])
            _put(_pending, user_id, kind=f"{action}_select", ids=[e["id"] for e in matches], request=text)
            return "schedule_select", "어떤 일정인가요? '첫 번째 거'처럼 말해 주세요.\n" + _choices(matches), False
        return ("schedule_delete", *_delete_events(user_id, matches)) if action == "delete" else ("schedule_update", *_move_event(user_id, matches[0], text))
