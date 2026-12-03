"""Shared normalization for recognized Korean commands from PC, web and mobile."""
from __future__ import annotations

import logging
import re

from .stt_corrections import correct_stt_text_with_flag

logger = logging.getLogger(__name__)

_NATIVE_HOUR_WORDS = {
    "한": 1,
    "하나": 1,
    "두": 2,
    "둘": 2,
    "세": 3,
    "셋": 3,
    "네": 4,
    "넷": 4,
    "다섯": 5,
    "여섯": 6,
    "일곱": 7,
    "여덟": 8,
    "아홉": 9,
    "열": 10,
    "열한": 11,
    "열한시": 11,
    "열두": 12,
    "열두시": 12,
}

_SINO_DIGITS = {
    "영": 0,
    "공": 0,
    "일": 1,
    "이": 2,
    "삼": 3,
    "사": 4,
    "오": 5,
    "육": 6,
    "륙": 6,
    "칠": 7,
    "팔": 8,
    "구": 9,
}


# "밤 12시"와 "밤 1~4시"는 오후가 아니라 자정을 넘긴 시각이다.
LATE_NIGHT_HOURS = frozenset({0, 1, 2, 3, 4, 12})


def _parse_korean_number_token(token: str) -> int | None:
    token = (token or "").strip()
    token = re.sub(r"\s+", "", token)
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token in _NATIVE_HOUR_WORDS:
        return _NATIVE_HOUR_WORDS[token]
    if token == "반":
        return 30

    total = 0
    current = 0
    matched = False
    i = 0
    while i < len(token):
        ch = token[i]
        if ch in _SINO_DIGITS:
            current = _SINO_DIGITS[ch]
            matched = True
            i += 1
            continue
        if ch == "십":
            matched = True
            total += (current or 1) * 10
            current = 0
            i += 1
            continue
        return None

    if not matched:
        return None
    return total + current


def _replace_korean_number_before_unit(text: str, unit: str) -> str:
    pattern = rf"(?P<num>[0-9가-힣]+)\s*{unit}"

    def _repl(match: re.Match[str]) -> str:
        value = _parse_korean_number_token(match.group("num"))
        if value is None:
            return match.group(0)
        return f"{value}{unit}"

    return re.sub(pattern, _repl, text)


def normalize_domain_text(text: str) -> str:
    normalized = (text or "").strip()
    if not normalized:
        return normalized

    normalized, corrected = correct_stt_text_with_flag(normalized)
    if corrected:
        logger.info("STT correction applied: %r -> %r", text, normalized)

    normalized = normalized.replace('"', "").replace("'", "")
    normalized = re.sub(r"\s+", " ", normalized).strip()
    normalized = re.sub(r"^(?:헤이\s*|야\s*)?(?:아리아야|아리야|아리아|aria)(?:[,.!?]+\s*|\s+|$)", "", normalized, flags=re.IGNORECASE).strip()

    normalized = re.sub(
        r"\b(새벽)\s*(\d{1,2})시",
        lambda m: f"오전 {m.group(2)}시",
        normalized,
    )
    normalized = re.sub(
        r"\b(저녁|밤)\s*(\d{1,2})시",
        lambda m: m.group(0) if m.group(1) == "밤" and int(m.group(2)) in LATE_NIGHT_HOURS else f"오후 {m.group(2)}시",
        normalized,
    )

    normalized = re.sub(
        r"(?P<num>[0-9가-힣]+)\s*시\s*반",
        lambda m: (
            f"{_parse_korean_number_token(m.group('num'))}시 30분"
            if _parse_korean_number_token(m.group("num")) is not None
            else m.group(0)
        ),
        normalized,
    )
    normalized = _replace_korean_number_before_unit(normalized, "시")
    normalized = _replace_korean_number_before_unit(normalized, "분")
    normalized = _replace_korean_number_before_unit(normalized, "시간")

    if re.search(r"(알람|깨워|기상)", normalized):
        normalized = re.sub(r"마쳐\s*줘", "맞춰줘", normalized)
        normalized = re.sub(r"마처\s*줘", "맞춰줘", normalized)
        normalized = re.sub(r"마춰\s*줘", "맞춰줘", normalized)
        normalized = re.sub(r"맞처\s*줘", "맞춰줘", normalized)
        normalized = re.sub(r"맛춰\s*줘", "맞춰줘", normalized)
        normalized = re.sub(r"알람\s*좀", "알람", normalized)

    if re.search(r"(일정|할\s*일|메모|기록|브리핑)", normalized):
        normalized = re.sub(r"해 조", "해줘", normalized)
        normalized = re.sub(r"알려 조", "알려줘", normalized)
        normalized = re.sub(r"정리 해", "정리해", normalized)

    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized
