from __future__ import annotations

import os
import logging
import pickle
import re
from pathlib import Path
from typing import Optional


# ─────────────────────────────────────────────────────────
# Intent 상수
# ─────────────────────────────────────────────────────────

class Intent:
    EVENT_ADD    = "event_add"
    EVENT_DELETE = "event_delete"
    EVENT_QUERY  = "event_query"
    EVENT_UPDATE = "event_update"
    TASK_ADD     = "task_add"
    TASK_DONE    = "task_done"
    TASK_DELETE  = "task_delete"
    TASK_QUERY   = "task_query"
    REMINDER_SET = "reminder_set"
    MEMO_SAVE    = "memo_save"
    CONTEXT_SAVE = "context_save"
    QUERY        = "query"
    UNKNOWN      = "unknown"


# ─────────────────────────────────────────────────────────
# 부정/취소 신호 — 이 단어가 있으면 ADD 계열보다 DELETE를 우선
# ─────────────────────────────────────────────────────────

_NEGATION_SIGNALS: set[str] = {
    "취소", "취소야", "취소됐어", "취소됐음", "취소할게", "취소해",
    "삭제", "삭제해", "지워", "없애", "없어진", "없어졌어",
    "안가", "못가", "안가게됐어", "못가게됐어",
    "깼어", "펑크났어", "못해", "안해", "안해도돼",
}

# ─────────────────────────────────────────────────────────
# Rule 기반 키워드 맵
# ─────────────────────────────────────────────────────────

