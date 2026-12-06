"""
STT 오인식 교정기.

두 층으로 동작:
  1. 도메인 교정 사전 — 자주 오인식되는 단어 직접 매핑
  2. 자모(子母) 유사도 — 사전에 없으면 키워드 수준 fuzzy matching

한국어 STT 주요 오류 패턴:
  - 경음화: 일정→일쩡, 추가→추까, 취소→취쇼
  - 종성 탈락: 할일→하릴, 알림→알리
  - 모음 혼동: ㅐ/ㅔ (세/새), ㅗ/ㅜ
"""
from __future__ import annotations

import re

# ─────────────────────────────────────────────
# 도메인 교정 사전 (STT가 자주 틀리는 단어)
# ─────────────────────────────────────────────

_CORRECTIONS: dict[str, str] = {
    # 일정
    "일쩡": "일정", "일째": "일정", "익쩡": "일정", "이정": "일정",
    "이쩡": "일정", "일쟁": "일정",
    # 취소
    "취쇼": "취소", "취수": "취소", "취숴": "취소",
    # 스케줄
    "스캐줄": "스케줄", "스케쥴": "스케줄", "스체줄": "스케줄",
    "스케줄": "스케줄", "스케쥴": "스케줄",
    # 미팅
    "미령": "미팅", "미딩": "미팅", "미팅": "미팅",
    # 알람 / 알림
    "얼람": "알람", "알남": "알람", "알랑": "알람",
    "아름": "알림", "알리": "알림",
    # 메모
    "메보": "메모", "메무": "메모",
    # 추가
    "추까": "추가", "추카": "추가",
    # 삭제
    "삭게": "삭제", "삭재": "삭제", "사게": "삭제",
    # 완료
    "완뇨": "완료", "완류": "완료", "완로": "완료",
    # 치과
    "치꽈": "치과", "치콰": "치과", "치과": "치과",
    # 병원
    "병온": "병원", "벙원": "병원",
    # 약속
    "약쏙": "약속", "약쏙": "약속",
    # 확인
    "하긴": "확인", "화긴": "확인",
    # 내일
    "내릴": "내일", "네일": "내일",
    # 할일
    "하릴": "할일", "한일": "할일", "할릴": "할일",
    # 예약
    "예략": "예약", "에약": "예약",
    # 회의
    "회이": "회의", "훼의": "회의",
    # 등록
    "등노": "등록", "등롤": "등록",
    # 변경
    "변겸": "변경", "변겡": "변경",
    # 수정
    "수쟁": "수정", "수증": "수정",
    # 조회
    "조훼": "조회", "초회": "조회",
    # 오전/오후
    "어전": "오전", "어후": "오후",
}

# 뒤에 "하다/되다"가 붙는 명사. STT는 "취쇼해줘"처럼 어미까지 붙여서 내보낸다.
# 이 명사로 교정되는 경우에만 붙은 어미를 떼고 본다.
# 단어 안 아무 데서나 바꾸면 "이정도"→"일정도", "네일샵"→"내일샵"처럼 멀쩡한 말이 깨진다.
_HADA_NOUNS = frozenset({
    "취소", "추가", "삭제", "완료", "확인", "예약", "등록", "변경", "수정", "조회", "메모",
})
# 그 자체로 흔한 말이라 어미가 붙어도 교정하지 않는다.
# 예: "하긴해"(하긴 해), "사게해줘"(사게 해 줘 → "삭제해줘"가 되면 지우기 명령이 된다)
_AMBIGUOUS_WRONG = frozenset({"하긴", "사게"})
_HADA_ENDING = re.compile(r"^(?:하|해|했|할|한|합|함|됐|돼|되|된|될|됨)[가-힣]*$")


def _correct_with_ending(clean: str) -> str | None:
    """'취쇼해줘'처럼 오인식 명사 + 하다/되다 어미면 명사만 고쳐서 돌려준다."""
    for wrong in sorted(_CORRECTIONS, key=len, reverse=True):
        right = _CORRECTIONS[wrong]
        if wrong == right or right not in _HADA_NOUNS or wrong in _AMBIGUOUS_WRONG:
            continue
        if clean.startswith(wrong) and _HADA_ENDING.match(clean[len(wrong):]):
            return right + clean[len(wrong):]
    return None


