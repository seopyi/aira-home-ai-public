# ARIA Roadmap

Last reviewed from code: 2026-08-05

이 로드맵은 "지금 코드가 어디에 있고, 다음에 무엇을 옮기면 구조가 좋아지는가"를 기준으로 정리한다.

## North Star

ARIA는 사용자가 직접 모든 것을 기록하는 앱이 아니라, 사용자의 하루를 자동으로 기억하고 사용자가 대화, 확인, 수정, 브리핑으로 관리하는 개인 생활 AI다.

Target architecture:

```text
Mac mini server
  owns reasoning, data, automation, runtime, backups

Desktop voice client
  owns wake word, mic, speaker, STT/TTS, speaker ID, device glue

Mobile app
  owns review, capture, correction, notifications, companion UX
```

## Current State

Done or mostly present:

- FastAPI central server in `apps/server`.
- `/server/assistant/respond` and `/server/assistant/stream`.
- Shared `/api/*` app router.
- Events/tasks/alarms/sleep/lifelog/memory/chat/usage DB modules.
- SQLite default with PostgreSQL support.
- Docker server and PostgreSQL compose override.
- Runtime services: alarm worker, proactive scheduler, watchdog.
- Today agenda, planning intelligence, briefings.
- Desktop wake word, VAD, STT/TTS, barge-in, speaker identification.
- iOS companion client; an Android Compose UI prototype is present but deferred.
- Mac mini TTS bridge.
- Usage dashboard and backup tooling.

In progress / structural debt:

- Server still imports `apps/pc-assistant` modules via `sys.path`.
- DB implementations and schema are canonical in `aria_core.db`; root and
  desktop compatibility import paths remain until desktop packaging migration.
- Day, route, wake, and condition policies are canonical in `aria_core`; other
  location, weather, notification, report, and runtime modules still sit under
  the desktop tree.
- Desktop local GPT path duplicates some server brain logic.
- Android is not a supported client: its handwritten API and repository data layer is missing from Git.
- No full auth model.
- No first-class migration tool.
- No MCP server yet.

## Phase 1. Documentation And Boundary Lock

Goal: Make future work converge instead of adding more duplicate paths.

Tasks:

- Keep `docs/architecture.md` current.
- Record boundary changes in `docs/decisions.md`.
- Treat `/api/*` as CRUD and `/server/*` as intelligence/operations.
- Document prompt behavior in `docs/prompts.md`.
- Keep `docs/mcp.md` as future tool boundary.

Exit criteria:

- A new agent can identify where to add server, desktop, and mobile features.
- New business logic defaults to server.

## Phase 2. Server Ownership Cleanup

Goal: Remove the awkward server-to-PC import dependency.

Tasks:

- [x] Move shared DB implementations and schema to the canonical `aria_core.db` package.
- [x] Move `api_router.py` into `apps/server` and retain a desktop compatibility import.
- Move server-owned modules out of `apps/pc-assistant`:
  - `weather_client.py`
  - `route_calculator.py`
  - `home_location.py`
  - `wake_planner.py`
  - `day_planner.py`
  - `weekly_report.py`
  - `fcm_sender.py`
  - server-used parts of `condition_score.py`
- [x] Move genuinely shared day, route, wake, and condition policies to
  `aria_core` instead of duplicating them under the server.
- Keep desktop-only modules in `apps/pc-assistant`:
  - wake word
  - audio input
  - local STT/TTS
  - voice profiles
  - OS adapters

Exit criteria:

- `apps/server` no longer needs to prepend `apps/pc-assistant` to `sys.path` for core server behavior.
- Desktop remote mode still works.
- Mobile APIs still work.

## Phase 3. Database And Migration Hardening

Goal: Make data reliable enough for always-on home use.

Tasks:

- [x] Choose `aria_core/db/schema.sql` as the canonical schema source.
- Add migration tooling instead of ad hoc schema init.
- Normalize SQLite/PostgreSQL schema differences.
- Add migration tests for SQLite -> PostgreSQL.
- Add backup restore documentation.
- Decide retention for chat history, usage logs, and memory.
- Add indexes for common mobile/server queries if needed.

Exit criteria:

- New schema changes are versioned.
- PostgreSQL setup can be verified by one command.
- Backups have a tested restore path.

## Phase 4. Assistant Reliability

Goal: Reduce wrong actions and reduce GPT cost.

Tasks:

