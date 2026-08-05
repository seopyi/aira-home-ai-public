# ARIA Home AI Architecture

Last reviewed from code: 2026-08-05

이 문서는 현재 레포의 실제 코드 기준 구조를 한 번에 파악하기 위한 기준 문서다. README보다 코드가 우선이며, 현재 방향은 `apps/pc-assistant`에 남아 있는 비즈니스 로직을 점진적으로 `apps/server`로 옮기는 것이다.

## One Line

ARIA는 `Mac mini server + cross-platform desktop voice client + mobile companion app` 구조의 개인 생활 AI 비서다.

- `apps/server`: 중앙 두뇌. FastAPI, 인텐트 라우팅, DB, 브리핑, 프로액티브 알람, GPT fallback, 운영/백업.
- `apps/pc-assistant`: 데스크톱 음성 클라이언트. 웨이크워드, 마이크, VAD, STT/TTS, barge-in, 화자 식별, 로컬 장치 glue.
- `apps/mobile`: 모바일 companion. 일정/할 일/알람/브리핑/대화/기억 확인과 빠른 입력.
- `aria_core/db`: 현재 공유 DB 구현과 스키마의 단일 기준. SQLite/PostgreSQL 겸용 추상화.
- `apps/pc-assistant/db` 및 루트 `db`: 기존 실행 경로를 위한 임시 호환 어댑터.

## Repository Map

```text
apps/
  server/
    main.py                 FastAPI app, lifecycle, /server/* endpoints
    assistant_service.py    text assistant router and GPT fallback
    runtime.py              alarm worker, proactive scheduler, watchdog
    planning_service.py     day intelligence, departure/sleep/replan signals
    agenda_service.py       today snapshot and briefing text
    api_router.py           canonical /api/* CRUD/mobile API router
    maintenance_service.py  diagnostics
    sqlite_backup.py        SQLite backup helper
    nlp/                    rule/semantic/parser NLP stack

  pc-assistant/
    voice_assistant.py      desktop voice loop
    wake_word_listener.py   background wake phrase detector
    remote_server_client.py server bridge used by desktop client
    api_router.py           compatibility import for the server-owned router
    db/                     calendar, memory, cache, usage, lifelog, history
    local_stt.py            local faster-whisper path
    local_tts.py            local TTS path
    voice_profiles.py       multi-speaker enrollment/identification
    alarm_worker.py         pending alarm loop and TTS/push delivery

aria_core/
  time_utils.py             shared Asia/Seoul clock
  db/                       canonical DB domains, connection, and schema
  planning/                 shared day, route, and wake planning policies
  insights/                 shared condition scoring and future life insights

  mobile/
    android/                Kotlin/Compose Android client
    ios/                    SwiftUI iOS client

db/
  *.py                      compatibility adapters to aria_core.db

docs/
  architecture.md           this file
  decisions.md              architectural decisions and tradeoffs
  mcp.md                    future tool/MCP boundary
  prompts.md                assistant prompt and routing policy
  roadmap.md                migration and product roadmap
```

## Runtime Topology

```text
User voice
  -> desktop wake word listener
  -> desktop VAD recording
  -> speaker identification, optional
  -> STT, local or OpenAI
  -> desktop normalizer
  -> server /server/assistant/respond when USE_REMOTE_SERVER=true
  -> server routing cascade
  -> DB mutation or GPT fallback
  -> server response payload
  -> desktop TTS, local or OpenAI
```

```text
Mobile app
  -> FastAPI /api/* for CRUD and snapshots
  -> /server/assistant/respond for text chat
  -> /server/briefing/* and /server/planning/* for intelligence
  -> server DB
```

```text
Server boot
  -> apps.server.main.lifespan
  -> runtime.start_runtime_services()
  -> optional alarm worker
  -> QA embedding backfill
  -> semantic router warmup
  -> proactive scheduler
  -> watchdog
```

## Server

Main entry point: `apps/server/main.py`.

The server is a FastAPI app named `ARIA Server`. It includes two API surfaces:

- Native server APIs under `/server/*`.
- Shared app APIs under `/api/*`, mounted from `apps/pc-assistant/api_router.py` through `ensure_pc_assistant_on_path()`.

Key endpoints:

- `GET /`, `GET /health`: service and runtime health.
- `GET /capabilities`, `GET /topology`: responsibility boundary metadata.
- `GET /server/runtime`: alarm/proactive/watchdog status.
- `POST /server/assistant/respond`: non-streaming assistant response.
- `POST /server/assistant/stream`: SSE streaming response, mostly useful for GPT paths.
- `GET /server/agenda/today`: today schedule snapshot.
- `GET /server/planning/today`: day intelligence and signals.
- `GET /server/planning/replan`: replan summary plus intelligence.
- `GET /server/location/home`: stored home location.
- `GET /server/weather`: weather report by hours ahead and optional address.
- `GET /server/briefing/today`, `/leave`, `/sleep`: briefing text plus context.
- `GET /server/proactive/signals`: current proactive signals.
- `POST /server/proactive/sync`: create proactive alarms from current signals.
- `GET /server/chat/history`: recent chat history.
- `POST /server/capture`: mobile text capture, direct NLP if confident, memo otherwise.
- `GET /server/maintenance/*`: backup and diagnostics endpoints.
- `GET /server/admin/usage`, `/server/admin/usage.json`: usage dashboard.

## Assistant Routing

Main function: `apps/server/assistant_service.py::respond_to_user_text`.

Routing order:

1. Normalize STT/domain text with `correct_stt_text`.
2. Resolve pronouns from session context, e.g. "그거".
3. Split simple multi-intent utterances and process each part.
4. Detect day planning with `is_day_plan()`.
5. Resolve pending route/place confirmation.
6. Handle route time queries and client actions.
7. Match fast regex rules in `_match_rule()`.
8. Route through semantic router for natural variants of supported intents.
9. Parse through NLP parser for event/task/reminder/memo/context CRUD.
10. Use QA cache for similar previous GPT answers.
11. Call GPT as final fallback.
12. Parse hidden `SAVE` and `MEMORY` markers.
13. Save chat history and QA cache.

Important property: GPT is deliberately late in the cascade. Most schedule/task/alarm paths should be deterministic or local NLP before paying GPT latency/cost.

Response shape from `/server/assistant/respond` commonly includes:

- `handled`: whether the request was processed.
- `intent`: route label such as `nlp_task_add`, `sem_today_briefing`, `general_chat`.
- `answer`: user-facing text.
- `mutated`: whether data changed.
- `checked_at`: timestamp.
- `history_used`: supplied or loaded context size.
- `session_id`: caller session.
- `post_sync`: optional proactive alarm sync result after mutations.
- `client_action`: optional client-side action, currently route URLs.

## NLP Stack

Server NLP lives in `apps/server/nlp`.

- `intent_classifier.py`: enum and keyword/classifier fallback.
- `training_data.py`: examples for intent matching/training.
- `parser.py`: main parse result assembly.
- `entity_extractor.py`: date/time/title/entity extraction.
- `date_parser.py`: Korean date/time parsing.
- `semantic_router.py`: sentence-transformer semantic intent router.
- `model_trainer.py`, `model.pkl`: local model tooling/artifact.
- `stt_corrector.py`, `tokenizer.py`: normalization helpers.

The semantic router is warmed on server startup in a background thread. It is used only for known safe server handlers, not arbitrary DB writes.

## Shared App API

`apps/server/api_router.py` owns `/api/*` and is mounted by both:

- `apps/server/main.py`
- `apps/pc-assistant/web_app.py`, through a compatibility import

Important groups:

- Events: `GET/POST /api/events`, `PATCH/DELETE /api/events/{id}`.
- Tasks: `GET/POST /api/tasks`, `PATCH /api/tasks/{id}/done`, `DELETE /api/tasks/{id}`.
- Alarms: `GET/POST /api/alarms`, `PATCH /api/alarms/{id}/triggered`, `DELETE /api/alarms/{id}`.
- Sleep: `GET /api/sleep`, `GET /api/sleep/stats`.
- Condition: `GET /api/condition/today`.
- Lifelog: exercise, meal, journal, summary.
- Health: weight and water logging.
- Today: `GET /api/today`, a compact home snapshot.
- Device: FCM token registration and test push.
- Chat: daily/recent history and stats.
- Reports: weekly/monthly report text.
- Memory: list/delete/delete all long-term memory.

## Database

Current DB design is SQL-first, not ORM-first.

Canonical connection abstraction:

- `aria_core/db/connection.py`

