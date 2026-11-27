# ARIA AI 시스템 현재 구조와 기능

> 기준일: 2026-10-21
> 주요 코드: `apps/server`, `apps/pc-assistant`  
> 목적: AI 관련 작업 전에 필요한 파일과 호출 흐름만 읽어 토큰과 탐색 시간을 줄인다.

## 1. 가장 먼저 읽을 요약

- 2026-11-06 생활 기록 연결: 기상 보고·꾸준히 체크·건강 API가 같은 기상/수면을 사용한다. 실제 시각은 `goal_checkins.performed_at`, 접수 시각은 `checked_at`이며 채팅 정정 후 타임라인·수면 컨디션도 함께 바뀐다. 늦게 알려준 취침은 유일한 기상과 합치고, 낮잠·질문·계획·타인·중복 요청은 실제 아침 기상과 구분한다. 날짜별 할 일 완료와 영양제 전체 완료/목록 추가도 앱 저장소와 연결한다. `docs/CONNECTED_LIFELOG_KO.md`, `docs/evaluation/2026-11-06-connected-lifelog.json` 참조.

- 2026-11-05 날짜별 체크리스트: `daily_plan_conversation.py`가 `내일 할 일: 책 반납, 과제 제출` 같은 명시 입력을 `daily_plan_items`에 저장한다. 일반 대화에서 시간표를 추정하지 않는다. 기상 음성·아침 브리핑은 그날의 직접 작성한 미완료 할 일을 먼저 읽고 다른 사용자·날짜를 섞지 않는다. 날짜별 기상 시각을 정하면 기본 기상 알림과 중복되지 않는다. 운영은 기존 기상 설정과 기록을 보존했고 나머지 생활 시간표 16개를 보관했다. `docs/DAILY_CHECKLIST_KO.md`와 해당 검증 JSON을 따른다.

- 2026-11-03 운영 수정: 실제 “아니야 아니야 조용해 / 나도 안 불렀다고”를 대기로 처리하고 인용문은 취소하지 않는다. 알림은 실제 전송 성공이 있어야 완료로 기록하며, 휴대폰 미래 회차는 전송 확인과 독립적으로 간격/요일을 유지해 계산한다. UTC 목표 시각도 한국 시각으로 정규화한다. 네이티브 서버 자동 SQLite 백업(기본 30분), 종료/복구와 오래된 백업 진단을 연결했고 Compose는 별도 백업 서비스를 유지한다. Python 535개 검증 후 운영 반영. `docs/COLLECTED_DATA_REVIEW_2026-11-03_KO.md` 참조.

- AI 판단의 중심은 `apps/server` FastAPI 서버다.
- 2026-11-06 생활 의미 공통화: 대화 제어 뒤 `life_understanding.py`·`life_conversation.py`가 실제 행동·계획·조회·부정을 해석하고 날짜·수량·문맥을 검증한다. 기존 도메인 테이블과 꾸준히·타임라인을 연결하고 원문·행동/접수 시각·수정 이력을 `life_observations`에 보관한다. 확인된 개인 표현은 사용자별로 저장하며 낯선 로컬 모델 제안은 확인 전 실행하지 않는다. 확정되지 않거나 기존 전용 명령인 경우 아래의 기존 정책/수면/일정 경로로 이어진다. 구현 범위·한계·검증은 `docs/LIFE_UNDERSTANDING_KO.md`를 따른다.
- 2026-10-24 일반 대화 분리: `local_conversation.py`가 최근 사흘의 영속 대화·관련 기억·오늘 실제 기록을 인용 문맥으로 사용한다. 대화용 무료 Gemma 3 4B와 명령 해석용 Qwen 3.5 4B를 분리했으며 일반 대화는 도구를 실행하지 않는다. 실제 활동이 없는 자기 평가, 일상 조건문, 주제 전환, 번역·계산의 오분류도 보강했다. 모델은 호출당 한 번, 유료 호출은 계속 차단한다. 평가와 남은 한계는 `docs/FREE_CONVERSATION_KO.md` 참조.
- 2026-10-23 대화 실행 경계: 대화 제어 다음에 `utterance_policy.py`로 질문·가정·인용·부정·타인 보고를 판별하고 `sleep_conversation.py`로 과거 취침/기상 보고·수정·번호 선택을 처리한다. 도구와 로컬 모델은 그 뒤에 실행한다. 원문의 물음표를 유지하고 상태 질문에는 실제 DB로 답한다. 다른 주제가 들어오면 이전 확인과 대상 참조를 버리고, 새로 조회한 대상만 후속 대화에 연결한다. 같은 초의 대화는 영속 순서 열로 정렬한다. 소스/검증/배포는 `docs/CONVERSATION_ROUTING_KO.md`, `docs/evaluation/2026-10-23-conversation-routing.json` 참조.
- 2026-10-23 생활 알림의 `auto` 전달은 집 음성/외출 휴대폰으로 전환한다. `aria_core/notifications/routing.py`가 워커와 `/api/mobile/reminders`의 정책을 공유한다. Firebase 없는 iPhone은 OS에 로컬 예약한다. 집·외출은 명시적인 모드이며 주말/위치를 추정하지 않는다. 운영·실기기 적용과 상세 한계는 `docs/LIFESTYLE_NOTIFICATIONS_KO.md` 참조.
- PC assistant는 마이크, 웨이크워드, STT, 화자 식별, TTS, 로컬 디바이스 동작을 담당하는 클라이언트다.
- iOS는 텍스트/SSE와 조회 API를 소비하며 자체 모델 추론은 하지 않는다.
- iOS는 텍스트 일정 생성·수정·삭제도 중앙 API로 수행한다. iPhone 음성 기능은 사용자 요구에 따라 제외한다. PC와 모바일이 같은 DB를 읽고 쓰며 `내일/모레 일정 브리핑`은 요청한 날짜의 최신 DB를 조회한다.
- Mac 상시 실행은 `tools/home_service.py`로 관리한다. 외부 연결과 앱 설치는 `docs/HOME_MOBILE_SYNC_KO.md`를 따른다.
- 16GB Mac의 명령 STT는 8비트 large-v3-turbo와 128MiB MLX 캐시를 사용한다. 언어 모델은 2분 유휴 시 해제하고 PC 대화 요청은 최소 30초를 기다린다. 설정과 측정 결과는 `docs/MEMORY_TUNING_KO.md`를 따른다.
- 서버는 룰 → 시맨틱 라우터 → NLP 파서 → 로컬 언어 모델(JSON 제안) → 검증된 도구 순서로 처리한다. 유료 AI는 명시적 요청도 차단한다.
- 일정/할 일/알람/수면/라이프로그/기억/대화/사용량의 공통 DB 구현은 `aria_core/db`에 있고 PC의 `db` 모듈은 호환 어댑터다.
- “내가 지금일어났어 / 나 일어났어 / 잠에서 깼어”는 로컬 `sleep_manual` 규칙으로 기상 시각을 저장한다. 취침 기록이 있으면 종료하고 수면 시간을 계산하며, 없으면 `wake_logs`에 기상만 저장하여 수면 시간을 추정하지 않는다. `GET /api/lifelog/timeline?date=YYYY-MM-DD&user_id=...`는 해당 한국 날짜의 `sleep_logs` 취침·기상과 독립 기상을 시간순으로 합쳐 반환한다. `POST /api/sleep/end`도 취침 기록 없이 기상 저장을 지원한다. 새 테이블은 서버 시작 시 기존 데이터를 보존하면서 생성된다.
- 네이티브 서버와 PC는 PC `.env` → PC `.env.local` → 루트 `.env` → 루트 `.env.local` 순서로 설정을 읽는다. 프로세스 환경변수가 우선한다. 상대 `DB_PATH`는 PC 실행 폴더를 기준으로 해석하여 실행 위치에 따라 다른 DB가 생기지 않게 한다.
- 서버 시작 시 시맨틱 임베딩 워밍업, Q&A 임베딩 backfill, 프로액티브 스케줄러, watchdog, 선택적 알람 worker가 백그라운드로 실행된다.

