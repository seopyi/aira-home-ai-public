from __future__ import annotations

import re


# 날짜/시간 제거 패턴 (제목 추출 시)
_DATE_TIME_PATTERNS = [
    r"\d{1,2}\s*월\s*\d{1,2}\s*일",
    r"(?<!\d)\d{1,2}\s*일(?!\s*[뒤후])",   # N일 (N일뒤 제외)
    r"\d{1,2}\s*시\s*\d{1,2}\s*분\s*(에|쯤|경)?",
    r"\d{1,2}\s*시\s*(에|쯤|경)?(?!\s*간)",
    r"\d{1,2}\s*분\s*[뒤후]",
    r"\d{1,2}\s*시간\s*[뒤후]",
    r"(한|두|세|네|다섯)\s*시간\s*(반|뒤|후)?",
    r"오전|오후|저녁|아침|점심|새벽|밤|낮|자정",
    r"오늘|내일|모레|글피",
    r"이틀|사흘|나흘|닷새|엿새",
    r"다음다음주|다다음주|다음주|다음\s*주|이번주|이번\s*주|지난주|지난\s*주",
    r"[월화수목금토일]요일",
    r"이번\s*주말|다음\s*주말|주말",
]

# 의도 동사 제거 패턴 (제목 추출 시) — 명사는 보존
_INTENT_VERB_PATTERNS = [
    r"추가해줘|추가해|추가할게",
    r"취소해줘|취소해|취소할게|취소됐어",
    r"삭제해줘|삭제해",
    r"지워줘|지워주세요",
    r"완료했어|끝냈어|처리했어|다했어|다 했어|했어|했음|끝남|완성|됐어",
    r"알려줘|알려주세요|알려줄래",
    r"잊지\s*마|기억해줘|기억해",
    r"등록해줘|등록해",
    r"예약해줘|예약해",
    r"잡아줘|잡아|넣어줘|넣어",
    r"해줘요|해줄래요|해주세요|해주실래요|해주시겠어요",
    r"해줘|해줄래|해줄게",
    r"해야해|해야됨|해야함|해야겠어|해야하는데",
    r"메모해줘|메모해|적어줘|기록해줘|남겨줘",
    r"완료|완료처리|체크해줘",
    r"맞춰줘|맞춰줄래|맞춰",
    # 일정/알람/스케줄 조사 결합형 — 명사 뒤 조사만 제거
    r"(?<=[일정스케줄약속알람])\s*(에|좀|을|도|은|는|이|으로|추가|등록)?",
    r"봐야[죠지요]?",
    r"해야[겠지죠요]?",
    r"야[죠지]?\s*$",
    r"좀\s*$",
    r"일정\s*$",
    r"스케줄\s*$",
]

_LOCATION_MARKERS = ["에서", "에가", "로가", "로 가", "가야", "근처", "쪽에서"]


def extract_title(text: str) -> str:
    """
    입력 문장에서 날짜/시간/의도 동사를 제거하고 핵심 제목만 추출한다.

    "다음주 화요일 오후 3시에 치과 예약해줘" → "치과"
    "내일 저녁 친구 만나" → "친구 만나"
    "보고서 제출해야함" → "보고서 제출"
    """
    result = text.strip()

    # 1단계: 날짜/시간 제거
    for pattern in _DATE_TIME_PATTERNS:
        result = re.sub(pattern, " ", result)

    # 2단계: 의도 동사 제거
    for pattern in _INTENT_VERB_PATTERNS:
        result = re.sub(pattern, " ", result)

    # 앞뒤 고립 조사 제거
    result = re.sub(r"^[에을를이가은는도만로의,]\s+", "", result)
    result = re.sub(r"\s+[에을를이가은는도만로의]\s*$", "", result)
    result = re.sub(r"\s+", " ", result).strip()

    # 너무 짧으면 원본에서 마지막 명사 추출 시도
    if len(result) <= 1:
        result = _fallback_extract(text)

    return result.strip()


def extract_location(text: str) -> str | None:
    """
    장소 정보를 추출한다.
    "강남에서 미팅" → "강남"
    "강남역 근처 카페" → "강남역 근처"
    """
    # 복합 장소 패턴 먼저
    m = re.search(r"(\S+\s*\S*)\s*(에서|에가|로가|로 가|가야)", text)
    if m:
        candidate = m.group(1).strip()
        if not re.search(r"오늘|내일|모레|오전|오후|저녁|\d", candidate):
            return candidate

    for marker in _LOCATION_MARKERS[:4]:
        m = re.search(rf"(\S+){marker}", text)
        if m:
            candidate = m.group(1)
            if not re.search(r"오늘|내일|모레|오전|오후|저녁|\d", candidate):
                return candidate
    return None


def extract_duration_minutes(text: str) -> int | None:
    """
    소요 시간을 분 단위로 추출한다.
    "2시간짜리 미팅" → 120
    "30분 회의" → 30
    "1시간 반" → 90
    "한 시간 반" → 90
    """
    # 한국어 숫자 포함 X시간 반
    m = re.search(r"(한|두|세|네|다섯|\d+)\s*시간\s*반", text)
    if m:
        kr_map = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5}
        raw = m.group(1)
        hours = kr_map.get(raw, int(raw) if raw.isdigit() else 1)
        return hours * 60 + 30

    # N시간 N분
    m = re.search(r"(\d+)\s*시간\s*(\d+)?\s*분?", text)
    if m:
        hours = int(m.group(1))
        minutes = int(m.group(2)) if m.group(2) else 0
        return hours * 60 + minutes

    # N분
    m = re.search(r"(\d+)\s*분", text)
    if m:
        return int(m.group(1))

    return None


def extract_person(text: str) -> str | None:
    """
    사람 이름이나 관계를 추출한다.
    "친구 만나", "엄마랑 밥", "팀장님 미팅", "선배랑 약속"
    """
    patterns = [
        # 가족/친척
        r"(친구|가족|엄마|아빠|부모님|동생|형|누나|언니|오빠|할머니|할아버지|이모|삼촌|사촌|조카)",
        # 직장/학교
        r"(팀장|부장|대리|과장|사장|대표|교수|선생|부팀장|팀원|동료|선배|후배|인턴|사수)님?",
        # 의료진
        r"(의사|간호사|선생)님",
        # 조사 앞 인물
        r"(\S{2,3})랑\s",
        r"(\S{2,3})이랑\s",
        r"(\S{2,3})과\s",
        r"(\S{2,3})와\s",
        r"(\S{2,3})한테\s",
    ]
    for pattern in patterns:
        m = re.search(pattern, text)
        if m:
            return m.group(1)
    return None


# ─────────────────────────────────────────────
# Private helpers
# ─────────────────────────────────────────────

_SKIP_WORDS = frozenset([
    "오늘", "내일", "오후", "오전", "저녁", "아침", "추가", "취소",
    "삭제", "예약", "알림", "알려", "잊지", "메모", "일정", "스케줄",
    "약속", "회의", "확인", "완료", "처리", "기록", "저장",
])


def _fallback_extract(text: str) -> str:
    words = text.split()
    korean_words = [w for w in words if re.search(r"[가-힣]", w) and len(w) >= 2]
    candidates = [w for w in korean_words if not any(skip in w for skip in _SKIP_WORDS)]
    return max(candidates, key=len) if candidates else (max(korean_words, key=len) if korean_words else text)