_RULES: dict[str, list[str]] = {
    Intent.EVENT_ADD: [
        # 장소/행위 명사
        "약속", "미팅", "회의", "면접", "병원", "치과", "안과", "한의원",
        "건강검진", "검진", "세미나", "강의", "수업", "결혼식", "돌잔치",
        "모임", "행사", "여행", "출장", "회식", "식사", "데이트",
        # 동작 동사
        "예약", "예약해", "예약해줘", "예약해주세요",
        "일정추가", "일정넣어", "일정등록",
        "잡아", "잡아줘", "잡아주세요",
        "넣어", "넣어줘", "넣어주세요",
        "추가", "추가해", "추가해줘", "추가해주세요",
        "등록", "등록해", "등록해줘", "등록해주세요",
        "스케줄", "스케줄에",
        # 만남
        "만나", "만날게", "만날거야", "볼게", "볼거야", "만나기로",
        # 존댓말 어미
        "있어요", "있습니다",
    ],
    Intent.EVENT_DELETE: [
        "취소", "취소해", "취소할게", "취소됐어", "취소야", "취소됐음",
        "지워", "지워줘", "지워주세요",
        "삭제", "삭제해", "삭제해줘", "삭제해주세요",
        "없애", "없애줘", "없애주세요",
        "안가", "못가", "못 가", "안 가",
        "일정취소", "약속취소",
        "빼줘", "빼주세요",
        "없어진", "없어졌어", "깼어", "펑크났어",
        "취소하고싶어", "취소하고 싶어",
    ],
    Intent.EVENT_QUERY: [
        "일정뭐야", "뭐있어", "언제야", "언제있어",
        "이번주일정", "오늘일정", "내일일정", "스케줄확인",
        "뭐해", "뭐할거야", "어떻게돼", "확인",
        "비어있어", "비어있는", "시간돼", "시간있어",
        "일정있어", "스케줄어때", "일정어때",
        "뭐있었더라", "얼마나바빠",
    ],
    Intent.TASK_ADD: [
        "해야해", "해야됨", "해야함", "해야겠어", "해야해요", "해야됩니다",
        "사야해", "사야됨", "사야함", "사야겠어",
        "가야해", "가야됨", "가야함",
        "내야해", "내야됨", "내야함",
        "해야할", "할일", "할 일",
        "잊지말고", "잊지마", "잊지말아줘",
        "챙겨야", "챙겨야해", "챙겨야됨",
        "제출", "납부", "신청", "주문",
        "넣어줘", "목록에",
        "기억해줘", "적어줘",
        "해야하는데",
    ],
    Intent.TASK_DONE: [
        "완료", "했어", "했음", "했어요",
        "끝냈어", "끝났어", "끝남", "처리했어", "처리했음",
        "다했어", "다 했어", "다했음", "완성", "됐어",
        "체크해줘", "완료처리",
        "샀어", "샀음", "샀어요",
        "갔어", "갔다왔어", "다녀왔어", "다녀왔어요",
        "보냈어", "보냈음", "보냈어요",
        "냈어", "냈음",
        "찾아왔어", "받아왔어",
        "납부했어", "제출했어", "제출했음",
        "이거완료", "완료야",
    ],
    Intent.TASK_DELETE: [
        "할일삭제", "할일지워", "할일빼줘",
        "지워줘", "없애줘", "안해도돼", "안 해도 돼", "안해도됩니다",
        "취소야", "필요없어", "필요없어요",
        "목록에서빼줘", "빼줘", "안해도될것같아",
    ],
    Intent.TASK_QUERY: [
        "할일목록", "할일뭐있어", "할일보여줘", "할일알려줘",
        "할일확인", "오늘할일", "해야할일", "할일리스트",
        "남은할일", "아직안한거", "할일뭐야", "해야하는거",
        "체크리스트", "못한거", "안한거",
        "할일몇개", "남았어",
    ],
    Intent.EVENT_UPDATE: [
        "바꿔줘", "바꿔주세요", "수정해줘", "수정해주세요",
        "변경해줘", "변경해주세요",
        "옮겨줘", "옮겨주세요",
        "미뤄줘", "미뤄주세요",
        "앞당겨줘", "앞당겨주세요",
        "조정해줘", "조정해주세요",
        "고쳐줘", "고쳐주세요",
        "시간바꿔", "날짜바꿔", "일정수정", "일정변경",
        "당겨줘", "뒤로미뤄줘",
    ],
    Intent.REMINDER_SET: [
        "알려줘", "알려주세요", "알려줄래",
        "알림", "알람", "알람맞춰", "알람맞춰줘",
        "기억해줘", "잊지마", "잊지 마", "상기",
        "시간되면", "되면알려",
        "깨워줘", "깨워주세요", "모닝콜",
        "뒤에알려", "후에알려", "있다가알려",
        "전에알려", "분전알려",
        "타이머", "리마인더", "설정해줘",
    ],
    Intent.MEMO_SAVE: [
        "메모", "메모해줘", "메모해주세요",
        "적어줘", "적어주세요",
        "기록", "기록해줘", "기록해주세요",
        "남겨줘", "남겨주세요",
        "저장해줘", "저장해주세요",
        "노트", "note",
        "써줘", "써주세요",
    ],
    Intent.QUERY: [
        "어때", "알려줘", "뭐야", "있어", "없어",
        "오늘", "이번주", "다음주", "상황",
        "어떻게", "어떠냐", "괜찮아",
    ],
}


# ─────────────────────────────────────────────────────────
# 액션 한정 키워드 (이 단어가 있으면 해당 인텐트로 즉시 확정)
# ─────────────────────────────────────────────────────────

