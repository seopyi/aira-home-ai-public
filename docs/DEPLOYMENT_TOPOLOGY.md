# ARIA 배포 구조와 운영 스택

이 문서는 ARIA Home AI를 나중에 안정적으로 배포할 때 무엇을 어디에 띄우고, Docker가 어떤 역할을 하며, 각 클라이언트가 서버와 어떻게 연결되는지 정리한다.

## 한 줄 요약

배포의 중심은 `apps/server` FastAPI 서버다. 서버는 Docker에서 24시간 실행하고, 데이터베이스와 백업도 Docker로 관리한다. PC 음성 클라이언트와 모바일 앱은 서버에 붙는 클라이언트로 두는 구조가 가장 안전하다.

## 전체 연결 관계

```text
사용자
  |
  | voice
  v
PC / Mac voice client
apps/pc-assistant/voice_assistant_entry.py
  |
  | HTTP: ARIA_SERVER_URL
  v
Mac mini / server host
Docker Compose
  |
  +-- aria-server
  |     apps/server FastAPI
  |     - /health
  |     - /server/assistant/respond
  |     - /server/assistant/stream
  |     - /api/today, /api/events, /api/tasks, /api/alarms
  |     - alarm worker
  |     - proactive scheduler
  |     - watchdog
  |
  +-- aria-postgres              optional but recommended for real deployment
  |     PostgreSQL database
  |
  +-- aria-postgres-backup        PostgreSQL backup loop
  |
  +-- aria-backup                 SQLite-only backup loop
  |
  +-- aria_sqlite_data volume     SQLite phase only
  |
  +-- aria_logs volume
  |
  +-- host TTS bridge             macOS launchd process, outside Docker
        apps/server/mac_tts_bridge.py
        Docker -> http://host.docker.internal:8012/speak

iPhone / Android app
  |
  | HTTP: http://<Mac mini IP>:8000
  v
aria-server
```

## 필요한 스택

| 영역 | 현재 선택지 | 배포 권장 | 역할 |
|---|---|---|---|
| Host | Mac mini, Linux VM, cloud VM | Mac mini 또는 cloud VM | 24시간 서버 실행 |
| Runtime | Docker Compose | Docker Compose | 서버/DB/백업 프로세스 관리 |
| API server | FastAPI + Uvicorn | Docker container `aria-server` | 앱/PC가 붙는 중앙 API |
| DB | SQLite 또는 PostgreSQL | PostgreSQL | 일정, 할 일, 알람, 메모리, 히스토리 저장 |
| Backup | SQLite sidecar 또는 PostgreSQL dump loop | PostgreSQL backup loop | 장애 복구용 백업 |
| TTS | macOS `say` bridge | Mac mini면 launchd TTS bridge | 서버 알람 음성 출력 |
| PC voice client | Python process | launchd 또는 수동 실행 | 마이크, 웨이크워드, 스피커 담당 |
| Mobile app | iOS/Android | 서버 API 클라이언트 | 조회, 입력, 캡처, 알림 UI |
| Push | APNs/FCM | 앱 등록 후 별도 설정 | 모바일 푸시 알림 |
| Secrets | `.env` | 서버 host의 `.env` | API key, DB password, token |

## Docker Compose 구성

### 기본 compose

파일: `compose.yaml`

기본 구성은 다음 두 서비스다.

| 서비스 | 컨테이너 | 역할 |
|---|---|---|
| `aria-server` | `aria-server` | FastAPI 서버와 백그라운드 runtime |
| `aria-backup` | `aria-backup` | SQLite 백업 루프 |

주요 설정:

```yaml
ports:
  - "${ARIA_SERVER_HOST_PORT:-8000}:8000"

restart: unless-stopped

healthcheck:
  http://127.0.0.1:8000/health
```

의미:

- 호스트의 `8000` 포트를 컨테이너의 `8000`으로 연결한다.
- `restart: unless-stopped`라서 Docker가 살아 있으면 컨테이너가 재시작된다.
- `/health`로 서버와 백그라운드 워커 상태를 확인한다.

### PostgreSQL overlay

파일: `compose.postgres.example.yaml`

실제 배포에서는 PostgreSQL overlay를 함께 쓰는 편이 낫다.

추가되는 서비스:

| 서비스 | 컨테이너 | 역할 |
|---|---|---|
| `aria-postgres` | `aria-postgres` | PostgreSQL DB |
| `aria-postgres-backup` | `aria-postgres-backup` | `pg_dump` 기반 백업 루프 |

overlay가 하는 일:

- `aria-server`가 `aria-postgres`의 healthcheck를 기다린다.
- `DATABASE_URL`을 컨테이너 내부 주소로 만든다.
- SQLite 백업 sidecar는 `sqlite-only` profile로 밀어낸다.
- PostgreSQL 백업 컨테이너가 주기적으로 `backups/postgres`에 dump를 만든다.

실행 예:

```bash
docker compose -f compose.yaml -f compose.postgres.example.yaml up -d --build
```

상태 확인:

```bash
docker compose -f compose.yaml -f compose.postgres.example.yaml ps
curl http://127.0.0.1:8000/health
```

## 서비스별 역할

### `aria-server`

FastAPI 중앙 서버다.

담당:

- PC 음성 클라이언트 요청 처리
- 모바일 앱 API 처리
- GPT 응답, 스트리밍 응답
- 일정/할 일/알람 API
- 브리핑/인사이트/메모리 API
- 알람 worker
- proactive scheduler
- watchdog
- backup maintenance endpoint

대표 endpoint:

```text
GET  /health
GET  /api/today
GET  /api/events
GET  /api/tasks
GET  /api/alarms
POST /server/assistant/respond
POST /server/assistant/stream
GET  /server/chat/history
POST /server/maintenance/backup
GET  /server/maintenance/backups
```

### `aria-postgres`

운영 DB다. 외부에 직접 공개하지 않는 것이 원칙이다.

권장:

```env
POSTGRES_HOST_BIND=127.0.0.1
POSTGRES_HOST_PORT=5432
```

이렇게 두면 Mac mini 내부에서만 DB 포트에 접근할 수 있다. 앱이나 PC 클라이언트는 DB에 직접 붙지 않고 항상 `aria-server`를 거친다.

### `aria-postgres-backup`

PostgreSQL 백업 전용 sidecar다.

동작:

- `aria-postgres`가 healthy가 된 뒤 시작한다.
- `POSTGRES_BACKUP_INTERVAL_SEC`마다 `pg_dump`를 실행한다.
- `ARIA_POSTGRES_BACKUP_PATH`에 `.sql.gz` 파일을 쓴다.
- `POSTGRES_BACKUP_KEEP_DAYS`보다 오래된 백업을 지운다.

예:

```env
ARIA_POSTGRES_BACKUP_PATH=./backups/postgres
POSTGRES_BACKUP_INTERVAL_SEC=21600
POSTGRES_BACKUP_KEEP_DAYS=14
```

### `aria-backup`

SQLite phase에서만 쓰는 백업 컨테이너다. PostgreSQL overlay를 쓰면 운영에서는 사실상 `aria-postgres-backup`이 주 백업이 된다.

### Host TTS bridge

Docker 컨테이너는 Mac mini의 스피커를 안정적으로 직접 잡기 어렵다. 그래서 macOS 호스트에서 작은 HTTP TTS bridge를 띄우고, 서버 컨테이너가 거기로 요청한다.

흐름:

```text
aria-server container
  -> http://host.docker.internal:8012/speak
  -> host macOS process
  -> say 명령으로 스피커 출력
```

관련 파일:

```text
run-mac-tts-bridge.sh
apps/server/mac_tts_bridge.py
tools/install_macos_tts_launchd.sh
tools/uninstall_macos_tts_launchd.sh
```

launchd 설치:

```bash
./tools/install_macos_tts_launchd.sh
```

설정:

```env
ARIA_TTS_BRIDGE_URL=http://host.docker.internal:8012/speak
ARIA_TTS_BRIDGE_TOKEN=change-me
ARIA_TTS_BRIDGE_FALLBACK=false
```

## 클라이언트 연결

### PC 음성 클라이언트

파일:

```text
apps/pc-assistant/voice_assistant_entry.py
apps/pc-assistant/remote_server_client.py
```

서버 모드에서는 PC 클라이언트가 마이크/스피커만 담당하고, 판단은 서버로 넘긴다.

`.env` 예:

```env
USE_REMOTE_SERVER=true
ARIA_SERVER_URL=http://<Mac mini IP>:8000
ARIA_SERVER_TIMEOUT_SEC=5
```

