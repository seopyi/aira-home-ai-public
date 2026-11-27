"""The user's agreed monthly plan. Installed explicitly, never at server startup."""
from __future__ import annotations

from functools import lru_cache

# Keep the original identity when the user changes the execution dates.
PLAN_REF = "lifestyle-reset-20261026:"
PLAN_START = "2026-10-24"
PLAN_END = "2026-11-23"
ALL_DAYS = list(range(7))

# Notification copy is separate from the plan's notes. Avoid fixed clock times:
# users can move an activity without changing its description.
RESET_REMINDER_MESSAGES = {
    "wake": "일어날 시간이에요. 물 한 잔 마시고 천천히 하루를 시작해요.",
    "stretch": "가볍게 스트레칭할 시간이에요. 20분 정도 몸을 풀어봐요.",
    "breakfast": "아침 챙겨 드세요. 오늘 식단은 앱에서 확인할 수 있어요.",
    "english": "영어 공부할 시간이에요. 독해나 단어부터 시작해 봐요.",
    "study": "오늘 공부를 시작할 시간이에요. 할 일 하나부터 시작해 봐요.",
    "lunch": "점심 챙겨 드세요. 식사 후에는 잠깐 몸도 움직여요.",
    "walk": "식사 후 가볍게 걸을 시간이에요. 15분 정도 걸어봐요.",
    "snack": "간식 챙길 시간이에요. 두유, 과일, 견과류로 간식을 챙겨요.",
    "dinner": "저녁 챙겨 드세요. 오늘 식단은 앱에서 확인할 수 있어요.",
    "exercise": "이제 운동 갈 준비를 해요. 하던 공부를 마무리해 주세요.",
    "care": "샤워하고 보습할 시간이에요. 씻고 나서 보습도 챙겨 주세요.",
    "japanese": "일본어 공부할 시간이에요. 20분 정도 가볍게 해봐요.",
    "wind-down": "이제 잘 준비를 해요. 휴대폰과 하던 일을 정리해 주세요.",
    "bed": "잘 시간이에요. 편안한 밤 보내세요.",
    "shopping": "이번 주 장볼 시간이에요. 필요한 재료와 냉장고 재고를 확인해 주세요.",
    "restock": "냉장고 재료를 확인할 시간이에요. 부족한 것만 챙겨 주세요.",
    "review": "이번 주를 돌아볼 시간이에요. 다음 주에 챙길 일도 확인해 봐요.",
}

# Exact text replacements preserve any unrelated edits made on the phone.
PERIOD_DESCRIPTION_REVISIONS = {
    "shopping": [("## 준비일\n10/25 · 11/1 · 11/8 · 11/15 일요일 14:00 장보기, 15:00 재료 손질.",
                  "## 시작 전 준비\n10/24 토요일 아침부터 시작한다. 첫날 먹을 재료는 시작 전에 준비한다.\n\n## 일요일 장보기\n10/25 · 11/1 · 11/8 · 11/15 · 11/22 일요일 14:00 장보기, 15:00 재료 손질. 마지막 장보기는 남은 기간과 재고에 맞춰 수량을 줄인다.")],
    "review": [("28일 중 24일 정도를 이어가면 성공으로 보는 기본 원칙.",
                "10/24~11/23 한 달 동안 실행과 회복을 기록한다. 하루를 놓쳐도 다음 일정부터 이어간다."),
               ("## 4주 흐름\n1주차 10/26~11/1: 적응, 자세와 수면 리듬 익히기\n2주차 11/2~11/8: 정착, 체중 평균과 회복 확인\n3주차 11/9~11/15: 안정되면 반복수·중량 소폭 증가\n4주차 11/16~11/22: 기록 비교, 다음 4주 조정.",
                "## 한 달 흐름\n1주차 10/24~10/30: 적응, 자세와 수면 리듬 익히기\n2주차 10/31~11/6: 정착, 체중 평균과 회복 확인\n3주차 11/7~11/13: 안정되면 반복수·중량 소폭 증가\n4주차 11/14~11/20: 쌓인 기록과 회복 확인\n마무리 11/21~11/23: 기록 비교, 다음 한 달 조정.")],
}


def revise_period_description(source_ref: str, description: str) -> str:
    for before, after in PERIOD_DESCRIPTION_REVISIONS.get(source_ref.removeprefix(PLAN_REF), []):
        description = description.replace(before, after)
    return description


def reset_practices(user_id: str = "default") -> list[dict]:
    def activity(key, title, clock, details, *, weekdays=None):
        return {"user_id": user_id, "title": title, "description": revise_period_description(PLAN_REF + key, details),
                "source": "api", "source_ref": PLAN_REF + key,
                "starts_on": PLAN_START, "ends_on": PLAN_END, "reminder_kind": "scheduled",
                "reminder_enabled": True, "reminder_delivery_mode": "auto",
                "reminder_interval_days": 1, "reminder_weekdays": ALL_DAYS if weekdays is None else weekdays,
                "preferred_time": clock}

    meal_basics = "\n\n## 식사 기준\n밥은 조리된 무게로 한 끼 180~210g, 채소 약 200g을 기본으로 한다.\n하루 열량 2,100~2,300kcal와 단백질 110~125g은 처음 제시한 추정 목표다. 실제 제품 영양성분과 섭취량으로 확인한다. 채소·과일은 하루 총 400g 이상을 목표로 한다.\n외식하거나 재료가 없으면 가능한 식사로 바꾸고 굶어서 보상하지 않는다."
    return [
        activity("wake", "기상", "07:00", "일어나 물 한 잔을 마시고 세면하자.\n\n## 아침 시작\n07:00 기상. 원하면 체중을 확인한다. 침대에서 나오기부터 시작한다.\n23:00~07:00 수면 8시간이 기본 목표다. 기록 버튼은 실천 기록이며 수면 시간을 임의로 생성하지 않는다."),
        activity("stretch", "실내 스트레칭", "07:15", "집에서 가볍게 몸을 풀자. 아침 산책 대신 스트레칭 20분.\n\n## 07:15~07:35\n편안한 범위에서 목·어깨·등·골반·다리를 천천히 풀어준다. 통증을 참고 강하게 늘리지 않는다. 끝나면 아침 식사 준비."),
        activity("breakfast", "아침 식사", "07:45", "오늘 요일의 아침 메뉴를 확인하고 먹자.\n\n## 월·수·금·일 · A 식단\n고단백 플레인 그릭요거트 200g, 달걀 2개, 오트밀 40g, 블루베리 70g.\n\n## 화·목·토 · B 식단\n달걀 3개, 통곡물빵 2장, 무가당 두유 250mL, 과일 1개." + meal_basics),
        activity("english", "영어 공부", "08:20", "독해·어휘·영작을 가볍게 시작하자.\n\n## 기본 50분\n독해 25분 + 어휘 15분 + 영작 10분. 도서관 출발 시간에 맞춰 줄일 수 있다. 교재와 구체적인 진도는 아직 정하지 않았다."),
        activity("study", "공부", "09:30", "09~10시 사이 도서관에 도착해 오늘 공부를 시작하자.\n\n## 도서관에서\n09:30은 도착 범위의 기본 알림 시각이다. 실제 출발·이동 시간에 맞춰 바꿀 수 있다.\n수업, 과제, 개인 학습을 모두 ‘공부’로 묶는다. 프로젝트·포트폴리오·복습을 별도 실천으로 나누지 않는다.\n점심·간식·저녁과 휴식을 끼워 넣고, 기본적으로 20시 운동에 맞춰 정리한다. 도서관 폐관은 21시다.\n\n## 공부가 잘되는 날\n30분 더 공부하고 운동을 20:30에 시작할 수 있다. 그날 귀가는 21:40 이후로 보고 일본어·휴식 분량을 줄인다. 취침 전 남은 일을 몰아넣지 않는다. 일요일은 집중 공부를 쉬고 회복한다.", weekdays=list(range(6))),
        activity("lunch", "점심 식사", "12:00", "점심을 챙겨 먹고 잠깐 앉아 있는 시간을 끊자.\n\n## 요일별 점심\n월: 갈릭 닭가슴살 150g + 밥 + 브로콜리\n화: 간장 닭가슴살 150g + 밥 + 채소\n수: 물참치 130g + 달걀 2개 + 밥 + 채소\n목: 허브 닭가슴살 150g + 밥 + 양배추\n금: 매콤 닭가슴살 150g + 밥 + 채소\n토: 커리 닭가슴살 150g + 밥 + 채소\n일: 자유식, 단백질 + 밥 + 채소를 중심으로 선택." + meal_basics),
        activity("walk", "식후 걷기", "12:35", "점심 후 15분 정도 가볍게 걷자.\n\n## 앉아 있는 시간 끊기\n공부 사이에 짧게 몸을 움직인다. 날씨나 수업에 맞춰 가능한 장소와 시간으로 조정한다."),
        activity("snack", "간식", "15:30", "두유·과일·견과류로 간식을 챙기자.\n\n## 고정 간식\n무가당 두유 200mL + 바나나 1개 + 무염 견과류 20g.\n그날 단백질 섭취가 부족하면 고단백 요거트나 달걀 등으로 조절한다."),
        activity("dinner", "저녁 식사", "18:30", "도서관에 있는 동안 저녁을 챙기자.\n\n## 시간\n18~19시 범위에서 먹는다. 기본 알림은 18:30이며 앱에서 바꿀 수 있다.\n\n## 요일별 저녁\n월: 고등어 150g + 두부 100g + 밥 + 양배추\n화: 두부 300g + 달걀 2개 + 밥 + 토마토\n수: BBQ 닭가슴살 150g + 밥 + 브로콜리\n목: 고등어 150g + 두부 100g + 밥 + 브로콜리\n금: 두부 300g + 달걀 2개 + 밥 + 토마토\n토: 연어 150g + 밥 + 브로콜리\n일: 닭가슴살 150g + 밥 + 채소." + meal_basics),
        activity("exercise", "운동", "19:50", "20시 운동에 맞춰 공부를 정리하고 헬스장으로 가자.\n\n## 시간과 원칙\n기본 20:00~21:00, 귀가 약 21:10. 19:50은 정리·이동 준비 알림이다. 실제 이동 시간에 맞춰 바꾼다. 운동 전 5~8분 몸풀기. 첫 주는 대부분 2세트부터, 자세가 안정되면 아래 세트 수로 늘린다. 마지막에 2~3회 더 할 여유를 남긴다.\n\n## 월 · 상체 A\n체스트프레스 3×8~12\n랫풀다운 3×8~12\n시티드로우 2×10~12\n숄더프레스 2×8~12\n레터럴레이즈 2×12~15\n플랭크 2×30~45초\n\n## 화 · 하체 A\n레그프레스 3×10~12\n덤벨 루마니안 데드리프트 3×8~10\n레그컬 2×10~15\n카프레이즈 2×12~15\n데드버그 2×좌우 10\n\n## 목 · 상체 B\n인클라인 덤벨프레스 3×8~12\n보조 풀업 또는 랫풀다운 3×8~12\n머신로우 2×10~12\n레터럴레이즈 2×12~15\n이두컬 2×10~12\n삼두 푸시다운 2×10~12\n\n## 금 · 하체 B\n고블릿 스쿼트 또는 핵스쿼트 3×8~12\n힙쓰러스트 3×8~12\n레그익스텐션 2×12~15\n레그컬 2×10~15\n사이드플랭크 2×좌우 30초\n\n## 수·토 · 유산소\n빠르게 걷기 45분.\n일요일은 휴식·회복. 못한 운동을 다음 날 두 배로 보상하지 않는다.", weekdays=list(range(6))),
        activity("care", "샤워·피부 보습", "21:10", "귀가하면 샤워하고 피부 보습을 하자.\n\n## 21:10~21:30\n씻고 보습하며 자극을 줄인다. 이후 일본어를 가볍게 공부한다. 지속되는 피부 증상·붓기·피로는 생활 기록과 별도로 평가받는다는 기존 원칙을 유지한다."),
        activity("japanese", "일본어 공부", "21:30", "일본어를 20분 정도 가볍게 공부하자.\n\n## 21:30~21:50\n기초 문자·어휘·여행 회화. 교재와 진도는 아직 미정이다. 늦게 귀가한 날은 5~10분으로 줄이고 이후 편하게 쉬자."),
        activity("wind-down", "취침 준비", "22:30", "휴대폰과 하던 일을 정리하고 잘 준비를 하자.\n\n## 22:30~23:00\n내일 필요한 것과 일정을 확인하고 조용히 쉬는 흐름으로 전환한다. 밀린 공부나 운동을 이 시간에 몰아넣지 않는다."),
        activity("bed", "취침", "23:00", "23시 취침, 다음 날 7시 기상이 기본 목표야.\n\n## 수면 목표\n8시간 수면을 확보하는 생활 리듬을 만든다. 실제 잠든 시각과 일어난 시각은 별도로 기록하며, 이 실천 버튼만으로 수면 시간을 만들지 않는다."),
        activity("shopping", "장보기·재료 준비", "14:00", "주간 장을 보고 재료를 손질·소분하자.\n\n## 준비일\n10/25 · 11/1 · 11/8 · 11/15 일요일 14:00 장보기, 15:00 재료 손질.\n\n## 일주일 장보기\n소스 닭가슴살 약 1.05kg\n냉동 고등어 300g · 연어 150g\n물참치 1캔 · 두부 약 1kg · 달걀 24개\n고단백 플레인 그릭요거트 800g\n무가당 두유 약 2.2L (간식 1.4L + B 아침 0.75L)\n냉동 브로콜리 1~1.2kg, 양배추·당근·토마토 등 나머지 채소\n바나나·사과 등 과일 10개 안팎, 냉동 블루베리 300g\n밥 14끼, 오트밀·통곡물빵·무염 견과류\n\n## 보관\n조리 후 빨리 냉장하고 3~4일 이내 먹거나 냉동한다. 냉동 제품의 포장 지침을 확인한다. 식단과 재고에 맞춰 수량을 조정한다.", weekdays=[6]),
        activity("restock", "중간 재료 보충", "21:50", "귀가 후 냉장고 재고를 확인하고 부족한 재료를 챙기자.\n\n## 수요일\n10/28 · 11/4 · 11/11 · 11/18. 도서관·운동 일정을 고려해 기존 19:50에서 귀가 후 21:50으로 옮긴 기본안이다. 채소 2~3일분과 재고를 확인하고 무리한 준비는 다음 가능한 시간으로 조정한다.", weekdays=[2]),
        activity("review", "주간 점검", "19:30", "이번 주를 돌아보고 다음 주를 준비하자.\n\n## 일요일\n수면·식사·운동·공부·피부 상태와 피로를 간단히 돌아본다. 하루를 놓쳤다고 굶거나 두 배로 운동하지 않는다.\n28일 중 24일 정도를 이어가면 성공으로 보는 기본 원칙.\n\n## 4주 흐름\n1주차 10/26~11/1: 적응, 자세와 수면 리듬 익히기\n2주차 11/2~11/8: 정착, 체중 평균과 회복 확인\n3주차 11/9~11/15: 안정되면 반복수·중량 소폭 증가\n4주차 11/16~11/22: 기록 비교, 다음 4주 조정.\n공부는 그날 필요한 내용을 선택하고 일요일 집중 공부는 쉰다.", weekdays=[6]),
    ]


@lru_cache(maxsize=1)
def _reminder_defaults() -> dict[str, tuple[str, str]]:
    return {row["source_ref"]: (row["title"], row["description"].split("\n", 1)[0])
            for row in reset_practices()}


def reset_reminder_message(goal: dict) -> str | None:
    """Use reviewed copy only while the original activity's meaning is intact."""
    source_ref = str(goal.get("source_ref") or "")
    original = _reminder_defaults().get(source_ref)
    current = (goal.get("title"), str(goal.get("description") or "").split("\n", 1)[0])
    if original != current:
        return None
    return RESET_REMINDER_MESSAGES.get(source_ref.removeprefix(PLAN_REF))
