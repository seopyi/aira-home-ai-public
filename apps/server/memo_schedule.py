"""메모 줄 → 일정·할 일. 해석(미리보기)과 등록(적용)을 나눈다.

설계(still-focus-desktop `docs/aria-sync.md` 5장):
- 사람이 버튼을 눌렀을 때만 해석하고, 확인 화면에서 고른 것만 등록한다.
- 메모(원본)는 서버가 고치지 않는다. 일정·할 일(가공 데이터)은 따로 저장하고,
  어느 메모의 어느 줄에서 왔는지 `desk_note_links`에 남긴다.
- 같은 줄은 두 번 등록하지 않는다. 줄 글이 바뀌었으면 [다시 반영]으로 기존 항목을 고친다.

미리보기는 아무것도 저장하지 않는다. 적용은 미리보기 결과를 사람이 고친 값을 받는다.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from aria_core.db import desk_sync
from aria_core.db.connection import Q, atomic, fetchone, get_conn
from aria_core.time_utils import now_local

from .nlp.date_parser import has_date_expression, has_time_expression, parse_datetime, parse_time_range
from .nlp.entity_extractor import extract_title

MAX_ITEMS = 30
TITLE_LIMIT = 100
KINDS = ("event", "task")

# "- ", "* ", "• ", "1. ", "- [ ] " 같은 목록 머리는 제목에 넣지 않는다.
_BULLET = re.compile(r"^\s*(?:[-*•·]\s*(?:\[[ xX]\]\s*)?|\d{1,2}[.)]\s+|\[[ xX]\]\s*)")
# 메모에는 "12/20"처럼 적는 일이 많다. 해석기는 "12월 20일"만 알아서 바꿔 준다.
_SLASH_DATE = re.compile(r"(?<![\d/])(1[0-2]|0?[1-9])/(3[01]|[12]\d|0?[1-9])(?![\d/])")
_PERIOD = re.compile(r"오전|오후|아침|점심|낮|저녁|밤|새벽|자정|\d{1,2}:\d{2}")
_CLOCK = re.compile(r"\d{1,2}\s*시(?!간)|\d{1,2}:\d{2}")
_DEADLINE = re.compile(r"까지")


def _clean(line: str) -> str:
    return _BULLET.sub("", line).strip()


def _for_parser(text: str) -> str:
    return _SLASH_DATE.sub(lambda m: f"{int(m.group(1))}월 {int(m.group(2))}일", text)


def _iso(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat(timespec="seconds")


def interpret(line: str, now: datetime | None = None) -> dict | None:
    """한 줄을 일정·할 일 후보로 해석한다. 날짜도 시간도 없으면 None.

    음성 오인식 교정(`stt_corrector`)은 쓰지 않는다. 키보드로 쓴 글에 적용하면
    "24일"이 "내일"로 바뀐다(aria-sync.md 5장).
    """
    now = now or now_local()
    text = _clean(line)
    if not text:
        return None
    parsed_text = _for_parser(text)
    if not (has_date_expression(parsed_text) or has_time_expression(parsed_text)):
        return None
    span = parse_time_range(parsed_text, now=now)
    start = span[0] if span else parse_datetime(parsed_text, now=now)
    if start is None:
        return None
    end = span[1] if span else start + timedelta(hours=1)
    has_clock = bool(_CLOCK.search(parsed_text))
    # "3시 병원"은 새벽이 아니다. 오전·새벽이라고 쓰지 않은 1~6시는 오후로 본다 (aria-sync.md 5장).
    if has_clock and not _PERIOD.search(parsed_text) and 1 <= start.hour <= 6:
        start, end = start + timedelta(hours=12), end + timedelta(hours=12)
    deadline = bool(_DEADLINE.search(text))
    kind = "event" if has_clock and not deadline else "task"
    title = extract_title(parsed_text)
    title = re.sub(r"^(?:까지|부터)\s*", "", title).strip(" ,.!?~") or text
    return {
        "kind": kind,
        "title": title[:TITLE_LIMIT],
        "start_at": _iso(start),
        "end_at": _iso(end),
        "due_at": _iso(start),
        "has_time": has_clock,
    }


def _lines(body: str) -> list[tuple[int, str]]:
    """(1부터 세는 줄 번호, 앞뒤 공백을 뺀 줄). 빈 줄은 뺀다."""
    return [(number, line.strip()) for number, line in enumerate(body.splitlines(), start=1) if line.strip()]


def _item(kind: str, item_id: str, user_id: str) -> dict | None:
    table = "events" if kind == "event" else "tasks"
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q(f"SELECT id, title FROM {table} WHERE id=? AND user_id=?"), (item_id, user_id))
        return fetchone(cur)
    finally:
        conn.close()


def _conflicts(user_id: str, start_at: str, end_at: str, title: str) -> tuple[list[dict], bool]:
    from aria_core.db.calendar import list_events
    from .schedule_planner import find_conflicts

    start, end = datetime.fromisoformat(start_at), datetime.fromisoformat(end_at)
    day = start.date().isoformat()
    events = list_events(user_id, start_date=f"{day}T00:00:00", end_date=f"{end.date().isoformat()}T23:59:59")
    overlapping = find_conflicts(events, start_dt=start, end_dt=end)
    same = re.sub(r"\s+", "", title)
    duplicate = any(re.sub(r"\s+", "", str(event.get("title") or "")) == same
                    and str(event.get("start_at") or "")[:10] == day for event in events)
    return [{"id": event["id"], "title": event["title"], "start_at": event["start_at"]} for event in overlapping], duplicate


def _link_state(link: dict | None, user_id: str) -> tuple[str, dict | None]:
    if not link or not link.get("item_id"):
        return "new", None
    item = _item(link["kind"], link["item_id"], user_id)
    if not item:
        # 일정을 지웠으면 그 줄은 다시 등록할 수 있다.
        return "new", None
    return "linked", {"kind": link["kind"], "id": item["id"], "title": item["title"]}


def preview(user_id: str, key: str, lines: list[int] | None = None, now: datetime | None = None) -> dict:
    """메모 한 장의 후보. 저장하지 않는다.

    ``lines``를 주면 그 줄만 본다(PC처럼 줄을 골라 누를 때). 그때는 날짜가 없는 줄도
    날짜 없는 할 일 후보로 돌려준다.
    """
    note = desk_sync.get_note(user_id, key)
    if note is None:
        return {"key": key, "version": 0, "candidates": []}
    now = now or now_local()
    present = _lines(note["body"])
    texts = {text for _, text in present}
    links = desk_sync.list_links(user_id, key)
    by_text = {link["line_text"]: link for link in links}
    # 글이 바뀐 줄을 찾는다: 같은 줄 번호에 링크가 있는데 그 링크의 옛 글이 메모 어디에도 없다.
    orphan_by_line = {link["line_no"]: link for link in links if link["line_text"] not in texts}
    wanted = set(lines) if lines else None
    candidates = []
    for number, text in present:
        if wanted is not None and number not in wanted:
            continue
        found = interpret(text, now)
        if found is None:
            if wanted is None:
                continue
            found = {"kind": "task", "title": _clean(text)[:TITLE_LIMIT], "start_at": None, "end_at": None,
                     "due_at": None, "has_time": False}
        status, linked = _link_state(by_text.get(text), user_id)
        if status == "new" and number in orphan_by_line:
            old_status, old = _link_state(orphan_by_line[number], user_id)
            if old_status == "linked":
                status, linked = "changed", {**old, "line_text": orphan_by_line[number]["line_text"]}
        candidate = {"line": number, "text": text, **found, "status": status, "linked": linked,
                     "conflicts": [], "duplicate": False}
        if found["kind"] == "event" and found["start_at"] and status == "new":
            candidate["conflicts"], candidate["duplicate"] = _conflicts(user_id, found["start_at"], found["end_at"], found["title"])
        candidates.append(candidate)
    return {"key": key, "version": note["version"], "candidates": candidates[:MAX_ITEMS]}


def _valid_time(value, label: str) -> str:
    try:
        return _iso(datetime.fromisoformat(str(value)))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}을 확인해 주세요.") from exc


def _checked(item: dict) -> dict:
    kind = item.get("kind")
    if kind not in KINDS:
        raise ValueError("종류는 일정이나 할 일이어야 해요.")
    title = " ".join(str(item.get("title") or "").split())
    if not title or len(title) > TITLE_LIMIT:
        raise ValueError(f"제목은 1~{TITLE_LIMIT}자로 적어 주세요.")
    checked = {"kind": kind, "title": title, "line": int(item.get("line") or 0), "text": str(item.get("text") or "").strip()}
    if kind == "event":
        checked["start_at"] = _valid_time(item.get("start_at"), "시작 시각")
        end = item.get("end_at") or _iso(datetime.fromisoformat(checked["start_at"]) + timedelta(hours=1))
        checked["end_at"] = _valid_time(end, "끝 시각")
        if checked["end_at"] <= checked["start_at"]:
            raise ValueError("끝 시각은 시작 시각보다 뒤여야 해요.")
    else:
        checked["due_at"] = _valid_time(item["due_at"], "마감") if item.get("due_at") else None
    return checked


def _create(user_id: str, item: dict) -> str:
    from aria_core.db.calendar import add_event, add_task

    if item["kind"] == "event":
        # add_event가 알림을 잡는다(_sync_event_reminders_safely). 기존 알림 흐름을 그대로 탄다.
        return add_event(user_id=user_id, title=item["title"], start_at=item["start_at"], end_at=item["end_at"])
    return add_task(user_id=user_id, title=item["title"], due_at=item["due_at"])


def _update(item_id: str, item: dict) -> None:
    from aria_core.db.calendar import update_event, update_task

    if item["kind"] == "event":
        update_event(item_id, title=item["title"], start_at=item["start_at"], end_at=item["end_at"])
    else:
        update_task(item_id, title=item["title"], due_at=item["due_at"])


def apply(user_id: str, key: str, items: list[dict]) -> dict:
    """확인 화면에서 고른 후보만 등록한다.

    - 메모에 그 줄 글이 지금도 있어야 한다. 없으면 건너뛴다(그사이 메모가 바뀜).
    - 이미 등록된 줄은 다시 만들지 않는다(두 번 눌러도, 두 기기에서 눌러도 하나).
    - ``replace``(= 미리보기의 ``linked.line_text``)를 주면 그 옛 줄에서 만든 항목을 고친다([다시 반영]).
    """
    if not items:
        raise ValueError("등록할 줄을 골라 주세요.")
    if len(items) > MAX_ITEMS:
        raise ValueError(f"한 번에 {MAX_ITEMS}줄까지 등록할 수 있어요.")
    checked = [(_checked(item), item.get("replace")) for item in items]
    note = desk_sync.get_note(user_id, key)
    present = {text: number for number, text in reversed(_lines(note["body"]))} if note else {}
    links = {link["line_text"]: link for link in desk_sync.list_links(user_id, key)}
    result = {"created": [], "updated": [], "skipped": []}
    for item, replace in checked:
        text = item["text"]
        if text not in present:
            result["skipped"].append({"text": text, "reason": "메모에서 그 줄이 바뀌었거나 지워졌어요."})
            continue
        line_no = present[text]
        with atomic():
            if replace:
                old = links.get(str(replace))
                if not old or not old["item_id"] or old["kind"] != item["kind"] or not _item(old["kind"], old["item_id"], user_id):
                    result["skipped"].append({"text": text, "reason": "다시 반영할 일정을 찾지 못했어요."})
                    continue
                _update(old["item_id"], item)
                desk_sync.set_link(user_id, key, text, line_no=line_no, kind=item["kind"], item_id=old["item_id"],
                                   old_text=str(replace))
                result["updated"].append({"text": text, "kind": item["kind"], "id": old["item_id"], "title": item["title"]})
                continue
            existing = desk_sync.claim_link(user_id, key, text, line_no, item["kind"])
            if existing and existing["item_id"] and _item(existing["kind"], existing["item_id"], user_id):
                result["skipped"].append({"text": text, "reason": "이미 등록한 줄이에요.", "id": existing["item_id"]})
                continue
            item_id = _create(user_id, item)
            desk_sync.set_link(user_id, key, text, line_no=line_no, kind=item["kind"], item_id=item_id)
            result["created"].append({"text": text, "kind": item["kind"], "id": item_id, "title": item["title"]})
    return result