실행:

```bash
./run-pc-assistant.sh
```

24시간 운영은 launchd 등록을 따로 만드는 것이 좋다. 수동 터미널 실행은 개발용이다.

### iOS / Android 앱

앱은 서버 API 클라이언트다. DB나 Docker에 직접 연결하지 않는다.

연결 주소:

```text
http://<Mac mini LAN IP>:8000
```

주의:

- 실제 iPhone에서 `localhost`는 Mac mini가 아니라 iPhone 자기 자신이다.
- 같은 Wi-Fi에서 Mac mini IP를 써야 한다.
- App Store/TestFlight/Push까지 가려면 Apple Developer Program이 필요하다.

## 환경변수 묶음

### 서버 기본

```env
ARIA_SERVER_HOST_PORT=8000
ARIA_SERVER_RUN_ALARM_WORKER=true
ARIA_SERVER_RUN_PROACTIVE_SCHEDULER=true
ARIA_SERVER_ENABLE_WATCHDOG=true
ARIA_SERVER_ALARM_POLL_SEC=10
ARIA_SERVER_PROACTIVE_INTERVAL_SEC=300
ARIA_SERVER_WATCHDOG_INTERVAL_SEC=20
```

### LLM / 외부 API

```env
OPENAI_API_KEY=...
KMA_API_KEY=...
HOME_ADDRESS=...
```

### PostgreSQL

```env
POSTGRES_HOST_BIND=127.0.0.1
POSTGRES_HOST_PORT=5432
POSTGRES_DB=aria_home_ai
POSTGRES_USER=aria
POSTGRES_PASSWORD=replace-with-long-random-password
```

### Backups

```env
ARIA_POSTGRES_BACKUP_PATH=./backups/postgres
POSTGRES_BACKUP_INTERVAL_SEC=21600
POSTGRES_BACKUP_KEEP_DAYS=14

ARIA_SQLITE_BACKUP_PATH=./backups/sqlite
SQLITE_BACKUP_INTERVAL_SEC=1800
SQLITE_BACKUP_KEEP_DAYS=14
SQLITE_BACKUP_COMPRESS=false
```

### TTS bridge

```env
ARIA_TTS_BRIDGE_URL=http://host.docker.internal:8012/speak
ARIA_TTS_BRIDGE_TOKEN=replace-with-random-token
ARIA_TTS_BRIDGE_TIMEOUT_SEC=10
ARIA_TTS_BRIDGE_FALLBACK=false
ARIA_TTS_BRIDGE_HOST=0.0.0.0
ARIA_TTS_BRIDGE_PORT=8012
ARIA_TTS_BRIDGE_VOICE=Yuna
ARIA_TTS_BRIDGE_RATE=185
```

## 배포 단계

### 1. Mac mini 준비

```bash
git clone <repo>
cd aira-home-ai
cp .env.macmini.example .env
```

`.env`에서 최소로 채울 것:

- `OPENAI_API_KEY`
- `POSTGRES_PASSWORD`
- `ARIA_TTS_BRIDGE_TOKEN`
- `HOME_ADDRESS`
- 필요한 경우 `KMA_API_KEY`

### 2. TTS bridge 설치

Mac mini 스피커로 알람을 말하게 하려면:

```bash
./tools/install_macos_tts_launchd.sh
```

확인:

```bash
launchctl print gui/$(id -u)/ai.aria.tts-bridge
curl -X POST http://127.0.0.1:8012/speak \
  -H 'Content-Type: application/json' \
  -d '{"text":"ARIA TTS 테스트"}'
```

### 3. Docker 서비스 실행

SQLite phase:

```bash
docker compose up -d --build
```

PostgreSQL 권장 phase:

```bash
docker compose -f compose.yaml -f compose.postgres.example.yaml up -d --build
```

### 4. 확인

```bash
docker compose ps
curl http://127.0.0.1:8000/health
docker compose logs -f aria-server
```

PostgreSQL overlay를 쓰는 경우:

```bash
docker compose -f compose.yaml -f compose.postgres.example.yaml ps
docker compose -f compose.yaml -f compose.postgres.example.yaml logs -f aria-postgres-backup
```

### 5. PC 음성 클라이언트 연결

PC 또는 Mac의 `apps/pc-assistant/.env`:

