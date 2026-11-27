"""Ground complete local plans in owner data and commit all steps together."""
from __future__ import annotations

import re
import logging
import time
from datetime import datetime, timedelta
from aria_core.db import calendar as db
from aria_core.db.connection import atomic, get_conn, Q
from aria_core.time_utils import now_local, now_iso
from .nlp import parse
from .nlp.date_parser import has_date_expression, has_time_expression, parse_datetime, parse_time_range, parse_date_range, parse_change_datetime
from .nlp.entity_extractor import extract_title, extract_duration_minutes, _DATE_TIME_PATTERNS
from . import local_actions as actions, schedule_commands as calendar

_pending: dict[str, dict] = {}
_recent: dict[str, dict] = {}
_undo: dict[str, dict] = {}
logger = logging.getLogger(__name__)
_CONDITION = re.compile(r"[가-힣]+(?:으면|다면|라면)|(?:오|되|끝나|가능하|있|없)면|경우에만|때만|만약")
_WISH = re.compile(r"(해|깨워|알려|옮겨|바꿔|챙겨|남겨|넣어|잡아)\s*(?:줬|두었|뒀|놓았|놓|두|주었|주)으면\s*좋겠(?:어요|어)")
_ALARM_STOP = re.compile(r"(?:울리지|안\s*울리).*?(?:해|마|줘)|끄\s*(?:줘|주세요)|꺼\s*(?:줘|주세요)|해제\s*해")
_REOPEN = re.compile(r"완료\s*(?:취소|해제)|체크\s*해제|미완료\s*(?:로|처리)")
_TABLES = {"event":"events", "task":"tasks", "alarm":"alarms"}
_FIELDS = {
    "event":"id user_id title description start_at end_at location category priority is_all_day recurrence_rule is_completed created_at updated_at".split(),
    "task":"id user_id title description due_at priority is_completed completed_at created_at updated_at".split(),
    "alarm":"id user_id event_id task_id trigger_at alarm_type delivery_mode title reason source_text priority dedupe_key payload_json is_triggered escalation_count last_escalation_at created_at updated_at".split(),
}


class Clarify(Exception):
    def __init__(self, answer, index=0, kind="time", choices=None, domain=None):
        self.answer, self.index, self.kind, self.choices = answer, index, kind, choices or []
        self.domain = domain


def _compact(text): return re.sub(r"\s+", "", text or "")


def _rows(domain, user, all_rows=False):
    if domain=="event": return db.list_events(user_id=user,include_completed=all_rows)
    if domain=="task": return db.list_tasks(user_id=user,include_completed=all_rows)
    return db.list_alarms(user_id=user,include_triggered=all_rows)


def _version(domain,row): return tuple(row.get(k) for k in _FIELDS[domain])


def _split(text):
    text=re.sub(r"(추가|등록|삭제|취소|완료|변경|수정)\s*하고\s*",r"\1해줘 그리고 ",text)
    text=re.sub(r"해\s*주고\s*|해줘\s*그리고\s*", "해줘 그리고 ",text)
    return [p.strip(" ,.;") for p in re.split(r"\s*그리고\s*|;|\n",text) if p.strip(" ,.;")]


def _condition(text):
    text=_WISH.sub(r"\1줘",text)
    for pattern,kind in ((r"(?:가|이)?\s*비어\s*있으면|(?:일정이\s*)?겹치지\s*않으면","free"),
                         (r"(?:같은|동일한|중복(?:된)?)\s*(?:할\s*일|일정|알람)(?:이|가)?\s*없으면","absent")):
        m=re.search(pattern,text)
        if m:return text[:m.start()]+" "+text[m.end():],kind
    if _CONDITION.search(text):
        raise Clarify("그 조건은 현재 기록만으로 판단할 수 없어요. 조건을 빼거나 일정 충돌·중복 조건으로 말씀해 주세요.",kind="unsupported")
    return text,None


def _context(domain,user):
    recent=_recent.get(user)
    recent=recent if recent and recent["domain"]==domain else None
    fallback=actions._recent_tasks.get(user) if domain=="task" else calendar._get(calendar._recent,user) if domain=="event" else actions._recent_alarms.get(user)
    if recent and recent["expires"]>time.monotonic() and (not fallback or recent["expires"]>=fallback["expires"]):
        return {"ids":[r["id"] for r in recent["rows"]],"versions":{r["id"]:_version(domain,r) for r in recent["rows"]},"expires":recent["expires"]}
    if fallback and fallback["expires"]>time.monotonic():
        if domain=="alarm":
            row=fallback["row"]
            return {"ids":[row["id"]],"versions":{row["id"]:_version(domain,row)},"expires":fallback["expires"]}
        return fallback
    return None