# ─────────────────────────────────────────────
# 한글 자모 분해 (자모 레벨 유사도용)
# ─────────────────────────────────────────────

_CHO  = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_JUNG = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_JONG = " ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"


def _decompose(text: str) -> str:
    """한글 문자열을 자모 시퀀스로 변환."""
    result: list[str] = []
    for char in text:
        code = ord(char)
        if 0xAC00 <= code <= 0xD7A3:
            code -= 0xAC00
            jong = code % 28
            jung = (code // 28) % 21
            cho  = code // 28 // 21
            result.append(_CHO[cho])
            result.append(_JUNG[jung])
            if jong:
                result.append(_JONG[jong].strip())
        else:
            result.append(char)
    return "".join(result)


def _edit_distance(a: str, b: str) -> int:
    """표준 DP 편집 거리."""
    la, lb = len(a), len(b)
    dp = list(range(lb + 1))
    for i in range(1, la + 1):
        prev = dp[0]
        dp[0] = i
        for j in range(1, lb + 1):
            temp = dp[j]
            if a[i - 1] == b[j - 1]:
                dp[j] = prev
            else:
                dp[j] = 1 + min(prev, dp[j], dp[j - 1])
            prev = temp
    return dp[lb]


def _jamo_similar(word: str, target: str, threshold: int = 3) -> bool:
    """자모 레벨로 분해 후 편집 거리가 threshold 이하면 유사로 판단."""
    if abs(len(word) - len(target)) > 2:
        return False
    return _edit_distance(_decompose(word), _decompose(target)) <= threshold


# ─────────────────────────────────────────────
# 주요 도메인 키워드 목록 (fuzzy 후보용)
# ─────────────────────────────────────────────

_DOMAIN_KEYWORDS: list[str] = [
    "일정", "스케줄", "약속", "미팅", "회의", "면접", "예약",
    "취소", "삭제", "추가", "수정", "변경", "확인",
    "할일", "메모", "알림", "알람", "완료",
    "치과", "병원", "안과", "한의원",
    "오늘", "내일", "모레", "이번주", "다음주",
]


def correct(text: str) -> str:
    """
    STT 오인식 교정 파이프라인.

    1. 도메인 사전으로 단어 단위 교정
    2. 사전 미스 시 자모 유사도로 키워드 교정

    Returns:
        교정된 텍스트 (원본과 같으면 동일 문자열 반환)
    """
    words = text.split()
    corrected: list[str] = []
    changed = False

    for word in words:
        # 단계 1: 직접 사전 교정
        clean = re.sub(r"[^\w가-힣]", "", word)
        if clean in _CORRECTIONS:
            corrected.append(_CORRECTIONS[clean])
            changed = True
            continue

        # 단계 1-1: 사전 단어 + 하다/되다 어미 ("취쇼해줘" → "취소해줘")
        with_ending = _correct_with_ending(clean)
        if with_ending is not None:
            corrected.append(with_ending)
            changed = True
            continue

        # 단계 2: 자모 유사도로 도메인 키워드 교정.
        # 두 글자 일반 명사는 오교정 위험이 크다. 예: "데모" -> "메모".
        if len(clean) >= 3:
            best_kw: str | None = None
            best_dist = 999
            for kw in _DOMAIN_KEYWORDS:
                if abs(len(clean) - len(kw)) <= 2:
                    dist = _edit_distance(_decompose(clean), _decompose(kw))
                    # 자모 길이 대비 거리 비율 30% 이하면 유사
                    threshold = max(2, len(_decompose(kw)) // 4)
                    if dist <= threshold and dist < best_dist:
                        best_dist = dist
                        best_kw = kw
            if best_kw and best_kw != clean:
                corrected.append(best_kw)
                changed = True
                continue

        corrected.append(word)

    return " ".join(corrected) if changed else text


def correct_and_log(text: str) -> tuple[str, bool]:
    """
    교정 결과와 교정 여부를 함께 반환.
    교정됐으면 (교정문, True) 반환.
    """
    result = correct(text)
    return result, result != text
