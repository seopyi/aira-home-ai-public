# Aria_home_ai

ARIA Home AI monorepo입니다.

## Structure

- `apps/pc-assistant`: 현재 동작 중인 PC 기반 AI 엔진, 음성 비서, 웹 대시보드, API, DB 로직
- `apps/mobile`: 앞으로 만들 Android/iOS 모바일 클라이언트 자리
- `docs`: 음성 UX 업그레이드 노트와 트러블슈팅 문서

## Current Focus

지금 실제 기능은 `apps/pc-assistant`에 들어 있습니다.
모바일 앱은 AI가 만든 일정, 알람, 요약, 대화 기반 계획을 휴대폰에서 확인하고 관리하는 클라이언트로 분리할 예정입니다.

## Quick Start

```bash
cd apps/pc-assistant
pip install -r requirements.txt
python voice_assistant.py
```

웹 대시보드는 아래처럼 실행할 수 있습니다.

```bash
cd apps/pc-assistant
python -m uvicorn web_app:app --reload
```

루트에서 바로 실행하고 싶다면 아래 스크립트를 써도 됩니다.

```bash
./run-pc-assistant.sh
./run-pc-web.sh
```

Windows에서는 `run-pc-assistant.bat`, `run-pc-web.bat`를 사용할 수 있습니다.
