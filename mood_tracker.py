"""
기분/스트레스 추론 모듈

대화 내용 + 수면 + 일정 과부하 → 번아웃/스트레스 위험 감지

입력:
  - 최근 대화 텍스트 (voice_assistant.py history)
  - 컨디션 스코어 (condition_score.py)
  - 최근 수면 패턴 (db/sleep_log.py)
  - 일정 밀도 (db/calendar.py)

출력:
  MoodState 객체
    .level      : "좋음" / "보통" / "주의" / "위험"
    .risk_score : 0~100 (높을수록 번아웃 위험)
    .signals    : 감지된 신호 목록
    .advice     : 제안 문장

사용:
  from mood_tracker import MoodTracker
  tracker = MoodTracker()
  state = tracker.analyze(recent_texts=["너무 힘들어", "잠을 못 잤어"])
  print(state.level, state.advice)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional


# ── 키워드 사전 ──────────────────────────────────────────────────────────────

_STRESS_KEYWORDS = [
    "힘들", "지쳐", "지친", "피곤", "못 자", "못자", "잠을 못",
    "스트레스", "우울", "짜증", "화가", "답답", "싫어", "하기 싫",
    "번아웃", "포기", "그냥", "모르겠", "힘이 없", "의욕 없",
    "머리 아프", "몸이 안 좋", "아파", "기운 없",
]

_POSITIVE_KEYWORDS = [
    "좋아", "신나", "기뻐", "행복", "즐거", "잘 잤", "개운", "상쾌",
    "뿌듯", "했어", "완료", "끝냈", "성공", "잘됐", "최고",
]

_BURNOUT_PATTERNS = [
    r"(\d+)\s*일\s*동안\s*(못\s*잠|밤샘|야근)",
    r"밤\s*(새|샜|새고)",
    r"(3|4|5)\s*시간\s*밖에\s*안",
    r"계속\s*(힘들|피곤|지쳐)",
]


@dataclass
class MoodState:
    risk_score: int           # 0~100
    signals: list[str] = field(default_factory=list)
    keyword_hits: list[str] = field(default_factory=list)

    @property
    def level(self) -> str:
        if self.risk_score >= 70:
            return "위험"
        elif self.risk_score >= 50:
            return "주의"
        elif self.risk_score >= 30:
            return "보통"
        else:
            return "좋음"

    @property
    def emoji(self) -> str:
        return {"위험": "🔴", "주의": "🟠", "보통": "🟡", "좋음": "🟢"}.get(self.level, "⚪")

    @property
    def advice(self) -> str:
        if self.risk_score >= 70:
            return (
                "요즘 많이 힘드신 것 같아요. 지금 하시는 일 중에 잠깐 내려놓을 수 있는 게 있다면 "
                "오늘은 그냥 쉬어도 괜찮아요. 번아웃이 오기 전에 미리 쉬는 게 더 효율적이에요."
            )
        elif self.risk_score >= 50:
            return (
                "좀 지쳐있는 것 같아서요. 오늘 일정 중 덜 중요한 것 하나만 미뤄봐요. "
                "산책이나 잠깐 스트레칭도 도움 돼요."
            )
        elif self.risk_score >= 30:
            return "컨디션이 완전히 좋진 않아요. 물 한 잔 마시고 10분 휴식을 추천해요."
        else:
            return "컨디션 좋아요! 오늘도 파이팅이에요."

    def for_gpt(self) -> str:
        """GPT 시스템 프롬프트용 기분 상태 텍스트"""
        if self.risk_score < 30:
            return ""
        lines = [
            f"\n\n── 기분/스트레스 감지 ──",
            f"위험도: {self.risk_score}/100 ({self.level}) {self.emoji}",
        ]
        if self.signals:
            lines.append(f"감지 신호: {', '.join(self.signals[:3])}")
        if self.risk_score >= 50:
            lines.append("※ 사용자가 지쳐있을 수 있음. 공감 먼저, 일정 강요 금지.")
        return "\n".join(lines)


class MoodTracker:
    """
    대화 텍스트 + DB 데이터로 기분 상태 추론.
    """

    def analyze(
        self,
        recent_texts: Optional[list[str]] = None,
        user_id: str = "default",
    ) -> MoodState:
        """
        최근 대화 + DB 데이터로 MoodState 반환.

        Parameters
        ----------
        recent_texts : 최근 사용자 발화 목록 (최신 ~ 오래된 순)
        user_id      : DB 사용자 ID
        """
        risk = 0
        signals: list[str] = []
        keyword_hits: list[str] = []

        # ── 대화 텍스트 분석 ─────────────────────────────────────────────
        if recent_texts:
            combined = " ".join(recent_texts[-10:])  # 최근 10개만

            # 스트레스 키워드
            for kw in _STRESS_KEYWORDS:
                if kw in combined:
                    keyword_hits.append(kw)
            stress_hit = len(keyword_hits)
            risk += min(40, stress_hit * 8)
            if stress_hit >= 3:
                signals.append(f"스트레스 표현 {stress_hit}회")

            # 번아웃 패턴
            for pat in _BURNOUT_PATTERNS:
                if re.search(pat, combined):
                    risk += 15
                    signals.append("번아웃 패턴 감지")
                    break

            # 긍정 키워드 → 위험도 감소
            pos_hits = sum(1 for kw in _POSITIVE_KEYWORDS if kw in combined)
            risk -= min(20, pos_hits * 5)

        # ── 수면 데이터 ──────────────────────────────────────────────────
        try:
            from db.sleep_log import get_sleep_stats
            stats = get_sleep_stats(user_id=user_id, days=3)
            avg_h = stats.get("avg_duration_h", 7.0) or 7.0
            if avg_h < 4.5:
                risk += 25
                signals.append(f"심각한 수면 부족 ({avg_h:.1f}h/일)")
            elif avg_h < 6.0:
                risk += 15
                signals.append(f"수면 부족 ({avg_h:.1f}h/일)")
        except Exception:
            pass

        # ── 일정 과부하 ──────────────────────────────────────────────────
        try:
            from condition_score import get_today_score
            score = get_today_score(user_id)
            if score.focus_hours >= 10:
                risk += 20
                signals.append(f"일정 과부하 ({score.focus_hours:.1f}h)")
            elif score.focus_hours >= 8:
                risk += 10
        except Exception:
            pass

        # ── 연속 고부하 일수 ──────────────────────────────────────────────
        try:
            from db.calendar import list_events
            consecutive_heavy = 0
            for d in range(1, 4):  # 최근 3일
                day = (datetime.now() - timedelta(days=d)).strftime("%Y-%m-%d")
                events = list_events(
                    user_id=user_id,
                    start_date=f"{day}T00:00:00",
                    end_date=f"{day}T23:59:59",
                )
                focus_h = 0.0
                for e in events:
                    try:
                        s = datetime.fromisoformat(e["start_at"])
                        ed = datetime.fromisoformat(e["end_at"])
                        focus_h += (ed - s).total_seconds() / 3600.0
                    except Exception:
                        pass
                if focus_h >= 7:
                    consecutive_heavy += 1
            if consecutive_heavy >= 3:
                risk += 20
                signals.append("3일 연속 과부하 일정")
            elif consecutive_heavy >= 2:
                risk += 10
        except Exception:
            pass

        risk = max(0, min(100, risk))
        return MoodState(risk_score=risk, signals=signals, keyword_hits=keyword_hits)

    def check_and_advise(
        self,
        recent_texts: Optional[list[str]] = None,
        user_id: str = "default",
        threshold: int = 50,
    ) -> Optional[str]:
        """
        위험도가 threshold 이상이면 조언 문장 반환, 아니면 None.
        voice_assistant.py 대화 루프에서 주기적으로 호출.
        """
        state = self.analyze(recent_texts=recent_texts, user_id=user_id)
        if state.risk_score >= threshold:
            return state.advice
        return None


if __name__ == "__main__":
    tracker = MoodTracker()

    # 테스트 시나리오
    test_texts = ["너무 힘들어", "잠도 못 잤어", "스트레스받아"]
    state = tracker.analyze(recent_texts=test_texts)
    print(f"위험도: {state.risk_score}/100 ({state.level}) {state.emoji}")
    print(f"감지 신호: {state.signals}")
    print(f"키워드: {state.keyword_hits}")
    print(f"조언: {state.advice}")