_ACTION_OVERRIDES: dict[str, list[str]] = {
    Intent.TASK_ADD: [
        "할일추가", "할일추가해줘", "할일로추가", "할일로넣어",
        "할일에추가", "할일에넣어", "할일목록에", "할일목록에넣어",
        "할 일 추가", "할 일로 추가", "할 일에 추가", "할 일에 넣어",
        "해야할일로", "해야 할 일로",
    ],
    # 알람/리마인더 — "알람 넣어줘"가 EVENT_ADD("넣어줘")로 새지 않도록 최우선 확정
    Intent.REMINDER_SET: [
        "알람맞춰", "알람 맞춰", "알람설정", "알람해줘", "알람켜줘",
        "알람넣어", "알람추가", "알람등록", "알람울려",
        "알림맞춰", "알림설정", "알림넣어", "알림추가", "알림등록",
        "깨워줘", "깨워주세요", "모닝콜",
        "타이머", "리마인더",
        "전에알려줘", "되면알려줘", "때알려줘",
        "뒤에알려줘", "후에알려줘", "있다가알려줘",
    ],
    Intent.EVENT_UPDATE: [
        "바꿔줘", "바꿔", "바꿔주세요",
        "수정해줘", "수정해", "수정해주세요",
        "변경해줘", "변경해", "변경해주세요",
        "옮겨줘", "옮겨", "옮겨주세요",
        "미뤄줘", "미뤄", "미뤄주세요",
        "앞당겨줘", "앞당겨", "앞당겨주세요",
        "조정해줘", "조정해", "조정해주세요",
        "고쳐줘", "고쳐", "고쳐주세요",
        "당겨줘", "당겨주세요",
    ],
    Intent.EVENT_DELETE: [
        "취소해줘", "취소해", "취소할게",
        "없애줘", "없애", "없애주세요",
        "삭제해줘", "삭제해", "삭제해주세요",
        "일정지워줘", "일정지워",
        "약속취소해줘", "일정취소해줘",
        "빼줘", "빼주세요", "제외해줘",
    ],
    Intent.TASK_DONE: [
        "완료처리", "완료했어", "다했어", "끝냈어", "처리했어",
        "완료했음", "끝났어", "다했음",
    ],
    Intent.TASK_DELETE: [
        "할일지워", "할일삭제", "할일지워줘",
        "안해도돼", "안 해도 돼", "안해도됩니다",
        "할일빼줘", "목록에서빼줘",
    ],
    Intent.TASK_QUERY: [
        "할일목록", "할일보여줘", "할일알려줘", "할일뭐있어",
        "해야할일", "남은할일", "뭐해야해", "뭐해야됨",
        "할일목록보여줘", "체크리스트보여줘",
    ],
    Intent.CONTEXT_SAVE: [
        "그거메모해", "그거저장해", "그거적어줘", "이거메모해",
        "방금거메모", "아까거저장", "그거기억해줘", "그거남겨줘",
        "그거할일로", "그리고메모해", "그거저장해줘", "이거저장해줘",
        "방금한말메모", "방금내용저장",
    ],
    Intent.EVENT_QUERY: [
        "일정보여줘", "일정알려줘", "일정확인해줘",
        "이번주일정", "다음주일정", "이번달일정", "오늘일정", "내일일정",
        "스케줄알려줘", "스케줄보여줘",
        "일정뭐야", "스케줄뭐야",
    ],
    Intent.EVENT_ADD: [
        "일정추가", "일정등록", "일정넣어", "일정잡아",
        "약속잡아", "회의잡아", "예약해줘", "예약해주세요",
    ],
}


# ─────────────────────────────────────────────────────────
# Rule 분류기
# ─────────────────────────────────────────────────────────

# Spoken queries often insert particles or use "알려줄 수 있어" rather than
# the imperative "알려줘". Keep these reads independent of an LLM.
_SCHEDULE_QUERY_RE = re.compile(
    r"(?:일정|스케줄|약속|회의|미팅|예약)(?:이|가|은|는|을|를|에)?(?:좀|다시|한번)?"
    r"(?:뭐|뭔|언제|몇시|어떻게|어떤|알려(?:줘|주|줄)|보여|확인|조회|목록|있는지|있나요|있니|있을까)"
    r"|(?:무슨|어떤)(?:일정|스케줄|약속|회의|미팅|예약)"
)
_SCHEDULE_ACTION_RE = re.compile(
    r"추가(?:해|하|할)|등록(?:해|하|할)|넣어|저장(?:해|하|할)|취소|삭제|지워|빼줘|"
    r"바꿔|수정(?:해|하|할)|변경(?:해|하|할)|옮겨|미뤄|예약해|잡아|알람|알림|타이머"
)


