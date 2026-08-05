# Mac mini deployment notes

## Current operating model

- `aria-server` runs the FastAPI backend and background planning runtime inside Docker.
- `aria-backup` runs as a sidecar and creates rolling SQLite backups on a schedule.
- The Mac mini host runs a tiny TTS bridge process with the built-in `say` command.
- Docker containers send alarm speech to the host bridge instead of trying to own the speaker directly.

## First-time setup on the Mac mini

1. Copy `.env.macmini.example` to `.env` and fill in the API keys.
2. Start the host TTS bridge on macOS:

```bash
chmod +x run-mac-tts-bridge.sh
./run-mac-tts-bridge.sh
```

3. In another terminal, start Docker services:

```bash
docker compose up -d --build
```

4. Check status:

```bash
docker compose ps
docker compose logs -f aria-server
docker compose logs -f aria-backup
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/server/maintenance/backups
```

## Alarm speech flow

- `ARIA_SERVER_RUN_ALARM_WORKER=true` enables the alarm worker inside `aria-server`.
- `ARIA_TTS_BRIDGE_URL=http://host.docker.internal:8012/speak` points the container to the Mac mini host bridge.
- `ARIA_TTS_BRIDGE_TOKEN` should match between `.env` and the bridge process.
- `ARIA_TTS_BRIDGE_FALLBACK=false` keeps the server from trying local desktop audio inside Docker if the bridge is unavailable.

## Backup strategy while SQLite is still the main DB

- Backups are written to `${ARIA_SQLITE_BACKUP_PATH:-./backups/sqlite}` on the host.
- `aria-backup` uses SQLite's online backup API, so it can copy the live DB safely.
- `SQLITE_BACKUP_INTERVAL_SEC` controls how often backups are taken.
- `SQLITE_BACKUP_KEEP_DAYS` removes old files automatically.
- `SQLITE_BACKUP_COMPRESS=true` will write `.gz` backups instead of raw `.sqlite3` files.

## Manual backup commands

From inside Docker:

```bash
docker compose exec aria-server python -m apps.server.backup_sqlite once
docker compose exec aria-server python -m apps.server.backup_sqlite list
```

Via API:

```bash
curl -X POST http://127.0.0.1:8000/server/maintenance/backup
curl http://127.0.0.1:8000/server/maintenance/backups
```

## Restore guideline

1. Stop Docker services.
2. Pick the backup file you want from `backups/sqlite/`.
3. Replace the live `calendar.db` with that backup copy.
4. Start Docker again with `docker compose up -d`.

Do the restore only while the containers are stopped.

## Future PostgreSQL migration

The current backup path is only for the SQLite phase. Once `DATABASE_URL` points to PostgreSQL, switch to PostgreSQL-native dump and restore jobs and disable the SQLite backup helper.

For the Mac mini self-hosted PostgreSQL path, use [MAC_MINI_POSTGRES.md](/c:/Androidapp_Project_Personal/Ai_daily_manager/docs/MAC_MINI_POSTGRES.md).