- Add focused tests for `respond_to_user_text`.
- Test routing order: rule, semantic, NLP, cache, GPT.
- Add regression cases for Korean date/time parsing.
- Track GPT fallback rate and latency.
- Add confidence/preview policy for destructive changes.
- Improve session handling for "그거", pending route confirmations, and saveable lists.
- Make server prompt canonical and desktop prompt fallback-only.

Exit criteria:

- Common schedule/task/alarm commands work without GPT.
- Ambiguous delete/update flows ask for clarification.
- GPT usage is observable and controlled.

## Phase 5. Desktop Voice Client Refactor

Goal: Make `apps/pc-assistant` a clean cross-platform voice endpoint.

Tasks:

- Split `voice_assistant.py` into smaller modules:
  - app bootstrap
  - wake loop
  - recording/VAD
  - STT
  - speaker ID
  - server bridge
  - TTS playback
  - barge-in
- Expand `desktop_platform.py` into thin OS adapters.
- Keep remote mode as primary.
- Remove or freeze local business logic where server replacement exists.
- Add Mac mini launchd instructions and Windows startup instructions.

Exit criteria:

- One shared desktop voice client works on macOS and Windows.
- OS differences live in adapters.
- Server owns assistant decisions.

## Phase 6. Mobile Companion Maturity

Goal: Make mobile the main review/correction surface.

Tasks:

- Align Android and iOS API coverage.
- Add server URL/user settings parity.
- Add capture flow parity.
- Add memory management parity.
- Add schedule/task/alarm editing polish.
- Add push notification UX for proactive alarms.
- Add offline/error states that do not feel broken.

Exit criteria:

- Mobile can view, correct, and capture the day without voice.
- Mobile does not duplicate server reasoning.

## Phase 7. Security And Multi-Device

Goal: Make the system safer beyond a trusted LAN/dev setup.

Tasks:

- Add auth for server APIs.
- Add per-device tokens.
- Add user/session model beyond `default`.
- Scope mobile tokens by user.
- Audit state-changing calls.
- Protect backup and diagnostics endpoints.
- Review sensitive memory deletion/export.

Exit criteria:

- Server can be exposed through a tunnel/domain with controlled access.
- Device registration and user identity are explicit.

## Phase 8. MCP / Agent Tooling

Goal: Let local/AI agents inspect and operate ARIA safely.

Tasks:

- Implement read-only MCP tools first.
- Add guarded write tools.
- Add audit logging.
- Keep MCP wrapping server services, not duplicating logic.
- Add local-only bind or token auth.

Exit criteria:

- Agents can read today's state and diagnostics safely.
- Writes require explicit user intent or confirmation.

## Phase 9. Product Intelligence

Goal: Move from CRUD assistant to proactive life companion.

Ideas:

- Better day conflict resolution.
- Weekly/monthly insight cards.
- Sleep and wake recommendations with confidence.
- Departure preparation from weather/route/context.
- Repeating routine detection.
- "What changed today?" summaries.
- Smart capture cleanup: convert captured memos into tasks/events after confirmation.

Exit criteria:

- ARIA catches useful things before the user asks.
- User can see why ARIA made a suggestion.

## Phase 10. Observability And Quality

Goal: Keep always-on behavior understandable.

Tasks:

- Add structured logs for assistant routing.
- Add p95 latency and GPT fallback rate.
- Add alarm delivery status.
- Add TTS bridge health checks.
- Add mobile API smoke tests.
- Add Docker health checks beyond `/health`.
- Add a single "doctor" command/script.

Exit criteria:

- A failure can be diagnosed from one dashboard or one command.

## Near-Term Priority List

Recommended next work:

1. Move server-owned imports out of `apps/pc-assistant`.
2. Add tests around `respond_to_user_text`.
3. Canonicalize DB package and schema.
4. Make remote desktop mode the default documented path.
5. Align Android/iOS API clients.
6. Add basic auth/token before exposing server outside LAN.
7. Implement read-only MCP only after boundaries settle.

## Do Not Do Yet

- Do not build a separate macOS voice client from scratch.
- Do not move heavy reasoning into mobile.
- Do not add new GPT-first handlers for simple CRUD.
- Do not expose MCP or server admin endpoints publicly without auth.
- Do not refactor all legacy code at once; migrate by boundary.

## Success Metrics

Engineering:

- GPT fallback rate decreases for operational commands.
- Server imports no longer depend on `apps/pc-assistant` path hacks.
- Mobile and desktop use the same server behavior.
- Background runtime can be diagnosed quickly.

Product:

- User can ask, view, correct, and be reminded with low friction.
- ARIA feels like it remembers the day without requiring manual logging.
- Voice and mobile complement each other rather than duplicating work.
