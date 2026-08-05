## Refactor Plan: Remove the remaining server dependency on PC-assistant modules

### Current State

The new `aria_core` package owns database, time, planning, and condition-scoring implementations, while legacy root and PC import paths remain compatibility adapters. The server still calls `ensure_pc_assistant_on_path()` because location, weather, push delivery, reports, alarm execution, and database initialization are implemented as top-level modules under `apps/pc-assistant`.

The remaining coupling is not uniform:

- `home_location.py` combines portable location/geocoding policy with desktop `config` and `app_runtime` path resolution.
- `weather_client.py` is portable HTTP/parsing logic but reads desktop configuration and imports the desktop location name.
- `fcm_sender.py` is a server-capable Firebase integration used by server API and scheduler code, but it is historically owned by the PC directory.
- `weekly_report.py` is report policy over shared DB contracts, with a desktop-only CLI/TTS tail and an unused/config-coupled `DB_PATH` import.
- `alarm_worker.py` combines server polling and alarm state transitions with PC-only TTS, morning-script, smart-alarm, and local OpenAI behavior.
- `init_db.py` owns shared schema bootstrap but imports desktop `config` and `app_runtime`; Docker entrypoint imports it through the injected PC path.

The working tree already contains extensive uncommitted migration work. All changes in this plan must be additive or narrowly scoped; unrelated formatting and user edits must be preserved.

### Target State

The server imports all shared/runtime dependencies through explicit repository packages and can start, initialize SQLite, serve all existing routes, run report/push operations, and start its alarm loop without adding `apps/pc-assistant` to `sys.path`.

- Canonical location and weather implementations live under `aria_core` with environment/path inputs resolved without desktop configuration.
- Canonical report generation and Firebase notification behavior live under `aria_core` and depend on `aria_core.db` contracts.
- Canonical DB bootstrap lives under `aria_core.db` and accepts or resolves its database/schema paths explicitly.
- Alarm polling/state-transition logic has a server-safe canonical implementation with delivery dependencies injected or isolated; PC-specific audio/smart-wake behavior stays in a PC adapter.
- Existing PC module names remain compatibility adapters, preserving scripts and PyInstaller entry points.
- Existing API shapes and the 56-path OpenAPI surface remain unchanged.

### Affected Files

| File | Change Type | Dependencies |
|------|-------------|--------------|
| `aria_core/location.py` or `aria_core/location/*` | create | Environment/path contract; blocks weather and server place imports |
| `aria_core/weather.py` or `aria_core/weather/*` | create | Canonical location and time utilities; blocks server weather imports |
| `aria_core/notifications/fcm.py` | create | Firebase optional dependency and canonical DB connection |
| `aria_core/reports/weekly.py` | create | Canonical DB report queries and time utilities |
| `aria_core/db/bootstrap.py` | create | Canonical schema and connection/path resolution |
| `aria_core/alarms/worker.py` | create | Calendar DB contract, clock, delivery interfaces |
| `apps/pc-assistant/home_location.py` | modify | Compatibility re-export plus desktop defaults/path configuration |
| `apps/pc-assistant/weather_client.py` | modify | Compatibility re-export |
| `apps/pc-assistant/fcm_sender.py` | modify | Compatibility re-export |
| `apps/pc-assistant/weekly_report.py` | modify | Compatibility re-export; retain CLI/TTS wrapper |
| `apps/pc-assistant/init_db.py` | modify | Compatibility/CLI wrapper around canonical bootstrap |
| `apps/pc-assistant/alarm_worker.py` | modify | PC delivery adapter and compatible `run_loop` entry point |
| `apps/server/main.py`, `agenda_service.py`, `assistant_service.py`, `maintenance_service.py`, `planning_service.py`, `place_resolver.py` | modify | Direct canonical location/weather imports |
| `apps/server/api_router.py`, `routine_scheduler.py` | modify | Direct canonical report/FCM imports |
| `apps/server/docker_entrypoint.py` | modify | Direct canonical DB bootstrap import |
| `apps/server/runtime.py` | modify | Direct server-safe alarm worker import; removal of PC-path dependency when no other caller needs it |
| `apps/server/bootstrap.py` and remaining server callers | modify/cleanup | Remove path injection only after an import-graph check proves it unused |
| `apps/server/Dockerfile`, `apps/server/requirements.txt`, `apps/pc-assistant/voice_assistant.spec` | modify if required | Package canonical modules and optional runtime dependencies |
| `tests/test_location_weather_contract.py` | create | Pure parsing/path/config and adapter identity contracts |
| `tests/test_notifications_reports_contract.py` | create | Disposable SQLite and mocked Firebase contracts |
| `tests/test_db_bootstrap_contract.py` | create | Repeated SQLite initialization and explicit path behavior |
| `tests/test_alarm_worker_contract.py` | create | Polling/state transition with fake delivery and no real sleep/network/audio |
| `tests/test_server_startup.py` and support helpers | modify | Assert server imports without PC path and preserve route count |
| Related architecture/decision records | modify/create | Record verified final boundary and trade-offs after implementation |

Exact package file granularity will be chosen in Phase 1 from the smallest coherent public surfaces; compatibility function names and signatures are the contract.

### Execution Plan

#### Phase 1: Contracts and dependency boundaries

