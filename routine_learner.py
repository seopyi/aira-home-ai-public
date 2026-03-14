"""
루틴 패턴 학습기 - 반복 행동을 감지하고 자동으로 일정 제안

동작 원리:
  1. 캘린더 일정 + 라이프로그(운동/식사)에서 반복 패턴 추출
  2. routine_patterns 테이블에 패턴 저장 (시간대, 요일, 활동 유형)
  3. 오늘 아직 안 한 루틴이 있으면 프리액티브 제안 메시지 생성

예시 패턴:
  - 매일 오전 7시 → 아침 식사
  - 월~금 오후 8시 → 공부/업무
  - 주말 오전 → 운동

사용:
  from routine_learner import RoutineLearner
  learner = RoutineLearner()
  learner.learn()                          # DB에서 패턴 학습 (주 1회 권장)
  suggestions = learner.get_suggestions()  # 오늘 제안 목록
"""
from __future__ import annotations

import sqlite3
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from config import DB_PATH

DEFAULT_USER = "default"

_WEEKDAY_KO = ["월", "화", "수", "목", "금", "토", "일"]
_ACTIVITY_KO = {
    "study": "공부", "exercise": "운동", "meal": "식사",
    "sleep": "수면", "work": "업무", "personal": "개인",
}


def _conn() -> sqlite3.Connection:
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