## 2. 최소 읽기 순서

작업 종류별로 다음 파일만 먼저 읽는다.

| 작업 | 먼저 읽을 파일 |
|---|---|
| 서버 API 추가/변경 | `apps/server/main.py`, 필요 시 `apps/pc-assistant/api_router.py` |
| 사용자 발화 처리 | `apps/server/assistant_service.py` |
| 일정/할 일 NLP | `apps/server/nlp/parser.py`, `entity_extractor.py`, `date_parser.py` |
| 일정 삭제·이동 대화 | `apps/server/schedule_commands.py` (대상 선택, 날짜/시간 이동, 삭제 되돌리기) |
| 자연어 표현 확장 | `apps/server/local_language.py`, `local_actions.py`, `aria_core/local_ai.py` |
| 일반 대화·이어 말하기 | `apps/server/local_conversation.py`, `tests/test_local_conversation.py` |
| AI 비용 정책 | `aria_core/ai_policy.py` (STT/TTS 포함 유료 폴백 차단) |
| 오늘 계획/브리핑 | `apps/server/planning_service.py`, `agenda_service.py` |
| 백그라운드 알람 | `apps/server/runtime.py`, `apps/pc-assistant/alarm_worker.py` |
| PC 음성 루프 | `apps/pc-assistant/voice_assistant.py`, `config.py` |
| STT 품질 | `apps/pc-assistant/local_stt.py`, `audio_enhancement.py`, `stt_corrections.py` |
| TTS | `apps/pc-assistant/tts_client.py`, `local_tts.py`, 필요 시 `apps/server/mac_tts_bridge.py` |
| 화자 식별 | `apps/pc-assistant/voice_profiles.py` |
| 데이터 계약 | `apps/pc-assistant/api_router.py`, `apps/pc-assistant/db/*` |
| iOS 연결 | `docs/IOS_CURRENT_STATE_KO.md`, `apps/mobile/ios/AiraHomeAI/AiraHomeAI/AriaAPI.swift` |

## 3. 시스템 경계

```text
iOS SwiftUI ───────┐
                   ├─ HTTP/SSE ─→ FastAPI 중앙 서버
PC Voice Client ───┘                 │
  │                                  ├─ 룰/NLP/시맨틱 라우팅
  ├─ 마이크/VAD/STT                  ├─ 계획/브리핑/프로액티브 판단
  ├─ 화자 식별                       ├─ 무료 Ollama 언어 해석/도구 검증
  ├─ TTS/스피커                      └─ 공유 DB 모듈
  └─ URL/로컬 기기 액션                   │
                                      SQLite 또는 DATABASE_URL
```

### 서버 소유

- API, 인텐트 오케스트레이션, 일반 대화 fallback.
- 일정/할 일/알람/기억/대화 데이터 접근.
- 오늘 집계, 컨디션 기반 계획, 브리핑, 출발/수면 제안.
- 프로액티브 알람 생성, 런타임 감시, 백업/진단.

### PC 클라이언트 소유

- 오디오 장치 선택, 녹음, VAD, 웨이크워드 흐름.
- 로컬/원격 STT 선택, 음성 전처리와 보정.
- 다중 화자 프로필 식별/등록/강화.
- 로컬/원격 TTS와 실제 재생.
- 서버가 반환한 안전한 `open_url` 클라이언트 액션.
- 서버 사용이 꺼졌거나 실패했을 때 로컬 룰/GPT fallback.

## 4. 서버 시작 흐름

진입점: `apps/server/main.py`

```text
FastAPI lifespan
  ├─ start_runtime_services()
  │   ├─ 선택적 alarm worker
  │   ├─ Q&A embedding backfill thread
  │   ├─ semantic router warmup thread
  │   ├─ proactive scheduler (기본 활성)
  │   └─ watchdog (기본 활성)
  └─ routine_scheduler.start()
```

`ensure_pc_assistant_on_path()`가 `apps/pc-assistant`를 import 경로에 넣은 뒤 `api_router`, `db`, `condition_score`, `weather_client` 등 기존 모듈을 사용한다. 이 결합 때문에 서버만 별도 패키징할 때 PC assistant 공유 모듈도 함께 있어야 한다.

## 5. 사용자 발화 처리 흐름

핵심 함수: `apps/server/assistant_service.py::respond_to_user_text`

```text
입력 정리 + session 문맥/대명사 보정
  → 복합 인텐트 분할 가능 여부 확인
  → 하루 계획 fast path
  → 정규식 룰 매칭
  → semantic router 유사도 매칭
  → 키워드 NLP parse + entity 추출
  → 처리 가능한 CRUD/조회 intent dispatch
  → Q&A semantic cache 조회
  → OpenAI Chat Completions fallback
  → MEMORY/SAVE marker 처리
  → 대화 기록 및 사용량 저장
```

대표 직접 처리 기능:

- 현재 시각, 서버 상태/진단, 백업 상태/실행.
- 오늘/외출 전/취침 전 브리핑, 재계획, 프로액티브 sync.
- 날씨, 경로/출발 시간, 집 위치, 교통수단.
- 컨디션, 상대 알람, 기상 추천/기상 시각.
- 일정 CRUD, 할 일 추가/완료/삭제/조회, 리마인더.
- 메모/문맥 저장, 기억 조회/삭제.
- 음악 제어, 볼륨, 루틴 CRUD, Tapo 기기 제어.

