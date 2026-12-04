"""Memo-tab sorting that never asks the conversation model to answer.

A memo is something to keep, not a question. Lines that clearly name things to buy
go to the shopping list here; everything else goes through the rule pipeline, and
whatever it cannot place is handed back so the person picks where it belongs.
"""
from __future__ import annotations

import re

ASK_ANSWER = "어디에 담을지 골라 주세요."

_BUY = re.compile(
    r"^(?P<items>.+?)\s*(?:(?<=[가-힣])(?:을|를)\s*)?"
    r"(?:사기|사야\s*(?:함|해|됨|돼|지|겠다|겠음|할\s*(?:것|거))?|살\s*(?:것|거)|사\s*오기|사와야\s*(?:함|해|됨|돼)?"
    r"|구매(?:하기|해야\s*(?:함|해|됨|돼))?|주문(?:하기|해야\s*(?:함|해|됨|돼))?)\s*[.!~]*$"
)
# A date or time means the line belongs to a day; the rule pipeline places those.
_DATED = re.compile(
    r"오늘|내일|모레|글피|어제|요일|주말|이번\s*주|다음\s*주|오전|오후|아침|점심|저녁|밤|새벽"
    r"|\d+\s*(?:시|분|월)|\d+\s*일(?![가-힣])"
)
_NOT_SHOPPING = re.compile(r"[?？]|피싱|사기\s*(?:당|꾼|조심|예방|피해)|(?:전세|투자|보험)\s*사기|안\s*사|사지\s*말")
_SPLIT = re.compile(r"\s*[,，、/·]\s*|\s+(?:그리고|및)\s+|(?<=[가-힣]{2})(?:이랑|랑|하고)\s+")


def shopping_items(text: str) -> list[str]:
    """'닭가슴살 주문', '우유랑 계란 사기' → items; anything less certain → []."""
    line = " ".join(text.split())
    if not line or len(line) > 80 or _DATED.search(line) or _NOT_SHOPPING.search(line):
        return []
    match = _BUY.match(line)
    if not match:
        return []
    items = [part.strip(" .") for part in _SPLIT.split(match.group("items"))]
    items = [item for item in items if item]
    if not items or len(items) > 10 or any(len(item) > 30 for item in items):
        return []
    return items