It uses:

- `DATABASE_URL` beginning with `postgresql://` or `postgres://` -> psycopg2 PostgreSQL.
- Otherwise SQLite via environment `DB_PATH`; legacy desktop configuration is a
  fallback when the environment value is absent.
- `Q(sql)` converts SQLite `?` placeholders to PostgreSQL `%s`.

Core schema source:

- `aria_core/db/schema.sql`

The root `db` and `apps/pc-assistant/db` packages contain compatibility
adapters only while legacy desktop callers are migrated.

Main tables:

- `users`
- `events`
- `tasks`
- `alarms`
- `sleep_logs`
- `weight_logs`
- `water_logs`
- `exercise_logs`
- `meal_logs`
- `journal_entries`
- `lifelog_highlights`
- `routine_patterns`
- `chat_history`
- `device_tokens`
- `api_usage_logs`
- `sync_sources`

Additional tables are created dynamically by modules:

- `qa_cache` in `aria_core/db/qa_cache.py`
- `user_memory` in `aria_core/db/user_memory.py`

The current design keeps SQLite as local/default and PostgreSQL as Docker/Mac mini migration target.

## Desktop Voice Client

Main entry point: `apps/pc-assistant/voice_assistant.py`.

Primary responsibilities:

- Load `.env` and runtime config from `config.py`.
- Optionally connect to remote server when `USE_REMOTE_SERVER=true`.
- Start proactive/local trigger threads when enabled.
- Load voice profiles and identify speaker.
- Start wake word listener.
- Record command audio using VAD.
- Run STT, local or OpenAI.
- Normalize recognized text.
- Send to server or run local GPT/tool path.
- Stream TTS sentence-by-sentence.
- Detect barge-in during TTS and stop playback.
- Persist chat history.

Important local modules:

- `wake_word_listener.py`: detects `아리아`, `아리아야`, `hey aria`, etc.
- `remote_server_client.py`: typed-ish urllib bridge to server endpoints.
- `voice_profiles.py`: multi-user voice enrollment and identification.
- `audio_input.py`: device selection and sample rate handling.
- `desktop_platform.py`: OS-specific beep/console behavior.
- `local_stt.py`, `local_tts.py`: local speech paths.

Remote mode is the preferred direction. Local mode remains useful for offline/dev fallback but duplicates some server brain logic.

## Mobile Clients

Android:

- Main activity: `apps/mobile/android/app/src/main/java/ai/aria/mobile/MainActivity.kt`
- App shell: `ui/AriaApp.kt`
- DI/settings: `di/AppContainer.kt`
- Screens: `ui/screens/*`
- ViewModels: `ui/viewmodel/*`

Android is an early, currently deferred prototype. Its UI shell, screens, and
ViewModels are present, but `data/remote/AriaApi.kt` and
`data/AriaRepository.kt` are missing from Git. Those are handwritten source
files rather than generated build outputs, so a clean checkout does not compile
the client. The endpoint list below represents the intended prototype contract,
not a currently verified supported client:

- `/health`
- `/api/today`
- `/api/events`
- `/api/tasks`
- `/api/alarms`
- `/api/sleep`
- `/api/sleep/stats`
- `/api/condition/today`
- `/api/health/water`
- `/server/briefing/today`
- `/server/briefing/leave`
- `/server/briefing/sleep`
- `/server/assistant/respond`

iOS:

- App: `AiraHomeAIApp.swift`
- API client: `AriaAPI.swift`
- Settings: `AppSettings.swift`
- State: `AriaViewModel.swift`
- Screens: `HomeView`, `DayView`, `ScheduleView`, `InsightView`, `MemoryView`, `BriefingView`, `CaptureView`, `SettingsView`.

iOS has a broader API client and includes:

- `/server/assistant/stream`
- `/server/capture`
- `/server/planning/today`
- `/api/report/weekly`
- `/api/memory`
- `/api/chat/history/recent`
- `/api/device/register`

## Background Runtime

`apps/server/runtime.py` owns long-running server threads:

- Alarm worker: optional, enabled by `ARIA_SERVER_RUN_ALARM_WORKER`.
- Proactive scheduler: enabled by default via `ARIA_SERVER_RUN_PROACTIVE_SCHEDULER`.
- Watchdog: enabled by default via `ARIA_SERVER_ENABLE_WATCHDOG`.
- QA embedding backfill.
- Semantic router warmup.

