# Aria_home_ai - ARIA 스타일 AI 비서

마이크 음성 → Whisper API (STT) → GPT-4o-mini → 텍스트 출력

이 문서는 apps/pc-assistant 기준 안내입니다.
저장소 루트에서 시작했다면 먼저 apps/pc-assistant로 이동한 뒤 명령을 실행하세요.

**크로스플랫폼**: Windows(PC) ↔ Linux(라즈베리파이) 소스 코드 동일, `config.py`만 수정하면 이식 완료.

---

## 설계 원칙 (1년 안 런칭용)

| 항목 | 설명 |
|------|------|
| **CPU 아키텍처** | PC(x86) ↔ 라즈베리파이(ARM) → 실행 파일 X, **소스 코드** 배포. 이식 시 `pip install`만 반복 |
| **하드웨어 경로** | 마이크/스피커 장치명이 OS마다 다름 → **config.py**로 분리. 이식 시 5분 내 설정 |
| **스펙 제한** | 라즈베리파이 CPU 부담 방지 → **로컬 AI 모델 사용 X**, Whisper/GPT는 **API**만 사용 |

---

## 요구사항

- Python 3.10+
- OpenAI API 키 (유료)
- 마이크

---

## 설치

```bash
pip install -r requirements.txt
```

### Linux / 라즈베리파이 추가 패키지

```bash
# libsndfile (soundfile), PortAudio (sounddevice) 의존성
sudo apt update
sudo apt install -y libsndfile1 libportaudio2 portaudio19-dev
pip install -r requirements.txt
```

---

## API 키 발급 (OpenAI)

**API 키는 여기서 발급합니다:**

👉 **https://platform.openai.com/api-keys**

- 로그인 → Create new secret key
- 발급된 키(`sk-...`)를 `.env`에 저장
- **API URL은 따로 설정할 필요 없음** — SDK가 자동으로 `https://api.openai.com` 사용

---

## API 키 설정

**방법 1: 환경변수**

```powershell
# Windows PowerShell
$env:OPENAI_API_KEY = "sk-your-api-key-here"
```

```bash
# Linux / 라즈베리파이
export OPENAI_API_KEY=sk-your-api-key-here
```

**방법 2: .env 파일 (권장)**

프로젝트 루트에 `.env` 생성:

```
OPENAI_API_KEY=sk-your-api-key-here
```

> ⚠️ `.env`는 `.gitignore`에 포함되어 있어 커밋되지 않습니다.

---

## 설정: config.py

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `INPUT_DEVICE` | 마이크 장치 (None=시스템 기본) | `None` |
| `OUTPUT_DEVICE` | 스피커 장치 (TTS 시 사용) | `None` |
| `RECORD_SECONDS` | 녹음 길이(초) | `5` |
| `WHISPER_MODEL` | STT 모델 | `whisper-1` |
| `GPT_MODEL` | LLM 모델 (가벼운 것 권장) | `gpt-4o-mini` |
| `TTS_MODEL` | TTS 모델 (tts-1 → gpt-4o-mini-tts) | `tts-1` |
| `TTS_VOICE` | TTS 음성 (nova, alloy, coral 등) | `nova` |

**장치 확인 (라즈베리파이/USB 마이크 등):**

```bash
python list_audio_devices.py
```

출력된 인덱스 또는 이름을 `config.py`의 `INPUT_DEVICE`에 지정.

---

## 실행

```bash
python voice_assistant.py
```

1. Enter → 녹음 시작 (기본 5초)
2. Whisper → 텍스트 변환
3. GPT-4o-mini → 답변 생성
4. 화면에 텍스트 출력 + **TTS로 음성 재생**
5. **캘린더 연동**: "오늘 일정 알려줘", "내일 3시 회의 추가해줘" 등
6. `q` 입력 시 종료

**테스트:** `python test_tts.py` | `python test_calendar.py`

---

## 간단 웹 대시보드 (MVP)

일정/할일이 DB에 제대로 저장되고, 웹에서 확인 가능한지 검증하는 용도입니다.

```bash
pip install -r requirements.txt
python -m uvicorn web_app:app --reload
```

브라우저에서 `http://127.0.0.1:8000` 접속.

---

## 라즈베리파이 / 리눅스 이식 가이드

### 1. 소스 코드 복사

```bash
# Git 또는 USB 등으로 프로젝트 폴더 전체 복사
# 실행 파일(.exe)이 아니라 .py 소스 코드를 넘깁니다.
```

### 2. 라즈베리파이에서 설치

```bash
cd apps/pc-assistant
sudo apt install -y libsndfile1 libportaudio2 portaudio19-dev
pip install -r requirements.txt
```

### 3. config.py 수정 (5분)

```bash
python list_audio_devices.py   # 마이크/스피커 장치 확인
```

`config.py`에서:

```python
# USB 마이크 사용 시 예시
INPUT_DEVICE = 1   # 또는 "plughw:1,0"
OUTPUT_DEVICE = 0  # 스피커 (TTS 사용 시)
```

### 4. .env에 API 키 설정

```bash
echo "OPENAI_API_KEY=sk-..." > .env
```

### 5. 실행

```bash
python voice_assistant.py
```

---

## 파일 구조

```
apps/pc-assistant/
├── config.py
├── voice_assistant.py  # 메인 (STT + GPT + TTS + 캘린더)
├── init_db.py         # DB 초기화
├── db/
│   ├── schema.sql     # 테이블 스키마
│   └── calendar.py    # 일정·할일 CRUD
├── data/              # SQLite DB (gitignore)
├── test_camera.py
├── test_tts.py
├── test_calendar.py
└── README.md
```



