from __future__ import annotations

import re


# 날짜/시간/의도 관련 제거 패턴
_REMOVE_PATTERNS = [
    r"\d{1,2}\s*월\s*\d{1,2}\s*일",              # N월 N일
    r"\d{1,2}\s*시\s*\d{1,2}\s*분\s*(에|쯤|경)?", # N시 N분
    r"\d{1,2}\s*시\s*(에|쯤|경)?(?!\s*간)",       # N시 (N시간 제외)
    r"\d{1,2}\s*분\s*[뒤후]",                     # N분 뒤/후
    r"\d{1,2}\s*시간\s*[뒤후]",                   # N시간 뒤/후
    r"오전|오후|저녁|아침|점심|새벽|밤|낮|자정",
    r"오늘|내일|모레|글피",
    r"다음다음주|다다음주|다음주|다음\s*주|이번주|이번\s*주",
    r"[월화수목금토일]요일",
    r"이번\s*주말|다음\s*주말|주말",
    # 의도 키워드 (어미)
    r"추가해줘|추가해|추가할게|추가",
    r"취소해줘|취소해|취소할게|취소",
    r"삭제해줘|삭제해|삭제",
    r"완료했어|끝냈어|처리했어|다했어|다 했어|했어|했음|끝남|완성|됐어",
    r"알려줘|알려주세요|알려줄래",
    r"잊지\s*마|기억해줘|기억해",
    r"등록해줘|등록해|등록",
    r"예약해줘|예약해",
    r"잡아줘|잡아|넣어줘|넣어",
    r"해줘요|해줄래요|해주세요|해주실래요",
    r"해줘|해줄래|해줄게",
    r"해야해|해야됨|해야함",
    r"메모해줘|메모|적어줘|기록해줘|남겨줘",
    r"완료|완료처리|체크해줘",
    # 일정/알람 동사 표현
    r"맞춰줘|맞춰줄래|맞춰줄게|맞춰|맞춰야지",
    r"일정\s*(에|좀|을|도|은|는|이|으로)?",
    r"스케줄\s*(에|좀|을|도|은|는|이)?",
    r"약속\s*(에|좀|을|도|은|는|이)?",
    r"알람\s*(에|좀|을|도|은|는|이)?",
    # STT 오인식 명령 동사 (봐야죠/야죠 등)
    r"봐야[죠지요]?",
    r"해야[겠지죠요]?",
    r"야[죠지]?\s*$",
    r"좀\s*$",
]

# 장소 패턴 (제목에서 장소 분리)
_LOCATION_MARKERS = ["에서", "에가", "로가", "로 가", "가야"]


def extract_title(text: str) -> str:
    """
    입력 문장에서 날짜/시간/의도 키워드를 제거하고 핵심 제목만 추출한다.

    "다음주 화요일 오후 3시에 치과 예약해줘" → "치과"
    "내일 저녁 친구 만나" → "친구 만나"
    """
    result = text.strip()

    for pattern in _REMOVE_PATTERNS:
        result = re.sub(pattern, " ", result)

    # 앞뒤 고립 조사 제거
    result = re.sub(r"^[에을를이가은는도만로의,]\s+", "", result)
    result = re.sub(r"[에을를이가은는도만로의]\s*$", "", result)
    result = re.sub(r"\s+", " ", result).strip()

    # 너무 짧으면 원본에서 마지막 명사 추출 시도
    if len(result) <= 1:
        result = _fallback_extract(text)

    return result.strip()


def extract_location(text: str) -> str | None:
    """
    장소 정보를 추출한다.
    "강남에서 미팅" → "강남"
    """
    for marker in _LOCATION_MARKERS:
        m = re.search(rf"(\S+){marker}", text)
        if m:
            candidate = m.group(1)
            # 날짜/시간 키워드면 무시
            if not re.search(r"오늘|내일|모레|오전|오후|저녁|\d", candidate):
                return candidate
    return None


def extract_duration_minutes(text: str) -> int | None:
    """
    소요 시간을 분 단위로 추출한다.
    "2시간짜리 미팅" → 120
    "30분 회의" → 30
    """
    m = re.search(r"(\d+)\s*시간\s*(\d+)?\s*분?", text)
    if m:
        hours = int(m.group(1))
        minutes = int(m.group(2)) if m.group(2) else 0
        return hours * 60 + minutes

    m = re.search(r"(\d+)\s*분", text)
    if m:
        return int(m.group(1))

    return None


def extract_person(text: str) -> str | None:
    """
    사람 이름이나 관계를 추출한다.
    "친구 만나", "엄마랑 밥", "팀장님 미팅"
    """
    patterns = [
        r"(친구|가족|엄마|아빠|부모님|동생|형|누나|언니|오빠)",
        r"(팀장|부장|대리|과장|사장|대표|교수|선생)님",
        r"(\S+)랑\s",
        r"(\S+)이랑\s",
        r"(\S{2,})과\s",
        r"(\S{2,})와\s",
    ]
    for pattern in patterns:
        m = re.search(pattern, text)
        if m:
            return m.group(1)
    return None


# ─────────────────────────────────────────────
# Private helpers
# ─────────────────────────────────────────────

def _fallback_extract(text: str) -> str:
    """마지막 수단: 한글 명사처럼 보이는 가장 긴 어절 반환."""
    words = text.split()
    # 한글만 있는 어절 중 가장 긴 것
    korean_words = [w for w in words if re.search(r"[가-힣]", w) and len(w) >= 2]
    if not korean_words:
        return text
    # 의도/날짜 키워드가 아닌 것 중 가장 긴 것
    candidates = [
        w for w in korean_words
        if not re.search(
            r"오늘|내일|오후|오전|저녁|추가|취소|삭제|예약|알림|알려|잊지|메모",
            w
        )
    ]
    return max(candidates, key=len) if candidates else max(korean_words, key=len)
