# Start canonical shared code in a root aria_core package

## Problem

The server reaches shared code by inserting `apps/pc-assistant` into `sys.path`.
Database connection implementations existed in both root `db` and
`apps/pc-assistant/db`, and the desktop implementation also depended on a
top-level desktop `time_utils` module. The same import could therefore resolve
to different code depending on the working directory.

## Evidence

- A file comparison showed two different `db/connection.py` implementations.
- Server modules call `ensure_pc_assistant_on_path()` before importing `db`.
- PC scripts are commonly launched with `apps/pc-assistant` as their working directory.
- PyInstaller currently sets only the PC directory in `pathex` and does not install a root project package.
- A root-directory smoke test failed after the first connection move because the canonical module still imported desktop `time_utils`.

## Goal

Establish one explicit implementation location for genuinely shared runtime code
without breaking current server, desktop script, or future PyInstaller entry paths.

## Requirements

- Preserve existing `from db.connection ...` and `from time_utils ...` callers during migration.
- Make root and PC working-directory imports resolve to the same implementation.
- Preserve Asia/Seoul timestamp behavior.
- Avoid database access beyond disposable SQLite tests.

## Alternatives

1. Make the partial root `db` package canonical immediately.
2. Create an install-only `src/aria_core` package and update every launcher first.
3. Create a root `aria_core` package and keep narrow compatibility adapters while callers migrate.

## Decision

Choose option 3. `aria_core` is unambiguous and importable from the repository
root without packaging work. Move the DB implementations, schema, and shared
time utilities into that package. Both legacy DB paths re-export the canonical
functions, while the desktop compatibility package temporarily exposes the
repository root for current script entry points.

A `src/` layout remains a possible later improvement after development scripts,
Docker, and PyInstaller all install the project package consistently.

## Trade-offs

- There is now one connection implementation instead of divergent copies.
- Existing callers keep working during the staged migration.
- Temporary compatibility modules and one localized `sys.path` adjustment remain.
- Root layout is less isolated than a packaged `src/` layout.
- Server DB imports now name the canonical package directly.
- Desktop production callers still use compatibility imports, so the adapters
  cannot be removed yet.

## User Contribution

The user authorized comprehensive incremental refactoring and requested that
technical choices and trade-offs be retained as portfolio evidence.

## AI Assistance

AI compared duplicate implementations, inspected entry points and PyInstaller
configuration, selected the smallest migration unit, implemented adapters, and
ran root/desktop/server import smoke checks.

## Implementation

- Created `aria_core` and `aria_core.db`.
- Moved connection, calendar, chat history, user memory, lifelog, sleep,
  routines, shopping, QA cache, memory search, usage, and user-pattern
  implementations under `aria_core/db`.
- Moved the canonical schema to `aria_core/db/schema.sql`.
- Moved the shared Asia/Seoul clock to `aria_core/time_utils.py`.
- Replaced corresponding legacy root/desktop DB files and desktop time utilities with compatibility imports.
- Changed `init_db.py` to read the current configuration value when invoked.
- Updated every server DB caller to import `aria_core.db` explicitly.
- Added an environment-first SQLite path resolver so server and container DB
  connections no longer require the desktop `config` module; desktop defaults
  remain a compatibility fallback.
- Updated Docker and PyInstaller inputs so packaged runtimes include the
  canonical package and schema.
- Added contract assertions for the legacy adapters and disposable-database
  behavior across the migrated domains.

## Verification

- `python -m compileall -q aria_core apps db tests`: passed.
- `python -m unittest discover -s tests -v`: 26 tests passed locally after the
  later planning and path-decoupling slices.
- Root smoke: DB functions resolved to `aria_core`; timezone was `Asia/Seoul`.
- PC-directory smoke: compatibility imports resolved to the same canonical
  functions; timezone was `Asia/Seoul`.
- Server import/OpenAPI smoke reported 56 registered paths.
- A locally built server image imported `aria_core.db.calendar` and registered
  the same 56 paths without contacting remote services.
- A clean container probe opened SQLite from `DB_PATH` and imported server usage
  and backup modules without first adding the desktop directory to `sys.path`.

## Result

All current DB domains, schema initialization, and shared time behavior now have
one implementation and remain accessible from the verified entry contexts.
Server DB imports no longer depend on an ambiguous `db` package. This completes
the canonical DB implementation slice, but not the wider server boundary
refactor.

## Failed Attempts and Changes

The first desktop compatibility adapter calculated the repository root with
`parents[2]`, which resolved to `apps` and caused `ModuleNotFoundError` for
`aria_core`. The PC working-directory smoke test caught it; `parents[3]` was the
correct boundary.

When the new SQLite path resolver was added, the two explicit connection
compatibility adapters initially omitted it from their public exports. Test
discovery caught the missing compatibility surface; both adapters now expose
the canonical function.

After connection moved, the root smoke exposed its remaining dependency on the
desktop-only import name `time_utils`. Moving that pure shared clock into
`aria_core` removed the hidden dependency.

Contract tests also exposed two pre-existing reliability defects. Shopping
items repeated within one request bypassed the duplicate guard because the
in-memory set was not updated after insertion. User-pattern query helpers did
not close connections, which prevented temporary SQLite files from being
cleaned up on Windows. Both defects were fixed and retained as regression tests.

Two concurrent Docker build attempts raced while assigning the same temporary
tag. The completed image was inspected and its imports were verified; future
verification uses a unique tag to avoid confusing a tagging race with a source
or image failure.

## Remaining Risks

- Desktop callers still enter through compatibility adapters; they need a
  packaging-safe direct-import migration before those adapters can be removed.
- `apps/server` still prepends the desktop path for non-DB modules and owns
  neither its API router nor all business integrations.
- `aria_core.db.usage_log` retains a transitional fallback to desktop `config`
  so existing `.env` loading behavior is preserved.
- The Docker image path has been locally verified, but the PyInstaller spec has
  only been updated statically; a full desktop executable build remains pending.
- PostgreSQL behavior has not been verified because remote database access was
  intentionally excluded. SQLite contracts are the current evidence.

## Retrospective

Working-directory smoke tests caught failures that the unit suite alone missed.
A safe package migration must verify every supported entry context, not only
imports from the repository root.
