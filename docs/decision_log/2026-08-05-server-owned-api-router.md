# Make the server the owner of the shared app API router

## Problem

The central FastAPI server mounted `/api/*` by adding `apps/pc-assistant` to
`sys.path` and importing the desktop-owned `api_router.py`. Mobile CRUD APIs
were therefore deployed by the server but structurally owned by a desktop
client directory.

## Evidence

- `apps/server/main.py` imported top-level `api_router` only after mutating
  `sys.path`.
- The same router is consumed by the server, iOS, Android prototype, and the PC
  web UI; it is not a desktop-only concern.
- Server startup contracts already protect required routes and unique operation
  IDs, providing a safe ownership-migration boundary.

## Alternatives

1. Leave the router under the desktop client until every dependency moves.
2. Copy the router to the server and maintain two implementations.
3. Move the implementation to the server and keep one narrow desktop import
   adapter during packaging migration.

## Decision

Choose option 3. `apps/server/api_router.py` is the canonical implementation.
It imports DB behavior directly from `aria_core`, while
`apps/pc-assistant/api_router.py` only exposes the same router object for the
legacy `web_app.py` launch contract.

## Trade-offs

- API ownership now matches the central server architecture without duplicating
  routes.
- Existing PC web startup commands remain compatible.
- The server router still uses the temporary PC path for condition scoring,
  push delivery, and report generation. Moving the file does not falsely claim
  that these dependencies have already moved.
- The adapter adds a small amount of transitional code that must be removed
  after the desktop app is packaged with direct project imports.

## Verification

- Python compilation passed for `aria_core`, `apps`, `db`, and `tests`.
- The local suite increased to 19 passing tests, including identity verification
  that desktop and server imports expose the same router object.
- Server OpenAPI retained 56 paths and the required `/api/*` routes.
- A fresh Docker image initialized an ephemeral SQLite database, exposed 38
  router routes, and retained the same 56 OpenAPI paths.
- A PC-directory import reported 38 shared router routes.
- PC `web_app` OpenAPI generation succeeded with 35 paths after installing its
  already-declared `python-multipart` dependency into the minimal development
  environment.

## Remaining Risk

- Condition, notification, and report modules imported by endpoint handlers
  still live under `apps/pc-assistant`.
- Endpoint response payloads are protected structurally, but broader request and
  response behavior tests are still needed before internal handlers are split.
- A hosted CI run and target-machine PC web smoke remain pending.

## Portfolio Value

This change demonstrates a staged ownership refactor: characterize the public
contract, move the canonical implementation, preserve the old entry point with
a tested adapter, and report remaining coupling rather than hiding it.