def remember_change(user,domain,rows):
    _recent[user]={"domain":domain,"rows":rows,"expires":time.monotonic()+600}


def _matches(domain,text,user):
    reference=bool(calendar._POINTER.search(text) or calendar._ORDINAL.search(text))
    rows=_rows(domain,user,domain=="task" and bool(reference or _REOPEN.search(text) or re.search(r"완료(?:한|된)|끝낸|끝난|처리한",text)))
    literal=[r for r in rows if _compact(r.get("title")) and _compact(r["title"]) in _compact(text)]
    if literal:
        longest=max(len(_compact(r["title"])) for r in literal)
        rows=[r for r in literal if len(_compact(r["title"]))==longest]
    elif calendar._POINTER.search(text) or calendar._ORDINAL.search(text):
        recent=_context(domain,user)
        ids=recent.get("ids",[]) if recent else [];versions=recent.get("versions",{}) if recent else {}
        current={r["id"]:r for r in rows};ordinal=calendar._ORDINAL.search(text)
        if ordinal:
            token=re.match(r"첫|두|세|네|다섯|마지막|\d+",_compact(ordinal[0]))[0]
            index={"첫":0,"두":1,"세":2,"네":3,"다섯":4,"마지막":len(ids)-1}.get(token,int(token)-1 if token.isdigit() else -1)
            ids=ids[index:index+1] if index>=0 else []
        rows=[current[i] for i in ids if i in current]
        if len(rows)!=len(ids) or any(versions.get(r["id"]) not in (None,_version(domain,r),actions._version(r),calendar._version(r)) for r in rows):
            raise Clarify("방금 조회한 항목이 변경됐어요. 다시 조회해 주세요.",kind="unsupported")
    elif not calendar._BULK.search(text):
        hint=extract_title(text)
        hint=re.sub(r"알람|알림|일정|(?:이름|제목|기한|마감)(?:을|를|은|는)?|남은|앞으로|울릴|목록|보여|바꿔|옮겨"," ",hint)
        hint=re.sub(r"(?:줘|주세요|해|으로|로|을|를)\s*$","",hint.strip())
        rows=[r for r in rows if _compact(hint) and _compact(hint) in _compact(r["title"])]
    if domain in ("event","alarm") and not calendar._MOVE.search(text):
        interval=parse_date_range(text,now=now_local());dt=parse_datetime(text,now=now_local());key="start_at" if domain=="event" else "trigger_at"
        if interval:rows=[r for r in rows if interval[0]<=datetime.fromisoformat(r[key]).date()<=interval[1]]
        elif dt and has_date_expression(text):rows=[r for r in rows if r[key][:10]==dt.date().isoformat()]
    return rows


