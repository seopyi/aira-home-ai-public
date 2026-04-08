# Aria_home_ai

ARIA Home AI monorepo입니다.

## Structure

- `apps/pc-assistant`: 로컬 음성 입력/출력과 장치 제어를 맡는 PC 클라이언트
- `apps/server`: Mac mini에서 돌아갈 중앙 AI 서버
- `apps/mobile`: 앞으로 만들 Android/iOS 모바일 클라이언트 자리
- `docs`: 음성 UX 업그레이드 노트, 서버 분리 문서, 트러블슈팅

## Current Focus

지금은 `apps/server`를 중심으로 AI 로직과 데이터 처리를 옮기고,
`apps/pc-assistant`는 웨이크워드, 마이크, 스피커, 장치 연동 중심의 클라이언트로 가볍게 만드는 단계입니다.

## Quick Start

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


