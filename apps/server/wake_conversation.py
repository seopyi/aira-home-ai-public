"""Deterministic snooze, only for a currently ringing daily wake cycle."""
import re

from aria_core.goals.wake import snooze
from aria_core.text.domain import normalize_domain_text
from .utterance_policy import non_execution_reason


def handle(text: str, user_id: str):
    if non_execution_reason(text):
        return None
    text = normalize_domain_text(text)
    if not re.fullmatch(
        r"(?:기상\s*(?:알림|알람)\s*)?(?:10|십)\s*분\s*만?\s*더"
        r"(?:\s*(?:잘게(?:요)?|잘래(?:요)?|자고\s*싶어(?:요)?|미뤄\s*(?:줘|주세요|줄래)?|있다가\s*깨워\s*줘))?[.!~\s]*", text
    ):
        return None
    due = snooze(user_id)
    if due:
        return "wake_snooze", f"10분 뒤 {due}에 다시 깨울게요.", True
    return "wake_snooze", "지금 반복 중인 기상 알림이 없어요.", False
