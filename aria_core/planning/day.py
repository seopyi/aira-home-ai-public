"""
Day planner: 자연어로 말한 하루 계획을 타임블록 일정으로 변환.

파이프라인:
- is_day_plan(text): 이 문장이 하루 계획인지 감지
- plan_from_text(client, text, base_date): GPT 1회로 블록 파싱 → 로컬에서 스케줄링 → DB에 add_event
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import List, Optional

from openai import OpenAI

from aria_core.model_config import GPT_MODEL
from aria_core.db.calendar import add_event, list_events


@dataclass
class PlanBlock:
    label: str
    start_hint: str  # "HH:MM" 또는 "after_previous" 등
    duration_minutes: int
    flexible: bool = True


def is_day_plan(text: str) -> bool:
    """하루 계획/루틴을 말하는 문장인지 간단히 감지."""
    t = text.strip()
    if len(t) < 5:
        return False
    has_time = any(k in t for k in ("시", "시간", "분 뒤", "분후", "분 후"))
    has_chain = any(k in t for k in ("하고", "그 다음", "그다음", "이후에", "끝나고"))
    has_activity = any(k in t for k in ("운동", "공부", "알바", "과제", "회의", "일할", "집에 복귀", "쉬고"))
    # A single timed activity belongs to ordinary calendar registration.
    # Planning requires either an explicit planning request or a sequence.
    has_plan_request = any(k in t for k in ("하루 계획", "하루계획", "계획 짜", "계획짜", "계획 세", "계획세", "시간표", "하루 일정 짜", "루틴 짜"))
    return has_plan_request or (has_chain and has_activity and has_time)


def _parse_blocks_with_gpt(
    client: OpenAI,
    text: str,
    base_date: datetime,
    model: str = GPT_MODEL,
) -> List[PlanBlock]:
    """GPT로 자연어 계획을 PlanBlock 리스트로 파싱 (한 번만 호출)."""
    system = (
        "너는 사용자의 하루 계획 문장을 분석해서 JSON 배열 형태의 타임블록 리스트를 만드는 도우미야. "
        "출력은 반드시 JSON만, 다른 텍스트 없이. 각 블록은 label, start_hint, duration_minutes, flexible 필드를 가져야 해. "
        "start_hint는 'HH:MM' 또는 'after_previous' 정도만 사용해. "
        "예: [{\"label\": \"운동\", \"start_hint\": \"13:00\", \"duration_minutes\": 120, \"flexible\": false}]."
    )
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": text},
        ],
    )
    content = resp.choices[0].message.content or "[]"
    try:
        raw = json.loads(content)
    except json.JSONDecodeError:
        # GPT가 형식을 어기면 안전하게 빈 계획 반환
        return []

    blocks: List[PlanBlock] = []
    for item in raw:
        try:
            label = str(item.get("label") or "작업")
            start_hint = str(item.get("start_hint") or "after_previous")
            dur = int(item.get("duration_minutes") or 60)
            flexible = bool(item.get("flexible", True))
            if dur <= 0:
                continue
            blocks.append(PlanBlock(label=label, start_hint=start_hint, duration_minutes=dur, flexible=flexible))
        except Exception:
            continue
    return blocks


def _load_existing_events(base_date: datetime):
    """해당 날짜의 기존 일정 목록."""
    date_str = base_date.strftime("%Y-%m-%d")
    start = f"{date_str}T00:00:00"
    end = f"{date_str}T23:59:59"
    return list_events(start_date=start, end_date=end)


_FOCUS_KEYWORDS = (
    "운동",
    "헬스",
    "러닝",
    "조깅",
    "공부",
    "스터디",
    "과제",
    "숙제",
    "알바",
    "근무",
    "업무",
    "일하기",
    "일할",
    "프로젝트",
    "코딩",
    "개발",
)


def _is_focus_work_label(label: str) -> bool:
    """집중도가 높은 '일/공부/운동' 계열 작업인지 간단히 판별."""
    text = (label or "").strip()
    return any(k in text for k in _FOCUS_KEYWORDS)


def _parse_time_hint(base_date: datetime, hint: str, default_start: datetime) -> datetime:
    """'HH:MM' 또는 기타 힌트를 실제 datetime으로 변환."""
    hint = hint.strip()
    if ":" in hint:
        try:
            h, m = hint.split(":", 1)
            return base_date.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
        except Exception:
            return default_start
    # after_previous 등은 상위 로직에서 처리
    return default_start


def _schedule_blocks(blocks: List[PlanBlock], base_date: datetime) -> List[dict]:
    """
    PlanBlock 리스트를 실제 start_at/end_at 이 포함된 이벤트 후보로 스케줄링.
    - 기존 일정과 겹치면, 겹치지 않는 다음 시간대로 단순 이동.
    - 매우 단순한 알고리즘: 오늘 하루 타임라인 위에서 오른쪽으로 밀어 붙이는 방식.
    """
    scheduled: List[dict] = []
    existing = _load_existing_events(base_date)

    # 기존 이벤트들을 (start, end) 튜플 리스트로 정렬
    busy = []
    for e in existing:
        try:
            s = datetime.fromisoformat(e["start_at"])
            e_dt = datetime.fromisoformat(e["end_at"])
            busy.append((s, e_dt))
        except Exception:
            continue
    busy.sort(key=lambda x: x[0])

    current = base_date.replace(second=0, microsecond=0)

    for block in blocks:
        # 시작 시간 결정
        if block.start_hint and block.start_hint != "after_previous":
            start = _parse_time_hint(base_date, block.start_hint, current)
        else:
            start = current

        end = start + timedelta(minutes=block.duration_minutes)

        # 기존 일정과 충돌하면, 겹치지 않는 다음 슬롯으로 이동
        moved = True
        while moved:
            moved = False
            for b_start, b_end in busy:
                if not (end <= b_start or start >= b_end):  # overlap
                    # 충돌: 이 바쁜 구간 뒤로 밀기
                    start = b_end
                    end = start + timedelta(minutes=block.duration_minutes)
                    moved = True
                    break

        # 결과 기록 및 busy 타임라인에 추가
        scheduled.append(
            {
                "title": block.label,
                "start_at": start.isoformat(timespec="seconds"),
                "end_at": end.isoformat(timespec="seconds"),
            }
        )
        busy.append((start, end))
        busy.sort(key=lambda x: x[0])
        current = end

    return scheduled


def plan_from_text(
    client: OpenAI,
    text: str,
    base_date: Optional[datetime] = None,
    model: str = GPT_MODEL,
) -> str:
    """
    자연어 하루 계획을 받아서:
    - GPT 1회로 PlanBlock 리스트 파싱
    - 로컬에서 스케줄링
    - DB에 add_event로 기록
    - 사용자에게 읽어줄 요약 문장 반환
    """
    base_date = base_date or datetime.now()
    blocks = _parse_blocks_with_gpt(client, text, base_date, model=model)
    if not blocks:
        return "말씀해 주신 계획을 이해하지 못했습니다. 시간을 포함해서 다시 한 번 말해 주세요."

    scheduled = _schedule_blocks(blocks, base_date)
    if not scheduled:
        return "오늘은 새로운 일정을 배치하지 못했습니다."

    # DB에 실제 이벤트 추가
    for ev in scheduled:
        add_event(
            user_id="default",
            title=ev["title"],
            start_at=ev["start_at"],
            end_at=ev["end_at"],
        )

    # 사용자에게 요약 설명
    lines = []
    for ev in scheduled:
        start = datetime.fromisoformat(ev["start_at"])
        end = datetime.fromisoformat(ev["end_at"])
        title = ev["title"]
        lines.append(
            f"- {start.strftime('%H:%M')}부터 {end.strftime('%H:%M')}까지 '{title}'"
        )
    summary = "말씀하신 계획을 바탕으로 오늘 일정을 이렇게 잡아 두었어요:\n" + "\n".join(lines)

    # === 하루 총 작업 시간 가드 (집중 작업 과도 배치 경고) ===
    # 해당 날짜의 기존 일정 + 이번에 추가한 블록 중에서
    # '운동/공부/일' 계열로 추정되는 작업의 총 시간을 계산.
    existing_events = _load_existing_events(base_date)

    focus_minutes_existing = 0
    for e in existing_events:
        title = e.get("title") or ""
        if not _is_focus_work_label(title):
            continue
        try:
            s = datetime.fromisoformat(e["start_at"])
            ed = datetime.fromisoformat(e["end_at"])
        except Exception:
            continue
        focus_minutes_existing += max(0, int((ed - s).total_seconds() / 60))

    focus_minutes_new = 0
    for ev in scheduled:
        if not _is_focus_work_label(ev.get("title") or ""):
            continue
        try:
            s = datetime.fromisoformat(ev["start_at"])
            ed = datetime.fromisoformat(ev["end_at"])
        except Exception:
            continue
        focus_minutes_new += max(0, int((ed - s).total_seconds() / 60))

    total_focus_minutes = focus_minutes_existing + focus_minutes_new
    # 기준: 약 11시간(660분) 이상이면 과도한 하루 작업으로 간주
    if total_focus_minutes >= 660:
        hours = total_focus_minutes / 60.0
        day_label = "해당 날짜"
        today = datetime.now().date()
        if base_date.date() == today:
            day_label = "오늘"
        elif base_date.date() == today + timedelta(days=1):
            day_label = "내일"

        summary += (
            f"\n\n추가로, {day_label} 운동/공부/일 등 집중 작업 시간이 "
            f"총 약 {hours:.1f}시간으로 꽤 깁니다. "
            "일부 작업을 내일로 미루거나 휴식 시간을 더 확보하는 것도 고려해 보세요."
        )

    return summary
