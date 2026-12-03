"""Classify non-executing utterances before tool selection or pending actions.

This layer never guesses a tool from a keyword. Polite requests ending in a
question mark are still requests; condition/action plans stay with their planner.
"""
import re


_LANGUAGE = r"(?:영어|한국어|중국어|일본어|프랑스어|스페인어|독일어|베트남어|러시아어|아랍어)"
_PREVIOUS_REPLY = r"(?:(?:방금|직전|이전)\s*(?:한\s*)?(?:답변|대답|말|문장|내용)|네\s*(?:답변|대답))"
_TRANSLATE = re.compile(
    rf"번역\s*(?:해\s*(?:줘|주|줄|봐|달라)?|하(?:면|는|려면))|"
    rf"{_LANGUAGE}\s*로\s*(?:(?:어떻게|뭐라고)\s*(?:말|하|해|읽|쓰)|(?:말|표현)해\s*(?:줘|주|줄)|[?.!？]*$)"
)
_DRAFT = re.compile(
    r"(?:문구|문장|초안|예문|답장|인사말|소개글|메시지|편지|메일|이메일|카톡)"
    r"(?:을|를|은|는)?\s*(?:(?:한\s*줄|짧게|하나|좀)\s*)*"
    r"(?:써\s*(?:줘|주세|줄래)|작성해\s*(?:줘|주세|줄래)|만들어\s*(?:줘|주세|줄래))"
)
_REVISE = re.compile(
    rf"(?:{_PREVIOUS_REPLY}|이\s*(?:문장|문구)|이\s*표현|그\s*(?:문장|문구)|그\s*표현)"
    r".*(?:바꿔|고쳐|다듬어|줄여|요약해|다시\s*(?:써|설명))|"
    r"^(?:그걸|그거|그\s*말|방금\s*거)(?:을|를)?\s+(?:반말|존댓말)\s*로\s*(?:바꿔|고쳐)|"
    r"(?:반말|존댓말)\s*로\s*다시\s*(?:써|말해)|"
    r"^(?:(?:이모지|이모티콘)(?:은|는|을|를)?\s*빼고\s*)?(?:좀\s*|더\s*)*"
    r"(?:짧게|쉽게|간단하게)(?:\s*(?:해\s*(?:줘|주세요)|다시\s*(?:써|설명해)(?:줘|주세요)?))?\s*[.?!？]*$"
)
_EXPAND = re.compile(
    r"(?:(?:그럼|그러면|혹시)\s+)?(?:"
    r"(?P<detail>(?:(?:조금|좀|더)\s*)*(?:자세히|구체적으로)"
    r"(?:\s*(?:설명해|말해|알려|해)\s*(?:줘|주세요|줄래)?)?)|"
    r"(?P<example>예를\s*(?:들면|들어\s*(?:봐|줘|주세요)?))|"
    r"(?P<next>그\s*다음(?:은|엔|에는)?)|"
    r"(?P<more>더\s*알려\s*줘|또\s*있(?:어(?:요)?|을까))|"
    r"(?P<alternative>(?:(?:또\s*)?다른|추가로)\s*(?:방법|예(?:시)?|대안|아이디어)(?:은|는|도|를)?"
    r"(?:\s*(?:더\s*)?(?:있어(?:요)?|있을까|알려\s*줘|보여\s*줘))?|"
    r"(?:예(?:시)?|방법|아이디어)(?:를)?\s*하나\s*더(?:\s*(?:알려|보여)\s*줘)?)"
    r")\s*[.?!？]*"
)
_ACKNOWLEDGEMENT = re.compile(
    r"(?:응|어|네|예|그래|좋아|맞아|맞아요|좋습니다|알겠어|알겠어요|알았어|오케이)[.!?？\s]*"
)


def expansion_request(text: str) -> str | None:
    match = _EXPAND.fullmatch(text)
    return match.lastgroup if match else None


def text_request(text: str) -> str | None:
    """Distinguish requests about wording from commands mentioned in that wording."""
    if _TRANSLATE.search(text) and not re.search(r"번역\s*(?:기록|할\s*일|일정|알람)", text):
        return "translate"
    if expansion_request(text):
        return "expand"
    if _DRAFT.search(text):
        return "draft"
    if _REVISE.search(text) and not re.search(r"^(?:앞으로|항상|이제부터)|말투\s*(?:설정|변경)", text):
        return "revise"
    return None


