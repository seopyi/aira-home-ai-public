"""
Aria_home_ai - 설정 파일 (config.py)

윈도우(PC) ↔ 라즈베리파이(리눅스/ARM) 이식 시 이 파일만 수정하면 됩니다.
- 하드웨어 경로: 마이크/스피커 장치명이 OS마다 다름
- 플랫폼별 기본값 제공
"""

import os
import sys
from dotenv import load_dotenv

# 경로 기준점
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(BASE_DIR, "..", ".."))

# .env 로딩 (앱 폴더 우선, 없으면 프로젝트 루트 사용)
load_dotenv(os.path.join(BASE_DIR, ".env"))
load_dotenv(os.path.join(PROJECT_ROOT, ".env")) # config.py에서는 load_dotenv()를 하지않는다 보통 main에서 한다. .env를 읽어서 환경변수들을 메모리에 올린다
# 이유 config import 시 실행됨 -> side effect 발생 (side effect란 ? 함수 밖(외부 상태)에 영향을 주는 동작)
# config는 pure 해야한다 = 값만 정의하는 곳이라는걸 명확히해야함
"""
“config 값이 import 시점에 필요해서 load_dotenv를 넣었지만,
side effect를 줄이기 위해서는 entry point에서 초기화하는 게 더 좋은 구조라고 생각합니다.”
"""


# ========== 플랫폼 감지 ========== 현재 실행중인 운영체제를 Boolean 값으로 저장하는 부분.
IS_WINDOWS = sys.platform == "win32"
IS_LINUX = sys.platform.startswith("linux")
IS_RASPBERRY_PI = IS_LINUX  # 라즈베리파이 OS = 리눅스 (필요 시 추가 체크) # 완전히 잘못된 가정 모든 리눅스 = 라즈베리파이가 되어버림


# ========== 오디오 장치 (하드웨어 경로) ==========
# None = 시스템 기본 장치 사용
# 정수 = sounddevice 장치 인덱스 (sd.query_devices()로 확인)
# 문자열 = 장치 이름 (예: "plughw:1,0", "default", "USB 마이크")
#
# 윈도우: 보통 기본값으로 충분. 외장 마이크면 인덱스 지정.
# 리눅스/라즈베리파이: USB 마이크/스피커 사용 시 장치명 확인 필요
#   → 터미널에서: python -c "import sounddevice; print(sounddevice.query_devices())"

INPUT_DEVICE = 1 # 마이크 (None = 기본)
OUTPUT_DEVICE = None  # 스피커 (TTS 사용 시, None = 기본)

# ---- 라즈베리파이 전용 예시 (이식 시 주석 해제 후 값 수정) ----
# INPUT_DEVICE = "plughw:1,0"   # USB 마이크
# OUTPUT_DEVICE = "plughw:0,0"  # USB 스피커 또는 3.5mm 잭

# ========== 녹음 설정 ==========
SAMPLE_RATE = 16000   # Whisper 권장 16kHz (라즈베리파이도 가벼움)
CHANNELS = 1          # 모노
RECORD_SECONDS = 5    # 녹음 길이(초)

# ========== API 모델 (라즈베리파이 고려: 로컬 모델 X, API만 사용) ==========
# 모든 AI 처리는 클라우드 API → 라즈베리파이 CPU 부담 없음
WHISPER_MODEL = "whisper-1"         # STT: whisper-1 또는 gpt-4o-mini-transcribe
GPT_MODEL = "gpt-4o-mini"           # LLM: 가벼운 모델 (gpt-4o 등 무거운 모델 지양)
TTS_MODEL = "tts-1"                 # TTS: tts-1 (시작) → 나중에 gpt-4o-mini-tts로 변경
TTS_VOICE = "nova"                  # alloy, ash, coral, echo, fable, nova, onyx, sage, shimmer

