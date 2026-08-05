# Remove global PC-client path injection from the server

- Date: 2026-08-06
- Status: accepted
- Related: `aria_core/text/stt_corrections.py`, `aria_core/integrations/music.py`, `aria_core/integrations/price.py`, `aria_core/integrations/tapo.py`, `apps/server/assistant_service.py`
- Extends: [shared runtime integrations](2026-08-05-shared-runtime-integrations.md)

## Problem

After the first shared-runtime migration, `assistant_service` still inserted `apps/pc-assistant` at the front of global `sys.path`. It needed four historical top-level modules: STT correction, price lookup, Tapo control, and music control. This made server import resolution depend on a desktop-client directory and allowed unrelated future imports to resolve accidentally from that directory.

## Evidence

- `assistant_service.py` called `ensure_pc_assistant_on_path()` unconditionally before importing STT correction.
- Music, price, and Tapo handlers repeated the same path mutation before dynamic imports.
- `apps/server/bootstrap.py` existed only to insert the PC directory.
- A clean subprocess test was required because the existing test helper deliberately adds the PC directory for compatibility tests.
- Direct execution from the PC working directory exposed the inverse problem: thin adapters could not see the repository-level `aria_core` package unless another module had already modified the path.

## Goal

Make the server import graph explicit and independent of the PC-client directory while preserving existing PC module names and script launch behavior.

## Requirements

- Preserve assistant command return contracts and 56 OpenAPI paths.
- Do not contact Naver, physical Tapo devices, YouTube, or local media processes during verification.
- Preserve STT user-correction storage and historical music authentication/cookie locations.
- Keep PC working-directory imports functional without requiring `PYTHONPATH`.

## Alternatives

1. Keep global path injection and document it as deployment configuration.
2. Copy the four implementations into the server.
3. Give the implementations explicit canonical package names, retain PC adapters, and isolate PC-only repository-path setup inside those adapters.

## Decision

Choose option 3. Portable text policy and optional integrations live under `aria_core`. The server imports them explicitly. PC filenames remain compatibility adapters and use a PC-local `_aria_core_compat.py` helper so legacy scripts can locate the repository package when launched from `apps/pc-assistant`.

Music remains an OS/device integration rather than pure business logic. Its canonical module preserves platform-specific `mpv` IPC and optional packages, but authentication and cookie paths now use explicit environment overrides with the historical PC directory as the fallback.

## Trade-offs

- Server startup no longer mutates `sys.path` or imports from the PC directory.
- One canonical implementation serves server and desktop callers without duplication.
- PC adapters still modify their own process path when executed from the historical working directory; this compatibility behavior is intentionally outside the server.
- `aria_core.integrations.music` contains OS/process-specific behavior, so `aria_core` is now a shared runtime package rather than a strictly pure domain package.
- Optional external integrations remain difficult to verify end to end without credentials, binaries, and devices.

## User Contribution

The user authorized continuation of the staged structural migration after reviewing the remaining scope and asked that the work remain suitable as honest portfolio evidence.

## AI Assistance

AI mapped the remaining imports, drafted the reviewed plan, migrated implementations and callers, added compatibility and clean-startup tests, ran local/container verification, and drafted this record.

## Implementation

- Moved STT correction to `aria_core.text.stt_corrections`.
- Moved price, Tapo, and music integrations to `aria_core.integrations`.
- Replaced every related server dynamic import with an explicit canonical import.
- Deleted `apps/server/bootstrap.py` and removed all server bootstrap calls.
- Added `_aria_core_compat.py` for legacy PC working-directory imports and applied it to root-level canonical adapters.
- Added optional-integration contracts and a clean subprocess server-import contract.

## Verification

- `python -m compileall -q aria_core apps db tests`: passed.
- `python -m unittest discover -s tests -v`: 37 tests passed, up from 31.
- Clean subprocess: server imported with no `apps/pc-assistant` entry in `sys.path`; OpenAPI remained exactly 56 paths.
- PC working-directory smoke with `PYTHONPATH` cleared: legacy init, STT, music, price, Tapo, location, weather, report, and planning module imports passed.
- Docker image `aria-home-ai:no-pc-bootstrap-20260806`: built successfully.
- Clean Docker probe: SQLite initialization, four canonical imports, server import, no PC path entry, and 56 OpenAPI paths passed.
- Live Naver/Tapo/music behavior: Pending; no external request, device control, or media process was executed.
- Performance: Not measured; no performance claim is made.
- Full PyInstaller executable build: Pending.

## Result

The server no longer depends on or globally exposes the PC-client source directory for import resolution. Compatibility is retained at the desktop boundary, and the verified test baseline increased to 37 while the API surface stayed at 56 paths.

## Failed Attempts and Changes

- The first compatibility design assumed repository-root availability because local tests preconfigured both import paths. Reviewing the actual `run-pc-assistant` working directory showed that direct adapters could fail. A PC-local compatibility helper was added and verified with `PYTHONPATH` cleared.

## Remaining Risks

- Real Tapo device switching, Naver price accuracy, YouTube lookup, `mpv` playback, and Windows/macOS IPC are unverified.
- The PC compatibility helper still relies on the current repository layout for source execution. A fully installed package would remove that transitional assumption.
- Music credentials stored only beside an older packaged executable may require `ARIA_PC_ASSISTANT_HOME`, `YTMUSIC_AUTH_PATH`, or `YTMUSIC_COOKIES_PATH` to preserve discovery.
- PyInstaller inputs are statically compatible through the repository root path, but a full executable build has not been run.

## Retrospective

Testing both sides of a compatibility boundary matters. A clean server process proved that the PC path was gone; a clean PC working-directory process proved that removing it from the server had not silently broken legacy desktop launch behavior.
