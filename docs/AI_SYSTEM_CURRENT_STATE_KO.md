# ARIA AI 시스템 현재 구조와 기능

> 기준일: 2026-07-14  
> 주요 코드: `apps/server`, `apps/pc-assistant`  
> 목적: AI 관련 작업 전에 필요한 파일과 호출 흐름만 읽어 토큰과 탐색 시간을 줄인다.

## 1. 가장 먼저 읽을 요약

- AI 판단의 중심은 `apps/server` FastAPI 서버다.
- PC assistant는 마이크, 웨이크워드, STT, 화자 식별, TTS, 로컬 디바이스 동작을 담당하는 클라이언트다.
- iOS는 텍스트/SSE와 조회 API를 소비하며 자체 모델 추론은 하지 않는다.
- 서버는 룰 → 시맨틱 라우터 → NLP 파서 → Q&A 캐시 → OpenAI fallback 순으로 가능한 한 GPT 호출을 피한다.
- 일정/할 일/알람/수면/라이프로그/기억/대화/사용량 DB 구현은 아직 `apps/pc-assistant` 아래에 있고, 서버가 bootstrap으로 해당 경로를 import한다.
- 즉, 논리적 주인은 서버지만 물리적 공유 모듈은 PC 폴더에 남아 있는 과도기 구조다.
- 서버 시작 시 시맨틱 임베딩 워밍업, Q&A 임베딩 backfill, 프로액티브 스케줄러, watchdog, 선택적 알람 worker가 백그라운드로 실행된다.

## 2. 최소 읽기 순서

작업 종류별로 다음 파일만 먼저 읽는다.

| 작업 | 먼저 읽을 파일 |
|---|---|
| 서버 API 추가/변경 | `apps/server/main.py`, 필요 시 `apps/pc-assistant/api_router.py` |
| 사용자 발화 처리 | `apps/server/assistant_service.py` |
| 일정/할 일 NLP | `apps/server/nlp/parser.py`, `entity_extractor.py`, `date_parser.py` |
| 자연어 표현 확장 | `apps/server/nlp/semantic_router.py`, `training_data.py` |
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
  ├─ 화자 식별                       ├─ OpenAI fallback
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

- 룰/NLP/캐시로 처리되면 완성 답을 단일 `delta` 이벤트로 보낸다.
- GPT fallback은 일반 대화 선행 호출 없이 OpenAI 스트림을 한 번 받아 여러 `delta` 이벤트로 전달한다.
- 종료는 `data: [DONE]`이다.
- iOS는 JSON의 `delta`만 누적한다.
- PC assistant는 별도 `get_gpt_response_streaming` 경로에서 문장 단위 TTS 콜백을 사용하며, 중앙 서버 사용 설정 시 먼저 원격 `/server/assistant/respond`를 시도한다.

`stream_assistant_response()`는 `_skip_general_chat=True`로 룰/NLP fast path만 확인한다. GPT 경로의 `MEMORY`/`SAVE` HTML 마커는 청크가 나뉘어도 SSE 사용자 화면에 노출되지 않도록 상태 기반 필터를 거친다.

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
- 유사 질문은 OpenAI 호출 없이 재사용한다.
- 시작 시 기존 행의 임베딩을 backfill한다.
- sentence-transformers 사용 불가 시 TF-IDF fallback이 있다.

### 프롬프트/문맥 제한

- 서버는 최근 대화 일부만 GPT에 전달한다.
- PC 음성 모드는 `VOICE_SYSTEM_PROMPT`를 사용하고, 일정 관련 질문일 때만 캘린더 문맥을 추가한다.
- PC는 질문 키워드에 맞춰 tool 목록을 선택한다.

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
  → 중앙 서버 우선 또는 로컬 응답 경로
  → 문장 단위 스트리밍 응답
  → TTS 합성 및 스피커 재생
  → 대화/사용량/화자 프로필 갱신
```

### STT

- 기본 로컬 `faster-whisper`, 설정에 따라 OpenAI Whisper API fallback.
- 녹음은 16kHz mono를 기본으로 하고 VAD/침묵 종료를 사용한다.
- `audio_enhancement.py`에서 전처리하고 `stt_corrections.py`/도메인 정규화에서 흔한 오류를 보정한다.
- STT 호출과 오디오 길이를 사용량 로그에 남긴다.

### 화자 식별

- `voice_profiles.py`가 resemblyzer GE2E 임베딩을 사용한다.
- 여러 사용자 프로필과 프로필당 임베딩 pool을 관리한다.
- 가족/관계 목소리 등록 트리거 후 여러 안내 문장을 녹음한다.
- 식별 성공 음성으로 프로필을 점진 강화한다.
- `voice_verifier.py`는 legacy 단일 사용자 검증 경로다.

### TTS

- 기본 로컬 edge-tts, 설정에 따라 OpenAI TTS.
- Mac TTS bridge가 구성되면 서버/다른 클라이언트에서 macOS 음성을 사용할 수 있다.
- PC가 최종 오디오 재생을 소유한다.

## 11. 데이터 저장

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