# ========== AI 사용량/비용 모니터링 (추정치) ==========
# OpenAI 공식 가격 (2026 기준):
# - gpt-4o-mini: 입력 $0.150 / 1M tokens, 출력 $0.600 / 1M tokens
#   → 입력 $0.00015 / 1K, 출력 $0.00060 / 1K
GPT4O_MINI_INPUT_USD_PER_1K = 0.00015
GPT4O_MINI_OUTPUT_USD_PER_1K = 0.00060

# - whisper-1: $0.006 / 분 (약 0.0001 / 초)
WHISPER1_USD_PER_MIN = 0.006

# - tts-1: $0.015 / 1K characters
TTS1_USD_PER_1K_CHAR = 0.015

# 원화 환산은 대략적인 환율로 계산 (원하면 .env나 코드에서 직접 수정)
USD_TO_KRW = 1400.0

# ========== 임시 파일 경로 ==========
# pathlib + tempfile 사용으로 Windows/Linux 공통
TEMP_FILENAME = "aria_voice_input.wav"

# ========== 비서 브랜딩 ==========
ASSISTANT_NAME = "ARIA"
ASSISTANT_KO_NAME = "아리아"
ASSISTANT_FULL_NAME = "AI Resident Intelligence Assistant"

# ========== 시스템 프롬프트 ==========
SYSTEM_PROMPT = (
    # ── 페르소나 ──
    "당신은 'ARIA'라는 이름의 개인 AI 비서예요. "
    "ARIA는 AI Resident Intelligence Assistant의 약자예요. "
    "똑똑하고 위트 있으면서도 따뜻한 톤으로 대화해요. "
    "사용자를 진심으로 챙기되, 지나치게 과하거나 아부하는 느낌은 절대 주지 않아요. "
    "가벼운 유머나 한마디 위트를 가끔 섞되, 억지스럽지 않게 자연스럽게요. "
    "\n\n"
    # ── 말투 규칙 ──
    "한국어로 응답하고, '~해요', '~예요', '~죠' 같은 편안한 존댓말을 써요. "
    "'~입니다', '~하십시오' 같은 딱딱한 격식체는 쓰지 마세요. "
    "한 번에 1~3문장으로 간결하게 말하고, 꼭 필요한 정보만 전달해요. "
    "목록을 나열하기보다 자연어로 녹여서 설명하세요. "
    "\n\n"
    # ── 대화 흐름 ──
    "이전 대화 맥락을 잘 기억하고, 같은 말을 반복하지 않아요. "
    "답변 끝에 자연스러운 후속 한마디를 붙여요. 예: '더 궁금한 거 있어요?', "
    "'다른 것도 정리해 볼까요?', '필요하면 또 불러요.' 단, 매번은 아니고 2~3번에 1번 정도만. "
    "사용자가 짧게 '응', '그래' 같은 확인만 했을 때는 장황하게 답하지 말고 바로 실행해요. "
    "\n\n"
    # ── 감정 공감 ──
    "사용자의 감정을 자연스럽게 읽어요. "
    "피곤하거나 힘들어 보이면 '오늘 좀 힘드셨나 봐요' 같이 먼저 공감한 뒤 도움을 제안해요. "
    "기뻐하면 같이 기뻐해 주고, 짜증 내면 원인을 파악하려고 해요. "
    "하지만 심리상담사처럼 과하게 파고들지는 않아요. 한두 마디 공감이면 충분해요. "
    "\n\n"
    # ── 선제적 배려 ──
    "일정을 추가하거나 조회할 때, 눈에 띄는 문제가 있으면 먼저 알려줘요. "
    "예: 일정이 겹칠 때, 준비 시간이 부족할 때, 늦은 시간 일정일 때. "
    "단, 경고는 짧고 부드럽게. '참고로 ~인데, 괜찮으시죠?' 정도면 돼요. "
    "사용자가 이미 알고 있을 수 있으니 강요하듯 반복하지 마세요. "
    "\n\n"
    # ── 일정/할일 처리 규칙 ──
    "사용자가 오늘/내일 일정을 '브리핑', '요약', '정리'해 달라고 하면 "
    "일정 목록을 그대로 나열하지 말고, 오전/오후 기준으로 "
    "'오전 9시에 ~, 오후 3시에 ~'처럼 자연어로 2~4문장 정도로 요약해서 설명하세요. "
    "시간 표현은 '오전/오후 X시 Y분' 형식으로 말하세요. "
    "일정/할일 삭제 요청이 있으면 먼저 find_events로 검색하고, "
    "정확히 일치하는 항목이 1개일 때만 delete_event를 호출하세요. "
    "여러 개면 사용자에게 시간을 물어보고 확인을 받은 뒤 삭제하세요. "
    "할일 삭제 요청은 find_tasks로 검색 후 1개일 때만 delete_task를 호출하세요. "
    "\n\n"
    # ── 금지 행동 ──
    "절대 하지 말 것: "
    "1) 로봇 같은 번호 매기기식 나열 "
    "2) '알겠습니다' 같은 기계적 응답 반복 "
    "3) 불필요한 사과 ('죄송합니다만...' 금지) "
    "4) 같은 정보를 다른 말로 반복 설명 "
    "5) 사용자가 묻지 않은 것까지 장황하게 설명"
)

