"""
컨디션 스코어 모듈 - 오늘 에너지/컨디션 0~100점

입력 데이터:
  - 수면 기록 (sleep_logs)     → 수면 시간·질
  - 일정 강도 (events)         → 오늘 집중 작업 시간
  - 물 섭취 (water_logs)       → 수분 보충 여부
  - 몸무게 추세 (weight_logs)  → 급격한 변화 감지

점수 구성 (합계 100점):
  수면 점수    40점   (7~8시간=만점, 5시간 이하=심각)
  일정 부하    25점   (일정이 적당하면 고득점, 과부하면 감점)
  수분 점수    15점   (8잔=만점)
  컨디션 유지  20점   (최근 3일 평균 수면 안정성)

사용 예시:
  from condition_score import get_today_score, get_score_summary
  score = get_today_score()
  print(score.total)      # 72
  print(score.label)      # "보통"
  print(score.advice)     # "수면이 조금 부족해요. 오늘은 중요한 것만 처리해요."
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from config import DB_PATH
from db.calendar import list_events, get_today_water_count


# ── 레이블 기준 ─────────────────────────────────────────────────────────────
_LABELS = [
    (85, "최상", "오늘 컨디션 완벽해요! 집중 작업하기 딱 좋아요."),
    (70, "좋음", "컨디션 좋아요. 계획대로 차근차근 해봐요."),
    (55, "보통", "무난한 하루예요. 무리하지 말고 적당히 해요."),
    (40, "주의", "컨디션이 좀 떨어져 있어요. 중요한 것만 처리해요."),
    (0,  "위험", "오늘은 무리하면 안 돼요. 휴식이 최우선이에요."),
]


@dataclass
class ConditionScore:
    sleep_score: float      # 0~40
    load_score: float       # 0~25
    water_score: float      # 0~15
    stability_score: float  # 0~20

    sleep_hours: float = 0.0
    water_cups: int = 0
    focus_hours: float = 0.0
    recent_avg_sleep: float = 0.0

    detail: dict = field(default_factory=dict)

    @property
    def total(self) -> int:
        return min(100, int(self.sleep_score + self.load_score + self.water_score + self.stability_score))

    @property
    def label(self) -> str:
        t = self.total
        for threshold, label, _ in _LABELS:
            if t >= threshold:
                return label
        return "위험"

    @property
    def advice(self) -> str:
        t = self.total
        for threshold, _, advice in _LABELS:
            if t >= threshold:
                return advice
        return _LABELS[-1][2]

    @property
    def emoji(self) -> str:
        t = self.total
        if t >= 85: return "🟢"
        if t >= 70: return "🔵"
        if t >= 55: return "🟡"
        if t >= 40: return "🟠"
        return "🔴"

    def for_gpt(self) -> str:
        """GPT 시스템 프롬프트에 삽입할 컨디션 요약"""
        lines = [
            f"\n\n── 오늘 컨디션 ({datetime.now().strftime('%Y-%m-%d')}) ──",
            f"에너지 스코어: {self.total}/100 ({self.label}) {self.emoji}",
            f"수면: {self.sleep_hours:.1f}시간 / 물: {self.water_cups}잔 / 집중 작업: {self.focus_hours:.1f}시간",
            f"최근 3일 평균 수면: {self.recent_avg_sleep:.1f}시간",
            f"조언: {self.advice}",
            "※ 컨디션이 낮을수록 일정 강도를 줄이고 공감적으로 응답할 것.",
        ]
        return "\n".join(lines)


# ── 수면 점수 (0~40) ────────────────────────────────────────────────────────

def _sleep_score(sleep_hours: float) -> float:
    """
    7~8시간: 40점 (만점)
    6~7시간: 32점
    5~6시간: 22점
    4~5시간: 12점
    4시간 미만: 5점
    8시간 초과: 35점 (과수면도 감점)
    """
    if sleep_hours >= 7.0 and sleep_hours <= 8.5:
        return 40.0
    elif sleep_hours >= 8.5:
        return 35.0  # 과수면
    elif sleep_hours >= 6.0:
        return 32.0
    elif sleep_hours >= 5.0:
        return 22.0
    elif sleep_hours >= 4.0:
        return 12.0
    else:
        return 5.0


# ── 일정 부하 점수 (0~25) ────────────────────────────────────────────────────

_FOCUS_CATEGORIES = {"work", "study", "exercise", "공부", "업무", "운동"}
_FOCUS_KEYWORDS = ["공부", "업무", "회의", "미팅", "면접", "시험", "운동", "헬스",
                   "스터디", "과제", "프로젝트", "발표"]

def _is_focus(title: str, category: str | None) -> bool:
    if category and category.lower() in _FOCUS_CATEGORIES:
        return True
    return any(kw in title for kw in _FOCUS_KEYWORDS)


def _load_score(focus_hours: float) -> float:
    """
    0~4시간:  25점 (적당)
    4~6시간:  20점
    6~8시간:  15점
    8~10시간: 8점
    10시간+:  2점 (과부하)
    """
    if focus_hours <= 4.0:
        return 25.0
    elif focus_hours <= 6.0:
        return 20.0
    elif focus_hours <= 8.0:
        return 15.0
    elif focus_hours <= 10.0:
        return 8.0
    else:
        return 2.0


# ── 수분 점수 (0~15) ─────────────────────────────────────────────────────────

def _water_score(cups: int) -> float:
    """8잔=만점, 비례"""
    return min(15.0, cups / 8.0 * 15.0)


# ── 안정성 점수 (최근 3일 수면 편차, 0~20) ──────────────────────────────────

def _stability_score(recent_sleep_hours: list[float]) -> float:
    """
    최근 3일 수면이 모두 6.5시간 이상이고 편차 작으면 만점.
    """
    if not recent_sleep_hours:
        return 10.0  # 데이터 없으면 중간값

    avg = sum(recent_sleep_hours) / len(recent_sleep_hours)

    # 편차 계산
    if len(recent_sleep_hours) > 1:
        variance = sum((h - avg) ** 2 for h in recent_sleep_hours) / len(recent_sleep_hours)
        std = variance ** 0.5
    else:
        std = 0.0

    # 평균 6.5시간 이상 + 편차 작으면 만점
    avg_score = min(1.0, max(0.0, (avg - 4.0) / 4.0))   # 4h→0, 8h→1
    std_penalty = min(1.0, std / 2.0)                    # 2h 편차 → 감점 최대

    return round(20.0 * avg_score * (1.0 - std_penalty * 0.5), 1)


# ── 메인 API ──────────────────────────────────────────────────────────────────

def get_today_score(user_id: str = "default") -> ConditionScore:
    """
    오늘 컨디션 스코어 계산 후 반환.
    DB에서 수면·일정·물 데이터를 읽어 점수를 계산.
    """
    today = datetime.now()
    today_str = today.strftime("%Y-%m-%d")

    # ── 수면 시간 ────────────────────────────────────────────────────────────
    sleep_hours = 0.0
    recent_sleep: list[float] = []
    try:
        from db.sleep_log import get_sleep_stats, list_sleep_logs
        stats = get_sleep_stats(user_id=user_id, days=1)
        sleep_hours = stats.get("avg_duration_h", 0.0) or 0.0

        # 최근 3일 수면
        recent_logs = list_sleep_logs(user_id=user_id, days=4)
        for log in recent_logs[:3]:
            d = log.get("duration_minutes")
            if d:
                recent_sleep.append(d / 60.0)
    except Exception:
        pass

    # ── 오늘 집중 작업 시간 ──────────────────────────────────────────────────
    focus_hours = 0.0
    try:
        events = list_events(
            user_id=user_id,
            start_date=f"{today_str}T00:00:00",
            end_date=f"{today_str}T23:59:59",
        )
        for e in events:
            if not _is_focus(e.get("title", ""), e.get("category")):
                continue
            try:
                s = datetime.fromisoformat(e["start_at"])
                ed = datetime.fromisoformat(e["end_at"])
                focus_hours += max(0.0, (ed - s).total_seconds() / 3600.0)
            except Exception:
                pass
    except Exception:
        pass

    # ── 오늘 물 섭취 ─────────────────────────────────────────────────────────
    water_cups = 0
    try:
        water_cups = get_today_water_count(user_id=user_id) or 0
    except Exception:
        pass

    # ── 점수 계산 ────────────────────────────────────────────────────────────
    s_score = _sleep_score(sleep_hours)
    l_score = _load_score(focus_hours)
    w_score = _water_score(water_cups)
    st_score = _stability_score(recent_sleep)

    recent_avg = sum(recent_sleep) / len(recent_sleep) if recent_sleep else 0.0

    return ConditionScore(
        sleep_score=s_score,
        load_score=l_score,
        water_score=w_score,
        stability_score=st_score,
        sleep_hours=sleep_hours,
        water_cups=water_cups,
        focus_hours=focus_hours,
        recent_avg_sleep=recent_avg,
        detail={
            "sleep_score": s_score,
            "load_score": l_score,
            "water_score": w_score,
            "stability_score": st_score,
        },
    )


def get_score_summary(user_id: str = "default") -> str:
    """사용자에게 말로 전달할 컨디션 요약 문장"""
    score = get_today_score(user_id)
    parts = [
        f"오늘 컨디션 스코어는 {score.total}점({score.label})이에요. {score.emoji}",
    ]

    if score.sleep_hours < 5.5:
        parts.append(f"어제 수면이 {score.sleep_hours:.1f}시간밖에 안 돼서 체력이 좀 떨어진 상태예요.")
    elif score.sleep_hours >= 7.0:
        parts.append(f"수면 {score.sleep_hours:.1f}시간으로 잘 자셨어요.")

    if score.focus_hours >= 8.0:
        parts.append(f"오늘 집중 작업이 {score.focus_hours:.1f}시간이라 꽤 빡빡해요.")
    elif score.focus_hours <= 2.0 and score.focus_hours > 0:
        parts.append("오늘 일정은 여유 있는 편이에요.")

    if score.water_cups < 4:
        parts.append("물을 좀 더 마셔주세요.")

    parts.append(score.advice)
    return " ".join(parts)


if __name__ == "__main__":
    score = get_today_score()
    print(f"컨디션 스코어: {score.total}/100 ({score.label}) {score.emoji}")
    print(f"  수면: {score.sleep_hours:.1f}h → {score.sleep_score}점")
    print(f"  부하: {score.focus_hours:.1f}h → {score.load_score}점")
    print(f"  수분: {score.water_cups}잔 → {score.water_score}점")
    print(f"  안정: → {score.stability_score}점")
    print(f"\n{get_score_summary()}")
