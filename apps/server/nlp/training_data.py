"""
NLP 모델 학습 데이터.
(문장, 의도) 쌍의 리스트.
GPT가 처리한 케이스도 여기에 자동으로 쌓인다.
"""

from .intent_classifier import Intent

TRAINING_DATA: list[tuple[str, str]] = [
    # ── event_add (일정 추가) ─────────────────────────
    ("내일 치과 예약해줘",                   Intent.EVENT_ADD),
    ("화요일 오후에 미팅 잡아줘",             Intent.EVENT_ADD),
    ("다음주 금요일 저녁 약속 추가해",         Intent.EVENT_ADD),
    ("이번주 토요일 친구 만나",               Intent.EVENT_ADD),
    ("3시에 회의 있어",                      Intent.EVENT_ADD),
    ("오늘 오후 2시 면접",                   Intent.EVENT_ADD),
    ("다음주 월요일 팀장님이랑 미팅",          Intent.EVENT_ADD),
    ("내일 아침 운동",                       Intent.EVENT_ADD),
    ("모레 오전 11시 병원",                  Intent.EVENT_ADD),
    ("목요일 점심 약속 잡아줘",               Intent.EVENT_ADD),
    ("5월 15일에 결혼식 있어",               Intent.EVENT_ADD),
    ("이번 주말 여행 일정 추가해줘",           Intent.EVENT_ADD),
    ("내일 저녁 엄마랑 밥",                  Intent.EVENT_ADD),
    ("수요일 오후 2시 부장님 미팅",           Intent.EVENT_ADD),
    ("다음주 화요일 오후 3시에 치과",         Intent.EVENT_ADD),
    ("금요일 저녁 동생이랑 약속",             Intent.EVENT_ADD),
    ("오늘 밤 운동 일정 넣어줘",              Intent.EVENT_ADD),
    ("내일 오전 10시 중요 회의",             Intent.EVENT_ADD),
    ("이번주 수요일 점심 미팅",               Intent.EVENT_ADD),
    ("내일 오후 1시 30분 안과",              Intent.EVENT_ADD),
    ("화요일 아침 7시 조깅",                 Intent.EVENT_ADD),
    ("다음주 목요일 오전 팀 회의 잡아줘",      Intent.EVENT_ADD),
    ("3월 20일 오후 세미나",                 Intent.EVENT_ADD),
    ("다음 주 수요일 저녁 친구 모임",          Intent.EVENT_ADD),
    ("이번 금요일 퇴근 후 약속",              Intent.EVENT_ADD),

    # ── event_delete (일정 삭제/취소) ────────────────
    ("내일 약속 취소해줘",                   Intent.EVENT_DELETE),
    ("화요일 미팅 취소",                     Intent.EVENT_DELETE),
    ("오늘 저녁 약속 없애줘",                Intent.EVENT_DELETE),
    ("치과 예약 취소",                       Intent.EVENT_DELETE),
    ("다음주 일정 지워줘",                   Intent.EVENT_DELETE),
    ("회의 취소됐어",                        Intent.EVENT_DELETE),
    ("내일 면접 못 가게 됐어",               Intent.EVENT_DELETE),
    ("금요일 약속 안 가",                    Intent.EVENT_DELETE),
    ("수요일 미팅 삭제해줘",                 Intent.EVENT_DELETE),
    ("이번주 토요일 일정 취소",               Intent.EVENT_DELETE),
    ("내일 약속 없어진 것 같아",              Intent.EVENT_DELETE),
    ("목요일 팀 회의 취소됐어",               Intent.EVENT_DELETE),

    # ── event_query (일정 조회) ──────────────────────
    ("오늘 일정 뭐야",                       Intent.EVENT_QUERY),
    ("이번주 뭐있어",                        Intent.EVENT_QUERY),
    ("내일 뭐해",                            Intent.EVENT_QUERY),
    ("다음주 스케줄 알려줘",                  Intent.EVENT_QUERY),
    ("이번 주 일정 확인해줘",                 Intent.EVENT_QUERY),
    ("오늘 몇 시에 약속있어",                 Intent.EVENT_QUERY),
    ("내일 일정 있어",                       Intent.EVENT_QUERY),
    ("오늘 뭐 있지",                         Intent.EVENT_QUERY),
    ("이번주 바빠",                          Intent.EVENT_QUERY),
    ("다음주 언제 시간 돼",                   Intent.EVENT_QUERY),
    ("오늘 비어있는 시간 있어",               Intent.EVENT_QUERY),
    ("이번 달 일정 보여줘",                   Intent.EVENT_QUERY),

    # ── task_add (할일 추가) ─────────────────────────
    ("약 사야해",                            Intent.TASK_ADD),
    ("보고서 제출해야함",                     Intent.TASK_ADD),
    ("마트 가야해",                          Intent.TASK_ADD),
    ("세금 납부 잊지마",                      Intent.TASK_ADD),
    ("운동화 사야됨",                        Intent.TASK_ADD),
    ("청소해야함",                           Intent.TASK_ADD),
    ("이메일 답장해야해",                     Intent.TASK_ADD),
    ("전화해야 할 사람 있어",                 Intent.TASK_ADD),
    ("택배 찾아야해",                        Intent.TASK_ADD),
    ("책 반납해야함",                        Intent.TASK_ADD),
    ("차 기름 넣어야해",                     Intent.TASK_ADD),
    ("엄마한테 전화해야해",                   Intent.TASK_ADD),
    ("서류 챙겨야함",                        Intent.TASK_ADD),
    ("세탁소 맡겨야해",                      Intent.TASK_ADD),
    ("통장 정리해야겠어",                     Intent.TASK_ADD),

    # ── task_done (할일 완료) ────────────────────────
    ("약 샀어",                              Intent.TASK_DONE),
    ("보고서 제출했음",                      Intent.TASK_DONE),
    ("청소 다 했어",                         Intent.TASK_DONE),
    ("전화했어",                             Intent.TASK_DONE),
    ("완료",                                 Intent.TASK_DONE),
    ("마트 다녀왔어",                        Intent.TASK_DONE),
    ("이메일 보냈어",                        Intent.TASK_DONE),
    ("세금 냈어",                            Intent.TASK_DONE),
    ("체크해줘",                             Intent.TASK_DONE),
    ("끝났어",                               Intent.TASK_DONE),

    # ── reminder_set (알림 설정) ─────────────────────
    ("30분 후에 알려줘",                     Intent.REMINDER_SET),
    ("2시간 뒤에 알림 해줘",                  Intent.REMINDER_SET),
    ("내일 아침 8시에 깨워줘",               Intent.REMINDER_SET),
    ("약 먹을 시간 알려줘",                   Intent.REMINDER_SET),
    ("10분 전에 알림 줘",                    Intent.REMINDER_SET),
    ("회의 30분 전에 알려줘",                 Intent.REMINDER_SET),
    ("저녁 7시에 알림",                      Intent.REMINDER_SET),
    ("내일 오전 9시 알람",                   Intent.REMINDER_SET),
    ("출발 시간 되면 알려줘",                 Intent.REMINDER_SET),
    ("잊지 않게 알려줘",                     Intent.REMINDER_SET),

    # ── memo_save (메모) ─────────────────────────────
    ("메모해줘",                             Intent.MEMO_SAVE),
    ("적어줘",                               Intent.MEMO_SAVE),
    ("기록해줘",                             Intent.MEMO_SAVE),
    ("남겨줘",                               Intent.MEMO_SAVE),
    ("저장해줘",                             Intent.MEMO_SAVE),
    ("노트에 써줘",                           Intent.MEMO_SAVE),
    ("메모로 남겨줘",                         Intent.MEMO_SAVE),
    ("이거 기억해줘",                         Intent.MEMO_SAVE),
    ("나중에 볼 수 있게 저장해줘",             Intent.MEMO_SAVE),

    # ── task_delete (할일 삭제) ──────────────────────────────
    ("약 사는 거 취소해줘",                   Intent.TASK_DELETE),
    ("보고서 제출 할일 지워줘",               Intent.TASK_DELETE),
    ("마트 가는 거 없애줘",                   Intent.TASK_DELETE),
    ("청소 할일 삭제해줘",                    Intent.TASK_DELETE),
    ("엄마한테 전화 안 해도 돼",              Intent.TASK_DELETE),
    ("책 반납 취소야",                        Intent.TASK_DELETE),

    # ── task_query (할일 조회) ───────────────────────────────
    ("할일 목록 보여줘",                      Intent.TASK_QUERY),
    ("오늘 뭐 해야해",                        Intent.TASK_QUERY),
    ("할일 뭐 있어",                          Intent.TASK_QUERY),
    ("남은 할일 알려줘",                      Intent.TASK_QUERY),
    ("아직 안 한 거 뭐야",                    Intent.TASK_QUERY),
    ("할일 리스트 확인해줘",                  Intent.TASK_QUERY),
    ("해야 할 일 보여줘",                     Intent.TASK_QUERY),
    ("오늘 할일 뭐야",                        Intent.TASK_QUERY),
    ("할일 목록",                             Intent.TASK_QUERY),
    ("지금 할일 뭐 남았어",                   Intent.TASK_QUERY),

    # ── event_update (일정 수정) ─────────────────────────────
    ("치과 예약 4시로 바꿔줘",               Intent.EVENT_UPDATE),
    ("내일 미팅 3시로 수정해줘",             Intent.EVENT_UPDATE),
    ("오늘 약속 하루 미뤄줘",                Intent.EVENT_UPDATE),
    ("회의 시간 변경해줘",                   Intent.EVENT_UPDATE),
    ("일정 시간 좀 바꿔줘",                  Intent.EVENT_UPDATE),
    ("치과 약속 다음주로 옮겨줘",             Intent.EVENT_UPDATE),
    ("면접 시간 앞당겨줘",                   Intent.EVENT_UPDATE),
    ("저녁 약속 7시로 조정해줘",             Intent.EVENT_UPDATE),

    # ── query (일반 조회) ────────────────────────────
    ("오늘 날씨 어때",                        Intent.QUERY),
    ("지금 몇 시야",                          Intent.QUERY),
    ("이번주 뭐 해야해",                      Intent.QUERY),
    ("오늘 바빠",                             Intent.QUERY),
    ("오늘 상태 어때",                        Intent.QUERY),
    ("이번주 여유있어",                       Intent.QUERY),
    ("지금 어떤 일정있어",                    Intent.QUERY),
]


def get_augmented_data() -> list[tuple[str, str]]:
    """기본 데이터 + 어미/시간대 변형으로 증강된 데이터 반환."""
    augmented = list(TRAINING_DATA)

    time_variants = [
        ("오전", "오후"), ("오후", "저녁"), ("저녁", "아침"),
        ("내일", "다음주"), ("다음주", "이번주"),
    ]
    ending_variants = [
        ("해줘", "해줘요"), ("해줘", "해주세요"),
        ("야", "이야"), ("이야", "야"),
    ]

    for original, intent in TRAINING_DATA:
        for src, dst in time_variants + ending_variants:
            if src in original:
                augmented.append((original.replace(src, dst), intent))

    return augmented
