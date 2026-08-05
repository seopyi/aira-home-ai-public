# Move shared runtime integrations out of the PC client

- Date: 2026-08-05
- Status: accepted
- Related: `aria_core/location.py`, `aria_core/weather.py`, `aria_core/notifications/fcm.py`, `aria_core/reports/weekly.py`, `aria_core/db/bootstrap.py`, `aria_core/alarms/worker.py`
- Extends: [canonical core package](2026-08-05-canonical-core-package.md), [shared planning and insights](2026-08-05-shared-planning-and-insights.md)

## Problem

Server location, weather, push, report, alarm, and database-startup flows still imported top-level modules from `apps/pc-assistant`. Several implementations were portable or server-facing, but their historical location forced server callers and Docker startup to rely on PC path injection and desktop configuration names.

## Evidence

- Server modules imported `home_location`, `weather_client`, `fcm_sender`, `weekly_report`, `alarm_worker`, and `init_db` after modifying `sys.path`.
- Location and weather read desktop `config` and `app_runtime` at import time.
- Weekly reports queried shared data but imported an unused desktop `DB_PATH` and legacy `db` names.
- FCM stored device tokens through the legacy DB import path.
- Alarm polling mixed shared DB state transitions and server bridge/push delivery with PC-only local TTS and morning scripts.
- The first Docker probe exposed one residual `place_resolver -> app_runtime` dependency that local tests did not reveal.

## Goal

Give shared runtime integrations a canonical owner that the server and Docker image can import without first adding the PC directory, while retaining existing PC import names and entry points.

## Requirements

- Preserve public function names and existing server API routes.
- Keep PC scripts working through compatibility adapters.
- Avoid real Kakao, KMA, Firebase, OpenAI, or audio calls during verification.
- Preserve repeated SQLite initialization.
- Do not claim live push, weather accuracy, PostgreSQL, performance, or PyInstaller results without evidence.

## Alternatives

1. Copy the modules into `apps/server`, creating duplicate implementations.
2. Keep the PC modules canonical and continue path injection.
3. Move shared behavior to `aria_core`, use environment-first runtime configuration, and retain PC adapters.

## Decision

Choose option 3. Location, weather, reports, FCM, DB bootstrap, and alarm polling now have canonical modules under `aria_core`. Server callers import those modules directly. The original PC filenames re-export canonical APIs.

Alarm delivery uses a transitional boundary: bridge, push, message construction, and DB state remain server-safe; PC morning-script, local TTS, and smart-alarm integrations are loaded lazily when that runtime is present. This preserves compatibility without making the canonical module import the PC client at startup.

## Trade-offs

- Six server runtime domains now have explicit shared ownership and one implementation.
- Environment-first paths remove desktop configuration imports from these canonical startup paths.
- Compatibility adapters and lazy PC delivery hooks remain temporary complexity.
- `assistant_service` still injects the PC path for separate music, Tapo, price, STT-correction, and other device integrations. Therefore complete server-to-PC decoupling is not claimed.
- Alarm integration tests cover message construction and disabled bridge behavior, not the complete infinite polling/escalation matrix.

## User Contribution

The user identified the six next migration targets, confirmed that the work should support an honest portfolio story, and authorized execution after reviewing the refactor plan.

## AI Assistance

AI inspected the import graph, wrote the staged plan, moved canonical implementations, retained adapters, added contract tests, diagnosed the Docker-only residual path dependency, and drafted this evidence record.

## Implementation

- Added canonical location/weather modules and shared runtime path helpers.
- Added canonical notification, report, DB-bootstrap, and alarm packages.
- Replaced server imports for the six target domains and other pure time/path calls.
- Kept the six original PC modules as compatibility adapters and CLI entry points where applicable.
- Removed unnecessary PC bootstrap calls from server main, API router, planning, agenda, maintenance, place, Docker startup, runtime, and routine scheduler modules.
- Added shared-runtime contracts for adapter identity, coordinate conversion, repeated DB bootstrap, FCM token persistence, alarm message construction, disabled bridge behavior, and exact OpenAPI path count.

## Verification

- `python -m compileall -q aria_core apps db tests`: passed using the repository virtual environment.
- `python -m unittest discover -s tests -v`: 31 tests passed, up from the previously recorded 26.
- OpenAPI contract: exactly 56 paths.
- Docker image `aria-home-ai:shared-runtime-20260805`: built successfully.
- Clean container probe with `/tmp/aria-contract.db`: canonical DB initialization, location, weather, report, FCM, and alarm imports passed before any PC path was present; FCM token persistence passed; server import retained 56 OpenAPI paths.
- External-service accuracy/delivery: Not measured.
- Performance: Not measured; no performance improvement is claimed.

## Result

The six selected runtime domains now have canonical shared implementations and compatible desktop import paths. The server no longer needs PC path injection for those domains. The test suite increased to 31 passing contracts and the Docker/OpenAPI baseline remained stable.

## Failed Attempts and Changes

- Initial local verification invoked the Windows Store `python.exe` alias and failed with an access error. The repository `.venv` interpreter was used instead.
- The first new SQLite test left its inspection connection open, which Windows detected during temporary-directory cleanup. The test now closes the connection explicitly.
- The first container probe failed because `place_resolver` still imported PC `app_runtime` for its data path. Replacing that import with `aria_core.runtime_config.data_dir` made the rebuilt probe pass.

## Remaining Risks

- Complete removal of `apps/server/bootstrap.py` was completed by the follow-up decision: [remove global PC-client path injection](2026-08-06-remove-server-pc-path-bootstrap.md).
- Live Kakao/KMA/Firebase behavior, PostgreSQL initialization, and full PyInstaller executable builds remain pending.
- Import-time environment constants remain in parts of the integrations; long-running processes that mutate environment variables after import will not see new values.
- The PostgreSQL bootstrap retains simplistic semicolon splitting and broad recovery behavior; replacing it with a migration tool is a separate decision.

## Retrospective

Container probes are important boundary tests: the local suite included the PC directory on `sys.path` for compatibility and therefore could not expose the final `app_runtime` import. Testing canonical modules before adding that path found the hidden dependency.