응답의 주요 공통 필드는 코드 경로에 따라 `handled`, `answer`, `intent`, `mutated`, `client_action` 등이다. 클라이언트별로 실제 소비 필드가 다르므로 변경 시 iOS와 PC를 함께 확인한다.

## 6. 스트리밍 경로

`POST /server/assistant/stream`은 `stream_assistant_response`를 `text/event-stream`으로 감싼다.

- 룰/NLP 및 로컬 언어 모델의 검증된 답은 단일 `delta` 이벤트로 보낸다. 변경 요청의 확인/수행도 음성과 같은 경로를 사용한다.
- 레거시 스트림 어댑터는 loopback 모델만 사용할 수 있다. 외부 OpenAI 연결은 차단된다.
- 종료는 `data: [DONE]`이다.
- iOS는 JSON의 `delta`만 누적한다.
- PC assistant는 별도 `get_gpt_response_streaming` 경로에서 문장 단위 TTS 콜백을 사용하며, 중앙 서버 사용 설정 시 먼저 원격 `/server/assistant/respond`를 시도한다.

`stream_assistant_response()`는 `_skip_general_chat=True`로 룰/NLP 및 로컬 언어 해석을 확인한다. 레거시 스트림 경로의 `MEMORY`/`SAVE` HTML 마커는 청크가 나뉘어도 SSE 사용자 화면에 노출되지 않도록 상태 기반 필터를 거친다.

## 7. 토큰 절감 장치

### 룰과 NLP 우선

- 정규식/키워드로 확정 가능한 명령은 GPT를 호출하지 않는다.
- `nlp/parser.py`는 intent classifier와 entity extractor를 합치고 신뢰도가 낮을 때만 `needs_gpt`로 보낸다.

### 시맨틱 라우터

- `paraphrase-multilingual-MiniLM-L12-v2` 문장 임베딩을 사용한다.
- intent별 예시 표현과 코사인 유사도를 비교한다.
- 서버 시작 시 백그라운드 워밍업한다.
- 모델 사용이 불가능하면 전체 서버를 죽이지 않고 다음 fallback 경로로 넘어간다.

### Q&A 시맨틱 캐시

- `db/qa_cache.py`가 이전 질문/답과 임베딩을 저장한다.
- 레거시 저장 모듈은 유지하지만 새 일반 대화에서는 재사용하지 않는다. 사용자/날짜에 따라 달라지는 실행 결과를 캐시로 답하지 않는다.
- 시작 시 기존 행의 임베딩을 backfill한다.
- sentence-transformers 사용 불가 시 TF-IDF fallback이 있다.

### 프롬프트/문맥 제한

- 로컬 해석은 같은 사용자 DB의 오늘 대화 최근 3쌍과 현재 일정/할일 일부를 참고한다. 모델의 대상은 현재 원문에 있는 글자여야 하며 날짜 계산은 프로그램이 수행한다.
- PC의 두 응답 함수는 중앙 `respond_to_user_text` 계약을 사용한다. 원격 모드에서는 HTTP로, 로컬 모드에서는 같은 서비스를 직접 호출한다.
- 원격 오류/미처리 응답은 명확히 전달하고 과거 PC 조회 룰이나 유료 GPT로 자동 우회하지 않는다. 일반 대화의 모델/비용 정책은 서버가 결정한다.

## 8. 장기 기억

구현: `apps/pc-assistant/db/user_memory.py`, 서버 연결: `assistant_service.py`

- 카테고리: `preference`, `fact`, `habit`, `health`, `goal`, `relationship`.
- GPT 응답의 `<!-- MEMORY:category|key|value -->` 마커를 파싱해 저장한다.
- 같은 `user_id + key`는 갱신한다.
- 다음 일반 대화 프롬프트에 활성 기억을 주입한다.
- 삭제는 실제 행 삭제가 아닌 `is_active=0` 소프트 삭제다.

`fetch_memories()`는 iOS 목록 식별에 필요한 안정적인 문자열 `id`를 함께 반환한다.

## 9. 계획, 브리핑, 프로액티브 기능

### 오늘 snapshot — `agenda_service.py`

- 오늘 일정, 충돌, 할 일, 지연 항목, 알람을 집계한다.
- 사람이 읽을 오늘 브리핑 텍스트를 만든다.

### 오늘 intelligence — `planning_service.py`

`build_today_intelligence`는 다음을 조합한다.

- `snapshot`
- 컨디션 점수/조언/수면/집중/수분
- 빈 시간 구간
- 일정 충돌 이동 제안
- 지연 할 일 재배치 제안
- 다음 일정 출발 계획
- 다음 날 첫 일정 기반 수면/기상 계획
- 부하 가이드
- 중요도를 포함한 `signals`

### 프로액티브 런타임

- 기본 300초마다 `default` 사용자의 프로액티브 알람 생성을 확인한다.
- watchdog가 worker 상태를 기본 20초마다 감시하고 죽은 thread를 재시작한다.
- alarm worker는 기본 비활성이며 환경변수로 켠다.
- 현재 프로액티브 scheduler의 userId는 `default`로 고정되어 있어 다중 사용자 전체를 순회하지 않는다.

## 10. PC 음성 파이프라인

진입점: `apps/pc-assistant/voice_assistant.py`

```text
대기/웨이크 감지
  → VAD 기반 명령 녹음
  → 음성 전처리/품질 통계
  → STT와 화자 식별 병렬 처리 가능
  → 사용자별 history/DB 문맥 선택
  → 중앙 서비스 응답 (HTTP 또는 직접 호출)
  → 최종 답변을 인터럽트 가능한 TTS 콜백에 전달
  → TTS 합성 및 스피커 재생
  → 대화/사용량/화자 프로필 갱신
```

### STT