class RoutineLearner:
    """
    캘린더+라이프로그에서 반복 패턴을 학습하고
    오늘 할 일을 프리액티브하게 제안하는 클래스.
    """

    def __init__(self, user_id: str = DEFAULT_USER, min_confidence: float = 0.5):
        self.user_id = user_id
        self.min_confidence = min_confidence

    # ── 학습 ────────────────────────────────────────────────────────────────

    def learn(self, days: int = 30) -> int:
        """
        최근 N일 데이터에서 패턴 학습. 반환: 저장된 패턴 수.
        """
        patterns: dict[str, dict] = {}  # key: (activity_type, hour) → stats

        # 캘린더 이벤트 패턴
        self._learn_from_events(patterns, days)
        # 운동 패턴
        self._learn_from_exercise(patterns, days)

        # DB에 저장
        saved = 0
        for key, stats in patterns.items():
            if stats["count"] < 2:
                continue  # 2번 이상 반복돼야 패턴
            confidence = min(1.0, stats["count"] / max(1, days / 7))
            if confidence < 0.3:
                continue
            self._upsert_pattern(
                pattern_name=stats["name"],
                typical_hour=stats["hour"],
                typical_weekday=stats.get("weekdays", ""),
                activity_type=stats["activity_type"],
                confidence=confidence,
                observation_count=stats["count"],
            )
            saved += 1

        return saved

    def _learn_from_events(self, patterns: dict, days: int) -> None:
        since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
        with _conn() as con:
            rows = con.execute(
                """SELECT title, start_at, category FROM events
                   WHERE user_id=? AND start_at >= ?""",
                (self.user_id, since),
            ).fetchall()

        hour_activity: dict[tuple, list] = defaultdict(list)
        for row in rows:
            try:
                dt = datetime.fromisoformat(row["start_at"])
                cat = row["category"] or "personal"
                hour_activity[(cat, dt.hour)].append(dt.weekday())
            except Exception:
                continue

        for (cat, hour), weekdays in hour_activity.items():
            key = f"event_{cat}_{hour}"
            unique_weekdays = list(set(weekdays))
            patterns[key] = {
                "name": f"{_ACTIVITY_KO.get(cat, cat)} ({hour}시)",
                "hour": hour,
                "activity_type": cat,
                "weekdays": ",".join(str(d) for d in sorted(unique_weekdays)),
                "count": len(weekdays),
            }

    def _learn_from_exercise(self, patterns: dict, days: int) -> None:
        since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
        with _conn() as con:
            rows = con.execute(
                """SELECT exercise_type, recorded_at FROM exercise_logs
                   WHERE user_id=? AND recorded_at >= ?""",
                (self.user_id, since),
            ).fetchall()

        hour_type: dict[tuple, list] = defaultdict(list)
        for row in rows:
            try:
                dt = datetime.fromisoformat(row["recorded_at"])
                hour_type[(row["exercise_type"], dt.hour)].append(dt.weekday())
            except Exception:
                continue

        for (ex_type, hour), weekdays in hour_type.items():
            key = f"exercise_{ex_type}_{hour}"
            patterns[key] = {
                "name": f"{ex_type} ({hour}시)",
                "hour": hour,
                "activity_type": "exercise",
                "weekdays": ",".join(str(d) for d in sorted(set(weekdays))),
                "count": len(weekdays),
            }

    def _upsert_pattern(
        self,
        pattern_name: str,
        typical_hour: int,
        typical_weekday: str,
        activity_type: str,
        confidence: float,
        observation_count: int,
    ) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        with _conn() as con:
            existing = con.execute(
                """SELECT id FROM routine_patterns
                   WHERE user_id=? AND pattern_name=?""",
                (self.user_id, pattern_name),
            ).fetchone()
            if existing:
                con.execute(
                    """UPDATE routine_patterns
                       SET confidence=?, observation_count=?, last_seen=?,
                           typical_hour=?, typical_weekday=?
                       WHERE id=?""",
                    (confidence, observation_count, now,
                     typical_hour, typical_weekday, existing["id"]),
                )
            else:
                con.execute(
                    """INSERT INTO routine_patterns
                       (id, user_id, pattern_name, typical_hour, typical_weekday,
                        activity_type, confidence, observation_count, last_seen)
                       VALUES (?,?,?,?,?,?,?,?,?)""",
                    (str(uuid.uuid4()), self.user_id, pattern_name,
                     typical_hour, typical_weekday, activity_type,
                     confidence, observation_count, now),
                )

    # ── 제안 ────────────────────────────────────────────────────────────────

    def get_suggestions(self) -> list[str]:
        """
        오늘 아직 안 한 루틴 중 현재 시각 ±1시간 내 패턴 → 제안 문장 목록.
        """
        now = datetime.now()
        current_hour = now.hour
        current_weekday = now.weekday()

        with _conn() as con:
            patterns = con.execute(
                """SELECT * FROM routine_patterns
                   WHERE user_id=? AND confidence >= ?
                   ORDER BY confidence DESC""",
                (self.user_id, self.min_confidence),
            ).fetchall()

        suggestions: list[str] = []
        for p in patterns:
            # 요일 필터
            weekdays_str = p["typical_weekday"] or ""
            if weekdays_str:
                weekdays = [int(d) for d in weekdays_str.split(",") if d.strip()]
                if weekdays and current_weekday not in weekdays:
                    continue

            # 시간 필터 (±2시간)
            hour_diff = abs(p["typical_hour"] - current_hour)
            if hour_diff > 2:
                continue

            activity = _ACTIVITY_KO.get(p["activity_type"], p["activity_type"])
            hour = p["typical_hour"]
            name = p["pattern_name"]

            if hour_diff == 0:
                suggestions.append(f"지금 평소에 {name} 하시는 시간이에요. 오늘도 하실 건가요?")
            elif p["typical_hour"] > current_hour:
                diff = p["typical_hour"] - current_hour
                suggestions.append(f"{diff}시간 뒤 평소 {name} 시간이에요. 미리 준비하시겠어요?")

        return suggestions[:3]  # 최대 3개

    def get_suggestions_text(self) -> Optional[str]:
        """제안이 있으면 하나의 문자열로, 없으면 None."""
        suggestions = self.get_suggestions()
        if not suggestions:
            return None
        return " / ".join(suggestions)

    def get_all_patterns(self) -> list[dict]:
        """현재 학습된 패턴 전체 반환"""
        with _conn() as con:
            rows = con.execute(
                """SELECT * FROM routine_patterns
                   WHERE user_id=? ORDER BY confidence DESC""",
                (self.user_id,),
            ).fetchall()
        return [dict(r) for r in rows]


if __name__ == "__main__":
    learner = RoutineLearner()
    print("패턴 학습 중...")
    n = learner.learn()
    print(f"학습된 패턴: {n}개\n")

    patterns = learner.get_all_patterns()
    for p in patterns:
        wd = p.get("typical_weekday", "")
        days_str = "/".join(_WEEKDAY_KO[int(d)] for d in wd.split(",") if d.strip()) if wd else "매일"
        print(f"  [{p['activity_type']}] {p['pattern_name']} "
              f"({days_str}, 신뢰도 {p['confidence']:.0%}, {p['observation_count']}회)")

    print("\n오늘 제안:")
    for s in learner.get_suggestions():
        print(f"  - {s}")
