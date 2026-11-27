"""
NLP 모델 학습 데이터.
(문장, 의도) 쌍의 리스트.
GPT가 처리한 케이스도 여기에 자동으로 쌓인다.
"""

from .intent_classifier import Intent

TRAINING_DATA: list[tuple[str, str]] = [
    # ── event_add (일정 추가) ─────────────────────────
    # 기본 반말
    ("내일 치과 예약해줘",                        Intent.EVENT_ADD),
    ("화요일 오후에 미팅 잡아줘",                  Intent.EVENT_ADD),
    ("다음주 금요일 저녁 약속 추가해",              Intent.EVENT_ADD),
    ("이번주 토요일 친구 만나",                    Intent.EVENT_ADD),
    ("3시에 회의 있어",                           Intent.EVENT_ADD),
    ("오늘 오후 2시 면접",                        Intent.EVENT_ADD),
    ("다음주 월요일 팀장님이랑 미팅",               Intent.EVENT_ADD),
    ("내일 아침 운동",                            Intent.EVENT_ADD),
    ("모레 오전 11시 병원",                       Intent.EVENT_ADD),
    ("목요일 점심 약속 잡아줘",                    Intent.EVENT_ADD),
    ("5월 15일에 결혼식 있어",                    Intent.EVENT_ADD),
    ("이번 주말 여행 일정 추가해줘",               Intent.EVENT_ADD),
    ("내일 저녁 엄마랑 밥",                       Intent.EVENT_ADD),
    ("수요일 오후 2시 부장님 미팅",               Intent.EVENT_ADD),
    ("다음주 화요일 오후 3시에 치과",              Intent.EVENT_ADD),
    ("금요일 저녁 동생이랑 약속",                  Intent.EVENT_ADD),
    ("오늘 밤 운동 일정 넣어줘",                   Intent.EVENT_ADD),
    ("내일 오전 10시 중요 회의",                  Intent.EVENT_ADD),
    ("이번주 수요일 점심 미팅",                    Intent.EVENT_ADD),
    ("내일 오후 1시 30분 안과",                   Intent.EVENT_ADD),
    ("화요일 아침 7시 조깅",                      Intent.EVENT_ADD),
    ("다음주 목요일 오전 팀 회의 잡아줘",           Intent.EVENT_ADD),
    ("3월 20일 오후 세미나",                      Intent.EVENT_ADD),
    ("다음 주 수요일 저녁 친구 모임",              Intent.EVENT_ADD),
    ("이번 금요일 퇴근 후 약속",                   Intent.EVENT_ADD),
    # 높임말 / 존댓말
    ("내일 치과 예약해주세요",                     Intent.EVENT_ADD),
    ("다음주 회의 일정 추가해주시겠어요",            Intent.EVENT_ADD),
    ("화요일 오후에 미팅 잡아주세요",              Intent.EVENT_ADD),
    ("목요일 점심 약속 추가해 주실 수 있나요",      Intent.EVENT_ADD),
    ("이번주 금요일 오후 3시에 미팅 넣어주세요",    Intent.EVENT_ADD),
    ("다음달 첫 주 월요일 회의 등록해주세요",       Intent.EVENT_ADD),
    # 구어체 / 자연어 변형
    ("내일 병원 가야 해",                         Intent.EVENT_ADD),
    ("모레 오후에 면접이 있어",                    Intent.EVENT_ADD),
    ("이번주 목요일에 치과 가야돼",                Intent.EVENT_ADD),
    ("다음주 화요일에 부서 회의야",                Intent.EVENT_ADD),
    ("금요일 저녁에 친구 만나기로 했어",            Intent.EVENT_ADD),
    ("내일 오전에 건강검진 잡혀 있어",             Intent.EVENT_ADD),
    ("수요일 3시에 팀 미팅 있어",                 Intent.EVENT_ADD),
    ("다음달 15일 결혼기념일이야",                 Intent.EVENT_ADD),
    ("이번주 토요일 동창 모임 있어",               Intent.EVENT_ADD),
    ("내일 저녁 7시 회식이야",                    Intent.EVENT_ADD),
    # 명사형 / 짧은 표현
    ("내일 치과",                                Intent.EVENT_ADD),
    ("화요일 회의",                              Intent.EVENT_ADD),
    ("다음주 금요일 미팅",                        Intent.EVENT_ADD),
    ("목요일 오후 면접",                          Intent.EVENT_ADD),
    ("내일 오전 10시 병원 예약",                  Intent.EVENT_ADD),

    # ── event_delete (일정 삭제/취소) ────────────────
    ("내일 약속 취소해줘",                        Intent.EVENT_DELETE),
    ("화요일 미팅 취소",                          Intent.EVENT_DELETE),
    ("오늘 저녁 약속 없애줘",                     Intent.EVENT_DELETE),
    ("치과 예약 취소",                            Intent.EVENT_DELETE),
    ("다음주 일정 지워줘",                        Intent.EVENT_DELETE),
    ("회의 취소됐어",                             Intent.EVENT_DELETE),
    ("내일 면접 못 가게 됐어",                    Intent.EVENT_DELETE),
    ("금요일 약속 안 가",                         Intent.EVENT_DELETE),
    ("수요일 미팅 삭제해줘",                      Intent.EVENT_DELETE),
    ("이번주 토요일 일정 취소",                    Intent.EVENT_DELETE),
    ("내일 약속 없어진 것 같아",                   Intent.EVENT_DELETE),
    ("목요일 팀 회의 취소됐어",                    Intent.EVENT_DELETE),
    # 높임말
    ("내일 약속 취소해주세요",                    Intent.EVENT_DELETE),
    ("화요일 미팅 취소해주시겠어요",               Intent.EVENT_DELETE),
    ("치과 예약 삭제해주세요",                    Intent.EVENT_DELETE),
    # 자연어 변형
    ("내일 치과 안 가도 될 것 같아",              Intent.EVENT_DELETE),
    ("금요일 약속이 펑크났어",                    Intent.EVENT_DELETE),
    ("목요일 회의 없어졌어",                      Intent.EVENT_DELETE),
    ("오늘 저녁 약속 깼어",                       Intent.EVENT_DELETE),
    ("다음주 일정 다 취소야",                     Intent.EVENT_DELETE),
    ("내일 병원 예약 취소하고 싶어",              Intent.EVENT_DELETE),
    ("화요일 미팅 빼줘",                          Intent.EVENT_DELETE),

    # ── event_query (일정 조회) ──────────────────────
    ("오늘 일정 뭐야",                            Intent.EVENT_QUERY),
    ("이번주 뭐있어",                             Intent.EVENT_QUERY),
    ("내일 뭐해",                                 Intent.EVENT_QUERY),
    ("다음주 스케줄 알려줘",                       Intent.EVENT_QUERY),
    ("이번 주 일정 확인해줘",                     Intent.EVENT_QUERY),
    ("오늘 몇 시에 약속있어",                     Intent.EVENT_QUERY),
    ("내일 일정 있어",                            Intent.EVENT_QUERY),
    ("오늘 뭐 있지",                              Intent.EVENT_QUERY),
    ("이번주 바빠",                               Intent.EVENT_QUERY),
    ("다음주 언제 시간 돼",                        Intent.EVENT_QUERY),
    ("오늘 비어있는 시간 있어",                    Intent.EVENT_QUERY),
    ("이번 달 일정 보여줘",                        Intent.EVENT_QUERY),
    # 높임말
    ("오늘 일정 알려주세요",                      Intent.EVENT_QUERY),
    ("이번주 스케줄 보여주세요",                   Intent.EVENT_QUERY),
    ("다음주 일정 확인해주시겠어요",               Intent.EVENT_QUERY),
    # 자연어
    ("내일 뭐 있었더라",                          Intent.EVENT_QUERY),
    ("이번주 얼마나 바빠",                         Intent.EVENT_QUERY),
    ("다음주 월요일 비어 있어",                    Intent.EVENT_QUERY),
    ("오늘 오후에 약속 있었나",                    Intent.EVENT_QUERY),
    ("이번달 일정 몇 개나 있어",                  Intent.EVENT_QUERY),
    ("이번 주말에 뭐 있어",                        Intent.EVENT_QUERY),
    ("내일 스케줄 어떻게 돼",                     Intent.EVENT_QUERY),
    ("화요일 오후 비어 있어",                     Intent.EVENT_QUERY),

    # ── task_add (할일 추가) ─────────────────────────
    ("약 사야해",                                 Intent.TASK_ADD),
    ("보고서 제출해야함",                          Intent.TASK_ADD),
    ("마트 가야해",                               Intent.TASK_ADD),
    ("세금 납부 잊지마",                           Intent.TASK_ADD),
    ("운동화 사야됨",                             Intent.TASK_ADD),
    ("청소해야함",                                Intent.TASK_ADD),
    ("이메일 답장해야해",                          Intent.TASK_ADD),
    ("전화해야 할 사람 있어",                      Intent.TASK_ADD),
    ("택배 찾아야해",                             Intent.TASK_ADD),
    ("책 반납해야함",                             Intent.TASK_ADD),
    ("차 기름 넣어야해",                          Intent.TASK_ADD),
    ("엄마한테 전화해야해",                        Intent.TASK_ADD),
    ("서류 챙겨야함",                             Intent.TASK_ADD),
    ("세탁소 맡겨야해",                           Intent.TASK_ADD),
    ("통장 정리해야겠어",                          Intent.TASK_ADD),
    # 높임말
    ("약 사야 해요",                              Intent.TASK_ADD),
    ("보고서 제출해야 해요",                       Intent.TASK_ADD),
    ("청소 해야 할 것 같아요",                    Intent.TASK_ADD),
    ("마트 가야 하는데 기억해주세요",              Intent.TASK_ADD),
    # 자연어 변형
    ("우유 좀 사야겠다",                          Intent.TASK_ADD),
    ("오늘 저녁 청소 해야 하는데",                Intent.TASK_ADD),
    ("내일까지 보고서 내야 해",                   Intent.TASK_ADD),
    ("이번 주 안에 세금 내야 해",                 Intent.TASK_ADD),
    ("오늘 운동 꼭 해야 해",                      Intent.TASK_ADD),
    ("내일 아침에 약 먹어야 해",                  Intent.TASK_ADD),
    ("이거 할일에 넣어줘",                        Intent.TASK_ADD),
    ("장 봐야 하는데 메모해줘",                   Intent.TASK_ADD),
    ("친구한테 연락해야 했는데 기억해줘",          Intent.TASK_ADD),
    ("과제 제출 잊지마",                          Intent.TASK_ADD),
    ("카드값 내야 하는 거 적어줘",                Intent.TASK_ADD),

    # ── task_done (할일 완료) ────────────────────────
    ("약 샀어",                                   Intent.TASK_DONE),
    ("보고서 제출했음",                           Intent.TASK_DONE),
    ("청소 다 했어",                              Intent.TASK_DONE),
    ("전화했어",                                  Intent.TASK_DONE),
    ("완료",                                      Intent.TASK_DONE),
    ("마트 다녀왔어",                             Intent.TASK_DONE),
    ("이메일 보냈어",                             Intent.TASK_DONE),
    ("세금 냈어",                                 Intent.TASK_DONE),
    ("체크해줘",                                  Intent.TASK_DONE),
    ("끝났어",                                    Intent.TASK_DONE),
    # 높임말
    ("보고서 제출했어요",                         Intent.TASK_DONE),
    ("청소 다 했어요",                            Intent.TASK_DONE),
    ("약 샀어요",                                 Intent.TASK_DONE),
    # 자연어 변형
    ("운동 다 했어",                              Intent.TASK_DONE),
    ("숙제 끝냈어",                               Intent.TASK_DONE),
    ("처리 완료했어",                             Intent.TASK_DONE),
    ("오늘 운동 완료",                            Intent.TASK_DONE),
    ("방금 약 먹었어",                            Intent.TASK_DONE),
    ("택배 받아왔어",                             Intent.TASK_DONE),
    ("회의 다녀왔어",                             Intent.TASK_DONE),
    ("전화 통화했어",                             Intent.TASK_DONE),
    ("장 다 봐왔어",                              Intent.TASK_DONE),
    ("세탁소 찾아왔어",                           Intent.TASK_DONE),
    ("카드값 납부했어",                           Intent.TASK_DONE),
    ("이거 완료야",                               Intent.TASK_DONE),
    ("다 끝냈어",                                 Intent.TASK_DONE),

    # ── reminder_set (알림 설정) ─────────────────────
    ("30분 후에 알려줘",                          Intent.REMINDER_SET),
    ("2시간 뒤에 알림 해줘",                      Intent.REMINDER_SET),
    ("내일 아침 8시에 깨워줘",                    Intent.REMINDER_SET),
    ("약 먹을 시간 알려줘",                        Intent.REMINDER_SET),
    ("10분 전에 알림 줘",                         Intent.REMINDER_SET),
    ("회의 30분 전에 알려줘",                     Intent.REMINDER_SET),
    ("저녁 7시에 알림",                           Intent.REMINDER_SET),
    ("내일 오전 9시 알람",                        Intent.REMINDER_SET),
    ("출발 시간 되면 알려줘",                     Intent.REMINDER_SET),
    ("잊지 않게 알려줘",                          Intent.REMINDER_SET),
    # 높임말
    ("30분 후에 알려주세요",                      Intent.REMINDER_SET),
    ("내일 아침 8시에 깨워주세요",                Intent.REMINDER_SET),
    ("1시간 뒤에 알림 설정해주세요",              Intent.REMINDER_SET),
    # 자연어 변형
    ("1시간 있다가 알려줘",                       Intent.REMINDER_SET),
    ("20분 있다가 알람 울려줘",                   Intent.REMINDER_SET),
    ("내일 오전 7시 반에 깨워줘",                 Intent.REMINDER_SET),
    ("잠깐 뒤에 알려줘",                          Intent.REMINDER_SET),
    ("저녁 먹기 전에 알려줘",                     Intent.REMINDER_SET),
    ("한 시간 뒤 알람",                           Intent.REMINDER_SET),
    ("오후 3시에 약 먹으라고 알려줘",             Intent.REMINDER_SET),
    ("2시간 후 알림 맞춰줘",                      Intent.REMINDER_SET),

    # ── memo_save (메모) ─────────────────────────────
    ("메모해줘",                                  Intent.MEMO_SAVE),
    ("적어줘",                                    Intent.MEMO_SAVE),
    ("기록해줘",                                  Intent.MEMO_SAVE),
    ("남겨줘",                                    Intent.MEMO_SAVE),
    ("저장해줘",                                  Intent.MEMO_SAVE),
    ("노트에 써줘",                               Intent.MEMO_SAVE),
    ("메모로 남겨줘",                             Intent.MEMO_SAVE),
    ("이거 기억해줘",                             Intent.MEMO_SAVE),
    ("나중에 볼 수 있게 저장해줘",               Intent.MEMO_SAVE),
    # 높임말
    ("메모해주세요",                              Intent.MEMO_SAVE),
    ("기록해주세요",                              Intent.MEMO_SAVE),
    ("저장해주시겠어요",                          Intent.MEMO_SAVE),
    # 자연어 변형
    ("이 내용 메모해줘",                          Intent.MEMO_SAVE),
    ("이거 노트에 남겨줘",                        Intent.MEMO_SAVE),
    ("나중에 볼 수 있게 적어줘",                 Intent.MEMO_SAVE),
    ("이거 잊어버릴 것 같아서 저장해줘",          Intent.MEMO_SAVE),
    ("방금 말한 거 기록해줘",                     Intent.MEMO_SAVE),
    ("이거 메모로 적어줘",                        Intent.MEMO_SAVE),

    # ── task_delete (할일 삭제) ──────────────────────────────
    ("약 사는 거 취소해줘",                       Intent.TASK_DELETE),
    ("보고서 제출 할일 지워줘",                   Intent.TASK_DELETE),
    ("마트 가는 거 없애줘",                       Intent.TASK_DELETE),
    ("청소 할일 삭제해줘",                        Intent.TASK_DELETE),
    ("엄마한테 전화 안 해도 돼",                  Intent.TASK_DELETE),
    ("책 반납 취소야",                            Intent.TASK_DELETE),
    # 높임말
    ("할일 지워주세요",                           Intent.TASK_DELETE),
    ("이 할일 삭제해주시겠어요",                  Intent.TASK_DELETE),
    # 자연어 변형
    ("운동 할일 필요 없어",                       Intent.TASK_DELETE),
    ("오늘 마트 안 가도 될 것 같아",             Intent.TASK_DELETE),
    ("이 할일 빼줘",                              Intent.TASK_DELETE),
    ("청소 미뤄도 될 것 같아서 지워줘",           Intent.TASK_DELETE),
    ("할일 목록에서 빼줘",                        Intent.TASK_DELETE),
    ("이거 안 해도 되는데 지워줘",               Intent.TASK_DELETE),

    # ── task_query (할일 조회) ───────────────────────────────
    ("할일 목록 보여줘",                          Intent.TASK_QUERY),
    ("오늘 뭐 해야해",                            Intent.TASK_QUERY),
    ("할일 뭐 있어",                              Intent.TASK_QUERY),
    ("남은 할일 알려줘",                          Intent.TASK_QUERY),
    ("아직 안 한 거 뭐야",                        Intent.TASK_QUERY),
    ("할일 리스트 확인해줘",                      Intent.TASK_QUERY),
    ("해야 할 일 보여줘",                         Intent.TASK_QUERY),
    ("오늘 할일 뭐야",                            Intent.TASK_QUERY),
    ("할일 목록",                                 Intent.TASK_QUERY),
    ("지금 할일 뭐 남았어",                       Intent.TASK_QUERY),
    # 높임말
    ("할일 목록 보여주세요",                      Intent.TASK_QUERY),
    ("오늘 해야 할 일 알려주세요",               Intent.TASK_QUERY),
    # 자연어 변형
    ("오늘 뭐 해야 하지",                         Intent.TASK_QUERY),
    ("아직 못 한 거 뭐야",                        Intent.TASK_QUERY),
    ("체크 안 된 거 뭐야",                        Intent.TASK_QUERY),
    ("이번 주 할일 뭐 있어",                      Intent.TASK_QUERY),
    ("오늘 체크리스트 보여줘",                    Intent.TASK_QUERY),
    ("해야 하는 일 다 보여줘",                   Intent.TASK_QUERY),
    ("할일 몇 개 남았어",                         Intent.TASK_QUERY),
    ("지금 해야 할 일 목록",                      Intent.TASK_QUERY),

    # ── event_update (일정 수정) ─────────────────────────────
    ("치과 예약 4시로 바꿔줘",                    Intent.EVENT_UPDATE),
    ("내일 미팅 3시로 수정해줘",                  Intent.EVENT_UPDATE),
    ("오늘 약속 하루 미뤄줘",                     Intent.EVENT_UPDATE),
    ("회의 시간 변경해줘",                        Intent.EVENT_UPDATE),
    ("일정 시간 좀 바꿔줘",                       Intent.EVENT_UPDATE),
    ("치과 약속 다음주로 옮겨줘",                 Intent.EVENT_UPDATE),
    ("면접 시간 앞당겨줘",                        Intent.EVENT_UPDATE),
    ("저녁 약속 7시로 조정해줘",                  Intent.EVENT_UPDATE),
    # 높임말
    ("회의 시간 변경해주세요",                    Intent.EVENT_UPDATE),
    ("치과 예약 4시로 바꿔주세요",               Intent.EVENT_UPDATE),
    ("일정 수정해주시겠어요",                     Intent.EVENT_UPDATE),
    # 자연어 변형
    ("내일 약속 하루 뒤로 미뤄줘",               Intent.EVENT_UPDATE),
    ("오늘 미팅 한 시간 뒤로 옮겨줘",            Intent.EVENT_UPDATE),
    ("병원 예약 다음주로 조정해줘",              Intent.EVENT_UPDATE),
    ("금요일 약속 토요일로 바꿔줘",              Intent.EVENT_UPDATE),
    ("회의 30분 앞당겨줘",                       Intent.EVENT_UPDATE),
    ("다음 주 미팅 이번 주로 당겨줘",            Intent.EVENT_UPDATE),
    ("저녁 약속 시간 좀 조율해줘",               Intent.EVENT_UPDATE),

    ("내 말을 듣고 있어.",                             Intent.QUERY),
    ("내 목소리 기억해.",                              Intent.TASK_ADD),
    ("저, 스님한테 배울 시간 뿐싯고, 이제, 다음 단단하다.",         Intent.EVENT_UPDATE),
    ("2, 2, 1.",                                Intent.EVENT_ADD),
    ("내일 우리 어머니 생신이시거든",                        Intent.EVENT_ADD),
    ("지금 밖에 비와?",                               Intent.QUERY),
    ("근데 왜 너 왜 깨속 듣고 있어? 내가 한번 말해줘",            Intent.QUERY),
    ("오늘 오후 11시에 잠들어서 내일 오전 7시에 일어났어",          Intent.QUERY),
    ("오늘 오전 7시에 일어난 건 아니야",                     Intent.QUERY),
    ("오늘 운동했냐고 물어본 거야",                         Intent.QUERY),
    ("오늘 오전 9시 10분에 일어났어",                      Intent.QUERY),
    ("오늘 10:30에 잠들어서 13:30에 일어났어",              Intent.QUERY),
    ("어제 오후 11시에 자서 오늘 오전 7시에 일어났어",            Intent.QUERY),
    ("어제 오후 10시부터 오늘 오전 6시까지 잤어",               Intent.QUERY),
    ("오늘 몇 시에 자고 일어났어",                         Intent.QUERY),
    ("세탁 할 일은 목록에서 내려 줘",                       Intent.TASK_ADD),
    ("이불 세탁",                                   Intent.TASK_ADD),
    # ── query (일반 조회) ────────────────────────────
    ("오늘 날씨 어때",                            Intent.QUERY),
    ("지금 몇 시야",                              Intent.QUERY),
    ("이번주 뭐 해야해",                          Intent.QUERY),
    ("오늘 바빠",                                 Intent.QUERY),
    ("오늘 상태 어때",                            Intent.QUERY),
    ("이번주 여유있어",                           Intent.QUERY),
    ("지금 어떤 일정있어",                        Intent.QUERY),
    ("오늘 어때",                                 Intent.QUERY),
    ("지금 뭐 해야 해",                           Intent.QUERY),
    ("오늘 하루 어떻게 돼",                       Intent.QUERY),
]


def get_augmented_data() -> list[tuple[str, str]]:
    """기본 데이터 + 어미/시간대 변형으로 증강된 데이터 반환."""
    augmented = list(TRAINING_DATA)

    time_variants = [
        ("오전", "오후"), ("오후", "저녁"), ("저녁", "아침"),
        ("내일", "다음주"), ("다음주", "이번주"),
        ("오전", "아침"), ("저녁", "밤"),
    ]
    ending_variants = [
        ("해줘", "해줘요"),
        ("해줘", "해주세요"),
        ("해줘", "해줄래"),
        ("야", "이야"),
        ("있어", "있어요"),
        ("했어", "했어요"),
    ]

    seen: set[str] = {s for s, _ in TRAINING_DATA}
    for original, intent in TRAINING_DATA:
        for src, dst in time_variants + ending_variants:
            if src in original:
                variant = original.replace(src, dst)
                if variant not in seen:
                    augmented.append((variant, intent))
                    seen.add(variant)

    return augmented