def _compile(text,user,index,selected=None,previous=None):
    clean,condition=_condition(text)
    domain="task" if re.search(r"할\s*일",clean) else "alarm" if re.search(r"알람|알림",clean) else "event"
    reference=bool(calendar._POINTER.search(clean) or calendar._ORDINAL.search(clean))
    untyped=reference and not re.search(r"일정|약속|할\s*일|알람|알림",clean)
    deferred=bool(untyped and previous and previous["action"]=="add")
    if untyped:
        if previous and previous["action"]=="delete":raise Clarify("앞에서 삭제하는 항목을 다시 변경할 수는 없어요. 다른 항목의 이름을 말씀해 주세요.",index,"unsupported")
        if deferred:domain=previous["domain"]
        else:
            contexts=[(context["expires"],d) for d in ("event","task","alarm") if (context:=_context(d,user))]
            if not contexts:raise Clarify("어떤 항목인지 이름을 말씀하거나 목록을 먼저 조회해 주세요.",index,"unsupported")
            domain=max(contexts)[1]
    amount=re.search(r"(\d+)\s*(분|시간)\s*전",clean)
    if amount and domain=="alarm" and not (calendar._DELETE.search(clean) or calendar._MOVE.search(clean) or re.search(r"목록|조회|언제|몇\s*시|보여",clean)):
        return {"action":"linked_alarm","minutes":int(amount[1])*(60 if amount[2]=="시간" else 1),"text":clean,"domain":domain,"index":index}
    rename=re.search(r"(?:이름|제목)(?:을|를)?\s*(.+?)(?:으?로)\s*(?:바꿔|변경|수정)",clean)
    reopen=domain=="task" and bool(_REOPEN.search(clean))
    delete=bool(calendar._DELETE.search(clean) or domain=="alarm" and _ALARM_STOP.search(clean)) and not reopen;update=bool(calendar._MOVE.search(clean));done=domain=="task" and bool(re.search(r"완료|끝냈|체크",clean)) and not re.search(r"완료(?:한|된)|끝낸|끝난|처리한",clean)
    query=bool(re.search(r"목록|조회|보여|뭐|언제|몇\s*시|알려",clean)) and not (delete or update or done or re.search(r"등록|추가|맞춰|알람으로",clean))
    parsed=parse(clean,now=now_local())
    action="reopen" if reopen else "rename" if rename else "delete" if delete else "update" if update else "done" if done else "query" if query else "add" if parsed.intent in {"event_add","task_add","reminder_set"} else None
    if not action:
        from .local_language import interpret
        proposal=interpret(clean,user)
        if not proposal or proposal.intent=="chat":raise Clarify("모든 작업을 이해하지 못해서 아직 변경하지 않았어요. 일정·할일·알람별로 다시 말씀해 주세요.",index,"unsupported")
        domain="task" if proposal.intent.startswith("task_") else "alarm" if proposal.intent.startswith("alarm_") or proposal.intent=="reminder_set" else "event"
        action={"set":"add"}.get(proposal.intent.split("_")[-1],proposal.intent.split("_")[-1]);parsed.title=proposal.subject
    step={"domain":domain,"action":action,"text":clean,"condition":condition,"index":index}
    if action=="query":return step
    if action=="add":
        title=re.sub(r"(?:일정|스케줄|알람|알림)(?:으로|로|에|을|를)?"," ",parsed.title).strip(" ,.!?")
        title=re.sub(r"^(?:같은|동일한)\s*","",title)
        if not title:raise Clarify("무엇을 등록할까요? 이름을 말씀해 주세요.",index,"unsupported")
        dt=parse_datetime(clean,now=now_local())
        if domain in ("event","alarm") and (not dt or not has_time_expression(clean)):raise Clarify(f"'{title}' 시간을 말씀해 주세요. 아직 다른 작업도 실행하지 않았어요.",index)
        if domain=="alarm" and dt<=now_local():raise Clarify("알람은 앞으로 울릴 시간으로 말씀해 주세요.",index)
        interval=parse_time_range(clean,now=now_local());duration=int((interval[1]-interval[0]).total_seconds()/60) if interval else extract_duration_minutes(clean) or 60
        if not 0<duration<=10080:raise Clarify("일정 길이는 1분부터 7일까지 말씀해 주세요.",index,"unsupported")
        step.update(title=title,dt=dt.isoformat(timespec="seconds") if dt else None,duration=duration);return step
    if deferred:
        target={"id":f"planned:{previous['index']}","user_id":user,"title":previous["title"],"is_completed":0}
        if domain=="event":target.update(start_at=previous["dt"],end_at=(datetime.fromisoformat(previous["dt"])+timedelta(minutes=previous["duration"])).isoformat(timespec="seconds"))
        elif domain=="task":target["due_at"]=previous["dt"]
        else:target["trigger_at"]=previous["dt"]
        targets=[target];step["from_step"]=previous["index"]
    else:targets=_matches(domain,clean[:rename.start()] if rename else clean,user)
    if action=="reopen":targets=[r for r in targets if r.get("is_completed")]
    if selected:targets=[r for r in targets if r["id"]==selected]
    if not targets:raise Clarify("조건에 맞는 항목을 찾지 못했어요. 이름이나 날짜를 다시 말씀해 주세요.",index,"unsupported")
    bulk=bool(calendar._BULK.search(clean))
    if len(targets)>1 and not bulk:
        raise Clarify("어떤 항목인가요? 번호나 이름을 말씀해 주세요.\n"+"\n".join(f"{i}. {r['title']} {r.get('start_at') or r.get('due_at') or r.get('trigger_at') or ''}" for i,r in enumerate(targets,1)),index,"select",targets,domain)
    if bulk and action in ("rename","update"):raise Clarify("변경할 항목을 하나 골라 주세요.",index,"select",targets,domain)
    step.update(targets=targets,bulk=bulk)
    if rename:
        title=rename[1].strip(" '\".,!?")
        if not title or len(title)>160:raise Clarify("새 이름을 160자 이내로 말씀해 주세요.",index,"unsupported")
        step["title"]=title
    elif action=="update":
        old=targets[0].get("start_at") or targets[0].get("due_at") or targets[0].get("trigger_at");base=datetime.fromisoformat(old) if old else now_local();dt=parse_change_datetime(clean,now=now_local())
        shift=re.search(r"(\d+)\s*(분|시간).*?(미뤄|당겨|늦|일찍)",clean)
        if shift:
            delta=timedelta(minutes=int(shift[1])*(60 if shift[2]=="시간" else 1));dt=base-delta if re.search(r"당겨|일찍",shift[3]) else base+delta
        else:
            if not dt or not (has_date_expression(clean) or has_time_expression(clean)):raise Clarify("어느 날짜나 시간으로 바꿀까요?",index)
            if not has_date_expression(clean):dt=dt.replace(year=base.year,month=base.month,day=base.day)
            if not has_time_expression(clean):dt=dt.replace(hour=base.hour,minute=base.minute)
        if domain=="alarm" and dt<=now_local():raise Clarify("알람은 앞으로 울릴 시간으로 말씀해 주세요.",index)
        step["dt"]=dt.isoformat(timespec="seconds")
    return step


