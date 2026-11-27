from __future__ import annotations

import json
import os
import re
from pathlib import Path

from aria_core.runtime_config import data_dir


_PHRASE_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    # Confirmed from the user's microphone utterance. Match this whole short
    # call only; "엄마를 불러 갔어" and quoted descriptions must stay literal.
    (r"^((?:(?:헤이\s*|야\s*)?(?:아리아야|아리야|아리아|aria)(?:[,.!?]+\s*|\s+))?"
     r"그냥\s*불러)\s*갔(어|어요)([\s,.!?~…]*)$", r"\1봤\2\3"),
    (r"\baria\b", "아리아"),
    (r"아리아\s*(야|아|야아)\s*", ""),
    (r"해\s*조\b", "해줘"),
    (r"알려\s*조\b", "알려줘"),
    (r"정리\s*해\b", "정리해"),
    (r"마쳐\s*줘", "맞춰줘"),
    (r"마처\s*줘", "맞춰줘"),
    (r"마춰\s*줘", "맞춰줘"),
    (r"맞처\s*줘", "맞춰줘"),
    (r"맛춰\s*줘", "맞춰줘"),
    (r"알람\s*좀", "알람"),
    (r"알림\s*좀", "알림"),
    (r"내\s*일\b", "내일"),
    (r"할\s*리\b", "할 일"),
    (r"하\s*리\b", "할 일"),
    (r"할일", "할 일"),
    (r"투\s*두", "할 일"),
    (r"브리핑\s*해줘", "브리핑해줘"),
    (r"브리핑\s*알려줘", "브리핑 알려줘"),
    (r"날씨\s*알려줘", "날씨 알려줘"),
    (r"몇\s*시야", "몇 시야"),
    (r"몇시야", "몇 시야"),
    (r"기록\s*해줘", "기록해줘"),
    (r"메모\s*해줘", "메모해줘"),
    (r"저장\s*해줘", "저장해줘"),
    (r"추가\s*해줘", "추가해줘"),
    (r"삭제\s*해줘", "삭제해줘"),
    (r"완료\s*해줘", "완료해줘"),
    (r"취소\s*해줘", "취소해줘"),
    (r"깨워\s*조", "깨워줘"),
    (r"깨워\s*줘", "깨워줘"),
    (r"일어나게\s*해줘", "깨워줘"),
)


_WORD_REPLACEMENTS: dict[str, str] = {
    "일쩡": "일정",
    "일전": "일정",
    "일정좀": "일정",
    "스케줄": "일정",
    "스케쥴": "일정",
    "알람": "알람",
    "알람을": "알람",
    "알람이": "알람",
    "알림": "알림",
    "알림을": "알림",
    "메모": "메모",
    "메모장": "메모",
    "메모해": "메모해줘",
    "날시": "날씨",
    "날씨가": "날씨",
    "브리핑": "브리핑",
    "브리핑을": "브리핑",
    "브리핑좀": "브리핑",
    "할일": "할 일",
    "할일을": "할 일",
    "하릴": "할 일",
    "하리": "할 일",
    "할리": "할 일",
    "내일": "내일",
    "낼": "내일",
    "모래": "모레",
    "모래에": "모레",
    "오전": "오전",
    "오후": "오후",
    "새벽": "새벽",
    "저녁": "저녁",
    "밤": "밤",
    "추가": "추가",
    "추가해": "추가해줘",
    "삭제": "삭제",
    "삭제해": "삭제해줘",
    "취소": "취소",
    "취소해": "취소해줘",
    "완료": "완료",
    "완료해": "완료해줘",
    "기록": "기록",
    "기록해": "기록해줘",
    "저장": "저장",
    "저장해": "저장해줘",
    "알려조": "알려줘",
    "해조": "해줘",
}


