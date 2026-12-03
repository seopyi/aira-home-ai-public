"""Persist conversation context and serialize each owner's local tool turns."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import json
import logging
import sys
import threading
import time

from aria_core.db import assistant_state

logger = logging.getLogger(__name__)
TTL = 600
_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()
_depth = threading.local()


def bindings():
    from . import assistant_service as service, local_actions, schedule_commands, command_plan, sleep_conversation, life_conversation, wake_conversation
    rows = []
    for name in ("_session_saveable", "_pending_place_resolution", "_pending_schedule_decision", "_session_last_entity", "_session_pending"):
        rows.append(("service."+name, getattr(service,name), True))
    for prefix, module, names in (("local",local_actions,("_pending","_recent_tasks","_recent_alarms","_task_undo")),
                                  ("calendar",schedule_commands,("_pending","_recent","_undo")),
                                  ("plan",command_plan,("_pending","_recent","_undo")),
                                  ("sleep",sleep_conversation,("_pending",)),
                                  ("wake",wake_conversation,("_pending",)),
                                  ("life",life_conversation,("_pending", "_recent"))):
        rows.extend((prefix+"."+name,getattr(module,name),False) for name in names)
    for prefix, module_name, names in (("alarm","apps.server.alarm_commands",("_pending","_recent","_undo")),
                                      ):
        module = sys.modules.get(module_name)
        if module:
            rows.extend((prefix+"."+name,getattr(module,name),False) for name in names)
    return rows


def _encode(value):
    from .local_language import Proposal
    from aria_core.location import HomeLocation
    if isinstance(value,HomeLocation):
        from dataclasses import asdict
        return {"__aria_type":"home_location","value":asdict(value)}
    if isinstance(value, Proposal):
        return {"__aria_type":"proposal","intent":value.intent,"subject":value.subject,"reply":value.reply}
    if isinstance(value, datetime):
        return {"__aria_type":"datetime","value":value.isoformat()}
    if isinstance(value, tuple):
        return {"__aria_type":"tuple","items":[_encode(x) for x in value]}
    if isinstance(value, list):
        return [_encode(x) for x in value]
    if isinstance(value, dict):
        return {str(k): {"__aria_type":"deadline","value":time.time()+max(0,float(v)-time.monotonic())} if k=="expires" else _encode(v) for k,v in value.items()}
    if value is None or isinstance(value,(str,int,float,bool)):
        return value
    raise TypeError("Unsupported dialogue state value")


def _decode(value):
    from .local_language import Proposal
    if isinstance(value,list): return [_decode(x) for x in value]
    if not isinstance(value,dict): return value
    kind=value.get("__aria_type")
    if kind=="proposal": return Proposal(value["intent"],value["subject"],value["reply"])
    if kind=="home_location":
        from aria_core.location import HomeLocation
        return HomeLocation(**value["value"])
    if kind=="datetime": return datetime.fromisoformat(value["value"])
    if kind=="tuple": return tuple(_decode(x) for x in value["items"])
    if kind=="deadline": return time.monotonic()+float(value["value"])-time.time()
    return {key:_decode(item) for key,item in value.items()}


def snapshot(user_id: str) -> dict:
    from . import assistant_service as service
    state={}
    for name,store,legacy in bindings():
        value = service._ctx_get(store,user_id,user_id) if legacy else store.get(user_id)
        if value is None:continue
        deadline=service._context_deadlines.get((id(store),user_id),time.monotonic()+TTL) if legacy else value.get("expires",time.monotonic()+TTL)
        if deadline>time.monotonic():
            state[name]=_encode({"value":value,"expires":deadline})
    return state


def restore(user_id: str, state: dict, *, replace: bool=False) -> None:
    from . import assistant_service as service
    for name,store,legacy in bindings():
        if not replace and store.get(user_id) is not None:continue
        if replace:
            if legacy: service._ctx_pop(store,user_id,user_id)
            else: store.pop(user_id,None)
        if name not in state:continue
        try:
            item=_decode(state[name])
            if not isinstance(item,dict) or not isinstance(item.get("expires"),(int,float)) or "value" not in item:
                continue
            if not isinstance(item["value"],dict) and not (name=="service._session_last_entity" and isinstance(item["value"],str)):continue
            if not legacy and not isinstance(item["value"].get("expires"),(int,float)):continue
        except (KeyError, TypeError, ValueError):
            continue
        if item["expires"]<=time.monotonic():continue
        if legacy:
            service._ctx_set(store,user_id,user_id,item["value"])
            service._context_deadlines[(id(store),user_id)]=item["expires"]
        else:
            store[user_id]=item["value"]


def dismiss_pending(user_id: str, *, keep: str | None = None) -> None:
    """Discard this owner's unconfirmed instructions while preserving saved records and undo."""
    from . import assistant_service as service
    legacy_pending = {
        "service._session_saveable", "service._pending_place_resolution",
        "service._pending_schedule_decision", "service._session_last_entity", "service._session_pending",
    }
    for name, store, legacy in bindings():
        if name == keep:
            continue
        if name not in legacy_pending and not name.endswith("._pending"):
            continue
        if legacy:
            service._ctx_pop(store, user_id, user_id)
        else:
            store.pop(user_id, None)


def clear_memory() -> None:
    """Test/process restart hook; never deletes persisted user data."""
    for _name,store,_legacy in bindings():store.clear()
    from . import assistant_service as service
    service._context_deadlines.clear()


@contextmanager
def turn(user_id: str):
    depths=getattr(_depth,"owners",None)
    if depths is None: depths=_depth.owners={}
    if depths.get(user_id,0):
        depths[user_id]+=1
        try:yield
        finally:depths[user_id]-=1
        return
    with _locks_guard:
        lock=_locks.setdefault(user_id,threading.RLock())
    with lock:
        depths[user_id]=1
        try:
            stored=assistant_state.load(user_id)
            if stored:restore(user_id,stored)
            yield
        finally:
            try:assistant_state.save(user_id,snapshot(user_id))
            except Exception:logger.exception("Could not persist owner dialogue state")
            depths.pop(user_id,None)