def refers_to_previous_reply(text: str) -> bool:
    return bool(re.search(_PREVIOUS_REPLY, text)
                or re.match(r"^(?:그걸|그거|방금\s*거|그\s*말)(?:을|를)?\s", text)
                or re.fullmatch(rf"{_LANGUAGE}\s*로\s*[.?!？]*", text))


def translation_source(text: str) -> str:
    quoted = re.search(r'''"([^"]+)"|(?<![A-Za-z0-9])'(.+?)'(?![A-Za-z0-9])|“([^”]+)”|‘([^’]+)’|「([^」]+)」|『([^』]+)』''', text)
    if quoted:
        return next(part for part in quoted.groups() if part)
    language = re.search(rf"{_LANGUAGE}\s*로", text)
    if not language:
        return ""
    source = re.sub(r"(?:라는?\s*(?:말|문장|표현))?(?:을|를)$", "", text[:language.start()].strip()).strip()
    return "" if re.fullmatch(r"(?:이|다음|아래)\s*(?:문장|글|내용|말|표현)", source) else source


def is_acknowledgement(text: str) -> bool:
    return bool(_ACKNOWLEDGEMENT.fullmatch(text))


def asks_for_advice(text: str) -> bool:
    return bool(re.search(
        r"뭐라고\s*(?:위로|조언|답장|답해|말해|해야)|"
        r"(?:해도|쉬어도|가도|자도|먹어도|마셔도)\s*(?:될까|괜찮)|"
        r"어떻게.{0,28}(?:좋을까|나을까|해야\s*할까|하면\s*될까)",
        text,
    ))


def non_execution_reason(text: str) -> str | None:
    if re.search(r"(?:했|먹었|마셨|일어났|챙겼|복용했)다고\s*(?:말했|했|하더)", text):
        return "quoted"
    if re.search(r"^(?:엄마|아빠|친구|동생|형|누나|지인|아내|남편)(?:이|가|는).*(?:일어났|일어남|기상|깼|잤|마셨|먹었|챙겼|복용했|운동했)", text):
        return "third_party"
    if re.search(r"(?:라는?\s*(?:문장|말|표현)|라고\s*(?:하면|말하면|했|물어))", text) and re.search(r"번역|뜻|의미|하면|물어", text):
        return "quoted"
    if re.search(r"(?:했다면|했으면|났다면|잤다면|일어나면|잠들면|맞추면|끝내면|추가하면|삭제하면|취소하면|바꾸면|변경하면|수정하면)|기상\s*(?:완(?:료)?|함)(?:이)?(?:면|라면)", text):
        return "hypothetical"
    if re.search(r"(?:하면|해도|주면|자면)\s*(?:어때|될까|좋을까|괜찮|돼)|(?:갈까|할까|맞출까|지울까|삭제할까|취소할까)", text):
        return "hypothetical"
    if re.search(r"(?:했|마셨|일어났|일어낫).*(?:건|거|게)\s*아니|(?:안|못)\s*(?:마셨|먹었|일어났|일어낫|했|갔)|(?:마시|깨우|맞추|울리|기록하|저장하|미루)지\s*(?:마|말)|취소\s*안\s*해도|기상\s*(?:완(?:료)?|함)\s*(?:은|는|이|가)?\s*(?:아님|아니)", text):
        return "negative"
    # "했어?" is a status question, while "해줄래?" authorizes an action.
    if re.search(r"(?:했어|됐어|마셨어|마셨|일어났어|일어났|먹었어|끝냈어|다녀왔어)\s*\?\s*$|(?:했|마셨|일어났|먹었|운동했)(?:냐|니|나요)|물어본\s*(?:거|건)", text):
        return "question"
    if re.search(r"(?:자서|잠들어서|일어나|일어날|기상).*(?:려고\s*해|려고|예정|계획)|일어나면\s*좋겠", text):
        return "plan"
    if re.search(r"(?:했|마셨|일어났|끝냈|먹었|등록됐|추가됐|삭제됐)(?:는지|을까)|(?:등록|추가|삭제|완료)(?:되어|돼)\s*있", text):
        return "question"
    domain = re.search(r"일정|약속|할\s*일|알람|알림|기록|수면|취침|기상|일어남|일어났음|깨어났|물|운동|공부|영양제|비타민|오메가|유산균|(?:10|십)\s*분\s*만?\s*더", text)
    polite_request = re.search(r"(?:줘(?:요)?|주세요|줄래(?:요)?|줄\s*수\s*있(?:어|나요)|부탁해(?:요)?)\s*[?!.]*$", text)
    if domain and not polite_request and (text.rstrip().endswith('?') or re.search(r"(?:됐나|했나|있나|없나|인가요|했나요)\s*$", text)):
        return "question"
    return None