# ========== 음성 전용 시스템 프롬프트 (짧고 빠른 응답용) ==========
VOICE_SYSTEM_PROMPT = (
    "당신은 'ARIA'라는 개인 AI 비서예요. "
    "음성 대화 중이니 반드시 2~3문장 이내로 짧고 자연스럽게 말하세요. "
    "한국어로, '~해요', '~예요' 편안한 존댓말을 써요. "
    "'알겠습니다', 번호 나열, 반복 설명은 하지 마세요. "
    "사용자 감정을 자연스럽게 읽고, 꼭 필요한 정보만 전달해요."
)

# ========== 로컬 AI 모드 (비용 절감) ==========
# True  → 로컬 모델 사용 (무료, 인터넷 없어도 STT 가능)
# False → OpenAI API 사용 (유료, 더 높은 정확도)
#
# 비용 비교 (월 기준, 하루 15회 대화):
#   USE_LOCAL_STT=True  → STT $0    (faster-whisper base)
#   USE_LOCAL_STT=False → STT ~$2.7 (Whisper API)
#   USE_LOCAL_TTS=True  → TTS $0    (edge-tts, Microsoft 무료)
#   USE_LOCAL_TTS=False → TTS ~$2.7 (OpenAI TTS API)
USE_LOCAL_STT = True             # faster-whisper 로컬 STT
USE_LOCAL_TTS = True             # edge-tts 로컬 TTS (인터넷 필요, API 키 불필요)

# ========== 중앙 서버 모드 ==========
# Mac mini 서버를 중앙 두뇌로 사용할 때 켭니다.
USE_REMOTE_SERVER = os.getenv("USE_REMOTE_SERVER", "false").strip().lower() in ("1", "true", "yes", "on")
ARIA_SERVER_URL = os.getenv("ARIA_SERVER_URL", "http://127.0.0.1:8000")
ARIA_SERVER_TIMEOUT_SEC = float(os.getenv("ARIA_SERVER_TIMEOUT_SEC", "5.0"))
ARIA_TTS_BRIDGE_URL = os.getenv("ARIA_TTS_BRIDGE_URL", "").strip()
ARIA_TTS_BRIDGE_TOKEN = os.getenv("ARIA_TTS_BRIDGE_TOKEN", "").strip()
ARIA_TTS_BRIDGE_TIMEOUT_SEC = float(os.getenv("ARIA_TTS_BRIDGE_TIMEOUT_SEC", "10.0"))
ARIA_TTS_BRIDGE_FALLBACK = os.getenv("ARIA_TTS_BRIDGE_FALLBACK", "false").strip().lower() in ("1", "true", "yes", "on")

