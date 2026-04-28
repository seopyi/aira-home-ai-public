from __future__ import annotations
import re


# 제거할 조사/어미 목록 (긴 것 먼저)
_JOSA = [
    "에서도", "한테서", "로부터", "에게서",
    "에서", "한테", "에게", "으로", "까지", "부터",
    "에서", "이랑", "하고", "과는", "와는",
    "이랑", "과", "와", "은", "는", "이", "가",
    "을", "를", "도", "만", "로", "으로",
    "에", "의", "야", "아",
]

# 구어체 어미 (해줘, 해줘요, 해주세요, 해줄래 등)
_ENDINGS = [
    "해줘요", "해줄래요", "해주세요", "해주실래요",
    "해줘", "해줄래", "해줘어", "해줄게",
    "해봐", "해봐요", "해볼게", "해볼까",
    "시켜줘", "시켜줘요",
    "해야해", "해야됨", "해야함", "해야겠어",
    "했어", "했음", "했다",
    "잊지마", "잊지마요",
    "알려줘", "알려줘요", "알려주세요",
]


def tokenize(text: str) -> list[str]:
    """
    한국어 문장을 의미 단위 토큰 리스트로 분리한다.

    "다음주 화요일에 치과를 예약해줘"
    → ["다음주", "화요일", "치과", "예약"]
    """
    # 정규화
    text = text.strip()
    text = re.sub(r"[^\w\s가-힣0-9]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()

    words = text.split()
    tokens = []
    for word in words:
        clean = _strip_endings(word)
        clean = _strip_josa(clean)
        if clean and len(clean) >= 1:
            tokens.append(clean)

    return tokens


def _strip_endings(word: str) -> str:
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) > len(ending):
            return word[: -len(ending)]
    return word


def _strip_josa(word: str) -> str:
    for josa in _JOSA:
        if word.endswith(josa) and len(word) > len(josa) + 1:
            return word[: -len(josa)]
    return word