```env
USE_REMOTE_SERVER=true
ARIA_SERVER_URL=http://<Mac mini IP>:8000
```

실행:

```bash
./run-pc-assistant.sh
```

## 운영 중 확인할 것

### 서버 생존

```bash
curl http://127.0.0.1:8000/health
```

확인 포인트:

- `ok: true`
- `proactive_scheduler_alive: true`
- `watchdog_alive: true`
- 알람까지 운영하면 `alarm_worker_enabled: true`
- TTS까지 운영하면 `tts_bridge_configured: true`

### Docker 상태

```bash
docker compose ps
```

기대:

- `aria-server`: `Up`, `healthy`
- `aria-postgres`: `Up`, `healthy`
- `aria-postgres-backup`: `Up`

### 로그

```bash
docker compose logs -f aria-server
docker compose logs -f aria-postgres-backup
tail -f logs/mac-tts-bridge.err.log
```

### 백업

SQLite:

```bash
curl http://127.0.0.1:8000/server/maintenance/backups
docker compose exec aria-server python -m apps.server.backup_sqlite list
```

PostgreSQL:

```bash
ls -lh backups/postgres
```

## 보안 원칙

- `.env`는 절대 커밋하지 않는다.
- `POSTGRES_HOST_BIND=127.0.0.1`을 유지해서 DB를 외부에 열지 않는다.
- 외부 인터넷에서 서버에 붙일 때는 HTTPS reverse proxy를 앞에 둔다.
- 모바일 앱/PC 클라이언트는 DB가 아니라 API 서버에만 붙는다.
- TTS bridge token은 랜덤 문자열로 설정한다.
- OpenAI key, DB password, push key는 서버 host에만 둔다.

## 배포 단계별 추천 구조

### 개인 24시간 테스트

```text
Mac mini
  Docker: aria-server + aria-postgres + aria-postgres-backup
  launchd: TTS bridge

PC/Mac
  voice assistant 수동 실행 또는 launchd

iPhone
  Xcode personal team 설치
  서버 주소: http://<Mac mini IP>:8000
```

### 집 내부 베타

```text
Mac mini
  Docker Compose + PostgreSQL
  launchd TTS bridge
  공유기 고정 DHCP 또는 고정 IP

Clients
  iPhone / Android / PC assistant
  같은 LAN에서 Mac mini IP로 접속
```

### 외부 배포

```text
Cloud or exposed Mac mini
  HTTPS reverse proxy
  aria-server
  PostgreSQL
  backup storage
  monitoring

Mobile app
  App Store / TestFlight
  Push notification capability
```

외부 배포에서는 `http://<LAN IP>:8000` 구조를 그대로 쓰지 않는다. 도메인과 HTTPS를 붙이고, DB는 외부에서 직접 접근하지 못하게 막는다.

## 지금 레포 기준 현재 상태에 가까운 운영 모델

현재 Docker 상태는 PostgreSQL 운영 모델에 가깝다.

```text
aria-server            Up / healthy
aria-postgres          Up / healthy
aria-postgres-backup   Up
```

추가로 완전한 24시간 음성 테스트를 하려면:

1. `.env`에서 `ARIA_SERVER_RUN_ALARM_WORKER=true` 확인
2. `ARIA_TTS_BRIDGE_URL`과 `ARIA_TTS_BRIDGE_TOKEN` 설정
3. `./tools/install_macos_tts_launchd.sh` 실행
4. PC voice assistant 자동 실행 방식을 launchd로 추가

## 장애 시 빠른 판단

| 증상 | 먼저 볼 것 |
|---|---|
| 앱/PC가 서버에 못 붙음 | `/health`, Mac mini IP, 방화벽, 포트 8000 |
| 서버가 죽음 | `docker compose ps`, `docker compose logs aria-server` |
| DB 연결 실패 | `aria-postgres` health, `DATABASE_URL`, `POSTGRES_PASSWORD` |
| 알람이 안 울림 | `/health`의 alarm worker 상태 |
| 말소리가 안 남 | TTS bridge launchd 상태, `ARIA_TTS_BRIDGE_URL`, token |
| 백업이 안 쌓임 | backup 컨테이너 로그, backup path 권한 |
| iPhone만 연결 실패 | localhost 사용 여부, 같은 Wi-Fi, iOS 로컬 네트워크 권한 |