- `STT_BACKEND=auto`는 Apple Silicon에서 설치된 `mlx-whisper`의 로컬 `large-v3-turbo`를 쓰고, 다른 환경이나 MLX 실패 시 `faster-whisper` CPU를 사용한다. `requirements-local.txt`에 Apple Silicon용 MLX 의존성이 포함된다. 유료 API fallback은 `aria_core/ai_policy.py`에 의해 항상 차단된다. 로컬 인식 실패 시 API 키가 있어도 유료로 우회하지 않는다.
- 시작할 때 명령 인식 모델을 미리 준비한다. 같은 `LOCAL_STT_MODEL`을 다시 지정해도 로딩된 모델을 버리지 않는다.
- 녹음은 16kHz mono를 기본으로 하고 VAD/침묵 종료를 사용한다. 발화 시작 전에는 최근 200ms만 보존하고, 지속적인 말소리 없이 끝나면 STT를 실행하지 않는다.
- 원본 WAV는 화자 식별용으로 보존하고, STT 직전에 `audio_enhancement.py`의 전처리를 한 번만 적용한다. 짧고 드문 클릭 파형을 보수적으로 억제하며, 호출/명령 VAD에서도 해당 프레임이 발화나 종료 대기를 연장하지 않게 한다. 모든 키보드 소음을 분리하는 학습 모델은 아니다.
- `아리아 + 명령`을 함께 말하면 호출 감지기의 작은 모델이 인식한 명령을 바로 실행하지 않는다. 원본 클립을 명령 STT로 다시 인식하고 호출어를 제거한 뒤 처리한다. 재인식이 비었거나 실패하면 다시 말하도록 대기한다.
- `stt_corrections.py`/도메인 정규화에서 흔한 오류를 보정한다.
- STT 호출과 오디오 길이를 사용량 로그에 남긴다.
- 2026-10-23 짧은 발화 점검: `그냥 불러봤어`의 실제 오인식과 10.2초 일반 대화 지연을 확인했다. 해당 전체 문장의 보정과 모델 없는 호출 응답, 짧은 지속 발화의 18초 녹음 방지, 짧은 침묵 설정에서의 중복 CPU 종료 판정 생략을 반영했다. 합성 표본과 실제 마이크 정확도는 구분하며 `docs/VOICE_RESPONSE_QUALITY_KO.md`와 평가 JSON에 검증 범위를 기록한다.

### 화자 식별

- `voice_profiles.py`가 resemblyzer GE2E 임베딩을 사용한다.
- 여러 사용자 프로필과 프로필당 임베딩 pool을 관리한다.
- 가족/관계 목소리 등록 트리거 후 여러 안내 문장을 녹음한다.
- 식별 성공 음성으로 프로필을 점진 강화한다.
- `voice_verifier.py`는 legacy 단일 사용자 검증 경로다.

### TTS

- 2026-11-05 종합 점검은 `docs/VOICE_PIPELINE_AUDIT_2026-11-05_KO.md`를 참조한다. PC가 질문·따옴표를 지우기 전에 서버에 원문을 전달한다. `응/네/예`·숫자를 길이 필터로 버리지 않으며 호출+명령 뒤에도 후속 대화 창을 연다. 대화 중 단독 호출은 차임 후 계속 듣고, 웨이크용 MLX는 호출어를 강제로 유도하지 않는 프롬프트로 같은 로컬 모델을 공유한다. 앱·잠금·절전·종료는 키워드 언급만으로 실행하지 않는다.
- `LOCAL_TTS_ENGINE=macos` 또는 macOS의 `auto`는 `/usr/bin/say`로 오프라인 합성한다. `MACOS_TTS_VOICE`, `MACOS_TTS_RATE`를 사용하며 선택된 `OUTPUT_DEVICE`로 재생한다.
- 그 외 기본 로컬 엔진은 edge-tts다. 무료 전용 정책은 OpenAI TTS 등 유료 폴백을 차단한다.
- 2026-11-05 사용자가 직접 비교 후 여성 선희를 선택했다. 운영 설정은 `LOCAL_TTS_ENGINE=edge`, `LOCAL_TTS_VOICE=ko-KR-SunHiNeural`, `LOCAL_TTS_RATE=-5%`다. 읽을 텍스트는 Microsoft 온라인 합성 서버로 전송되며 API 키는 쓰지 않는다. `edge-tts>=7.3.1`을 사용하고 합성이 12초를 넘거나 연결·디코딩이 실패하면 macOS `say`로 대체한다. 이 대체 경로도 지정 출력 장치와 집/외출 정책을 유지한다.
- Bluetooth 통화 모드에서 출력이 16 kHz로 바뀌면 합성 오디오를 출력 장치의 실제 샘플레이트로 변환한다.
- 현재 기본·운영 `WAKE_ACK_MODE=chime`은 0.55초 유리벨 차임을 로컬에서 한 번 준비해 호출 때 재생한다. 부드러운 시작과 배음의 감쇠로 짧게 울리며 네트워크·TTS를 사용하지 않는다. 일반 대답은 선희 음성이다. `tts`를 선택하면 `네, 말씀하세요.`를 시작 시 한 번 준비한다. 온라인 준비 제한은 3초이며 실패하면 macOS 음성도 최대 3초 동안 준비한다. 둘 다 실패하면 실제 출력 장치의 짧은 확인음으로 대체한다. 선택한 호출 소리가 끝난 뒤 명령 녹음을 시작한다.
- 호출 확인 전에 웨이크 입력 스트림을 닫아 Bluetooth 입력/출력 모드 충돌과 자기 확인 음성 재인식을 피한다. `아리아 + 명령`을 한 번에 말한 경우도 설정한 확인 음성을 한 번만 재생하고 원본 명령을 다시 인식한다. 외출 중에는 건너뛰었다고 기록하며 실패한 재생을 성공으로 기록하지 않는다. `beep`는 macOS/Linux에서도 선택한 스피커로 실제 PCM을 재생하므로 launchd에서 터미널 벨만 남는 문제를 피한다.
- `WAKE_STT_BACKEND=auto`는 Apple Silicon에서 이미 준비한 로컬 MLX 명령 모델을 호출 인식에도 공유한다. 미설치/비지원 환경 또는 `cpu` 설정은 기존 faster-whisper `WAKE_STT_MODEL`을 사용하며, MLX 전사 실패 시 로컬 CPU 모델로 복구한다. 웨이크의 약한 말소리 증폭은 최대 8배로 제한하고 화자/키워드/잡음 검증은 유지한다.
- 웨이크 구간 로그는 키워드 일치 여부, 점수, 길이, 원본 RMS, 전사 시간을 남기고 확인 재생 시간도 기록한다. 음성을 파일이나 DB에 저장하는 진단 기능은 추가하지 않았다.
- `FULL_DUPLEX=false`에서는 TTS가 끝날 때까지 마이크 감시를 열지 않는다. Bluetooth에서 별도 입력·출력 스트림을 동시에 열 때의 재생 중단과 자기 음성 끼어들기 오탐을 방지한다.
- Bluetooth 마이크 설정/스트림이 실패하면 다음 웨이크 재시도에서 PortAudio 장치 목록을 재초기화하고 `INPUT_DEVICE` 이름으로 다시 찾는다. 녹음·TTS·duplex 스트림 사용 중에는 재초기화를 미뤄 기존 핸들을 보호한다. 입력 스트림 비활성 또는 오디오 콜백이 5초 동안 멈춘 경우에도 실패로 전환하며, 기존 15초 재시도 루프가 재연결을 복구한다. 말소리가 없는 정상 무음은 콜백이 계속 도착하므로 장애로 보지 않는다.
- 로컬 TTS 출력 장치를 찾거나 재생하는 데 실패한 경우에도 재생 세션을 닫은 뒤 안전하게 장치 목록을 갱신할 수 있으면 같은 `OUTPUT_DEVICE`로 한 번 재시도한다. 웨이크 리스너가 없는 서버 알람/TTS 프로세스에도 적용된다.
- Mac TTS bridge가 구성되면 서버/다른 클라이언트에서 macOS 음성을 사용할 수 있다.
- PC가 최종 오디오 재생을 소유한다.
- 모바일 홈에서 `/api/home-mode`로 집/외출을 저장한다. `aria_core/home_audio.py`가 TTS·duplex·웨이크 확인 음성을 막고 재생 중에도 외출 전환을 감시한다. 집 상태 조회 실패 시 음성을 내지 않는다.
- `aria_core/text/conversation.py`는 “안 불렀어 / 너 부른 거 아니야 / 대기 / 취소”와 명확한 인식 정정·청취 확인을 구분한다. 중앙 서버가 모델 호출 전에 처리하고, PC도 취소를 서버에 전달한 뒤 대기로 돌아간다. 대기와 인식 정정은 해당 사용자의 확인 대기·미완성 명령을 해제하며 저장된 일정·할일·알람과 실행 취소 기록은 보존한다. “듣고 있어?”는 미완성 명령을 유지한다. 날짜 정정, 명시적 일정 취소, 인용 문장을 대기 요청으로 처리하지 않는다.
- 목표 확인 전달 방식은 `notification / home_voice / both`다. `home_voice`는 외출 중 한 건을 유지하고 귀가 후 08~22시에만 전달한다. 집 음성 확인은 사용자별 최소 30분 간격이며 실제 진행/쉼 보고가 대기 상태를 해제한다. 전달 직후 다음 알람도 갱신하므로 재시작 없이 주기가 이어진다.
- 2026-10-21부터 모바일은 ‘꾸준히’ 실천 기록으로 표시한다. `goal_checkins.event_type=practice/rest`와 `recorded_on`으로 한국 날짜별 한 번만 저장하며, 기존 `checkin/completed`는 이력으로 보존하고 실천 일수로 추측하지 않는다. `reminder_weekdays`는 월(0)~일(6), 빈 배열은 기존 1~30일 간격이다. 오늘 실천/쉼 또는 이미 권유한 날은 추가 알림을 생략한다. ‘오늘 도서관 다녀왔어’ 같은 등록 실천의 명시적인 보고도 룰로 저장하며 질문·부정·과거 보고는 이 경로에서 추측하지 않는다. `docs/PRACTICE_TRACKING_KO.md` 참조.