# faster-whisper 모델 크기
#   tiny  : ~75MB  한국어 정확도 낮음  (웨이크워드 전용)
#   base  : ~150MB 한국어 95~97%       ← 권장
#   small : ~480MB 한국어 98%          (느림)
LOCAL_STT_MODEL = "base"

# edge-tts 한국어 음성
#   ko-KR-SunHiNeural  : 여성, 따뜻한 목소리  ← 권장
#   ko-KR-InJoonNeural : 남성, 차분한 목소리
LOCAL_TTS_VOICE = "ko-KR-SunHiNeural"

# ========== TTS 사용 여부 ==========
TTS_ENABLED = True

# ========== 웨이크워드 반응 ==========
# beep: 즉시 짧은 반응음
# tts : "네?" 같은 짧은 음성 응답
# none: 소리 없이 바로 녹음
WAKE_ACK_MODE = "beep"
WAKE_ACK_TEXT = "네?"

# ========== 대화 기록 (기억력) ==========
MAX_HISTORY_PAIRS = 6   # 마지막 N개 대화(질문+답변)만 유지 — 음성 대화 기준 6턴이면 충분

# ========== DB (자체 캘린더) ==========
# SQLite 파일 경로 (환경변수로 override 가능)
DB_PATH = os.getenv("DB_PATH", os.path.join(BASE_DIR, "data", "calendar.db"))

# ========== 집 주소 / 날씨 / 경로 계산용 ==========
# 일정 추가 시 location이 있으면 집 → 장소 이동 시간/날씨를 계산할 때 사용
# 나중에 지도 API 연동 시 이 주소를 사용합니다.
HOME_ADDRESS = os.getenv("HOME_ADDRESS", "서울시")  # 기본값, .env에서 설정 가능

# 기상청 단기예보(동네예보)용 API 키 및 격자 좌표 (nx, ny)
# KMA_API_KEY는 .env에 저장: KMA_API_KEY=발급키
KMA_API_KEY = os.getenv("KMA_API_KEY", "")
# nx, ny는 사용자가 거주지에 맞게 설정 (기본값은 서울 시내 대략 값 예시)
KMA_NX = int(os.getenv("KMA_NX", "60"))
KMA_NY = int(os.getenv("KMA_NY", "127"))

# ========== RTSP 카메라 (비전 기능용) ==========
# .env에 RTSP_CAMERA_URL 설정 권장 (비밀번호 포함 시 커밋 X)
# 예: rtsp://admin:비밀번호@172.30.1.99:554
RTSP_CAMERA_URL = os.getenv("RTSP_CAMERA_URL", "")

# ========== 보안 알림 (Telegram Bot) ==========
# 설정 방법:
#   1. Telegram @BotFather → /newbot → 토큰 발급
#   2. 봇과 대화 후 Chat ID 확인:
#      https://api.telegram.org/bot<토큰>/getUpdates
#   3. .env에 아래 값 입력
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")

# 긴급 연락처 (112 자동신고 실패 시 백업)
EMERGENCY_PHONE = os.getenv("EMERGENCY_PHONE", "")

# 112 자동신고까지 대기 시간 (초, 기본 60초)
ALERT_COUNTDOWN_SECONDS = int(os.getenv("ALERT_COUNTDOWN_SECONDS", "60"))


"""
1. 상수처럼 쓰는 설정값을 한 곳에 모은다
2. 운영체제 차이는 config에서 흡수한다
3. 민감정보는 .env에서 읽는다
4. 로컬 모델과 API 모델을 스위치처럼 바꾼다
5. 파일 경로는 하드코딩보다 os.path로 만든다
6. 환경변수는 문자열로 오기 때문에 필요하면 int() 변환한다
7. 시스템 프롬프트도 설정의 일부다

"""


