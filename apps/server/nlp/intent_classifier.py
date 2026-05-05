from __future__ import annotations

import os
import pickle
import re
from pathlib import Path
from typing import Optional

# ─────────────────────────────────────────────────────────
# Intent 상수
# ─────────────────────────────────────────────────────────

class Intent:
    EVENT_ADD    = "event_add"      # 일정 추가
    EVENT_DELETE = "event_delete"   # 일정 삭제
    EVENT_QUERY  = "event_query"    # 일정 조회
    EVENT_UPDATE = "event_update"   # 일정 수정
    TASK_ADD     = "task_add"       # 할일 추가
    TASK_DONE    = "task_done"      # 할일 완료
    TASK_DELETE  = "task_delete"    # 할일 삭제
    TASK_QUERY   = "task_query"     # 할일 조회
    REMINDER_SET = "reminder_set"   # 알림 설정
    MEMO_SAVE    = "memo_save"      # 메모 저장
    CONTEXT_SAVE = "context_save"   # 직전 대화 내용 저장 ("그거 메모해")
    QUERY        = "query"          # 일반 조회
    UNKNOWN      = "unknown"        # 분류 불가


# ─────────────────────────────────────────────────────────
# Rule 기반 키워드 맵
# ─────────────────────────────────────────────────────────

_RULES: dict[str, list[str]] = {
    Intent.EVENT_ADD: [
        "약속", "미팅", "회의", "면접", "병원", "치과", "안과", "한의원",
        "예약", "예약해", "일정", "일정추가", "잡아", "잡자", "넣어",
        "만나", "만날게", "만날거야", "볼게", "볼거야",
        "등록", "추가", "추가해", "스케줄", "행사", "모임",
        "오전에", "오후에", "저녁에", "아침에",
    ],
    Intent.EVENT_DELETE: [
        "취소", "취소해", "취소할게", "지워", "삭제", "없애",
        "안가", "못가", "못 가", "안 가", "일정취소", "약속취소",
    ],
    Intent.EVENT_QUERY: [
        "일정뭐야", "뭐있어", "언제야", "언제있어",
        "이번주일정", "오늘일정", "내일일정", "스케줄확인",
        "뭐해", "뭐할거야", "어떻게돼", "확인",
    ],
    Intent.TASK_ADD: [
        "해야해", "해야됨", "해야함", "해야겠어",
        "사야해", "사야됨", "사야함",
        "해야할", "할일", "할 일", "체크", "목록에",
        "잊지말고", "잊지마", "챙겨야", "챙겨야해",
        "제출", "보내야", "신청",
    ],
    Intent.TASK_DONE: [
        "완료", "했어", "했음", "끝냈어", "끝남", "처리했어",
        "다했어", "완성", "됐어", "체크해줘", "완료처리",
        "샀어", "샀음", "갔어", "갔다왔어", "다녀왔어",
        "보냈어", "보냈음", "냈어", "냈음", "찾아왔어",
    ],
    Intent.TASK_DELETE: [
        "할일삭제", "할일지워", "지워줘", "없애줘",
        "취소야", "안해도돼", "안 해도 돼",
    ],
    Intent.TASK_QUERY: [
        "할일목록", "할일뭐있어", "할일보여줘", "할일알려줘",
        "할일확인", "오늘할일", "해야할일", "할일리스트",
        "남은할일", "아직안한거", "할일뭐야", "해야하는거",
    ],
    Intent.EVENT_UPDATE: [
        "바꿔줘", "수정해줘", "변경해줘", "옮겨줘",
        "미뤄줘", "앞당겨줘", "조정해줘", "고쳐줘",
        "시간바꿔", "날짜바꿔", "일정수정", "일정변경",
    ],
    Intent.REMINDER_SET: [
        "알려줘", "알림", "알람", "알려", "기억해줘",
        "잊지마", "잊지 마", "상기", "remind",
        "시간되면", "되면알려", "N분전", "N시간전",
    ],
    Intent.MEMO_SAVE: [
        "메모", "적어줘", "기록", "기록해줘", "남겨줘",
        "저장해줘", "노트", "note",
    ],
    Intent.QUERY: [
        "어때", "알려줘", "뭐야", "있어", "없어",
        "오늘", "이번주", "다음주", "상황",
    ],
}


# ─────────────────────────────────────────────────────────
# 액션 한정 키워드 (이 단어가 있으면 해당 인텐트로 즉시 확정)
# ─────────────────────────────────────────────────────────