Runtime state is exposed through `/server/runtime` and `/health`.

Alarm delivery path:

- `alarm_worker.py` polls pending alarms.
- TTS can go through the Mac mini host bridge via `ARIA_TTS_BRIDGE_URL`.
- Push notifications can go through FCM sender paths.

## Deployment

Local server:

```bash
python -m uvicorn apps.server.main:app --reload
```

Desktop voice client:

```bash
cd apps/pc-assistant
python voice_assistant.py
```

PC local web app:

```bash
cd apps/pc-assistant
python -m uvicorn web_app:app --reload
```

Docker SQLite server:

```bash
docker compose up -d --build
```

Docker PostgreSQL mode:

```bash
docker compose -f compose.yaml -f compose.postgres.example.yaml up -d --build
```

Mac mini host TTS bridge:

```bash
./run-mac-tts-bridge.sh
```

## Configuration

Important environment variables:

- `OPENAI_API_KEY`: GPT/Whisper/TTS when remote or API-backed features need it.
- `GPT_MODEL`: default client model.
- `ARIA_SERVER_CHAT_MODEL`: server chat override.
- `ARIA_SERVER_URL`: desktop/mobile target server URL.
- `USE_REMOTE_SERVER`: desktop delegates assistant logic to server.
- `USE_LOCAL_STT`: desktop uses local faster-whisper.
- `USE_LOCAL_TTS`: desktop uses local TTS.
- `DB_PATH`: SQLite database path.
- `DATABASE_URL`: PostgreSQL connection string.
- `ARIA_SERVER_RUN_ALARM_WORKER`: run alarm worker in server process.
- `ARIA_SERVER_RUN_PROACTIVE_SCHEDULER`: run proactive scheduler.
- `ARIA_SERVER_ENABLE_WATCHDOG`: run watchdog.
- `ARIA_TTS_BRIDGE_URL`: server-to-host TTS bridge.
- `ARIA_TTS_BRIDGE_TOKEN`: bridge auth token.
- `KMA_API_KEY`, `KMA_NX`, `KMA_NY`: weather.
- `HOME_ADDRESS`: default home context.

## Ownership Boundaries

Server owns:

- Intent routing and assistant policy.
- GPT calls and prompt assembly.
- Schedule/task/alarm/memory/history data.
- Weather, route, home context, planning.
- Proactive alarms and background runtime.
- Backup, diagnostics, usage dashboard.

Shared core owns:

- Database contracts and schema.
- Deterministic day-block scheduling, route-time fallback, and wake-time policy.
- Condition-score calculation consumed by server and legacy desktop entry paths.

Desktop voice client owns:

- Wake word.
- Microphone capture.
- Local STT/TTS selection and playback.
- Barge-in.
- Speaker identification.
- OS/device-specific automation.
- Server bridge and reconnect UX.

Mobile owns:

- Viewing and editing user data.
- Text capture when voice is unavailable.
- Push token registration.
- Companion UX, not heavy reasoning.

## Known Structural Debt

- `apps/server` imports `apps/pc-assistant` modules through `sys.path`. This is intentional during migration but should be cleaned up.
- Day, route, wake, and condition implementations have moved to `aria_core`; the
  desktop filenames remain compatibility adapters until packaging migration.
- Root `db` and `apps/pc-assistant/db` remain as compatibility import paths;
  desktop callers and packaging must move before these adapters can be removed.
- Desktop local GPT/tool path still duplicates some server responsibility.
- Some Korean source comments/docs appear mojibake in the current shell output. Keep new docs UTF-8 and use `docs/UTF8_WORKFLOW.md` before bulk normalization.
- The server-owned `api_router.py` still has a legacy React Native header even
  though Android, iOS, PC web, and server use the contract.
- Mobile Android and iOS API coverage differs.

## Adding A Feature

Use this default path:

1. Decide owner: server, desktop voice client, or mobile.
2. If it changes data or reasoning, implement on server first.
3. Add deterministic rule/NLP handler before GPT fallback.
4. Add or reuse DB function in the shared DB layer.
5. Expose `/server/*` for intelligence or `/api/*` for CRUD.
6. Update mobile/desktop clients as thin consumers.
7. Add docs in `decisions.md` if the boundary changes.