def _check(steps,user,confirmed=False):
    future=list(_rows("event",user));previous=None; touched=set();planned_tasks=[]
    for step in steps:
        domain,action=step["domain"],step["action"]
        step.pop("skip",None)
        if action=="query":continue
        if step.get("condition") and action!="add":raise Clarify("조건부 요청은 현재 일정·할일·알람 등록에 적용할 수 있어요.",step["index"],"unsupported")
        current={r["id"]:r for r in _rows(domain,user,domain=="task" and (action=="reopen" or any(t.get("is_completed") for t in step.get("targets",[]))))}
        for target in step.get("targets",[]):
            if (domain,target["id"]) in touched:raise Clarify("같은 항목에 여러 변경이 들어왔어요. 최종 원하는 상태를 한 번으로 말씀해 주세요.",step["index"],"unsupported")
            touched.add((domain,target["id"]))
            if "from_step" not in step and (target["id"] not in current or _version(domain,current[target["id"]])!=_version(domain,target)):raise Clarify("대상이 이후에 변경되거나 삭제됐어요. 다시 요청해 주세요.",step["index"],"unsupported")
        if "from_step" in step and steps[step["from_step"]].get("skip"):
            step["skip"]="앞 작업에서 새 항목을 등록하지 않아 연결된 변경도 건너뛰었어요."
            previous=step
            continue
        if action=="linked_alarm":
            if not previous or previous["domain"]!="event" or previous["action"]!="add":raise Clarify("몇 분 전 알람인지 연결할 일정을 먼저 말씀해 주세요.",kind="unsupported")
            if datetime.fromisoformat(previous["dt"])-timedelta(minutes=step["minutes"])<=now_local():raise Clarify("일정 전 알람 시간이 이미 지났어요. 앞으로 울릴 시간으로 요청해 주세요.",kind="unsupported")
            continue
        if action=="add" and domain=="task":
            duplicate=next((r for r in _rows(domain,user)+planned_tasks if _compact(r["title"])==_compact(step["title"]) and (not step["dt"] or r.get("due_at")==step["dt"])),None)
            if duplicate and not re.search(r"하나\s*더|별도로|추가로|또\s*하나",step["text"]):step["skip"]=f"'{duplicate['title']}' 할일은 이미 등록되어 있어요."
            else:planned_tasks.append({"title":step["title"],"due_at":step["dt"]})
        if action=="add" and step.get("condition")=="absent":
            if any(_compact(r["title"])==_compact(step["title"]) for r in _rows(domain,user)):
                step["skip"]=f"같은 이름의 항목이 이미 있어서 '{step['title']}' 등록을 건너뛰었어요."
        if domain=="event" and action in ("add","update"):
            start=datetime.fromisoformat(step["dt"]);end=start+timedelta(minutes=step["duration"]) if action=="add" else start+(datetime.fromisoformat(step["targets"][0]["end_at"])-datetime.fromisoformat(step["targets"][0]["start_at"]))
            excluded={r["id"] for r in step.get("targets",[])}
            duplicate=next((r for r in future if action=="add" and r["title"]==step["title"] and r["start_at"]==step["dt"] and datetime.fromisoformat(r["end_at"])==end),None)
            conflicts=[r for r in future if r["id"] not in excluded and datetime.fromisoformat(r["start_at"])<end and datetime.fromisoformat(r["end_at"])>start]
            if step.get("skip"):pass
            elif duplicate:step["skip"]=f"'{duplicate['title']}' 일정은 이미 등록되어 있어요."
            elif conflicts and step.get("condition")=="free":step["skip"]=f"'{conflicts[0]['title']}' 일정이 겹쳐서 빈 시간 조건을 충족하지 않아요. 등록하지 않았어요."
            elif conflicts and not confirmed:raise Clarify(f"'{conflicts[0]['title']}' 일정과 겹쳐요. 요청한 작업을 모두 그대로 진행할까요?",step["index"],"confirm")
            if not step.get("skip"):future=[r for r in future if r["id"] not in excluded]+[{"id":f"planned:{step['index']}","title":step.get("title") or step["targets"][0]["title"],"start_at":step["dt"],"end_at":end.isoformat(timespec="seconds")}]
        if action=="delete" and domain=="event":future=[r for r in future if r["id"] not in {t["id"] for t in step["targets"]}]
        if step.get("bulk") and not confirmed:raise Clarify(f"항목 {len(step['targets'])}개를 모두 {'완료 처리' if action=='done' else '삭제'}할까요?",step["index"],"confirm")
        previous=step


