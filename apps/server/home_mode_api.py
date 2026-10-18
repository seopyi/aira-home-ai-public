"""Central API for the mobile home/away switch."""
import logging
import os
import sys
from typing import Literal
from fastapi import APIRouter
from pydantic import BaseModel
from aria_core.db.home_mode import get_home_mode, set_home_mode

router = APIRouter()
logger = logging.getLogger(__name__)


class HomeModeIn(BaseModel):
    mode: Literal["home", "away"]


@router.get("/home-mode")
def read_home_mode(user_id: str = "default"):
    return get_home_mode(user_id)


@router.patch("/home-mode")
def write_home_mode(body: HomeModeIn, user_id: str = "default"):
    state = set_home_mode(user_id, body.mode)
    primary_user = os.getenv("ARIA_PRIMARY_USER_ID", "default").strip() or "default"
    if body.mode == "away" and user_id == primary_user:
        module = sys.modules.get("local_tts")
        if module:
            try:
                module.stop()
            except Exception:
                # The state was saved; playback also observes it independently.
                logger.warning("Immediate audio stop unavailable; playback guard will enforce away mode")
    return state
