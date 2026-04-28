# 시작 플로우 — 뭘 언제 켜야 하나

---

## 상황별 한눈에 보기

| 상황 | 켜야 할 것 |
|------|-----------|
| 모바일 앱만 쓸 때 | Mac mini: Docker 스택 |
| PC 음성 비서만 쓸 때 | PC: voice_assistant.py |
| 모바일 + 음성 + TTS | Mac mini: Docker + TTS 브리지 / PC: voice_assistant.py |

---

## Mac mini — 24시간 서버 시작 플로우

### 1단계: Docker Desktop 켜기

Docker Desktop 앱 실행 → 상단 메뉴바에 고래 아이콘 뜨면 준비 완료

---

### 2단계: 터미널에서 스택 올리기

```bash
# 프로젝트 폴더로 이동
cd /path/to/Ai_daily_manager

# PostgreSQL + 서버 한번에 올리기
./run-docker-server-postgres.sh
```

Windows라면:
```
run-docker-server-postgres.bat
```

이 명령어 내부에서 하는 일:
```
docker compose -f compose.yaml -f compose.postgres.example.yaml up -d --build
                                                                      │   │
                                                                    백그라운드 이미지 재빌드
```

---

### 3단계: 올라오는 순서 (자동)

```
[1] aria-postgres 컨테이너 시작
        │
        └─ pg_isready 헬스체크 통과까지 대기 (최대 100초)
              ↓ 통과
[2] aria-server 컨테이너 시작
        │
        ├─ init_db() 실행 → 스키마 자동 생성
        └─ uvicorn 실행 → API 서버 준비 완료
```

---

### 4단계: 잘 올라왔는지 확인

```bash
# 서버 헬스체크
curl http://localhost:8000/health

# 정상이면 이렇게 나옴
{"ok": true, "service": "aria-server", ...}

# 컨테이너 상태 확인
docker compose -f compose.yaml -f compose.postgres.example.yaml ps
```

---

### 5단계 (선택): TTS 브리지 켜기

알람 소리나 AI 음성이 Mac mini 스피커로 출력되게 하려면:

```bash
# 터미널 새 탭 열고
./run-mac-tts-bridge.sh
```

이건 Docker 아니고 Mac mini에서 직접 실행하는 Python 스크립트.
켜놓으면 서버가 `/speak` 요청 보낼 때 `say` 명령어로 말함.

---

### 내릴 때

```bash
./stop-docker-server-postgres.sh
```

> `docker compose down` 해도 PostgreSQL 데이터는 **볼륨에 남아있어서 안 지워짐**

---

## PC — 음성 비서 시작

```bash
cd apps/pc-assistant
python voice_assistant.py
```

켜지면 자동으로 같이 시작되는 것들:
- 웨이크워드 감지 스레드 ("아리아")
- 선제적 알림 스레드
- 자율 트리거 스레드
- 오늘 대화 기록 DB에서 이어받기

---

## 모바일 앱 — 연결 흐름

```
앱 실행
  │
  ▼
HomeScreen 진입
  │
  ▼
LaunchedEffect → vm.refreshTodayLine() 호출
  │
  ├─ 서버 켜져 있음 → /api/today 응답 → 오늘 일정 표시
  │
  └─ 서버 꺼져 있음 → 예외 catch → 메시지 그대로 유지
                                    "ARIA와 연결하는 중이에요."
```

**"ARIA와 연결하는 중이에요." = 서버 응답 없음**
Docker 올리고 나서 앱을 아래로 당겨서 새로고침하거나 탭 이동했다 돌아오면 자동으로 다시 시도함.

---

## 로그 보는 법

```bash
# 서버 로그 실시간 보기
docker compose -f compose.yaml -f compose.postgres.example.yaml logs -f aria-server

# PostgreSQL 로그
docker compose -f compose.yaml -f compose.postgres.example.yaml logs -f aria-postgres

# 특정 줄 수만
docker compose -f compose.yaml -f compose.postgres.example.yaml logs --tail=50 aria-server
```

---

## 전체 플로우 요약

```
Mac mini 켬
  │
  ├─ Docker Desktop 실행
  ├─ ./run-docker-server-postgres.sh
  │     └─ aria-postgres 뜸 → aria-server 뜸
  └─ ./run-mac-tts-bridge.sh  (음성 출력 원하면)

PC 켬
  └─ python voice_assistant.py

모바일
  └─ 앱 실행 → 서버 연결되면 자동으로 오늘 정보 표시
```

---

## 자주 쓰는 명령 모음

```bash
# 올리기
./run-docker-server-postgres.sh

# 내리기
./stop-docker-server-postgres.sh

# 로그 보기
docker compose -f compose.yaml -f compose.postgres.example.yaml logs -f aria-server

# 서버 상태 확인
curl http://localhost:8000/health

# 런타임 스레드 상태 확인 (알람워커/스케줄러 살아있는지)
curl http://localhost:8000/server/runtime

# DB 테이블 행 수 확인
docker compose -f compose.yaml -f compose.postgres.example.yaml exec aria-server \
  python tools/postgres_bootstrap.py summary
```