def _snapshot(user):return {d:{r["id"]:r for r in _rows(d,user,True)} for d in _TABLES}


def record_changes(user,before):
    after=_snapshot(user)
    changes=[{"domain":d,"before":before[d].get(i),"after":after[d].get(i)} for d in _TABLES for i in before[d].keys()|after[d].keys() if before[d].get(i)!=after[d].get(i)]
    if changes:
        actions._task_undo.pop(user,None)
        calendar._undo.pop(user,None)
        _undo[user]={"changes":changes,"expires":time.monotonic()+600}
    return changes


def _execute(steps,user):
    from aria_core.alarms.service import create_or_update_alarm,schedule_reminder_dedupe_key
    answers=[];last_event=None;outputs={}
    for step in steps:
        domain,action=step["domain"],step["action"]
        if "from_step" in step:
            identities=outputs.get(step["from_step"],[])
            current={r["id"]:r for r in _rows(domain,user,True)}
            if not step.get("skip") and (not identities or any(i not in current for i in identities)):raise ValueError("A planned target was not created")
            step={**step,"targets":[current[i] for i in identities if i in current]}
        if step.get("skip"):answers.append(step["skip"]);last_event=None;continue
        if action=="query":
            completed=domain=="task" and bool(re.search(r"완료(?:한|된)|끝낸|끝난|처리한",step["text"]))
            rows=_rows(domain,user,completed)
            if completed:rows=[r for r in rows if r.get("is_completed")]
            if domain in ("event","alarm"):
                key="start_at" if domain=="event" else "trigger_at";date_range=parse_date_range(step["text"],now=now_local());dt=parse_datetime(step["text"],now=now_local())
                if date_range:rows=[r for r in rows if date_range[0]<=datetime.fromisoformat(r[key]).date()<=date_range[1]]
                elif has_date_expression(step["text"]) and dt:rows=[r for r in rows if r[key][:10]==dt.date().isoformat()]
                else:rows=[r for r in rows if datetime.fromisoformat(r.get("end_at") or r[key])>=now_local()]
            named=[r for r in rows if _compact(r["title"]) in _compact(step["text"])]
            if named:rows=named
            _recent[user]={"domain":domain,"rows":rows[:20],"expires":time.monotonic()+600}
            if domain=="event":calendar.remember_events(user,rows)
            if domain=="task":actions.remember_tasks(user,rows)
            label={"event":"일정","task":"할일","alarm":"알람"}[domain]
            answers.append(label+" 목록:\n"+"\n".join(f"{i}. {r['title']} {r.get('start_at') or r.get('due_at') or r.get('trigger_at') or ''}" for i,r in enumerate(rows[:20],1)) if rows else label+"이 없어요.")
        elif action=="linked_alarm":
            if not last_event:answers.append("일정을 새로 등록하지 않아 알람도 추가하지 않았어요.");continue
            trigger=datetime.fromisoformat(last_event["start_at"])-timedelta(minutes=step["minutes"])
            create_or_update_alarm(user_id=user,event_id=last_event["id"],trigger_at=trigger.isoformat(timespec="seconds"),title=f"{last_event['title']} {step['minutes']}분 전",alarm_type="schedule_reminder",delivery_mode="alarm" if re.search(r"소리|알람",step["text"]) else "notification",dedupe_key=schedule_reminder_dedupe_key(last_event["id"],step["minutes"]),source_text=step["text"],payload={"event_id":last_event["id"],"minutes_before":step["minutes"],"explicit_delivery":True})
            answers.append(f"'{last_event['title']}' {step['minutes']}분 전 알람도 연결했어요.")
        elif action=="add":
            if domain=="event":
                start=datetime.fromisoformat(step["dt"]);created_id=db.add_event(user,step["title"],step["dt"],(start+timedelta(minutes=step["duration"])).isoformat(timespec="seconds"));last_event=db.get_event(created_id);calendar.remember_events(user,[last_event])
            elif domain=="task":created_id=db.add_task(user,step["title"],due_at=step["dt"])
            else:created_id=create_or_update_alarm(user_id=user,title=step["title"],trigger_at=step["dt"],alarm_type="reminder",delivery_mode="alarm" if re.search(r"소리|알람",step["text"]) else "notification",dedupe_key=f"plan:{step['title']}:{step['dt']}",source_text=step["text"])
            answers.append(f"'{step['title']}' {'일정' if domain=='event' else '할일' if domain=='task' else '알람'}을 등록했어요."+(f" {step['dt']}" if step["dt"] else ""))
            created=[r for r in _rows(domain,user) if r["id"]==created_id]
            remember_change(user,domain,created)
            outputs[step["index"]]=[created_id]
        else:
            for target in step["targets"]:
                if action=="delete":getattr(db,"delete_"+domain)(target["id"])
                elif action=="done":db.complete_task(target["id"])
                elif action=="reopen":db.update_task(target["id"],is_completed=0,completed_at=None)
                elif action=="rename":getattr(db,"update_"+domain)(target["id"],title=step["title"])
                elif action=="update":
                    if domain=="event":
                        delta=datetime.fromisoformat(target["end_at"])-datetime.fromisoformat(target["start_at"]);db.update_event(target["id"],start_at=step["dt"],end_at=(datetime.fromisoformat(step["dt"])+delta).isoformat(timespec="seconds"))
                    elif domain=="task":db.update_task(target["id"],due_at=step["dt"])
                    else:db.update_alarm(target["id"],trigger_at=step["dt"],is_triggered=0,escalation_count=0,last_escalation_at=None)
                else:raise ValueError("Unsupported plan action")
            answers.append(f"{len(step['targets'])}개 항목을 {'미완료로 변경' if action=='reopen' else '완료 처리' if action=='done' else '삭제' if action=='delete' else '변경'}했어요."+(f" {step.get('title') or step.get('dt')}" if action in ('rename','update') else ""))
            identities={row["id"] for row in step["targets"]}
            remember_change(user,domain,[row for row in _rows(domain,user,True) if row["id"] in identities])
    return "\n".join(answers)