- [ ] Inventory each public symbol used by server and PC callers and add characterization tests for return shapes, function identity through adapters, environment/path resolution, and failure fallbacks.
- [ ] Define explicit configuration/path inputs for home-location storage, Kakao/KMA credentials, Firebase credentials, and DB bootstrap without importing desktop `config` or `app_runtime` from canonical modules.
- [ ] Define an alarm delivery boundary covering TTS bridge, local audio, push, morning wake-up, and state updates so tests can use fakes.
- [ ] Verify: run the new focused contract tests against the current implementation and record which tests intentionally fail only because canonical imports do not exist yet.

#### Phase 2: Location and weather implementation

- [ ] Move location value types, coordinate conversion, Kakao lookup, saved-home persistence, and lookup policy into `aria_core`; make storage location and defaults environment-first and injectable.
- [ ] Move KMA request/parsing/summary logic into `aria_core`, importing canonical location and `aria_core.time_utils` directly.
- [ ] Replace server location/weather imports with canonical imports and narrow the two PC modules to compatibility adapters.
- [ ] Verify: focused location/weather tests, mocked HTTP tests, root import smoke, and PC-working-directory adapter smoke.

#### Phase 3: Reports, notifications, and DB bootstrap

- [ ] Move weekly/monthly report generation into a canonical report module using `aria_core.db`; retain CLI/TTS behavior only in the PC wrapper.
- [ ] Move Firebase token persistence and push delivery into a canonical notification module with lazy optional Firebase initialization and canonical DB imports.
- [ ] Move schema bootstrap into `aria_core.db.bootstrap`, accepting an explicit DB path where appropriate and using the canonical schema; preserve repeated-run behavior and both SQLite/PostgreSQL branches without claiming untested PostgreSQL correctness.
- [ ] Update server API, schedulers, and Docker entrypoint to canonical imports; retain PC compatibility exports.
- [ ] Verify: disposable SQLite report/token/bootstrap contracts, mocked Firebase delivery tests, repeated initialization, and import tests with desktop modules unavailable.

#### Phase 4: Alarm worker separation

- [ ] Extract alarm polling, message selection, retry/escalation state transitions, and timing into the canonical alarm worker.
- [ ] Provide server-safe delivery implementations for bridge/push behavior without importing PC-only modules; keep local speaker, smart wake-up, and morning-script integrations in the PC adapter.
- [ ] Preserve `run_loop(poll_interval=10)` compatibility while adding a single-iteration/test seam to avoid real sleeps and external services.
- [ ] Update `apps/server/runtime.py` to import the canonical server worker directly.
- [ ] Verify: deterministic fake-clock/fake-delivery tests for ordinary, departure, sleep, wake, follow-up, success, and retry cases; runtime thread smoke with no network/audio.

#### Phase 5: Server boundary cleanup and full verification

- [ ] Search every `apps/server` import and remove `ensure_pc_assistant_on_path()` only where no remaining top-level PC import exists; delete or retain `bootstrap.py` based on verified callers rather than assumption.
- [ ] Update Docker/PyInstaller package inputs and architecture/roadmap documentation.
- [ ] Run `python -m compileall -q aria_core apps db tests`.
- [ ] Run `python -m unittest discover -s tests -v` and require all current 26 tests plus new contracts to pass.
- [ ] Import the server with a guard that rejects imports resolved from `apps/pc-assistant`, then assert exactly 56 OpenAPI paths.
- [ ] Build/run the server Docker image with no PC path configuration and verify SQLite connection, repeated DB initialization, backup, usage, location/weather import, report import, FCM import, and alarm runtime import without external calls.
- [ ] Perform PC-root and `apps/pc-assistant` working-directory smoke tests; statically verify the PyInstaller spec, and clearly report if a full executable build is not run.
- [ ] Search existing decision records, then update the related boundary record or add one material decision record through `engineering-decision-log` with only measured/verified claims.

### Rollback Plan

If a phase fails:

1. Keep the existing PC implementation or adapter functional and revert only the server caller for that domain to the last verified import boundary; do not reset the dirty working tree.
2. Migrate one domain at a time (location/weather, reports/FCM/bootstrap, alarms), so a failed later domain does not invalidate earlier verified canonical modules.
3. For alarm regressions, restore `apps/server/runtime.py` to the previous runner while retaining characterization tests and the extracted pure message/state helpers for a later attempt.
4. For Docker or packaging regressions, keep canonical source imports but restore the last verified Docker/spec inclusion settings, then diagnose package-data and optional-dependency resolution separately.

### Risks

- `alarm_worker` currently mixes server and device responsibilities; preserving every wake/audio behavior while removing server imports requires explicit delivery boundaries and the widest test matrix in this refactor.
- Environment variables are read at module import time in several current modules. Tests and multi-runtime behavior can become order-dependent unless canonical configuration is resolved lazily or passed explicitly.
- Firebase is optional and credential-dependent. Verification must mock SDK calls and test graceful unavailability; it cannot claim real push delivery without credentials/device evidence.
- Kakao and KMA are network services. Parsing and request construction can be verified with fixtures/mocks, but live accuracy and availability are outside offline verification.
- PostgreSQL bootstrap uses simplistic statement splitting and broad error recovery. Preserve behavior during this boundary move and record it as debt; changing migration strategy would be a separate material refactor.
- The dirty worktree contains many unrelated line-ending and documentation changes. Patches must be narrow, and no cleanup/reset operation should be used.
- Full removal of server bootstrap is conditional on a final import-graph scan; hidden PC dependencies may require a smaller additional adapter slice.