def classify_rule(text: str) -> tuple[str, float]:
    text_clean = re.sub(r"\s+", "", text)

    # 1. 부정/취소 신호 우선 체크 — DELETE가 ADD보다 먼저
    has_negation = any(re.sub(r"\s+", "", n) in text_clean for n in _NEGATION_SIGNALS)

    # 2. 액션 한정 키워드 체크
    for intent, overrides in _ACTION_OVERRIDES.items():
        for kw in overrides:
            if re.sub(r"\s+", "", kw) in text_clean:
                # 부정 신호 있는데 EVENT_ADD가 확정되려 하면 무시
                if intent == Intent.EVENT_ADD and has_negation:
                    continue
                return intent, 0.90

    if not has_negation and not _SCHEDULE_ACTION_RE.search(text_clean) and _SCHEDULE_QUERY_RE.search(text_clean):
        return Intent.EVENT_QUERY, 0.90

    # 3. 일반 키워드 점수 합산
    scores: dict[str, int] = {k: 0 for k in _RULES}
    for intent, keywords in _RULES.items():
        seen_clean: set[str] = set()
        for kw in keywords:
            kw_clean = re.sub(r"\s+", "", kw)
            if kw_clean in text_clean and kw_clean not in seen_clean:
                seen_clean.add(kw_clean)
                scores[intent] += _keyword_weight(kw)

    # 부정 신호 있으면 ADD 계열 점수 절반으로 감점
    if has_negation:
        scores[Intent.EVENT_ADD] = int(scores[Intent.EVENT_ADD] * 0.4)
        scores[Intent.TASK_ADD] = int(scores[Intent.TASK_ADD] * 0.4)

    total = sum(scores.values())
    if total == 0:
        return Intent.UNKNOWN, 0.0

    best = max(scores, key=scores.get)  # type: ignore[arg-type]
    confidence = scores[best] / total

    # 단독 1점짜리면 신뢰도 낮춤
    if scores[best] == 1 and len([v for v in scores.values() if v > 0]) >= 2:
        confidence *= 0.6

    return best, min(confidence, 1.0)


def _keyword_weight(kw: str) -> int:
    if len(kw) >= 5:
        return 4
    if len(kw) >= 4:
        return 3
    if len(kw) >= 2:
        return 2
    return 1


# ─────────────────────────────────────────────────────────
# ML 분류기 (학습된 모델이 있으면 사용)
# ─────────────────────────────────────────────────────────

_MODEL_PATH = Path(__file__).parent / "model.pkl"
_ml_model = None
_ml_load_attempted = False


def _load_ml_model():
    global _ml_model, _ml_load_attempted
    if _ml_model is not None:
        return _ml_model
    if _ml_load_attempted:
        return None
    _ml_load_attempted = True
    if _MODEL_PATH.exists():
        try:
            with open(_MODEL_PATH, "rb") as f:
                _ml_model = pickle.load(f)
        except (ImportError, OSError, EOFError, pickle.UnpicklingError, AttributeError, ValueError) as exc:
            logging.getLogger(__name__).warning("NLP model unavailable; using rule classifier: %s", exc)
    return _ml_model


def classify_ml(text: str) -> tuple[str, float]:
    model = _load_ml_model()
    if model is None:
        return Intent.UNKNOWN, 0.0

    try:
        intent = model.predict([text])[0]
        proba = model.predict_proba([text])[0]
        confidence = float(max(proba))
        return str(intent), confidence
    except Exception:
        return Intent.UNKNOWN, 0.0


# ─────────────────────────────────────────────────────────
# 앙상블 (Rule + ML 합산)
# ─────────────────────────────────────────────────────────

def classify(text: str) -> tuple[str, float]:
    """
    Rule 기반 + ML 기반 앙상블.
    부정 신호 우선 처리 → Rule 우선 → ML 보정.
    """
    rule_intent, rule_conf = classify_rule(text)
    from aria_core.ai_policy import rules_only
    if rules_only() or rule_conf >= 0.90:
        return rule_intent, rule_conf
    ml_intent, ml_conf = classify_ml(text)

    if ml_intent == Intent.UNKNOWN:
        return rule_intent, rule_conf

    if rule_intent == ml_intent:
        combined = min(1.0, (rule_conf + ml_conf) / 1.5)
        return rule_intent, combined

    if rule_conf >= ml_conf:
        return rule_intent, rule_conf * 0.85
    else:
        return ml_intent, ml_conf * 0.85
