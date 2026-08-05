# ARIA Decisions

Last reviewed from code: 2026-07-02

이 문서는 "왜 이렇게 만들었는가"를 남기는 결정 기록이다. 새 기능을 넣을 때 아래 결정과 충돌하면 먼저 이 파일을 갱신한다.

## D1. Server Is The Brain

Decision: Assistant reasoning, GPT fallback, schedule/task/alarm mutation, memory, history, planning, diagnostics, and background runtime belong in `apps/server`.

Why:

- 24/7 Mac mini server can own persistent state.
- Desktop and mobile clients stay thin.
- GPT policy, cost control, and memory behavior are centralized.
- Mobile and desktop get consistent answers.

Consequence:

- New business logic should default to server.
- `apps/pc-assistant` local logic is legacy/fallback unless the feature is truly audio/device-specific.

## D2. Desktop Client Is Ears, Mouth, And Device Glue

Decision: `apps/pc-assistant` should be treated conceptually as a cross-platform desktop voice client, not a Windows-only app.

It owns:

- Wake word detection.
- Microphone/VAD capture.
- Speaker identification.
- Local STT/TTS playback.
- Barge-in and audio interruption.
- OS-specific adapters.
- Server request/response bridge.

Why:

- Audio devices, wake word, and interruption are host concerns.
- macOS and Windows should share product voice UX with thin platform adapters.
- Server should not need direct microphone/speaker access except through a host bridge.

## D3. Keep Mac mini As First-Class Home Runtime

Decision: The practical production target is a Mac mini running the server continuously, with optional host TTS bridge for speaker output.

Why:

- Stable always-on home server.
- Can run Docker, background scheduler, backups, and TTS bridge.
- Avoids relying on a laptop or mobile device for automation.

Consequence:

- `/server/runtime`, watchdog, backups, and diagnostics are important product features, not just dev tools.

## D4. GPT Is Last, Not First

Decision: User input flows through cheap deterministic paths before GPT.

Current cascade:

1. STT correction and normalization.
2. Day-plan detector.
3. Pending place/route context.
4. Regex rules.
5. Semantic router for known handlers.
6. NLP parser for CRUD.
7. QA cache.
8. GPT fallback.

Why:

- Daily assistant use is latency and cost sensitive.
- Schedule/task/alarm operations need predictable behavior.
- Short STT mistakes should not automatically become GPT calls.

Consequence:

- Add rules or NLP handlers for repeated operational intents.
- Use GPT for ambiguity, general conversation, or high-level planning support.

## D5. Hidden Markers Beat Tool Calling For Lightweight Memory

Decision: General GPT fallback can return hidden HTML-like markers:

```text
<!-- SAVE:title|item1,item2,item3 -->
<!-- MEMORY:category|key|value -->
```

The server strips markers before showing the answer and persists the structured data.

Why:

- Natural answer text remains natural.
- Implementation is model-agnostic and simple.
- It avoids forcing every answer into JSON/function-call mode.

Risks:

- Marker hallucination.
- Parsing fragility.
- Hidden state tied to `session_id` or user.

Mitigation:

- Only parse known marker patterns.
- Keep categories constrained.
- Continue moving high-risk writes to explicit NLP/server handlers.

## D6. SQL Wrapper Over ORM For Now

Decision: Use raw SQL with a small dialect wrapper (`Q`) instead of adopting an ORM.

Why:

- Existing code is simple CRUD with known queries.
- SQLite and PostgreSQL compatibility is handled by placeholder conversion.
- Lower dependency and migration overhead.

Consequence:

- Be careful with schema drift.
- Prefer DB helper functions over ad hoc SQL in endpoint code.
- A real migration tool is a future roadmap item.

## D7. SQLite Default, PostgreSQL Migration Ready

Decision: SQLite remains the default/local DB, while PostgreSQL is supported through `DATABASE_URL` and Docker compose override.

Why:

- SQLite is easy for local desktop/server development.
- PostgreSQL is better for durable Mac mini/server operation and future multi-device use.
- The project is in an incremental migration phase.

Consequence:

- All DB code must remain compatible with both when practical.
- SQLite backup helper is disabled when PostgreSQL is active.
- PostgreSQL backup runs as a separate container in the compose override.

## D8. `/api/*` Is CRUD, `/server/*` Is Intelligence And Operations

Decision:

- `/api/*`: app-facing CRUD and simple data snapshots.
- `/server/*`: assistant, planning, briefings, runtime, maintenance, weather, home context.

Why:

- Mobile screens need stable CRUD-like endpoints.
- Intelligence endpoints can evolve separately.
- Operational server endpoints should not be mixed with app CRUD.

Consequence:

- Add schedule/task/alarm primitives under `/api/*`.
- Add reasoning, summaries, or background controls under `/server/*`.

## D9. Mobile Is Companion, Not Heavy Reasoner

Decision: Android and iOS clients call server APIs and should not own heavy AI logic.

Why:

- Mobile availability, battery, permissions, and model cost are worse for always-on reasoning.
- Server has the complete memory/history/context.
- Companion UX should focus on review, correction, capture, and notifications.

Consequence:

- Add mobile-specific screens by extending server APIs rather than duplicating logic.

## D10. ARIA Naming

Decision: Keep `ARIA` as product and assistant identity.

Observed meaning:

- Assistant name: `ARIA`.
- Korean wake name: `아리아`.
- Full name in config: `AI Resident Intelligence Assistant`.

Why:

- Easy Korean/English wake phrase.
- Softer than direct JARVIS branding while preserving personal assistant feel.
- Works as app name, package identity, env prefix, and prompt identity.

## D11. Remote Server Mode Is The Preferred Desktop Direction

Decision: `USE_REMOTE_SERVER=true` is the preferred architecture for the desktop client.

Why:

- Server centralizes reasoning and data.
- Client can run without `OPENAI_API_KEY` when local STT/TTS are enabled.
- Consistent behavior across desktop and mobile.

Consequence:

- Local GPT/function-call path can remain as fallback but should not receive major new business logic.

## D12. Runtime Health Is Part Of The Product

Decision: The server exposes runtime status, maintenance diagnostics, usage dashboard, and backup endpoints.

Why:

- A home AI is only useful if it runs reliably without constant manual care.
- Alarm worker/proactive scheduler/watchdog failures need visibility.
- GPT/STT/TTS cost needs tracking.

Consequence:

- New long-running services should register visible state in `/server/runtime` or diagnostics.

## D13. Platform-Specific Code Should Be Thin

Decision: macOS/Windows differences should be handled in adapters, not separate product clients.

Examples:

- Beep/acknowledgement sound.
- Audio device resolution.
- Startup/launchd/Windows startup registration.
- Local playback backend.
- Host OS metadata.

Consequence:

- Prefer refactoring `desktop_platform.py` and nearby adapters over forking `voice_assistant.py`.

## D14. Docs Should Describe Current State And Direction Separately

Decision: When documenting this repo, distinguish "current implementation" from "target architecture".

Why:

- The codebase is mid-migration from PC assistant logic to server.
- Some modules are mounted through `sys.path` intentionally.
- Over-clean docs would mislead future agents.

Consequence:

- Architecture docs should mention structural debt plainly.