## 11. 데이터 저장

- 홈 자동 컨디션은 `aria_core/insights/condition.py`의 수면 기록 기반 추정이다. 오늘 한국 날짜에 기상한 유효한 완료 기록 중 가장 긴 수면을 선택하고, 420분 기준의 부족 시간을 정확히 계산한다. 점수는 충분도의 100점 환산이며 임상 검증식은 아니다. 물·일정·체감 점수는 합산하지 않는다. 기록이 없으면 total/분 수/부족 시간은 null이며 계획·음성·리포트도 이를 낮은 점수로 판단하지 않는다. `docs/SLEEP_CONDITION_KO.md` 참조.

- 인사이트는 `GET /api/report/summary?days=7` (`aria_core/reports/insights.py`)에서 한국 날짜 기준 오늘을 포함한 최근 N일을 집계한다. 일정은 시작 날짜 기준으로 완료 여부와 관계없이 조회하고 등록/완료 개수를 반환한다. 수면은 기상 날짜 기준이며 취침 없는 `wake_logs`는 평균에서 제외한다. 비어 있는 수면 평균은 null로 반환하고 클라이언트가 기록 없음으로 표시한다.
- `water_logs.amount_ml`은 실제 용량을 저장하는 nullable 정수다. 서버 시작 시 기존 SQLite/PostgreSQL 테이블에 컬럼을 추가하고 이전 잔 기록은 NULL로 보존한다. 모바일은 `POST /api/health/water` 본문에 `amount_ml: 500`을 보내며, 본문이 없거나 빈 객체인 기존 클라이언트는 잔 단위를 유지한다. `/api/today`는 `water_ml`과 `legacy_water_cups`를 추가로 반환한다. 수분은 홈 기록량으로만 표시하고 자동 컨디션 추정에는 합산하지 않는다.

공유 DB 모듈은 `apps/pc-assistant/db`에 있다.

| 모듈 | 데이터 |
|---|---|
| `connection.py` | SQLite/`DATABASE_URL` 연결 추상화 |
| `calendar.py` | 일정, 할 일, 알람, 체중, 물 |
| `sleep_log.py` | 수면 기록/통계 |
| `lifelog.py` | 운동, 식사, 일기 |
| `chat_history.py` | 사용자별 대화 이력 |
| `user_memory.py` | 장기 기억 |
| `qa_cache.py` | 질문/답변과 임베딩 캐시 |
| `usage_log.py` | GPT/STT/TTS 사용량 |
| `routines.py` | 반복 루틴 |
| `user_patterns.py` | 사용자 행동 패턴 |

로컬 DB와 백업 파일은 소스가 아니므로 직접 편집하지 않는다. 스키마/마이그레이션 코드로 변경한다.

## 12. 주요 API 그룹

### `/api` — `apps/pc-assistant/api_router.py`

- events, tasks, alarms CRUD.
- sleep/condition/lifelog/health.
- today 집계.
- device token 등록/해제/test push.
- chat history/stats.
- weekly/monthly report.
- memory 목록/삭제.

### `/server` — `apps/server/main.py`

- assistant respond/stream.
- agenda/planning/replan.
- home location/weather.
- today/leave/sleep briefing.
- proactive signals/sync.
- chat history와 capture.
- routine CRUD와 scheduler status.
- runtime, backup, diagnostics, usage dashboard.

API를 변경하면 최소한 다음 소비자를 검색한다.

```powershell
rg -n '변경할_경로|변경할_응답키' apps/server apps/pc-assistant apps/mobile
```

## 13. 외부 연동과 주요 환경변수

