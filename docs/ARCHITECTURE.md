# Architecture

## Monorepo Layout

- `apps/pc-assistant`: PC-based ARIA engine
- `apps/mobile`: future Android/iOS client
- `docs`: project notes, troubleshooting, architecture docs

## PC Assistant Responsibility

- wake word, STT, GPT orchestration, TTS
- alarm execution and schedule generation
- local DB access and API/web dashboard
- home automation and assistant-side intelligence

## Mobile Responsibility

- show schedules, tasks, alarms, and briefings
- display AI-generated plans made from conversation
- let the user review and edit schedule data
- receive push notifications from the PC assistant/backend

## Integration Direction

- the PC assistant remains the main intelligence/runtime
- the mobile app acts as a client surface, not the main AI engine
- Android and iOS share one mobile app codebase when possible
- platform-specific assets stay under `apps/mobile/android` and `apps/mobile/ios`

## Related Docs

- `docs/SERVER_SPLIT.md`: ??? ????? ?? ??
- `docs/DESKTOP_VOICE_CLIENT_STRATEGY.md`: ?? ?? ?????? ???? ?? ?? ??
