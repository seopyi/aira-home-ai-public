## Refactor Plan: Remove the server PC-path bootstrap

### Current State

The six shared runtime domains migrated in the previous slice no longer need `apps/pc-assistant` on `sys.path`. One unconditional call remains in `apps/server/assistant_service.py` because it imports `stt_corrections` at module load, and several command handlers dynamically import `music_player`, `tapo_controller`, and `price_checker`. The same helper is repeated before some dynamic calls. This means server startup still mutates the global import path and can accidentally resolve future top-level imports from the desktop client.

The four remaining dependencies have different characteristics:

- STT correction is portable text policy plus a user-correction JSON path.
- Price checking is a portable Naver HTTP integration.
- Tapo control is a network device integration with optional third-party clients and environment configuration.
- Music control is OS/process-specific (`mpv`, `yt-dlp`, IPC sockets/named pipes) but is called by both server commands and the desktop client.

### Target State

The server starts and registers all routes without inserting `apps/pc-assistant` into `sys.path`. Canonical import names explicitly identify text policy and optional integrations. Existing PC module names remain compatibility adapters, and desktop resource paths for music authentication/cookies and STT user corrections remain configurable and backward compatible.

`apps/server/bootstrap.py` is removed only after repository and container checks prove there are no callers. Optional integrations must fail gracefully when credentials, Python packages, executables, or physical devices are unavailable.

### Affected Files

| File | Change Type | Dependencies |
|------|-------------|--------------|
| `aria_core/text/stt_corrections.py` | create | Shared runtime data-path helper |
| `aria_core/integrations/price.py` | create | Naver credentials and mocked HTTP |
| `aria_core/integrations/tapo.py` | create | Optional Tapo client and environment configuration |
| `aria_core/integrations/music.py` | create | `mpv`, `yt-dlp`, optional `ytmusicapi`, OS IPC, configurable desktop assets |
| `apps/pc-assistant/stt_corrections.py` | modify | Compatibility re-export |
| `apps/pc-assistant/price_checker.py` | modify | Compatibility re-export |
| `apps/pc-assistant/tapo_controller.py` | modify | Compatibility re-export |
| `apps/pc-assistant/music_player.py` | modify | Compatibility re-export |
| `apps/server/assistant_service.py` | modify | Direct canonical imports and removal of bootstrap calls |
| `apps/server/bootstrap.py` | delete if unused | Blocked by final import-graph and Docker checks |
| `tests/test_optional_integrations_contract.py` | create | Adapter identity, graceful unavailability, mocked I/O, no process/device access |
| `tests/test_server_startup.py`, `tests/test_support.py` | modify | Assert server startup without PC path; keep separate desktop adapter smoke setup |
| `apps/pc-assistant/voice_assistant.spec` | modify if required | Canonical packages and legacy music asset paths |
| Architecture and decision records | modify/create | Verified boundary, remaining device-runtime risks |

### Execution Plan

#### Phase 1: Types and Interfaces

- [ ] Characterize public functions used by server and desktop callers: STT correction, price configuration/result shape, Tapo availability/control, and music `(success, message)` results.
- [ ] Define environment-first paths for STT corrections and music auth/cookie assets, preserving the current PC data locations as compatibility defaults.
- [ ] Add tests that prohibit network, subprocess, device, and real IPC access.
- [ ] Verify: focused tests pass against legacy behavior or identify only expected missing canonical imports.

#### Phase 2: Portable Policies and Network Integrations

- [ ] Move STT correction to `aria_core.text` and use `aria_core.runtime_config.data_dir`.
- [ ] Move price and Tapo implementations to explicit `aria_core.integrations` modules with lazy optional dependencies.
- [ ] Convert original PC modules to compatibility adapters and update server imports.
- [ ] Verify: adapter identity, correction fixtures, mocked price response, and Tapo unconfigured behavior.

#### Phase 3: Device Music Integration

- [ ] Move music control behind `aria_core.integrations.music` while retaining OS-specific implementation and return contracts.
- [ ] Resolve auth/cookie paths from explicit environment variables or compatibility PC locations instead of canonical module `__file__`.
- [ ] Replace all assistant music imports with the canonical module and keep the PC filename as an adapter.
- [ ] Verify: mocked search/subprocess/IPC behavior; no actual music process is started.

#### Phase 4: Bootstrap Removal and Verification

- [ ] Remove all `ensure_pc_assistant_on_path()` calls and the bootstrap import from server code.
- [ ] Search server and canonical packages for unresolved top-level desktop imports.
- [ ] Delete `apps/server/bootstrap.py` only when no caller remains.
- [ ] Separate test helpers so server-startup contracts do not pre-add the PC path, while desktop compatibility tests can still add it explicitly.
- [ ] Verify: `python -m compileall -q aria_core apps db tests`; full unit discovery; exact 56 OpenAPI paths; server import with a guard that rejects PC-path insertion.
- [ ] Rebuild the server Docker image and verify startup, SQLite bootstrap, optional integration imports, and 56 OpenAPI paths with no PC path present.
- [ ] Statistically verify PyInstaller inputs; report a full executable build as pending unless actually run.
- [ ] Use `engineering-decision-log` to update/cross-link the prior runtime record with measured results and honest remaining risks.

### Rollback Plan

If something fails:

1. Restore only the affected server handler to its last verified canonical/legacy boundary; do not reset the dirty working tree.
2. Keep each PC compatibility adapter in place so desktop launchers can return to the previous implementation path independently.
3. If music asset discovery changes behavior, restore the historical PC asset path as the first fallback while retaining the explicit environment override.
4. If Docker exposes another hidden import, retain `bootstrap.py` temporarily and migrate the newly identified dependency as a separate narrow slice before deletion.

### Risks

- Moving music code can change where `ytmusic_auth.json` and `ytmusic_cookies.txt` are found; explicit compatibility fallbacks and mocked path tests are required.
- Tapo control touches physical devices. Only availability and mocked calls can be verified without authorization and hardware; live switching must not be claimed.
- Naver price results are external and credential-dependent. Request construction/parsing can be tested, but live accuracy is pending.
- Current tests globally add the PC directory, which can hide server coupling. Server-startup verification must run in a clean subprocess/container or use a path guard.
- The dirty worktree contains earlier migration changes; all edits and rollback actions must remain narrow.