| 범주 | 변수 | 용도 |
|---|---|---|
| OpenAI | `OPENAI_API_KEY` | 서버 GPT fallback, 선택적 STT/TTS |
| 모델 | `ARIA_SERVER_CHAT_MODEL`, `GPT_MODEL` | 서버/PC 대화 모델 |
| PC→서버 | `USE_REMOTE_SERVER`, `ARIA_SERVER_URL`, `ARIA_SERVER_TIMEOUT_SEC` | 중앙 서버 위임 |
| STT/TTS | `USE_LOCAL_STT`, `LOCAL_STT_MODEL`, `USE_LOCAL_TTS`, `LOCAL_TTS_VOICE`, `TTS_ENABLED` | 음성 엔진 선택 |
| 웨이크 STT | `WAKE_STT_BACKEND`, `WAKE_STT_MODEL`, `WAKE_STT_BEAM_SIZE` | auto: 사용 가능한 MLX 명령 모델 공유, cpu: 기존 호출 모델 |
| 오디오 | `INPUT_DEVICE`, `OUTPUT_DEVICE`, `SAMPLE_RATE`, `COMMAND_*` | 장치/VAD/녹음 |
| 서버 runtime | `ARIA_SERVER_RUN_ALARM_WORKER`, `ARIA_SERVER_RUN_PROACTIVE_SCHEDULER`, `ARIA_SERVER_ENABLE_WATCHDOG`, 각 interval 변수 | background thread |
| DB | `DB_PATH`, `DATABASE_URL` | 저장소 연결 |
| 백업 | `SQLITE_BACKUP_DIR`, `SQLITE_BACKUP_INTERVAL_SEC`, `SQLITE_BACKUP_KEEP_DAYS`, `SQLITE_BACKUP_COMPRESS` | 자동 백업 |
| 날씨/위치 | `KMA_API_KEY`, `KAKAO_REST_API_KEY`, `HOME_ADDRESS` | 날씨/주소/경로 |
| 푸시 | `FIREBASE_CREDENTIALS_PATH` 또는 Firebase service account 변수 | FCM 발송 |
| Tapo | `TAPO_EMAIL`, `TAPO_PASSWORD`, 기기별 변수 | 스마트홈 |
| 비상 알림 | Telegram/Twilio 관련 변수, `EMERGENCY_PHONE` | 외부 알림 |
| TTS bridge | `ARIA_TTS_BRIDGE_URL`, `ARIA_TTS_BRIDGE_TOKEN` | macOS 음성 bridge |

비밀값은 문서나 git에 실제 값으로 기록하지 않는다.

## 14. 현재 구조적 위험과 우선순위

### P0/P1

1. 서버가 `apps/pc-assistant`를 `sys.path`에 넣어 공유 모듈을 import하는 과도기 결합.
2. API와 iOS가 `[String: Any]` 중심이라 데이터 계약 불일치를 정적으로 검출하지 못함.
3. iOS 원격 푸시는 Firebase 패키지/설정 파일과 Apple capability 실기기 설정이 남아 있음.
4. 인증/인가 없이 userId 문자열만으로 사용자 데이터를 나눔.

### P2

1. 서버와 PC 양쪽에 대화 룰/GPT fallback이 남아 있어 동작이 설정에 따라 달라질 수 있음.
2. 일부 broad `except Exception`이 장애를 숨기고 빈 데이터처럼 보이게 함.
3. 서버 background thread가 `default` 사용자만 대상으로 하는 부분이 있음.
4. 테스트가 기능 규모에 비해 매우 적고 iOS 테스트는 템플릿 수준.
5. README/PROJECT_CONTEXT가 구현 속도를 따라가지 못할 수 있으므로 이 문서와 함께 갱신해야 함.

## 15. 변경 영향 지도

| 변경 | 함께 확인할 곳 |
|---|---|
| assistant 응답 필드/SSE 형식 | iOS `AriaAPI`, `AriaViewModel`, PC `remote_server_client.py` |
| intent 이름/처리 | semantic router 예시, parser, assistant dispatch, capture 응답 UI |
| 일정/할 일/알람 스키마 | DB, `/api`, planning/agenda, iOS 날짜/홈 화면 |
| 기억 스키마 | prompt marker parser, DB, `/api/memory`, iOS MemoryView |
| userId 처리 | API 기본값, PC 화자 식별, iOS AppSettings/capture, runtime scheduler |
| 모델/프롬프트 | 서버 일반 대화, PC local fallback, usage logging, cache 무효화 고려 |
| background worker | runtime snapshot, watchdog, run scripts/Docker env, 알람 중복 방지 |
| 푸시 | fcm_sender, device API, iOS AppDelegate/capability/Firebase |

## 16. 실행과 빠른 검증

```powershell
# 중앙 서버
python -m uvicorn apps.server.main:app --reload

# PC 음성 클라이언트
Set-Location apps/pc-assistant
python voice_assistant.py

# PC 웹 UI
python -m uvicorn web_app:app --reload
```

서버 수정 후 최소 확인:

```text
GET /health
GET /capabilities
GET /server/runtime
GET /api/today?user_id=default
POST /server/assistant/respond
POST /server/assistant/stream
```

실제 DB를 쓰는 mutation 테스트는 운영 데이터와 분리된 test DB에서 수행한다.

### 2026-09-30 로컬 실사용 경로

