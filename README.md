# Aria_home_ai

ARIA Home AI monorepo입니다.

집의 음성 클라이언트와 외부의 iPhone이 하나의 중앙 서버를 사용하는 개인 비서입니다.
설계 선택, 구현 근거와 검증 범위는 [엔지니어링 개요](docs/ENGINEERING_OVERVIEW_KO.md)에 정리했습니다.

## Structure

- `apps/pc-assistant`: 로컬 음성 입력/출력과 장치 제어를 맡는 PC 클라이언트
- `apps/server`: Mac mini에서 돌아갈 중앙 AI 서버
- `apps/mobile`: 텍스트 대화·일정 편집·목표 확인·사이트 조회를 제공하는 SwiftUI iOS 앱과 Android 앱 구조
- `docs`: 음성 UX 업그레이드 노트, 서버 분리 문서, 트러블슈팅

## Current Focus

지금은 `apps/server`를 중심으로 AI 로직과 데이터 처리를 옮기고,
`apps/pc-assistant`는 웨이크워드, 마이크, 스피커, 장치 연동 중심의 클라이언트로 가볍게 만드는 단계입니다.

## Quick Start

Mac에서 서버·음성 클라이언트를 함께 실행하는 방법은 [로컬 실행 안내](docs/LOCAL_USE_KO.md),
iPhone과 외부 접속 설정은 [홈·모바일 연결 안내](docs/HOME_MOBILE_SYNC_KO.md)를 참고하세요.

PC 클라이언트 실행:

```bash
cd apps/pc-assistant
pip install -r requirements.txt
python voice_assistant.py
```

웹 대시보드 실행:

```bash
cd apps/pc-assistant
python -m uvicorn web_app:app --reload
```

중앙 서버 실행:

```bash
python -m uvicorn apps.server.main:app --reload
```

루트 편의 스크립트도 사용할 수 있습니다.

```bash
./run-pc-assistant.sh
./run-pc-web.sh
./run-server.sh
./run-server-24h.sh
```

Windows에서는 `.bat` 스크립트를 사용할 수 있고, 24시간 운영용은 `run-server-24h.bat`를 쓰면 됩니다.

## Docker

Mac mini 서버용 최소 Docker 구성도 추가돼 있습니다.
현재 기본 compose는 SQLite 유지형이고, PostgreSQL 전환용 예시 파일도 같이 들어 있습니다.

올리기:

```bash
docker compose up -d --build
```

내리기:

```bash
docker compose down
```

스크립트로는 이렇게 쓸 수 있습니다.

```bash
./run-docker-server.sh
./stop-docker-server.sh
```

추후 PostgreSQL로 바꿀 때는 `compose.postgres.example.yaml`을 참고하면 됩니다.

## Direction Docs

- `docs/SERVER_SPLIT.md`: ??? ????? ?? ??
- `docs/DESKTOP_VOICE_CLIENT_STRATEGY.md`: Mac mini + Windows? ?? ?? ?? ?? ????? ??
- `docs/MAC_MINI_OPERATIONS.md`: Mac mini ?? ???