_ACTION_OVERRIDES: dict[str, list[str]] = {
    Intent.EVENT_UPDATE: [
        "바꿔줘", "바꿔", "수정해줘", "수정해", "변경해줘", "변경해",
        "옮겨줘", "옮겨", "미뤄줘", "미뤄", "앞당겨줘", "앞당겨",
        "조정해줘", "조정해", "고쳐줘", "고쳐",
    ],
    Intent.EVENT_DELETE: [
        "취소해줘", "취소해", "취소할게", "없애줘", "없애",
        "삭제해줘", "삭제해",
    ],
    Intent.TASK_DONE: [
        "완료처리", "완료했어", "다했어", "끝냈어", "처리했어",
    ],
    Intent.TASK_DELETE: [
        "할일지워", "할일삭제", "안해도돼", "안 해도 돼",
    ],
    Intent.TASK_QUERY: [
        "할일목록", "할일보여줘", "할일알려줘", "할일뭐있어",
        "해야할일", "남은할일", "뭐해야해", "뭐해야됨",
    ],
    Intent.CONTEXT_SAVE: [
        "그거메모해", "그거저장해", "그거적어줘", "이거메모해",
        "방금거메모", "아까거저장", "그거기억해줘", "그거남겨줘",
        "그거할일로", "그리고메모해", "그거저장해줘", "이거저장해줘",
    ],
    Intent.EVENT_QUERY: [
        "일정보여줘", "일정알려줘", "일정확인해줘",
        "이번주일정", "다음주일정", "이번달일정", "오늘일정", "내일일정",
        "스케줄알려줘", "스케줄보여줘",
    ],
    Intent.CONTEXT_SAVE: [
        "그거메모해", "그거저장해", "그거적어줘", "이거메모해",
        "방금거메모", "그거기억해줘", "그거남겨줘", "그거할일로",
        "그리고메모해", "그거저장해줘", "이거저장해줘",
    ],
}


# ─────────────────────────────────────────────────────────
# Rule 분류기
# ─────────────────────────────────────────────────────────

def classify_rule(text: str) -> tuple[str, float]:
    """
    Rule 기반 의도 분류.
    반환: (intent, confidence 0.0~1.0)
    """
    text_clean = re.sub(r"\s+", "", text)

    # 1. 액션 한정 키워드 우선 체크 — 이게 있으면 의도 확정
    for intent, overrides in _ACTION_OVERRIDES.items():
        for kw in overrides:
            if re.sub(r"\s+", "", kw) in text_clean:
                return intent, 0.88

    # 2. 일반 키워드 점수 합산 (인텐트별 중복 제거)
    scores: dict[str, int] = {k: 0 for k in _RULES}
    for intent, keywords in _RULES.items():
        seen_clean: set[str] = set()
        for kw in keywords:
            kw_clean = re.sub(r"\s+", "", kw)
            if kw_clean in text_clean and kw_clean not in seen_clean:
                seen_clean.add(kw_clean)
                scores[intent] += _keyword_weight(kw)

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
    """구체적인 키워드일수록 가중치 높게."""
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


def _load_ml_model():
    global _ml_model
    if _ml_model is not None:
        return _ml_model
    if _MODEL_PATH.exists():
        with open(_MODEL_PATH, "rb") as f:
            _ml_model = pickle.load(f)
    return _ml_model


def classify_ml(text: str) -> tuple[str, float]:
    """
    ML 모델 기반 의도 분류.
    모델 없으면 (unknown, 0.0) 반환.
    """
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
    - Rule이 높으면 Rule 우선
    - ML 모델이 있고 확신하면 ML 보정
    - 최종 신뢰도 0.6 미만이면 GPT 필요
    """
    rule_intent, rule_conf = classify_rule(text)
    ml_intent, ml_conf = classify_ml(text)

    # ML 모델 없음 → Rule만
    if ml_intent == Intent.UNKNOWN:
        return rule_intent, rule_conf

    # 둘이 같으면 신뢰도 올림
    if rule_intent == ml_intent:
        combined = min(1.0, (rule_conf + ml_conf) / 1.5)
        return rule_intent, combined

    # 다르면 더 높은 쪽 채택 (단, 낮은 쪽 신뢰도만큼 깎음)
    if rule_conf >= ml_conf:
        return rule_intent, rule_conf * 0.85
    else:
        return ml_intent, ml_conf * 0.85