- `requirements-local.txt`와 Python 3.12 `.venv`로 서버·오디오·Whisper·화자 인코더를 설치한다. 선택적 NLP pickle의 sklearn 버전은 1.8.0이며 미설치/로드 실패 시 룰로 처리한다.
- `./run-local.sh`: 서버 + 음성 클라이언트 + `/web` 화면. `--lan`은 같은 Wi-Fi 휴대폰 접속, `--no-voice`는 서버/웹만 실행한다. 생성한 자식 프로세스만 종료하고 이미 실행 중인 ARIA 서버는 재사용한다.
- `/web`은 중앙 API의 일정/할 일/메모/알람을 표시하고 8초마다 갱신한다. 등록은 `/server/assistant/respond`를 이용한다. 모바일 웹 manifest와 홈 화면 추가를 제공하며 백그라운드 휴대폰 알람 전달은 제공하지 않는다.
- PC의 화자 `owner`는 데이터 사용자 `default`에 연결한다. `ARIA_PRIMARY_USER_ID`로 기본 데이터 사용자만 바꿀 수 있으며 가족 화자 ID는 계속 분리된다. 화자 인증에 사용하는 `owner` ID는 유지한다. 과거 `owner` 기록은 삭제/자동 이전하지 않는다.
- 중앙 서비스가 대화 기록을 저장하므로 PC가 같은 턴을 다시 저장하지 않는다. 화자가 바뀌면 해당 사용자의 history를 다시 읽는다.
- 숫자 발화 정규화는 `aria_core/text/domain.py`를 PC/서버/NLP가 공유한다. 단일 운동 일정은 하루 계획으로 처리하지 않는다. 시각 범위는 시작/종료를 분리하고 실제 길이를 저장한다.
- 날짜만 있는 일정/알람은 시간을 되묻고 날짜를 보존한다. 새 음성 세션에서도 이어서 답할 수 있고, 이어 받은 일정도 충돌 검사를 거친다. 알람의 기상/소리 메타데이터도 보존한다.
- 명시적인 `일정 잡아줘/등록해줘` 요청은 일반 알람/몸무게 규칙보다 먼저 처리한다. `아침 9시`는 체중 수치가 아니다. 일정과 시작 시각 알람을 함께 요청하면 일정과 연결된 알람을 모두 저장하고, 시간 되묻기와 충돌 확인 후에도 해당 요청을 보존한다. 다른 시각이나 `30분 전`처럼 별도 알람 시각이 명시된 복합 문장은 기존 분리 처리 경로를 따른다.
- 일정 삭제·이동은 유료 AI 없이 `schedule_commands.py`에서 처리한다. `도서관 일정 빼줘`, 조회/등록 직후 `그거 지워줘`, `첫 번째 거`, `모레 거`, `오후 3시 거`로 대상을 고른다. 여러 일정의 일괄 삭제는 개수와 후보를 알려준 뒤 확인한다. 다른 주제로 넘어가면 이전 선택/확인 대기는 해제된다. 참조 대상은 사용자별 일정 ID로 저장하며 매번 DB에서 소유자와 존재 여부를 다시 확인한다.
- `그거 오전 10시로 옮겨줘`, `도서관 일정 한 시간 미뤄줘`, `도서관 일정 모레로 옮겨줘`는 날짜/시각 중 지정하지 않은 부분과 원래 일정 길이를 유지한다. 다른 일정과 겹치면 변경 전에 되묻는다. 연결된 시작 알람은 일정 수정 시 함께 이동한다.
- `방금 삭제한 거 되돌려줘`는 가장 최근 대화 삭제의 일정 메타데이터와 아직 지나지 않은 알람을 복구한다. 음성 새 세션에서도 같은 사용자라면 이어지지만, 참조/선택/삭제 복구 기록은 서버 메모리에 10분간 유지되며 재시작 시 사라진다. 모바일 API에서 직접 삭제한 내역의 복구나 모든 자유 발화에 대한 이해를 제공하는 기능은 아니다. `tests/test_schedule_conversation.py`에서 실제 중앙 응답/일정 API를 통해 해당 대화를 검증한다.
- `/server/capture`는 즉시 처리로 데이터가 변경되지 않았으면 원문 `[캡처]` 메모를 저장한다. 성공 응답에는 `saved: true`를 추가하며 처리 오류는 HTTP 500으로 반환하여 iOS가 실패 항목을 유지하게 한다.
- 웨이크워드 준비 완료는 모델과 실제 InputStream이 열린 뒤 표시한다. 초기화 오류를 표시하고 15초 간격으로 복구를 시도한다. 큐에 오래된 오디오가 무제한 쌓이지 않게 제한한다.
- 화자 게이트 오류는 호출을 거절한다. 인증된 `아리아 + 명령`은 화자 ID와 명령을 전달한다. 명령 녹음 중에는 감지기 마이크를 종료하고 종료/취소/오류 후 대기를 다시 시작한다.
- `일정이 뭔지 알려줄 수 있어`처럼 조사와 질문형 어미가 들어간 일정 조회도 규칙으로 처리한다. 처리되지 않은 요청에는 서버/PC 로그와 응답의 `parsed_intent`, `confidence`, `needs_gpt`로 분류 실패 이유를 남긴다.
- `방금 피부약 먹었어 기록해주고 6시간뒤에알려줘`는 분리하지 않고 로컬 규칙으로 처리한다. 복용 기록 시각을 `[메모]`에 저장하고 같은 사용자/메모 ID에 연결한 `medication_reminder`를 만든다. 기본 전달은 음성이며 `조용히`/`소리 없이`를 명시하면 무음 알림이다. 알림은 기록 후 요청한 시간이 지났음을 알려주며 복용 주기나 용량을 자동 판단하지 않는다.
- `aria_core/integrations/my_website.py`는 My website의 기존 GET `/api/dashboard`, `/api/trading/portfolio`만 읽어 현황·행사·브리핑을 제공한다. 큰 시세 이력 전체 대신 포트폴리오 조회를 사용한다. 기본 URL은 `http://127.0.0.1:3000`, 요청 제한은 3초/4MiB, 메모리 캐시는 30초다. `MY_WEBSITE_ENABLED=false`로 비활성화할 수 있다. 수집기가 offline이면 최신 데이터로 답하지 않으며 무료 참가 여부를 비용 미확인에서 추측하지 않는다. 조회만으로 행사 참석 일정이 등록되지는 않는다.
- 모바일 `GET /api/sites`는 `apps/server/sites_api.py` → `my_website.site_snapshot()`으로 현재 연결 사이트 목록을 반환한다. My website의 대시보드에서 허용한 필드만 추려 출처 최대 100개, 앞으로 30일 행사 최대 20개, 소식 최대 8개와 전체 건수를 제공한다. 원본 데이터/내부 주소/모의계좌는 전달하지 않는다. `connected / partial / offline / disabled / unavailable`을 구분하며 조회 불가의 건수는 0 대신 null이다. 변경 작업과 AI 호출을 수행하지 않는다. 기존 웹사이트 코드를 고치지 않고 서버에서 앱용 계약을 유지한다.
- 일반 일정 브리핑은 메모/캡처를 미완료 할 일에서 제외하고 오늘 마감 항목명·알람 제목·이번 주 외부 세미나를 함께 말한다. 금융 정보를 포함하는 `종합/생활 브리핑`은 별도 보호 경로다.
- `finance_entries`, `finance_card_bills`는 사용자별 정수 원화 기록이다. 카드 청구액은 지출 합계에 다시 더하지 않는다. CSV는 `date,amount_krw,description` 형식이며 전체 검증 후 한 트랜잭션으로 가져온다. 동일 파일 재가져오기만 중복 방지되며 서로 다른 파일의 중복 구간은 자동 판정하지 않는다.
- `/api/finance/{entries,card-bills,import,summary}`와 금융 발화·종합 브리핑은 직접 loopback 또는 `ARIA_FINANCE_API_TOKEN` Bearer 인증을 요구한다. proxy forwarded 헤더가 있으면 loopback 예외를 적용하지 않는다. 금융 발화는 일반 chat_history에 저장하지 않는다. 은행/카드 자동 조회, 결제 실행, 투자 실행은 추가하지 않았다.
- `tools/check_wake.py`는 실제 마이크의 호출을 검사하며 오디오/DB를 저장하지 않는다. 모델 음성 파일 시험과 실제 사용자·마이크 시험은 구분한다.
- 2026-10-03 음성 품질 검증: `tests/test_voice_quality_contract.py`로 모델 재사용, 클릭만 있는 입력 거절, 말이 끝난 뒤 클릭이 종료 대기를 늘리지 않는지, 원본 WAV 보존, 명령 재인식/실패 경로를 확인했다. Yuna 합성 음성 2문장에 잡음 유무를 나눈 4개 표본에서 CPU small의 `현황→형광`, `장보기→창복이` 오류가 MLX large-v3-turbo에서는 올바르게 인식됐다. 모델 준비 후 STT만의 시간은 CPU 약 1.5~2.2초, MLX 약 0.9초였다. 최초 모델 다운로드/준비 약 43초는 해당 비교에서 제외했다. 사용자 음성·실제 Anker 마이크·전체 대화 지연에 대한 검증 결과는 아니다.
- 2026-10-05 호출 응답 보강: 호출 감지 후 확인 음성 재생까지 약 2초 걸리는 운영 로그와 Mac 출력 볼륨 0을 확인했다. 볼륨 복구 후 사용자가 안내 음성을 들었다고 확인했지만, 작은 단독 호출 누락은 추가 합성 시험에서 재현됐다. 캐시 확인 음성과 로컬 MLX 호출 인식으로 보강했다. `tools/evaluate_wake_quality.py`의 실제 VAD→전사→키워드 경로에서 합성 호출 9개와 유사한 이름/잡음 9개가 모두 통과했다. 준비 후 구간 처리 중앙값은 약 0.85초이며 전체 실제 호출 지연과 구분한다. 관련 회귀 검사 47개 통과. 상세 기록: `docs/evaluation/2026-10-05-wake-response.json`. 합성 시험은 실제 사용자·Anker 마이크 인식률의 증명이 아니다.
- 2026-10-05 의미 처리 보강: 운영 로그에서 “응? 안 불렀어”를 그대로 받아 적고도 “누구에게 전화할 계획이 있으신가요?”라고 답한 사례를 확인했다. 대화 제어를 모델 전에 처리하고 PC 대기 전 서버 확인 상태도 해제하도록 고쳤다. 대화 제어 7개를 포함한 대화 문맥·음성 등록·자유 표현·복합 명령 검사 129개가 임시 DB에서 통과했다. 새 세션/재시작 후 취소한 명령이 살아나지 않는지, 다른 사용자·저장 기록·실행 취소 보존, 정정·명령·인용의 구분을 확인했다. 이 검증은 모든 자유 표현의 완벽한 이해를 뜻하지 않는다. 기록: `docs/evaluation/2026-10-05-conversation-controls.json`.

