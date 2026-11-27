"""Explicit conversation controls shared by voice, web and mobile."""
from __future__ import annotations

import re
from .domain import normalize_domain_text

_STANDBY = {
    "아니야", "아니", "아냐", "됐어", "됐다", "취소", "취소해", "취소해줘",
    "그냥", "그냥됐어", "대기", "대기모드", "잠깐", "잠깐만", "괜찮아", "괜찮아요",
    "아무것도아니야", "잘못불렀어", "잘못불렀어요", "그만들어", "그만듣고있어",
    "조용해", "조용해줘", "조용해주세요", "조용히해", "조용히해줘", "조용히해주세요",
    "조용히있어", "조용히있어줘", "그만말해", "그만말해줘", "그만말해주세요",
    "조용히", "말하지마", "말하지마세요", "대답하지마", "대답하지마세요",
    "답하지마", "답변하지마", "응답하지마", "대답은하지마", "대답은하지마세요",
}
_REPAIR = {
    "잘못알아들었어", "잘못알아들었어요", "잘못들었어", "잘못들었어요",
    "내말잘못알아들었어", "내말을잘못알아들었어", "그말이아니야", "그게아니야",
}
_LISTENING = {
    "듣고있어", "듣고있니", "내말듣고있어", "내말들려", "대답이없네",
    "대답이없어", "왜대답안해", "왜대답을안해", "왜반응이없어", "왜반응없어",
    "대답안해", "대답안해요", "대답안하잖아", "대답을안하잖아", "대답안하냐",
    "대답안하니", "대답안하는거야", "대답좀해", "대답해줘", "대답해주세요",
    "응답안해", "응답안하잖아", "응답이없어", "반응안해", "반응안하잖아",
    "반응이없어", "반응없어", "반응좀해", "응답좀해", "내말들리니", "내말안들려",
}
_DISMISSED_CALL = re.compile(
    r"(?:(?:나|나는|나도|내가|난|너|너를|너한테|아리아|아리아를)){0,3}"
    r"(?:안불렀(?:어|어요|다|는데|는데요|다고|다니까|다니까요|거든|거든요)|"
    r"부른(?:거|게|건)(?:아니야|아니에요|아니라고|아니었어|아니거든))"
)
_DISMISSAL_PREFIX = re.compile(r"^(?:(?:아니야|아니에요|아니라고|아냐|아니|됐어요|됐어))+")
_QUIET_REQUEST = re.compile(r"(?:좀|제발|그냥)(?:조용히|조용(?:히)?(?:해|해줘|해주세요)|그만말해(?:줘|주세요)?)")
_SILENT_REPLY_SUFFIX = re.compile(
    r"(?<!\w)(?:그리고\s*)?(?:조용히(?:\s*해(?:\s*줘|\s*주세요)?)?|"
    r"(?:대답|답변|응답|답|말)\s*(?:은|는|을)?\s*"
    r"(?:하지\s*마(?:세요|요|줘)?|안\s*해도\s*돼(?:요)?|하지\s*말아(?:\s*줘|\s*주세요)?))"
    r"[\s,.!~…]*$"
)
_CASUAL_CALL = re.compile(
    r"(?:(?:나|나는|내가|난|너|너를|너한테|아리아|아리아를)){0,3}"
    r"(?:그냥)?(?:한번|좀)?"
    r"(?:(?:너|너를|너한테|아리아|아리아를))?"
    r"불러(?:봤(?:어|어요|는데|는데요)|본거(?:야|예요))"
)


def conversation_control(text: str) -> str | None:
    # Controls must be the user's own whole utterance. Domain normalization
    # removes ASCII quotes, so reject quotation before normalizing.
    if re.search(r'''["'“”‘’「」『』]''', text or ""):
        return None
    text = normalize_domain_text(text)
    # "응? 안 불렀어" is a dismissal, rather than a fresh affirmative turn.
    text = re.sub(r"^(?:(?:응|어|아|엥|아니)[,.!?]+\s*|(?:응|어|아니)\s+)", "", text)
    compact = re.sub(r"[\s,.!?~…]", "", text)
    # A repeated rejection may precede a quiet request or a dismissal, but a
    # correction or a following real command must still go through routing.
    dismissal = _DISMISSAL_PREFIX.sub("", compact)
    if compact and (compact in _STANDBY or not dismissal or dismissal in _STANDBY
                    or _DISMISSED_CALL.fullmatch(dismissal) or _QUIET_REQUEST.fullmatch(dismissal)
                    or _SILENT_REPLY_SUFFIX.fullmatch(text)):
        return "standby"
    if _CASUAL_CALL.fullmatch(compact):
        return "casual_call"
    if compact in _REPAIR:
        return "repair"
    listening = re.sub(r"^(?:(?:야|아니|너는|너|진짜|제발|좀|왜|시발|씨발|시빨|씨빨))+", "", compact)
    if compact in _LISTENING or listening in _LISTENING:
        return "listening"
    return None


def split_silent_reply(text: str) -> tuple[str, bool]:
    """Detach an explicit closing instruction about the immediate reply."""
    match = _SILENT_REPLY_SUFFIX.search(text)
    if match:
        command = text[:match.start()].rstrip(" \t\r\n,;")
        if command and conversation_control(text) != "standby":
            return command, True
    return text, False