_COMMAND_HINTS: tuple[str, ...] = (
    "알람",
    "알림",
    "일정",
    "할 일",
    "날씨",
    "브리핑",
    "메모",
    "기록",
    "저장",
    "추가",
    "삭제",
    "취소",
    "완료",
    "깨워",
)

_USER_CORRECTIONS_CACHE: tuple[float | None, dict[str, dict[str, str]]] = (None, {"phrases": {}, "words": {}})


def user_corrections_path() -> Path:
    override = os.getenv("STT_CORRECTIONS_PATH", "").strip()
    if override:
        return Path(override).expanduser()
    return data_dir() / "stt_corrections.json"


def _load_user_corrections() -> dict[str, dict[str, str]]:
    global _USER_CORRECTIONS_CACHE
    path = user_corrections_path()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        _USER_CORRECTIONS_CACHE = (None, {"phrases": {}, "words": {}})
        return _USER_CORRECTIONS_CACHE[1]

    cached_mtime, cached = _USER_CORRECTIONS_CACHE
    if cached_mtime == mtime:
        return cached

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        _USER_CORRECTIONS_CACHE = (mtime, {"phrases": {}, "words": {}})
        return _USER_CORRECTIONS_CACHE[1]

    def _clean_map(value) -> dict[str, str]:
        if not isinstance(value, dict):
            return {}
        cleaned: dict[str, str] = {}
        for wrong, right in value.items():
            wrong_text = str(wrong or "").strip()
            right_text = str(right or "").strip()
            if wrong_text and right_text:
                cleaned[wrong_text] = right_text
        return cleaned

    loaded = {
        "phrases": _clean_map(raw.get("phrases")),
        "words": _clean_map(raw.get("words")),
    }
    _USER_CORRECTIONS_CACHE = (mtime, loaded)
    return loaded


def _phrase_pattern(phrase: str) -> str:
    escaped = re.escape(phrase.strip())
    return re.sub(r"\\\s+", r"\\s*", escaped)


def _apply_user_phrase_corrections(value: str) -> str:
    corrections = _load_user_corrections().get("phrases", {})
    for wrong, right in sorted(corrections.items(), key=lambda item: len(item[0]), reverse=True):
        value = re.sub(_phrase_pattern(wrong), right, value, flags=re.IGNORECASE)
    return value


def _apply_user_word_corrections(value: str) -> str:
    words = _load_user_corrections().get("words", {})
    if not words:
        return value

    def _replace(match: re.Match[str]) -> str:
        token = match.group(0)
        return words.get(token, token)

    return re.sub(r"[가-힣A-Za-z]+", _replace, value)


def _replace_word(match: re.Match[str]) -> str:
    token = match.group(0)
    return _WORD_REPLACEMENTS.get(token, token)


def correct_stt_text(text: str) -> str:
    """Normalize common Korean STT slips before intent routing."""
    value = re.sub(r"\s+", " ", (text or "").strip())
    if not value:
        return value

    value = _apply_user_phrase_corrections(value)
    for pattern, replacement in _PHRASE_REPLACEMENTS:
        value = re.sub(pattern, replacement, value, flags=re.IGNORECASE)

    value = re.sub(r"[가-힣A-Za-z]+", _replace_word, value)
    value = _apply_user_word_corrections(value)
    value = re.sub(r"(?<=\d)\s*(시|분|시간)", r"\1", value)
    value = re.sub(r"(?<=\d)시\s*반", "시 30분", value)
    value = re.sub(r"\s+", " ", value).strip(" ,.!?")

    compact = value.replace(" ", "")
    if compact in {"뭐해", "뭐야", "몇시야"}:
        return value
    if any(hint.replace(" ", "") in compact for hint in _COMMAND_HINTS):
        value = re.sub(r"(줘|줘요|주세요)\s*$", "줘", value)
    return value


def correct_stt_text_with_flag(text: str) -> tuple[str, bool]:
    corrected = correct_stt_text(text)
    return corrected, corrected != (text or "").strip()
