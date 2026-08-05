## Refactor Plan: Server Boundary and Quality Baseline

### Current State

ARIA has a capable FastAPI server, desktop voice client, and active iOS client,
but the server is not independently owned at the code boundary. It prepends
`apps/pc-assistant` to `sys.path` and imports the desktop `db` package,
`api_router.py`, configuration, weather, routing, location, planning, and other
modules. A second partial `db` package exists at repository root. This makes
imports dependent on the launch directory and obscures the deployable boundary.

The most important iOS streaming contract has four `unittest` cases, but the
current environment cannot run them without installing declared dependencies.
There is no CI, lint, type-check, or coverage baseline. Large orchestration
functions such as `assistant_service.respond_to_user_text` and
`voice_assistant.main` combine routing, side effects, persistence, and fallback
logic, making safe refactoring difficult.

The working tree also contains intentional documentation/skill changes plus
many tracked files reported as modified only because of line-ending conversion.
Those unrelated paths must not be included in refactoring edits.

### Target State

- A clean checkout can install one declared Python development environment and run the core tests.
- Shared database code has one importable, explicitly named package rather than two ambiguous `db` trees.
- `apps/server` starts without adding `apps/pc-assistant` to `sys.path`.
- The FastAPI router and server-owned business integrations live under the server boundary.
- Desktop-only audio, wake-word, speaker, TTS/STT, and OS adapter code remains in `apps/pc-assistant`.
- High-risk orchestration functions are decomposed behind characterized interfaces without changing user-visible behavior.
- Every phase has recorded verification evidence; performance claims are made only after measurement.

### Affected Files

| File | Change Type | Dependencies |
|------|-------------|--------------|
| `pyproject.toml` | create | Defines install/test/lint configuration before package migration |
| `apps/server/requirements.txt` | modify | Must remain compatible with Docker runtime installation |
| `tests/test_ios_server_contract.py` | modify | Characterizes current iOS streaming behavior before imports move |
| `tests/test_server_startup.py` | create | Protects route registration and server-only startup |
| `tests/test_db_contract.py` | create | Protects SQLite behavior before canonical DB migration |
| `aria_core/__init__.py` | create | New explicit shared package boundary that remains importable by current script entry points |
| `aria_core/db/*` | create | Canonicalizes current `apps/pc-assistant/db/*` behavior one domain at a time |
| `db/*` | deprecate/delete later | Partial duplicate; removed only after all callers migrate |
| `apps/pc-assistant/db/*` | deprecate/delete later | Current canonical implementation; source for characterization and migration |
| `apps/server/bootstrap.py` | modify/delete later | Removed after server no longer imports desktop paths |
| `apps/server/api_router.py` | create | Takes ownership of the shared HTTP API from desktop |
| `apps/pc-assistant/api_router.py` | compatibility then cleanup | PC web remains a caller during transition |
| `apps/server/main.py` | modify | Imports the server-owned router and integrations |
| `apps/server/assistant_service.py` | modify | Migrates imports, then extracts routing/orchestration collaborators |
| `apps/server/agenda_service.py` | modify | Migrates DB, time, weather, and location dependencies |
| `apps/server/planning_service.py` | modify | Migrates planning and DB dependencies |
| `apps/server/runtime.py` | modify | Migrates workers and cache dependencies |
| `apps/server/usage_service.py` | modify | Migrates config and DB dependencies |
| `apps/server/maintenance_service.py` | modify | Migrates location/time dependencies |
| `apps/server/sqlite_backup.py` | modify | Migrates DB/time dependencies |
| `apps/server/docker_entrypoint.py` | modify | Starts server without desktop path injection |
| `apps/server/Dockerfile` | modify | Installs/copies the canonical package |
| `apps/pc-assistant/*.py` import callers | mechanical modify | Switches `db.*` imports to the canonical package |
| PC install/run/PyInstaller files | modify as needed | Ensures the shared package is available in dev and packaged runs |
| `.github/workflows/ci.yml` | create | Runs clean-checkout Python checks without secrets or remote services |
| `tools/benchmark_assistant_routing.py` | create | Measures routing distribution and latency with fixed local fixtures |
| `docs/architecture.md` and `docs/roadmap.md` | modify | Updated only after verified boundary changes |
| `docs/decision_log/*` | create/update | Records each material decision and measured outcome |

### Execution Plan

#### Phase 1: Characterization and Reproducible Baseline

- [x] Add a minimal root Python development/test configuration without changing runtime behavior.
- [x] Separate runtime and development dependencies; constrain only where reproducibility requires it and record the rationale.
- [x] Verify the existing Korean fixtures as UTF-8 and preserve their established contract meaning.
- [x] Add startup tests that assert `/health`, core `/api/*`, and iOS streaming routes are registered.
- [x] Add temporary-SQLite contract tests for memory, events/tasks, chat history, and connection behavior.
- [x] Ensure tests never contact remote Supabase, OpenAI, push services, or physical devices.
- [x] Verify: `python -m compileall -q apps db tests`.
- [x] Verify: `python -m unittest discover -s tests -v`.
- [x] Verify: import the FastAPI app from the repository root while DB contracts use disposable SQLite files.
- [x] Record baseline pass/fail counts and environment; do not describe missing tests as passing.

#### Phase 2: Canonical Shared Package