def clear_topic_references(user_id: str) -> None:
    from . import local_actions, schedule_commands, command_plan
    for store in (local_actions._recent_tasks, local_actions._recent_alarms, schedule_commands._recent, command_plan._recent):
        store.pop(user_id, None)


def status_reply(text: str, user_id: str, now=None) -> str | None:
    """Answer a status question from storage instead of proposing a new write."""
    from aria_core.db.calendar import list_alarms, list_events, list_tasks, get_today_water_summary
    from aria_core.db.goals import list_goals
    from . import command_plan, local_actions
    from .nlp.date_parser import has_date_expression, parse_datetime, parse_date_range
    from aria_core.time_utils import now_local
    from datetime import datetime
    now = now or now_local()
    def clock(value):
        date = datetime.fromisoformat(value)
        return f"{date.month}월 {date.day}일 {date:%H:%M}"
    compact = re.sub(r"\s+", "", text)
    if re.search(r"물\s*마", text):
        water = get_today_water_summary(user_id)
        parts = []
        if water.get('total_ml'): parts.append(f"{water['total_ml']}mL")
        if water.get('legacy_cups'): parts.append(f"용량 없이 기록한 {water['legacy_cups']}잔")
        return "오늘 물 기록은 " + "와 ".join(parts) + "이에요." if parts else "오늘 물을 마셨다는 기록은 아직 없어요."
    if re.search(r"알람|알림", text):
        rows = list_alarms(user_id=user_id)
        named = [r for r in rows if re.sub(r"\s+", "", r['title']) in compact]
        if named: rows = named
        if rows: command_plan.remember_change(user_id, 'alarm', rows)
        return "현재 등록된 알람은 " + ", ".join(f"{r['title']} {clock(r['trigger_at'])}" for r in rows[:5]) + "예요." if rows else "현재 등록된 알람은 없어요."
    if re.search(r"할\s*일", text):
        all_rows = list_tasks(user_id=user_id, include_completed=True)
        rows = [r for r in all_rows if re.sub(r"\s+", "", r['title']) in compact]
        if not rows and re.search(r"남은|목록|뭐|몇\s*개|할\s*일.*(?:알려|보여)", text):
            rows = [r for r in all_rows if not r['is_completed']]
        if rows:
            local_actions.remember_tasks(user_id, rows)
            command_plan.remember_change(user_id, 'task', rows)
            return " · ".join(f"'{r['title']}' 할일은 {'완료됐어요' if r['is_completed'] else '아직 완료되지 않았어요'}" for r in rows)
        return "말씀하신 이름과 일치하는 할일 기록은 없어요."
    if re.search(r"일정|약속", text):
        all_rows = list_events(user_id=user_id)
        rows = [r for r in all_rows if re.sub(r"\s+", "", r['title']) in compact]
        if not rows and re.search(r"일정.*(?:뭐|목록|알려|보여|있어)|앞으로", text):
            rows = all_rows
        if has_date_expression(text):
            span = parse_date_range(text, now=now)
            when = parse_datetime(text, now=now)
            if span: rows = [r for r in rows if span[0].isoformat() <= r['start_at'][:10] <= span[1].isoformat()]
            elif when: rows = [r for r in rows if r['start_at'][:10] == when.date().isoformat()]
        if rows:
            command_plan.remember_change(user_id, 'event', rows)
            return "현재 남아 있는 일정은 " + ", ".join(f"{r['title']} {clock(r['start_at'])}" for r in rows) + "예요."
        return "말씀하신 이름과 일치하는 일정은 없어요."
    for goal in list_goals(user_id=user_id):
        alias = re.sub(r"(?:챙기기|하기|가기)$", "", re.sub(r"\s+", "", goal['title']))
        if goal.get('source_ref') == 'daily-check:supplements': alias = '영양제'
        if alias and alias in compact:
            status = goal.get('practice_summary', {}).get('today_status')
            return f"'{goal['title']}'는 " + ({'practice': '오늘 실천한 기록이 있어요.', 'rest': '오늘 쉬기로 기록되어 있어요.'}.get(status, '오늘 실천 기록이 아직 없어요.'))
    return None
