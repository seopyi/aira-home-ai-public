# Mac Mini PostgreSQL

This guide keeps the current app architecture intact:

- mobile app -> FastAPI server
- PC assistant -> FastAPI server or shared DB layer
- FastAPI server -> self-hosted PostgreSQL on the Mac mini

The database stays private to the Mac mini. Clients should keep talking to the FastAPI server, not to PostgreSQL directly.

## Recommended shape

- Run PostgreSQL in Docker on the Mac mini.
- Keep PostgreSQL bound to `127.0.0.1` only.
- Expose only the FastAPI server through your chosen remote access path.
- Use PostgreSQL as the main DB engine and keep SQLite only as a migration source or emergency local fallback.

## 1. Prepare `.env`

Copy `.env.macmini.example` to `.env` and fill in these PostgreSQL values:

```bash
POSTGRES_HOST_BIND=127.0.0.1
POSTGRES_HOST_PORT=5432
POSTGRES_DB=aria_home_ai
POSTGRES_USER=aria
POSTGRES_PASSWORD=replace-with-a-long-random-password
```

Keep `DATABASE_URL` blank when you launch with the Postgres compose overlay. The overlay builds the container-internal URL automatically.

## 2. Start the Mac mini stack

Start the host TTS bridge first if you use spoken alarms:

```bash
chmod +x run-mac-tts-bridge.sh
./run-mac-tts-bridge.sh
```

Start the PostgreSQL-backed stack:

```bash
chmod +x run-docker-server-postgres.sh
./run-docker-server-postgres.sh
```

The same command in raw compose form is:

```bash
docker compose -f compose.yaml -f compose.postgres.example.yaml up -d --build
```

Stop it with:

```bash
./stop-docker-server-postgres.sh
```

## 3. Verify PostgreSQL connectivity

Run the bootstrap helper inside `aria-server`:

```bash
docker compose -f compose.yaml -f compose.postgres.example.yaml exec aria-server \
  python tools/postgres_bootstrap.py check
```

You can also inspect row counts later with:

```bash
docker compose -f compose.yaml -f compose.postgres.example.yaml exec aria-server \
  python tools/postgres_bootstrap.py summary
```

## 4. Migrate the current SQLite data

The base compose file still mounts `apps/pc-assistant/data`, so the server container can see the old SQLite file at `/app/apps/pc-assistant/data/calendar.db`.

Copy the current SQLite data into PostgreSQL:

```bash
docker compose -f compose.yaml -f compose.postgres.example.yaml exec aria-server \
  python tools/postgres_bootstrap.py migrate-sqlite \
  --sqlite-path /app/apps/pc-assistant/data/calendar.db
```

If you intentionally want to clear the PostgreSQL tables first, rerun with:

```bash
docker compose -f compose.yaml -f compose.postgres.example.yaml exec aria-server \
  python tools/postgres_bootstrap.py migrate-sqlite \
  --sqlite-path /app/apps/pc-assistant/data/calendar.db \
  --truncate-first
```

`--truncate-first` is destructive. Use it only after confirming you really want to replace the target data.

## 5. Check the API after the move

Once the stack is up:

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/server/runtime
curl http://127.0.0.1:8000/api/today
```

If these respond, the mobile app can keep using the same FastAPI server URL as before. The app does not need to know whether the backend is on SQLite or PostgreSQL.

## 6. Backup and restore

The SQLite sidecar backup service is disabled in PostgreSQL mode by the compose overlay. Use PostgreSQL-native dumps instead.

Create a backup from the Mac mini host:

```bash
mkdir -p backups/postgres
docker exec aria-postgres pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" \
  > "backups/postgres/aria-postgres-$(date +%Y%m%d-%H%M%S).sql"
```

Compressed backup:

```bash
mkdir -p backups/postgres
docker exec aria-postgres pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" \
  | gzip > "backups/postgres/aria-postgres-$(date +%Y%m%d-%H%M%S).sql.gz"
```

Restore from a plain SQL dump:

```bash
cat backups/postgres/your-backup.sql | docker exec -i aria-postgres \
  psql -U "$POSTGRES_USER" "$POSTGRES_DB"
```

Test restore on a non-production database first whenever possible.

## Security checklist

- Keep `POSTGRES_HOST_BIND=127.0.0.1` unless you have a very specific reason to expose the DB port.
- Do not let mobile clients connect to PostgreSQL directly.
- Rotate the PostgreSQL password if it ever ends up in logs, screenshots, or copied shell history.
- Keep remote access focused on the FastAPI layer, ideally behind Tailscale, a VPN, or a reverse proxy you trust.
- Schedule backups and do at least one real restore drill before relying on the Mac mini as the source of truth.