- [x] Create root `aria_core` as the uniquely named shared package; defer a `src/` layout until all script and PyInstaller entry points install the project package.
- [x] Move the connection abstraction and shared Asia/Seoul clock first, with tested compatibility adapters for existing imports.
- [x] Move the characterized calendar, chat-history, and user-memory domains behind the same compatibility boundary.
- [x] Move DB behavior into `aria_core.db` contract-first, beginning with connection and schema initialization.
- [x] Reconcile the divergent root and desktop `calendar.py`/`connection.py` implementations using tests, not file age.
- [x] Migrate one domain at a time: calendar, sleep/lifelog, memory/chat, routines/shopping, usage/cache.
- [ ] Update server and desktop callers after each domain passes tests. Server callers are complete; desktop callers remain on packaging-safe adapters.
- [x] Keep compatibility adapters only while unmigrated callers exist; label and test them.
- [x] Verify after each domain: unit tests plus a temporary-DB server import smoke test.
- [ ] Final verify: no production import uses ambiguous `from db...`.

#### Phase 3: Server Ownership Cleanup

- [x] Move the HTTP API router to `apps/server/api_router.py` while preserving paths and response shapes; keep the desktop import as a tested compatibility adapter.
- [x] Move shared day, route, wake, and condition policies into explicit `aria_core.planning` and `aria_core.insights` packages with desktop compatibility adapters.
- [ ] Move server-owned weather, route, home-location, planning, reporting, notification, and condition logic under `apps/server` or `aria_core` according to whether it is server-specific or genuinely shared.
- [ ] Change PC web/remote mode into clients of the server-owned contract instead of owners of it.
- [ ] Remove `ensure_pc_assistant_on_path()` from server modules only after the import graph is clean.
- [ ] Remove `apps/server/bootstrap.py` if no supported entry point uses it.
- [ ] Update Docker packaging so the server image contains only declared server/shared dependencies.
- [ ] Verify: server startup/route tests, iOS contract tests, Docker image build, and local health smoke test.
- [ ] Verify: `rg "ensure_pc_assistant_on_path|sys\.path.*pc-assistant" apps/server` returns no production matches.

#### Phase 4: Orchestration Decomposition

- [ ] Add characterization tests for rule, semantic, NLP, cache, GPT, memory-marker, persistence, and error paths.
- [ ] Extract assistant routing decisions from transport/stream formatting and external side effects.
- [ ] Replace repeated lazy imports and broad exception handling with explicit adapters and narrowly scoped failures where behavior is understood.
- [ ] Split the desktop voice loop into session state, audio capture, intent execution, TTS playback, and barge-in coordination without changing device behavior.
- [ ] Preserve fallback behavior for unavailable audio/ML dependencies.
- [ ] Verify server logic locally with fakes; mark physical microphone/speaker verification as pending until run on the target machine.

#### Phase 5: Automation and Measurement

- [x] Add CI configuration for syntax and unit/contract tests on Python 3.11 and 3.12. A hosted run remains pending until the changes are pushed.
- [ ] Add a fixed-fixture routing benchmark that reports rule/semantic/NLP/cache/GPT distribution, error count, and p50/p95 latency.
- [ ] Keep network/model-dependent benchmarks opt-in and label their hardware/model/configuration.
- [ ] Add backup/restore and worker-lifecycle tests that use disposable local data.
- [ ] Do not add or claim coverage, latency, accuracy, token, or cost targets until a baseline has been measured.
- [ ] Verify CI locally where possible and preserve benchmark output used by portfolio claims.

#### Phase 6: Cleanup and Portfolio Evidence

- [ ] Remove compatibility adapters and duplicate DB files only after import searches and tests prove they are unused.
- [ ] Update architecture, roadmap, runbooks, and stale Android claims to match verified behavior.
- [ ] Create or update a Decision Log after every material boundary/technology decision.
- [ ] Produce portfolio cases only from code, tests, measurements, and Git history that can be linked.
- [ ] Separate the user's decisions and implementation understanding from AI-assisted investigation/drafting.
- [ ] Final validation: clean-checkout install, full local test suite, server health/API smoke test, iOS build/device test, and target Mac mini smoke test.

### Rollback Plan

If a phase fails:

1. Stop at the current verification gate; do not continue migrating callers.
2. Revert only files introduced by that phase, preserving the current documentation and unrelated working-tree changes.
3. Keep the previous import path or compatibility adapter until equivalent behavior passes.
4. For DB work, use only disposable test databases; do not modify local runtime DB files or backups.
5. For schema work, add forward-only migrations. Never reverse or rewrite remote database history.
6. Preserve test output and record the failed approach before choosing a replacement.

### Risks

- Import shadowing between root `db` and desktop `db` can make tests pass from one working directory and fail from another; test root, server, and desktop entry contexts.
- Moving schema/connection code may alter SQLite/PostgreSQL behavior; characterize both interfaces and defer remote PostgreSQL access unless explicitly authorized.
- Docker and PyInstaller may omit a new package even when local imports pass; verify both packaging paths separately.
- Splitting orchestration before characterization could silently change routing priority, marker filtering, or persistence; lock these behaviors first.
- Device audio, iOS signing, APNs/FCM, and Mac-specific adapters cannot be fully verified on this Windows machine; report them as pending and request target-device checks when reached.
- The current line-ending-only modifications can pollute diffs; scope every patch and review semantic diffs before committing.
