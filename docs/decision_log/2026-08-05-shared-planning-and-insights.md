# Extract shared planning and condition policies from the desktop client

## Problem

The server imported day planning, route estimates, wake recommendations, and
condition scoring by adding `apps/pc-assistant` to `sys.path`. These modules
contain application policy used by both server and desktop flows, not microphone,
audio, or OS-specific behavior. Their location made the server appear to depend
on a desktop device even when the logic itself was portable.

## Evidence

- `assistant_service.py` imported `day_planner`, `route_calculator`, and
  `wake_planner` as top-level desktop modules.
- `planning_service.py` imported route and condition policies the same way.
- Route calculation has no external module dependency.
- Wake and day planning depend on the shared calendar contract; condition
  scoring depends on calendar and sleep contracts.
- `condition_score.py` imported `DB_PATH` but never used it, creating unnecessary
  configuration coupling.

## Goal

Give portable planning and insight policies an explicit shared owner while
preserving current desktop script and packaging entry points.

## Requirements

- Preserve route defaults, conflict handling, wake calculations, and condition
  score bounds.
- Do not call GPT, external route services, weather services, or remote databases
  during verification.
- Keep existing desktop import names operational until direct package imports are
  safe in every launcher and PyInstaller build.

## Alternatives

1. Move all policies under `apps/server`, forcing desktop local mode to depend on
   a server application package.
2. Copy the implementations into the server and accept duplication.
3. Move portable policies to `aria_core` and retain narrow desktop adapters.

## Decision

Choose option 3. Day, route, and wake policies live in `aria_core.planning`;
condition scoring lives in `aria_core.insights`. Server callers import those
packages directly. Legacy desktop module names re-export the canonical
functions.

## Trade-offs

- Shared behavior now has one implementation and explicit imports.
- The server removes four categories of top-level desktop imports without
  coupling portable logic to FastAPI.
- Compatibility adapters and the root path available to desktop scripts remain
  temporary complexity.
- Home location, weather, reports, notifications, DB initialization, and alarm
  runtime still keep the wider server-to-desktop bootstrap alive.

## User Contribution

The user requested continued structural improvement specifically to create
honest, evidence-backed portfolio material and authorized incremental
refactoring under the existing plan.

## AI Assistance

AI mapped the import graph, classified portable policy versus device-specific
code, migrated implementations and callers, added characterization contracts,
and performed local and container verification.

## Implementation

- Added `aria_core/planning/day.py`, `route.py`, and `wake.py`.
- Added `aria_core/insights/condition.py`.
- Converted the four original desktop modules into compatibility imports.
- Replaced server imports with explicit canonical paths.
- Removed desktop configuration coupling from server usage accounting by using
  `aria_core.model_config`.

## Verification

- Compilation passed for `aria_core`, `apps`, `db`, and `tests`.
- The local suite increased from 19 to 25 passing tests for this slice; the
  subsequent DB-path contract brought the current suite to 26.
- Tests cover route defaults, departure calculation, event-conflict movement,
  earliest-event wake calculation, condition bounds, and adapter identity.
- A fresh Docker image initialized an ephemeral SQLite database, imported the
  new packages, produced the expected 30-minute route default, and retained 56
  OpenAPI paths.
- Performance impact: Not measured; no performance improvement is claimed.

## Result

Planning and condition policies now have one shared implementation independent
of desktop audio/device ownership. Six additional contract tests protect the
migration and server API registration remains unchanged.

## Failed Attempts and Changes

The first new planning test referenced an assumed `isolated_db` helper. The
repository helper is named `temporary_sqlite_database`; test discovery caught
the mismatch before implementation verification, and the import was corrected.

## Remaining Risks

- GPT-backed day-plan parsing is not exercised with a live model; deterministic
  scheduling is the verified portion.
- Keyword-heavy Korean routing text needs dedicated UTF-8 fixtures before
  claims about language accuracy.
- PyInstaller has not been rebuilt after adding the planning and insights
  packages.
- PostgreSQL, iOS, and target Mac mini behavior remain pending.

## Retrospective

Ownership should follow the nature of the code, not its historical directory.
Moving portable policy to a shared core avoids both server-to-device coupling
and a second copy of the same business rules.
