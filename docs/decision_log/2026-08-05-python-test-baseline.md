# Establish a local Python contract-test baseline before refactoring

## Problem

The server-to-desktop boundary is about to change across many files, but the
repository had only four iOS/server `unittest` cases and no reproducible local
test environment. The default machine Python was 3.14 while the production
Docker images use Python 3.11, and the server dependencies were not installed.
This made environment failures indistinguishable from product regressions.

## Evidence

- Default interpreter: Python 3.14.3 with FastAPI, dotenv, OpenAI, and psycopg2 absent.
- Python 3.12.7 was already available and is closer to the Python 3.11 Docker runtime.
- With the original server requirements installed, the original suite ran four tests: two passed and two errored.
- Both errors came from string-based patches resolving `db.qa_cache` before that submodule was attached to the package.
- Server code imports NumPy-backed semantic routing and QA cache modules, but `numpy` was absent from `apps/server/requirements.txt`.

## Goal

Create a deterministic, offline safety net that protects current API, streaming,
memory, and SQLite behavior before changing package ownership or imports.

## Requirements

- Run on Python 3.11 or 3.12 without credentials.
- Never contact OpenAI, Supabase/PostgreSQL, push services, or physical devices.
- Use disposable SQLite files only.
- Record observed counts and failures rather than claiming unexecuted coverage.

## Alternatives

1. Refactor first and rely on manual testing afterward.
2. Add a large framework and coverage stack immediately.
3. Extend the existing standard-library `unittest` suite with focused contract tests.

## Decision

Choose option 3. Use Python 3.12 locally, keep `unittest` for the first baseline,
declare development requirements separately, and add only the missing runtime
dependency needed by server-imported modules. Defer lint, coverage, and CI to a
later measured phase.

## Trade-offs

- The baseline is small and fast but does not prove complete feature correctness.
- Standard-library tests minimize tooling changes but provide fewer fixtures and plugins than pytest.
- Direct dependencies still use compatible ranges rather than a full transitive lock file.
- Device audio, iOS UI, Mac-specific behavior, and PostgreSQL remain unverified.

## User Contribution

The user authorized repository-wide incremental refactoring and required that
material reasoning, trade-offs, and verification be recorded for portfolio use.

## AI Assistance

AI inspected interpreter/dependency state, ran the original tests, identified
the patch-resolution and DB-isolation failures, added characterization tests,
and drafted this evidence record.

## Implementation

- Added `.python-version` with Python 3.12 and `requirements-dev.txt`.
- Added missing `numpy>=1.24.0` to the server runtime requirements.
- Replaced fragile string patch targets with imported module objects.
- Added a reusable disposable-SQLite test context that forces PostgreSQL off.
- Added DB lifecycle/chat tests and FastAPI OpenAPI route-contract tests.
- Changed `init_db.py` to read `config.DB_PATH` when initialization runs instead of copying it at import time.
- Added a GitHub Actions matrix for Python 3.11/3.12 and documented the local commands.

## Verification

Environment: Windows, Python 3.12.7, local `.venv`, `DATABASE_URL` and
`OPENAI_API_KEY` blank.

- `python -m compileall -q apps db tests`: passed.
- `python -m unittest discover -s tests -v`: 9 tests passed in 0.855 seconds.
- Observed temporary DB paths were under the operating-system temp directory.
- OpenAI behavior was replaced with fakes; no remote service was called.
- GitHub Actions configuration was added but its remote run result is pending the next push.

## Result

The executed baseline improved from 2 passing plus 2 errors to 9 passing and
0 errors. This is a test-baseline result, not a measured production reliability
or performance improvement.

## Failed Attempts and Changes

The first disposable-DB helper patched `config.DB_PATH` but missed
`init_db.DB_PATH`, which had copied the value at import time. Four idempotent
initialization calls therefore targeted the ignored local desktop SQLite file
instead of temporary files. No remote DB was contacted. The helper now patches
the configuration source and the connection's cached database URL, while
`init_db.py` reads that source at execution time. The repeated successful run
printed only temporary paths.

The first route test inspected FastAPI route objects directly. The installed
FastAPI version represents included routers with an internal wrapper, so the
test now asserts the public OpenAPI contract instead of framework internals.

## Remaining Risks

- The local ignored SQLite file may have received idempotent schema/default-user writes during the failed isolation attempt.
- Dependency ranges do not yet guarantee byte-for-byte repeatability.
- PostgreSQL, Docker, PyInstaller, iOS device, and physical audio paths are pending.
- The new GitHub Actions workflow has not yet produced a hosted run result.
- The tests still mirror the current `sys.path` coupling; Phase 2 must remove that workaround.

## Retrospective

A test can be green while using the wrong resource. Verification must include
where data was written and which external boundaries were disabled, not only the
final assertion count.
