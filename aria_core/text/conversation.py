"""Explicit conversation controls shared by voice, web and mobile."""
from __future__ import annotations

import re
from .domain import normalize_domain_text

_STANDBY = {
    "아니야", "아니", "아냐", "됐어", "됐다", "취소", "취소해", "취소해줘",
    "그냥", "그냥됐어", "대기", "대기모드", "잠깐", "잠깐만", "괜찮아", "괜찮아요",
    "아무것도아니야", "잘못불렀어", "잘못불렀어요", "그만들어", "그만듣고있어",
}
_REPAIR = {
    "잘못알아들었어", "잘못알아들었어요", "잘못들었어", "잘못들었어요",
    "내말잘못알아들었어", "내말을잘못알아들었어", "그말이아니야", "그게아니야",
}
_LISTENING = {
    "듣고있어", "듣고있니", "내말듣고있어", "내말들려", "대답이없네",
    "대답이없어", "왜대답안해", "왜대답을안해", "왜반응이없어", "왜반응없어",
}
_DISMISSED_CALL = re.compile(
    r"(?:(?:나|나는|내가|난|너|너를|너한테|아리아|아리아를)){0,3}"
    r"(?:안불렀(?:어|어요|다|는데|는데요|다고|거든)|"
    r"부른(?:거|게|건)(?:아니야|아니에요|아니라고|아니었어|아니거든))"
)


def conversation_control(text: str) -> str | None:
    text = normalize_domain_text(text)
    # "응? 안 불렀어" is a dismissal, rather than a fresh affirmative turn.
    text = re.sub(r"^(?:(?:응|어|아|엥|아니)[,.!?]+\s*|(?:응|어|아니)\s+)", "", text)
    compact = re.sub(r"[\s,.!?~…]", "", text)
    if compact in _STANDBY or _DISMISSED_CALL.fullmatch(compact):
        return "standby"
    if compact in _REPAIR:
        return "repair"
    if compact in _LISTENING:
        return "listening"
    return None
