# Server Split

## Why

ARIA의 무거운 연산과 상태 관리를 Mac mini 서버로 모아야
8GB RAM 수준의 사용자 기기에서도 안정적으로 서비스를 제공할 수 있습니다.

## Keep On Client

다음 파일과 책임은 로컬 클라이언트에 남기는 편이 맞습니다.

- `apps/pc-assistant/wake_word_listener.py`: 웨이크워드 감지
- `apps/pc-assistant/local_stt.py`: 로컬 STT가 필요할 때의 장치 근접 처리
- `apps/pc-assistant/local_tts.py`: 로컬 오디오 출력
- `apps/pc-assistant/list_audio_devices.py`: 디바이스 탐색
- `apps/pc-assistant/voice_registrar.py`
- `apps/pc-assistant/voice_verifier.py`
- `apps/pc-assistant/voice_assistant.py` 중 마이크 입력, 웨이크 이벤트, 로컬 TTS 제어
- 장치 종속 자동화 코드 일부: 실제 집안 장비와 직접 붙는 부분

## Move To Server

다음 책임은 서버가 소유하는 방향이 맞습니다.

- `apps/pc-assistant/api_router.py`
- `apps/pc-assistant/db/*`
- `apps/pc-assistant/alarm_worker.py`
- `apps/pc-assistant/day_planner.py`
- `apps/pc-assistant/wake_planner.py`
- `apps/pc-assistant/route_calculator.py`
- `apps/pc-assistant/weather_client.py`
- `apps/pc-assistant/user_profile.py`
- `apps/pc-assistant/home_location.py`
- `apps/pc-assistant/fcm_sender.py`
- `apps/pc-assistant/weekly_report.py`
- `apps/pc-assistant/morning_briefing.py`
- `apps/pc-assistant/voice_assistant.py` 중 GPT 호출, 일정/알람 판단, 기억, 정규화, 도메인 처리

## Split Voice Assistant Internally

`voice_assistant.py`는 앞으로 두 덩어리로 갈라야 합니다.

1. local client
- wake word
- microphone capture
- local speech interruption handling
- audio playback
- server request/response bridge

2. server brain
- prompt assembly
- GPT call
- schedule/task/alarm intent handling
- relative time parsing
- memory/history persistence
- planning/recommendation logic

## What Was Added Now

- `apps/server`: Mac mini에서 띄울 중앙 서버 앱 뼈대
- shared API reuse via existing `api_router`
- server health/capabilities/topology endpoints`r`n- background alarm runtime for 24/7 server mode`r`n- today agenda snapshot endpoint for schedule-first clients

## Next Migration Targets

1. `api_router.py`와 `db/*`를 `apps/server` 기준 import로 정리
2. `voice_assistant.py`에서 GPT/일정 처리 부분을 서버 호출로 치환
3. 알람 워커를 서버 프로세스로 분리
4. 모바일 앱이 같은 서버를 보도록 인증/사용자 모델 정리


## Related Direction

?? ???? ?? ????? ??? Mac mini + Windows ?? ??? `docs/DESKTOP_VOICE_CLIENT_STRATEGY.md`? ???? ???.
