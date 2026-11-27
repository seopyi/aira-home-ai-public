"""Explicit date checklist commands; never infer a rigid daily schedule."""
import re
from datetime import timedelta

from aria_core.db import daily_plan
from aria_core.db.connection import atomic
from aria_core.time_utils import now_local
from .utterance_policy import non_execution_reason


def handle(text: str, user_id: str) -> tuple[str, bool] | None:
    if non_execution_reason(text):
        return None
    complete = re.fullmatch(r"(?:(오늘|어제)\s*(?:할\s*일(?:에서|중)?\s*)?)?(.+?)\s*(?:완료(?:했어|했어요)?|다\s*했어|끝냈어|끝냈어요|했어|했어요|체크해\s*줘)[.!]*", text)
    if complete:
        day = (now_local() - timedelta(days=1 if complete[1] == '어제' else 0)).date().isoformat()
        def key(value):
            return re.sub(r"(?:하기|해두기)$", "", re.sub(r"\s+", "", value))
        matches = [row for row in daily_plan.list_items(user_id, day) if key(row['title']) == key(complete[2])]
        if len(matches) > 1:
            return "같은 이름의 할 일이 여러 개라서 체크하지 않았어요. 꾸준히에서 원하는 항목을 골라 주세요.", False
        if matches:
            row = matches[0]
            updated = daily_plan.complete_item(user_id, row['id'])
            return f"'{row['title']}'을 꾸준히의 {complete[1] or '오늘'} 할 일에 체크했어요.", row['completed_at'] != updated['completed_at']
    supplement_add = re.fullmatch(r"(?:내\s*)?영양제(?:\s*목록)?\s*(?:에|로)\s*(.+?)\s*(?:추가해\s*(?:줘|주세요)|넣어\s*줘)[.!]*", text)
    if supplement_add:
        from aria_core.db.goals import list_goals, update_goal, _supplement_names
        goals = [g for g in list_goals(user_id=user_id, status='active') if g.get('source_ref') == 'daily-check:supplements' or '영양제' in g['title']]
        if len(goals) != 1:
            return "꾸준히에 영양제 실천을 하나 선택하거나 먼저 추가해 주세요.", False
        goal = goals[0]
        names = [name.strip() for name in re.split(r"[,，]|\s+그리고\s+|(?:이랑|랑|하고)\s+", supplement_add[1]) if name.strip()]
        try:
            names = _supplement_names(goal['supplement_names'] + names)
        except ValueError as exc:
            return str(exc), False
        changed = names != goal['supplement_names']
        if changed:
            update_goal(goal['id'], user_id=user_id, supplement_names=names)
        return "꾸준히의 챙길 영양제 목록에 저장했어요: " + ', '.join(names), changed
    query = re.fullmatch(r"(오늘|내일)\s*할\s*일\s*(?:목록\s*)?(?:좀\s*)?(?:보여\s*줘|알려\s*줘|읽어\s*줘|브리핑해\s*(?:줘|봐))[.!?]*", text)
    addition = re.fullmatch(r"(오늘|내일)\s*할\s*일(?:\s*정리)?\s*[:：]\s*(.+)", text, re.DOTALL)
    spoken = re.fullmatch(
        r"(오늘|내일)\s*할\s*일(?:\s*목록)?\s*(?:에|로)?\s+(.+?)\s*"
        r"(?:적어\s*(?:줘|주세요|주오)|넣어\s*줘|추가해\s*줘|저장해\s*줘|정리해\s*줘)[.!]*", text,
    )
    addition = addition or spoken
    match = query or addition
    if not match or non_execution_reason(text):
        return None
    day = (now_local() + timedelta(days=1 if match[1] == "내일" else 0)).date().isoformat()
    if query:
        items = daily_plan.list_items(user_id, day)
        if not items:
            return f"{match[1]}에 적어 둔 할 일이 없어요. ‘{match[1]} 할 일: 책 반납, 과제 제출’처럼 남겨 주세요.", False
        return f"{match[1]} 할 일이에요.\n" + "\n".join(
            ("✓ " if row["completed_at"] else "○ ") + row["title"] for row in items), False
    if spoken and re.search(r"이란\s|라는\s", match[2]):
        return (f"할 일 이름이 ‘{match[2]}’로 들렸어요. 항목을 정확히 나누기 어려워 아직 저장하지 않았어요. "
                "‘내일 할 일로 책 반납 그리고 과제 제출 적어줘’처럼 다시 말씀해 주세요."), False
    separators = r"[,，\n]+|\s+그리고\s+|(?:이랑|랑|하고)\s+" if spoken else r"[,，\n]+"
    titles = [title.strip(" -•\t") for title in re.split(separators, match[2]) if title.strip(" -•\t")]
    if not titles or len(titles) > 30 or any(len(title) > 200 for title in titles):
        return "할 일은 한 번에 30개까지, 각각 200자 이내로 적어 주세요.", False
    from .life_understanding import _COMPACT, clock_at, Clarify
    from .life_conversation import set_wake_plan
    try:
        wake_times = [clock_at(match[1] + ' ' + title, now_local(), 'wake', 'plan')[0]
                      for title in titles if '기상' in title and _COMPACT.fullmatch(match[1] + ' ' + title)]
        if len(set(wake_times)) > 1:
            return "하루의 기상 시각은 하나로 정해 주세요. 아직 저장하지 않았어요.", False
        if any(at <= now_local() for at in wake_times):
            return "앞으로 기상할 시각을 알려주세요. 이미 일어난 시각이면 기상 기록으로 말씀해 주세요.", False
        with atomic():
            for at in wake_times:
                set_wake_plan(user_id, at, now_local())
            for title in titles:
                daily_plan.add_item(user_id, day, title)
    except (Clarify, ValueError) as exc:
        return str(exc), False
    return f"{match[1]} 할 일 {len(titles)}개를 적어뒀어요. 아침 브리핑에서 먼저 알려드릴게요.", True