def _run(steps,user,confirmed=False):
    from . import dialogue_state
    memory=dialogue_state.snapshot(user)
    try:
        with atomic():
            _check(steps,user,confirmed);before=_snapshot(user);answer=_execute(steps,user)
            changes=record_changes(user,before)
            _pending.pop(user,None)
            from aria_core.db import assistant_state
            assistant_state.save(user,dialogue_state.snapshot(user))
        return answer,bool(changes)
    except BaseException:dialogue_state.restore(user,memory,replace=True);raise


def _restore(user):
    item=_undo.get(user)
    if not item or item["expires"]<=time.monotonic():return "최근에 되돌릴 변경이 없어요.",False
    from . import dialogue_state
    memory=dialogue_state.snapshot(user)
    try:
        with atomic():
            current=_snapshot(user)
            for change in item["changes"]:
                expected=change["after"];identity=(expected or change["before"])["id"]
                if current[change["domain"]].get(identity)!=expected:return "항목이 이후에 변경됐어요. 현재 목록을 다시 확인해 주세요.",False
            cur=get_conn().cursor()
            for domain in ("alarm","task","event"):
                for change in item["changes"]:
                    if change["domain"]==domain and change["before"] is None:cur.execute(Q(f"DELETE FROM {_TABLES[domain]} WHERE id = ? AND user_id = ?"),(change["after"]["id"],user))
            for domain in ("event","task","alarm"):
                for change in item["changes"]:
                    row=change["before"]
                    if change["domain"]!=domain or row is None:continue
                    if domain=="alarm" and datetime.fromisoformat(row["trigger_at"])<=now_local():continue
                    fields=_FIELDS[domain]
                    cur.execute(Q(f"INSERT INTO {_TABLES[domain]} ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)}) ON CONFLICT (id) DO UPDATE SET "+", ".join(f"{f} = excluded.{f}" for f in fields if f!='id')),tuple(row.get(f) for f in fields))
            _undo.pop(user,None);_pending.pop(user,None);_recent.pop(user,None)
            from aria_core.db import assistant_state
            assistant_state.save(user,dialogue_state.snapshot(user))
        return "방금 변경한 일정·할일·알람을 되돌렸어요. 이미 지난 알람은 다시 울리지 않아요.",True
    except BaseException:dialogue_state.restore(user,memory,replace=True);raise


