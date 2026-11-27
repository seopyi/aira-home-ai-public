"""Fail-quiet home output gate, rechecked while speech is playing."""
from __future__ import annotations
from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging
import os
import threading
from urllib.parse import urlparse, urlencode
from urllib.request import Request, urlopen

logger=logging.getLogger(__name__)
_playback_condition = ContextVar("aria_playback_condition", default=None)


@contextmanager
def playback_condition(condition):
    """Let an alarm's own cancellation condition stop its current playback."""
    token = _playback_condition.set(condition)
    try:
        yield
    finally:
        _playback_condition.reset(token)


def _condition_allowed(condition) -> bool:
    try:
        return condition is None or bool(condition())
    except Exception:
        return False


def home_audio_allowed(user_id: str | None = None) -> bool:
    if not _condition_allowed(_playback_condition.get()):
        return False
    owner=user_id or os.getenv("ARIA_PRIMARY_USER_ID","default").strip() or "default"
    try:
        address=os.getenv("ARIA_SERVER_URL","").rstrip("/")
        remote=os.getenv("USE_REMOTE_SERVER","").lower() in {"true","1","yes"}
        if remote and address and urlparse(address).hostname not in {"localhost","127.0.0.1","::1"}:
            request=Request(address+"/api/home-mode?"+urlencode({"user_id":owner}),headers={"Accept":"application/json"})
            with urlopen(request,timeout=.7) as response:state=json.load(response)
        else:
            from aria_core.db.home_mode import get_home_mode
            state=get_home_mode(owner)
        return state.get("mode")=="home"
    except Exception:
        logger.warning("Home mode unavailable; keeping the home speaker quiet")
        return False


@contextmanager
def guard_playback(stop_playback):
    condition = _playback_condition.get()
    if not home_audio_allowed():
        yield False
        return
    done=threading.Event()
    def watch():
        while not done.wait(.4):
            if not home_audio_allowed() or not _condition_allowed(condition):
                stop_playback()
                return
    watcher=threading.Thread(target=watch,name="aria-home-output-gate",daemon=True);watcher.start()
    try:yield True
    finally:done.set();watcher.join(timeout=1)
