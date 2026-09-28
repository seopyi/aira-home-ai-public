# ARIA 테스트 실행 가이드

## 모드 2가지

| 모드 | 설명 | 언제 쓰나 |
|------|------|-----------|
| **단독 모드** | PC 혼자 다 처리 | 로컬 개발, 서버 없을 때 |
| **서버 모드** | PC는 마이크/스피커, Mac Mini가 두뇌 | 맥미니 연결 테스트 |

---

## 단독 모드 (지금 기본)

### 필수 환경변수 (.env)

`apps/pc-assistant/.env` 파일:

```
OPENAI_API_KEY=sk-...

# 날씨 (없으면 날씨 기능만 안 됨)
KMA_API_KEY=발급키
KMA_NX=60
KMA_NY=127

# 집 주소 (이동 시간 계산용)
HOME_ADDRESS=서울시 강남구 xxx
```

### 켜야 하는 것

```bash
# 터미널 1개만 있으면 됨
cd apps/pc-assistant
python voice_assistant.py
```

이것만 켜면 자동으로 같이 돌아가는 것들:
- 알람 워커 (백그라운드 스레드)
- 선제적 알림 - proactive_alert (백그라운드 스레드)
- DB는 `data/calendar.db` SQLite 자동 생성

### 로컬 STT/TTS (기본값, 무료)

`config.py` 기본값이 로컬 모드라 추가 설정 없이 동작:
```python
USE_LOCAL_STT = True   # faster-whisper (첫 실행 시 모델 자동 다운로드 ~150MB)
USE_LOCAL_TTS = True   # edge-tts (인터넷만 있으면 됨, API 키 불필요)
```

OpenAI API TTS/STT 쓰려면 `config.py`에서 둘 다 `False`로 변경.

---

## 서버 모드 (Mac Mini 연결 시)

### Mac Mini에서 켜야 하는 것

```bash
# 방법 A: 직접 실행
cd apps/server
pip install -r requirements.txt
python -m uvicorn main:app --host 0.0.0.0 --port 8000

# 방법 B: Docker (권장 - 자동 재시작)
docker compose up -d --build

# 로그 보기
docker compose logs -f aria-server
```

Mac Mini `.env`:
```
OPENAI_API_KEY=sk-...
KMA_API_KEY=발급키
HOME_ADDRESS=서울시 강남구 xxx
```

### PC에서 설정 변경

`apps/pc-assistant/.env`:
```
USE_REMOTE_SERVER=true
ARIA_SERVER_URL=http://[Mac Mini IP]:8000

# 같은 와이파이면 LAN IP 사용
# 예: ARIA_SERVER_URL=http://192.168.0.10:8000
```

Mac Mini IP 확인:
```bash
# Mac에서
ipconfig getifaddr en0
```

### 켜야 하는 것 (서버 모드)

| 위치 | 실행 |
|------|------|
| Mac Mini | `docker compose up -d` 또는 `uvicorn main:app` |
| PC | `python voice_assistant.py` |

---

## 기능별 필요한 것

| 기능 | 필요한 것 |
|------|-----------|
| 음성 대화 (로컬) | `OPENAI_API_KEY` (GPT용), 마이크 |
| 음성 대화 (TTS API) | `OPENAI_API_KEY`, `USE_LOCAL_TTS=False` |
| 일정/할일 관리 | 없음 (SQLite 자동) |
| 목표 추적·상기 | 서버 + 알람 워커, 모바일 푸시는 FCM 설정 |
| 날씨 | `KMA_API_KEY` |
| 이동 시간 계산 | `HOME_ADDRESS` 설정 |
| 카메라 행동 감지 | 웹캠, `pip install mediapipe opencv-python` |
| FCM 푸시 알림 | `firebase-admin` 설치 + 서비스 계정 키 |
| TTS 브릿지 (Mac Mini 스피커) | `ARIA_TTS_BRIDGE_URL` 설정 |

---

## 자주 쓰는 명령

```bash
# 오디오 장치 확인 (마이크 인덱스 확인)
cd apps/pc-assistant
python list_audio_devices.py

# 현재 마이크 입력이 실제로 들어오는지 RMS 확인
python check_audio_input.py

# 주인 목소리 등록/강화 (실사용 마이크와 거리에서 10개 권장)
python3 voice_registrar.py --name 주인 --samples 10

# 실제 환경 화자 정확도 측정
# 조용한 주인, 소음 속 주인, 타인, 유튜브/노래, 방 소음을 차례로 녹음합니다.
python3 voice_calibrator.py

# DB 초기화 (처음 한 번만)
python init_db.py

# TTS 테스트
python test_tts.py

# 캘린더 DB 테스트
python test_calendar.py

# 서버 헬스체크
curl http://localhost:8000/health
```

화자 정확도 측정이 끝나면 `data/voice_calibration.json`에 다음 실행부터 사용할
임계값과 결과가 저장됩니다. 출력의 `내 목소리 통과율`과
`타인/미디어/소음 차단율`을 함께 확인해야 합니다. 한쪽만 높으면 실사용 정확도가
좋다고 볼 수 없습니다.

터미널 명령 대신 실행 중인 ARIA에게 `내 목소리 등록해줘` 또는
`화자 등록 시작해줘`라고 말해도 됩니다. ARIA가 7개 문장을 하나씩 읽어주며,
사용자가 따라 말하면 주인 프로필로 저장됩니다. 너무 작거나 짧게 들린 샘플은
같은 문장을 다시 요청합니다. 최초 등록 후 재등록은 기존 주인 목소리로 확인된
경우에만 가능합니다.

기본 `VOICE_ACCESS_MODE=owner`는 주인 프로필만 허용합니다. 등록된 가족 목소리도
허용하려면 `registered`, 화자 제한을 끄려면 `off`로 바꿉니다.

### 목표 추적과 상기

목표는 등록과 상기를 분리합니다. `영어 강의 끝내기를 목표로 등록해줘`는 기록만
하고, `2일마다 저녁 8시에 챙겨줘`까지 명시해야 알림이 생성됩니다. 다음 문장을
음성과 앱 대화창에서 동일하게 사용할 수 있습니다.

```text
이번 주에 영어 강의 끝내기를 목표로 등록하고 2일마다 저녁 8시에 챙겨줘
내 목표 보여줘
영어 강의 끝내기 목표 40% 진행했어
영어 강의 끝내기 목표 오늘은 상기하지 마
영어 강의 끝내기 목표 다시 챙겨줘
영어 강의 끝내기 목표 완료했어
```

웹사이트와 Obsidian 연동은 `GET/POST /api/goals`, `PATCH /api/goals/{goal_id}`와
`POST /api/goals/{goal_id}/checkins`를 사용합니다. 외부 항목은 `source`와
`source_ref`를 함께 보내면 같은 항목을 중복 생성하지 않고 갱신할 수 있습니다.
서버가 실제 푸시를 발송하려면 `ARIA_SERVER_RUN_ALARM_WORKER=true`와 FCM 설정이
필요합니다.

---

## 문제 해결

**마이크가 안 잡힐 때**
```bash
python list_audio_devices.py
# 출력된 인덱스를 config.py의 INPUT_DEVICE에 설정
INPUT_DEVICE = 1  # 예시
```

**faster-whisper 첫 실행 느릴 때**
- 모델 다운로드 중 (base 기준 ~150MB), 한 번만 받으면 캐시됨

**로그 위치**
```
apps/pc-assistant/logs/assistant.log   # 일반 로그
apps/pc-assistant/logs/error.log       # 에러 로그
apps/pc-assistant/logs/alarms.log      # 알람 워커 로그
```