def handle(text, user_id, history=None, session_id=None):
    from . import assistant_service as service
    def response(intent,answer,mutated=False):
        service._save_turn_safe(text,answer,user_id)
        return {"handled":True,"intent":intent,"answer":answer,"mutated":mutated,"checked_at":now_iso(),"session_id":session_id}
    text=actions.positive_alternative(text)
    if actions.NEGATIVE_ACTION.search(text) or actions.EXPLANATION_ONLY.search(text) or service._extract_explicit_paid_prompt(text)[0]:_pending.pop(user_id,None);return None
    if re.search(r"문자|카톡|카카오톡|이메일|메일",text) and re.search(r"보내\s*(?:줘|주세요|줄래|고)|(?:전송|발송)\s*해",text):
        actions.clear_pending(user_id);calendar._pending.pop(user_id,None);_pending.pop(user_id,None)
        service._ctx_pop(service._session_pending,session_id or user_id,user_id)
        service._ctx_pop(service._pending_schedule_decision,session_id or user_id,user_id)
        return response("unsupported_external_action","메시지 발송 서비스는 아직 연결되어 있지 않아 이번 요청을 실행하지 않았어요. 일정·할일·알람 작업을 따로 말씀해 주세요.")
    item=_pending.get(user_id)
    if item and item["expires"]<=time.monotonic():_pending.pop(user_id,None);item=None
    if calendar._UNDO.search(text):
        latest=_undo.get(user_id);others=[actions._task_undo.get(user_id),calendar._get(calendar._undo,user_id)]
        if latest and latest["expires"]>time.monotonic() and not any(v and v["expires"]>latest["expires"] for v in others):
            requested="task" if re.search(r"할\s*일",text) else "alarm" if re.search(r"알람|알림",text) else "event" if re.search(r"일정|약속",text) else None
            if requested and not any(c["domain"]==requested for c in latest["changes"]):return response("plan_undo_missing","가장 최근 변경에는 해당 항목이 없어요. 현재 목록을 확인해 주세요.")
            return response("plan_undo",*_restore(user_id))
        return None
    selected={}
    if item:
        if actions._NO.fullmatch(text):_pending.pop(user_id,None);return response("plan_cancel","요청을 취소했어요. 변경한 항목은 없어요.")
        parts=list(item["parts"]);selected=dict(item.get("selected",{}));kind=item["kind"]
        if kind=="confirm" and actions._YES.fullmatch(text):
            try:return response("plan_execute",*_run(item["steps"],user_id,True))
            except Clarify as exc:_pending.pop(user_id,None);return response("plan_stale",exc.answer)
            except Exception:
                logger.exception("Confirmed local plan failed")
                return response("plan_error","작업을 완료하지 못해서 이번 변경을 모두 취소했어요. 다시 요청해 주세요.")
        elif kind=="time" and actions.temporal_followup(text):
            i=item["index"];old=parse_datetime(parts[i],now=now_local());dt=parse_datetime(text,now=now_local())
            if old and dt and not has_date_expression(text):dt=dt.replace(year=old.year,month=old.month,day=old.day)
            if not dt:return response("plan_clarify","날짜와 시간을 다시 말씀해 주세요.")
            rest=parts[i]
            for pattern in _DATE_TIME_PATTERNS:rest=re.sub(pattern," ",rest)
            parts[i]=f"{dt.month}월 {dt.day}일 {dt.hour}시 {dt.minute}분 {rest}"
        elif kind=="select":
            choices=item["choices"];match=re.fullmatch(r"(첫|두|세|네|다섯|마지막|\d+)\s*(?:번째|번)?\s*(?:거|꺼|것)?[.!?]*",text.strip());named=[r for r in choices if _compact(r["title"])==_compact(text).strip(".!?")]
            if actions._YES.fullmatch(text):match=None
            if match:
                token=match[1];i={"첫":0,"두":1,"세":2,"네":3,"다섯":4,"마지막":len(choices)-1}.get(token,int(token)-1 if token.isdigit() else -1);named=choices[i:i+1] if i>=0 else []
            if len(named)==1:
                domain=item["domain"]
                current=next((r for r in _rows(domain,user_id,True) if r["id"]==named[0]["id"]),None)
                if current!=named[0]:
                    _pending.pop(user_id,None)
                    return response("plan_stale","그 항목이 이후에 변경됐어요. 다시 조회해 주세요.")
                selected[str(item["index"])]=named[0]["id"]
            elif actions._YES.fullmatch(text) or match:return response("plan_select","목록의 번호나 정확한 이름으로 하나 골라 주세요.")
            else:_pending.pop(user_id,None);item=None
        else:_pending.pop(user_id,None);item=None
    if not item:
        inferred=None
        if (calendar._POINTER.search(text) or calendar._ORDINAL.search(text)) and not re.search(r"일정|약속|할\s*일|알람|알림",text) and (calendar._DELETE.search(text) or calendar._MOVE.search(text) or _ALARM_STOP.search(text) or re.search(r"완료|체크",text)):
            contexts=[(context["expires"],domain) for domain in ("event","task","alarm") if (context:=_context(domain,user_id))]
            if not contexts:return response("plan_reference_missing","어떤 항목인지 이름을 말씀하거나 목록을 먼저 조회해 주세요.")
            inferred=max(contexts)[1]
            if not _context(inferred,user_id).get("ids"):return response("plan_reference_missing","직전 항목이 없거나 이미 삭제됐어요. 이름을 말씀하거나 목록을 다시 조회해 주세요.")
            if inferred:
                text += " "+{"event":"일정","task":"할일","alarm":"알람"}[inferred]
        parts=_split(text)
        if (service._is_explicit_event_add(text) and re.search(r"알람|알림",text)
                and not re.search(r"할\s*일|메모|목표|몸무게|\d+\s*(?:분|시간)\s*(?:전|뒤|후)",text)
                and len(re.findall(r"\d{1,2}\s*시(?!간)",text))<=1):return None
        alarm_special=bool(re.search(r"알람|알림",text) and (calendar._DELETE.search(text) or calendar._MOVE.search(text) or _ALARM_STOP.search(text) or re.search(r"목록|조회|보여|언제|몇\s*시|뭐",text)))
        task_special=bool(re.search(r"할\s*일",text) and (_REOPEN.search(text) or re.search(r"완료(?:한|된)|끝낸|끝난|처리한",text)))
        special=bool(inferred in ("alarm","task") or _CONDITION.search(_WISH.sub(r"\1줘",text)) or alarm_special or task_special or re.search(r"할\s*일.*(?:기한|마감|모든|모두|싹|몽땅|전부|전체|이름|제목).*?(?:바꿔|변경|수정|완료|삭제|지워)",text) or re.search(r"(?:일정|할\s*일|알람).*?(?:이름|제목).*?(?:바꿔|변경|수정)",text))
        if len(parts)==1 and not special:return None
        if len(parts)>1 and (service._MEDICATION_RECORD_REMINDER_RE.fullmatch(text) or ("목표" in text and service._GOAL_REMINDER_RE.search(text))):return None
        if len(parts)>8:return response("plan_limit","한 번에 최대 8개 작업까지 말씀해 주세요. 아직 실행하지 않았어요.")
        actions.clear_pending(user_id);calendar._pending.pop(user_id,None)
        service._ctx_pop(service._session_pending,session_id or user_id,user_id);service._ctx_pop(service._pending_schedule_decision,session_id or user_id,user_id)
    steps=[]
    try:
        for index,part in enumerate(parts):steps.append(_compile(part,user_id,index,selected.get(str(index)),steps[-1] if steps else None))
        _check(steps,user_id)
        return response("plan_execute",*_run(steps,user_id))
    except Clarify as exc:
        if exc.kind!="unsupported":_pending[user_id]={"parts":parts,"steps":steps,"kind":exc.kind,"index":exc.index,"choices":exc.choices,"selected":selected,"domain":exc.domain or ("task" if re.search(r"할\s*일",parts[exc.index]) else "alarm" if re.search(r"알람|알림",parts[exc.index]) else "event"),"expires":time.monotonic()+600}
        else:_pending.pop(user_id,None)
        return response("plan_"+exc.kind,exc.answer)
    except Exception:
        logger.exception("Local plan failed")
        _pending.pop(user_id,None)
        return response("plan_error","모든 작업을 처리하지 못해서 이번 변경을 취소했어요. 요청을 다시 말씀해 주세요.")