상세 실행·휴대폰·외부 접속 방법: [LOCAL_USE_KO.md](LOCAL_USE_KO.md).

## 17. 문서 유지관리 규칙

다음 변경이 있으면 이 문서를 같은 작업에서 갱신한다.

- AI 라우팅 순서, intent, 모델, 프롬프트 또는 cache 정책 변경.
- 서버/PC/iOS 책임 경계 변경.
- API 경로/요청/응답 계약 변경.
- DB schema, userId, 기억/대화 저장 방식 변경.
- worker, scheduler, watchdog, 백업 기본값 변경.
- 새로운 외부 연동이나 환경변수 추가.
- 위 위험 항목 해결 또는 신규 위험 발견.

업데이트 시 기준일을 바꾸고 “현재 코드에서 실제 실행되는가”를 우선 확인한다. README와 코드가 충돌하면 코드를 기준으로 문서를 고친다.

## 무료 로컬 언어 모델 운영 (2026-10-03)

2026-10-04 추가 개선: `local_actions.py`에서 확인 중 시간 정정, 이름·구어체 번호 선택, 조회한 할일의 ID·버전 검증, 삭제·완료 되돌리기를 처리한다. 최근 일정 삭제 또는 할일 삭제·완료를 10분 안에 한 번 되돌릴 수 있으며 예정된 연결 알람도 복구한다. `assistant_service.py`의 이름·앞으로의 일정 조회, 금지 동작과 대안 동작 구분, 다른 주제의 날짜가 시간 슬롯을 채우던 문제를 수정했다. 로컬 Ollama 모델은 `keep_alive=-1`로 유지한다. STT는 음성 프레임을 원음에서 확인하고 무음·타이핑을 디코딩 전에 제외하며 반복·비음성 전사를 걸러낸다. 20개 대화, 합성 음성/잡음 평가와 운영 재시작 결과는 `docs/LOCAL_AI_EVALUATION_KO.md`에 기록했다.

- 이 Mac에 Ollama 0.35.1과 qwen3.5:4b를 설치했다. 실행 파일은 `~/.local/share/aria/ollama/ollama`, 모델은 `~/.ollama/models`에 있다. `tools/run_local.py`가 로컬 daemon을 시작/감시하고 모델을 워밍업한다. cloud 기능은 `OLLAMA_NO_CLOUD=1`, daemon은 `127.0.0.1:11434`에만 바인딩한다.
- `LOCAL_LLM_CHAT_MODEL`을 사용하는 일반 대화/자연어 해석은 native `/api/chat`, `think=false`, JSON schema, 4096 context를 사용한다. 프록시/리다이렉트, 외부 주소, cloud 모델/alias를 차단한다. 미설치/다운/시간 초과는 오류로 알리며 유료 AI로 넘어가지 않는다.
- 규칙/NLP에서 못 처리한 변경 요청은 이해한 항목/동작을 보여 주고 확인한다. 여러 대상은 번호로 선택한다. `dialogue_state.py`와 `assistant_state.py`가 사용자별 10분 상태를 DB에 저장해 서버 재시작 뒤에도 이어간다. 확인 때 소유자와 DB 버전을 재검증한다. 직접 명확한 기본 명령은 기존 빠른 경로를 유지한다.
- `command_plan.py`는 최대 8개의 일정·할일·알람 작업을 모두 검증한 뒤 하나의 DB 트랜잭션으로 수행한다. 부족한 시간·모호한 대상·지원하지 않는 조건은 앞 작업도 실행하지 않는다. 빈 시간/중복 조건은 실제 DB로 판단하고, 사용자별 요청 ID는 24시간 재실행을 차단한다. 알람 CRUD, 할일 기한·완료 취소, 일정 이름 변경, 복합 변경 되돌리기를 공유한다.
- 로컬 모델이 제안한 날짜나 도구 코드를 실행하지 않는다. 대상 문자열을 원문에서 검증하고 날짜/시간은 기존 한국어 파서가 계산한다. 일정 충돌/알람 동기화/되돌리기는 기존 핸들러를 사용한다. 실제 쓰기 결과로 확인 문장을 만들며 완료 후 추가 모델 호출은 하지 않는다.
- 로컬 토큰은 사용량 화면에 `llm_local`, 비용 0원으로 기록한다. 예전 유료 사용 기록은 보존한다. 환경변수 true, API 키, “온라인 AI로 답해줘”로 무료 전용 정책을 우회할 수 없다.
- 실제 평가와 제한은 `docs/LOCAL_AI_EVALUATION_KO.md`를 참고한다. 모든 자유로운 표현, 실제 마이크 인식률, 영화 수준 자율 수행을 보장하지 않는다.
