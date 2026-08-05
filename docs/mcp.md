# ARIA MCP And Tool Boundary

Last reviewed from code: 2026-07-02

현재 레포에는 Model Context Protocol 서버 구현이 들어있지 않다. 이 문서는 앞으로 MCP나 tool layer를 붙일 때 어떤 경계로 설계해야 하는지 정리한 기준 문서다.

## Current State

There is no first-class MCP server in the repo.

Current "tool-like" surfaces are:

- FastAPI endpoints in `apps/server/main.py`.
- Shared `/api/*` router in `apps/pc-assistant/api_router.py`.
- Local OpenAI function-calling tools inside `apps/pc-assistant/voice_assistant.py`.
- Local helper modules such as calendar, memory, weather, route, TTS bridge, and FCM sender.

The server assistant does not currently use MCP. It uses a routing cascade and direct Python handlers.

## Why MCP Might Be Useful

MCP becomes useful if ARIA needs to expose its capabilities to:

- Claude/Codex/desktop agents.
- Other local automations.
- External tool callers.
- A future multi-agent planning layer.
- A safer boundary around local device and personal data operations.

MCP should not replace the internal FastAPI API immediately. It should wrap stable capabilities once boundaries are clear.

## Design Rule

FastAPI remains the product API. MCP is an agent/tool API.

- FastAPI is for mobile, desktop client, server runtime, and normal app behavior.
- MCP is for AI agents that need discoverable tools with schemas.

Do not make mobile or desktop depend on MCP unless there is a clear reason.

## Candidate MCP Server

Proposed location:

```text
apps/server/mcp_server.py
```

or, if it becomes large:

```text
apps/mcp/
  server.py
  tools/
```

It should import server/domain services, not duplicate logic.

## Candidate Tool Groups

### Schedule

- `list_events(user_id, start_date, end_date)`
- `create_event(user_id, title, start_at, end_at, location, description, priority, is_all_day)`
- `update_event(event_id, patch)`
- `delete_event(event_id)`

Backed by:

- `db.calendar`
- Existing `/api/events`

### Tasks

- `list_tasks(user_id, include_completed)`
- `create_task(user_id, title, due_at, description, priority)`
- `complete_task(task_id)`
- `delete_task(task_id)`

Backed by:

- `db.calendar`
- Existing `/api/tasks`

### Alarms

- `list_alarms(user_id)`
- `create_alarm(user_id, trigger_at, title, alarm_type, event_id, task_id)`
- `mark_alarm_triggered(alarm_id)`
- `delete_alarm(alarm_id)`

Backed by:

- `db.calendar`
- Existing `/api/alarms`

### Memory

- `list_memory(user_id, category)`
- `save_memory(user_id, category, key, value, confidence)`
- `forget_memory(user_id, key)`
- `forget_all_memory(user_id)`

Backed by:

- `db.user_memory`
- Existing `/api/memory`

### Briefing And Planning

- `today_agenda(user_id)`
- `today_intelligence(user_id)`
- `today_briefing(user_id)`
- `leave_briefing(user_id)`
- `sleep_briefing(user_id)`
- `replan_day(user_id)`
- `proactive_signals(user_id)`
- `sync_proactive_alarms(user_id)`

Backed by:

- `apps.server.agenda_service`
- `apps.server.planning_service`

### Operations

- `runtime_snapshot()`
- `diagnostics()`
- `list_backups(limit)`
- `create_backup(tag)`
- `usage_dashboard_data(period)`

Backed by:

- `apps.server.runtime`
- `apps.server.maintenance_service`
- `apps.server.sqlite_backup`
- `apps.server.usage_service`

### Capture And Assistant

- `capture_text(user_id, text, source)`
- `assistant_respond(user_id, text, session_id)`

Backed by:

- `/server/capture`
- `respond_to_user_text`

Use caution: these tools can mutate state and may call GPT.

## Tool Safety Policy

Tools should be divided by risk:

- Read-only: list events, list tasks, runtime, diagnostics, weather, briefings.
- Low-risk write: water log, journal entry, capture memo.
- Medium-risk write: create/update task, create/update event, create alarm.
- High-risk/destructive: delete events/tasks/alarms, forget memory, clear history.

Recommended MCP behavior:

- Read-only tools can run freely.
- Low-risk writes require clear user intent.
- Medium-risk writes should return a preview or confirmation requirement when called by autonomous agents.
- High-risk tools should require explicit confirmation outside the model's hidden reasoning.

## Authentication

Current FastAPI server has no full auth model in the inspected code. MCP should not be exposed publicly until auth is designed.

Minimum local-only policy:

- Bind MCP to `127.0.0.1`.
- Require an env token if accessible beyond loopback.
- Log tool calls with user/session/source.
- Never expose raw DB paths or backup files as generic filesystem tools.

Future policy:

- Per-device token.
- Per-user scopes.
- Tool-level permissions.
- Audit log in DB.

## Data Contracts

Use stable schema names that mirror current DB/API fields:

- `user_id`
- `event_id`
- `task_id`
- `alarm_id`
- `title`
- `description`
- `start_at`
- `end_at`
- `due_at`
- `trigger_at`
- `priority`
- `is_all_day`
- `is_completed`
- `category`
- `created_at`
- `updated_at`

Timestamps should be ISO 8601 local time unless a specific API states otherwise. The project currently uses Asia/Seoul local time helpers.

## Relationship To OpenAI Function Calling

The desktop client currently has local OpenAI function-calling tools in `voice_assistant.py`. That path is legacy/fallback in the target architecture.

Preferred direction:

1. Move tool effects to server service functions.
2. Expose the same functions through FastAPI.
3. Optionally expose stable functions through MCP.
4. Keep desktop OpenAI tool calls only for local/offline fallback.

## Relationship To Hidden Prompt Markers

The server GPT fallback uses hidden markers for lightweight save/memory extraction.

MCP should not depend on hidden markers. If an agent explicitly wants to save memory or create a task, it should call structured MCP tools.

Markers remain useful for conversational GPT fallback, especially when the user says "그거 메모해줘" after a free-form answer.

## First MCP Milestone

Implement a local read-only MCP server:

- `today_agenda`
- `list_events`
- `list_tasks`
- `list_alarms`
- `today_intelligence`
- `runtime_snapshot`
- `diagnostics`

Why read-only first:

- Low risk.
- Immediately useful for coding/debugging agents.
- Tests service import boundaries without mutation risk.

## Second MCP Milestone

Add guarded writes:

- `create_task`
- `complete_task`
- `create_event`
- `create_alarm`
- `capture_text`

Each write should return:

- `ok`
- created/updated id
- user-facing summary
- whether proactive sync ran
- any warning or ambiguity

## Third MCP Milestone

Add sensitive operations with explicit confirmation:

- delete event/task/alarm
- forget memory
- clear chat history
- manual backup

## Non-Goals

- Do not replace the mobile API with MCP.
- Do not expose arbitrary Python execution through MCP.
- Do not expose raw local database files.
- Do not let MCP duplicate assistant routing logic.
- Do not create a second scheduler/runtime inside MCP.

## Implementation Checklist

1. Choose MCP library/runtime.
2. Keep server imports going through service modules, not FastAPI request handlers when possible.
3. Define Pydantic-like input/output schemas.
4. Add read-only tools first.
5. Add a local smoke test.
6. Add auth/token policy before network exposure.
7. Document every tool in this file.
8. Add usage/audit logging before broad write tools.
