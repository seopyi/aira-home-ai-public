"""
메인 파서 엔트리포인트.

사용:
    from apps.server.nlp import parse

    result = parse("다음주 화요일 오후 3시에 치과 예약해줘")
    if result.needs_gpt:
        # GPT로 넘기기
    else:
        # result.intent, result.title, result.datetime 사용
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from aria_core.text.domain import normalize_domain_text

from .tokenizer import tokenize
from .date_parser import parse_datetime, parse_time_range, has_time_expression
from .intent_classifier import classify, Intent
from .entity_extractor import extract_title, extract_location, extract_duration_minutes, extract_person


@dataclass
class ParseResult:
    # ── 핵심 필드 ──────────────────────────────────────
    raw_text: str                       # 원본 입력
    intent: str                         # 의도 (Intent.* 상수)
    confidence: float                   # 신뢰도 0.0 ~ 1.0

    # ── 추출 엔티티 ────────────────────────────────────
    title: str = ""                     # 일정/할일 제목
    datetime_: Optional[datetime] = None  # 날짜/시간
    location: Optional[str] = None      # 장소
    duration_minutes: Optional[int] = None  # 소요 시간(분)
    person: Optional[str] = None        # 관련 인물

    # ── 제어 플래그 ────────────────────────────────────
    needs_gpt: bool = False             # True면 GPT에 넘겨야 함
    tokens: list[str] = field(default_factory=list)

    # ── 편의 프로퍼티 ──────────────────────────────────
    @property
    def is_event(self) -> bool:
        return self.intent in (Intent.EVENT_ADD, Intent.EVENT_DELETE, Intent.EVENT_QUERY)

    @property
    def is_task(self) -> bool:
        return self.intent in (Intent.TASK_ADD, Intent.TASK_DONE, Intent.TASK_DELETE)

    @property
    def datetime_iso(self) -> Optional[str]:
        return self.datetime_.isoformat(timespec="seconds") if self.datetime_ else None

    def to_dict(self) -> dict:
        return {
            "raw_text": self.raw_text,
            "intent": self.intent,
            "confidence": round(self.confidence, 3),
            "title": self.title,
            "datetime": self.datetime_iso,
            "location": self.location,
            "duration_minutes": self.duration_minutes,
            "person": self.person,
            "needs_gpt": self.needs_gpt,
        }


# ─────────────────────────────────────────────────────────
# GPT 필요 신뢰도 임계값
# ─────────────────────────────────────────────────────────

# intent별로 threshold 다르게 적용
# - 조회/완료처럼 DB 직접 처리 가능한 건 낮게 → GPT 폴백 최소화
# - 추가/수정은 잘못 처리하면 안 되니 조금 높게 유지
_GPT_THRESHOLD = 0.55
_GPT_THRESHOLD_BY_INTENT: dict[str, float] = {
    Intent.EVENT_QUERY:  0.25,
    Intent.TASK_QUERY:   0.25,
    Intent.TASK_DONE:    0.30,
    Intent.TASK_DELETE:  0.35,
    Intent.EVENT_DELETE: 0.35,
    Intent.MEMO_SAVE:    0.30,
    Intent.REMINDER_SET: 0.40,
    Intent.EVENT_ADD:    0.45,
    Intent.TASK_ADD:     0.40,
    Intent.EVENT_UPDATE: 0.50,
}


def parse(text: str, now: Optional[datetime] = None) -> ParseResult:
    """
    한국어 텍스트를 파싱해 ParseResult를 반환한다.

    confidence < 0.55 이면 result.needs_gpt = True.
    """
    text = normalize_domain_text(text)
    if not text:
        return ParseResult(
            raw_text=text,
            intent=Intent.UNKNOWN,
            confidence=0.0,
            needs_gpt=True,
        )

    # 0. STT 오인식 교정 (일쩡→일정, 취쇼→취소 등)
    try:
        from .stt_corrector import correct
        text = correct(text)
    except Exception:
        pass

    # 1. 토크나이징
    tokens = tokenize(text)

    # 2. 의도 분류
    intent, confidence = classify(text)
    intent_confidence = confidence

    # 3. 날짜/시간 추출
    dt = parse_datetime(text, now=now)
    if intent in (Intent.EVENT_ADD, Intent.REMINDER_SET) and not has_time_expression(text):
        dt = None

    # 4. 제목 추출
    title = extract_title(text)

    # 5. 부가 엔티티
    location = extract_location(text)
    duration = extract_duration_minutes(text)
    time_range = parse_time_range(text, now=now)
    if time_range:
        duration = int((time_range[1] - time_range[0]).total_seconds() // 60)
    person = extract_person(text)

    # 6. 신뢰도 보정
    confidence = _adjust_confidence(
        intent=intent,
        base_conf=confidence,
        has_datetime=dt is not None,
        has_title=bool(title),
        text=text,
    )

    threshold = _GPT_THRESHOLD_BY_INTENT.get(intent, _GPT_THRESHOLD)
    needs_gpt = confidence < threshold or intent == Intent.UNKNOWN

    # A known action with a missing time should ask for the time locally.
    # It must not depend on an LLM or silently invent a date.
    if intent in (Intent.EVENT_ADD, Intent.REMINDER_SET) and dt is None and intent_confidence >= 0.45:
        needs_gpt = False

    # Long but otherwise clean titles are legitimate registration requests.
    if not needs_gpt and intent in (Intent.EVENT_ADD, Intent.TASK_ADD):
        _DIRTY_TITLE_RE = re.compile(r"[?!,。.]\s*$|거든|이야|이잖|이에요|있어|해야|줘$|\s{2,}")
        if title and _DIRTY_TITLE_RE.search(title):
            needs_gpt = True

    return ParseResult(
        raw_text=text,
        intent=intent,
        confidence=confidence,
        title=title,
        datetime_=dt,
        location=location,
        duration_minutes=duration,
        person=person,
        needs_gpt=needs_gpt,
        tokens=tokens,
    )


# ─────────────────────────────────────────────────────────
# 신뢰도 보정
# ─────────────────────────────────────────────────────────

def _adjust_confidence(
    intent: str,
    base_conf: float,
    has_datetime: bool,
    has_title: bool,
    text: str,
) -> float:
    conf = base_conf

    # 일정 추가인데 날짜도 없고 제목도 없으면 깎음
    if intent == Intent.EVENT_ADD:
        if not has_datetime:
            conf *= 0.45  # datetime 없으면 GPT에 넘겨야 함 — 날짜 없는 일정 자동저장 방지
        if not has_title:
            conf *= 0.8

    # 할일 추가인데 제목이 없으면 깎음
    if intent == Intent.TASK_ADD and not has_title:
        conf *= 0.75

    # 일정/할일 조회는 제목이 없어도 자연스럽다.
    if intent == Intent.EVENT_QUERY and has_datetime and any(token in text for token in ("일정", "스케줄", "약속")):
        conf = max(conf, 0.75)

    if intent == Intent.TASK_QUERY and any(token in text for token in ("할일", "할 일", "해야할", "해야 할")):
        conf = max(conf, 0.75)

    # 알림 설정인데 시간이 없으면 깎음
    if intent == Intent.REMINDER_SET and not has_datetime:
        conf *= 0.6

    # 매우 짧은 문장은 신뢰도 낮춤
    if len(text) <= 3:
        conf *= 0.5

    return min(conf, 1.0)
