@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo.
echo ╔══════════════════════════════════════════════════════════════╗
echo ║   JARVIS AI Daily Manager - Windows 원클릭 설치 스크립트    ║
echo ║   Intel N100 미니PC / Windows 11 기준                        ║
echo ╚══════════════════════════════════════════════════════════════╝
echo.

:: ── 1. Python 확인 ──────────────────────────────────────────────────────────
echo [1/8] Python 버전 확인 중...
python --version >nul 2>&1
if errorlevel 1 (
    echo [오류] Python이 설치되어 있지 않거나 PATH에 없어요.
    echo        https://www.python.org/downloads/ 에서 3.10 이상 설치 후 재실행하세요.
    echo        설치 시 "Add Python to PATH" 체크박스 꼭 체크!
    pause
    exit /b 1
)
for /f "tokens=2" %%v in ('python --version 2^>^&1') do set PYVER=%%v
echo     Python %PYVER% 확인됨.

:: ── 2. pip 업그레이드 ────────────────────────────────────────────────────────
echo.
echo [2/8] pip 업그레이드 중...
python -m pip install --upgrade pip --quiet
echo     완료.

:: ── 3. 가상환경 생성 (선택) ──────────────────────────────────────────────────
echo.
echo [3/8] 가상환경 확인 중...
if not exist "venv\" (
    echo     venv 폴더 없음 → 가상환경 생성 중...
    python -m venv venv
    if errorlevel 1 (
        echo [경고] 가상환경 생성 실패. 전역 Python 환경에 설치를 계속합니다.
    ) else (
        echo     가상환경 생성 완료.
    )
) else (
    echo     기존 venv 폴더 발견 → 재사용.
)

:: 가상환경 활성화 (있는 경우)
if exist "venv\Scripts\activate.bat" (
    call venv\Scripts\activate.bat
    echo     가상환경 활성화됨.
)

:: ── 4. 핵심 패키지 설치 (requirements.txt에서 face_recognition 제외) ─────────
echo.
echo [4/8] 핵심 패키지 설치 중... (시간이 걸릴 수 있어요)
pip install ^
    "openai>=1.0.0" ^
    "sounddevice>=0.4.6" ^
    "soundfile>=0.12.1" ^
    "numpy>=1.24.0" ^
    "python-dotenv>=1.0.0" ^
    "fastapi>=0.110.0" ^
    "uvicorn>=0.27.0" ^
    "python-multipart>=0.0.9" ^
    "webrtcvad>=2.0.10" ^
    "edge-tts>=6.1.0" ^
    "pyttsx3>=2.90" ^
    --quiet
if errorlevel 1 (
    echo [오류] 핵심 패키지 설치 실패. 인터넷 연결을 확인해주세요.
    pause
    exit /b 1
)
echo     완료.

:: ── 5. OpenCV 설치 ───────────────────────────────────────────────────────────
echo.
echo [5/8] OpenCV + MediaPipe 설치 중...
pip install "opencv-python>=4.8.0" "mediapipe>=0.10.0" --quiet
if errorlevel 1 (
    echo [경고] OpenCV/MediaPipe 설치 실패. 카메라 기능이 작동하지 않을 수 있어요.
) else (
    echo     완료.
)

:: ── 6. faster-whisper (로컬 STT) 설치 ────────────────────────────────────────
echo.
echo [6/8] faster-whisper (로컬 STT) 설치 중...
pip install "faster-whisper>=1.0.0" --quiet
if errorlevel 1 (
    echo [경고] faster-whisper 설치 실패. OpenAI Whisper API로 폴백됩니다.
    echo        (OpenAI API 키가 있으면 정상 작동해요)
) else (
    echo     완료. (STT 비용 $0 로컬 모드 사용 가능)
)

:: ── 7. .env 파일 생성 ─────────────────────────────────────────────────────────
echo.
echo [7/8] 환경 설정 파일 (.env) 확인 중...
if not exist ".env" (
    echo     .env 파일 없음 → 템플릿 생성 중...
    (
        echo # JARVIS AI Daily Manager - 환경 설정
        echo # 이 파일은 절대 Git에 커밋하지 마세요!
        echo.
        echo # ── OpenAI API 키 (필수) ──────────────────────
        echo OPENAI_API_KEY=sk-여기에_OpenAI_API_키_입력
        echo.
        echo # ── 집 주소 (날씨/경로 계산용) ────────────────
        echo HOME_ADDRESS=서울시 강남구
        echo.
        echo # ── 기상청 날씨 API (선택) ────────────────────
        echo # KMA_API_KEY=발급키
        echo # KMA_NX=60
        echo # KMA_NY=127
        echo.
        echo # ── Telegram 알림 (선택) ─────────────────────
        echo # TELEGRAM_BOT_TOKEN=
        echo # TELEGRAM_CHAT_ID=
        echo.
        echo # ── TP-Link Tapo 스마트 플러그 (선택) ─────────
        echo # TAPO_USERNAME=타포계정@이메일.com
        echo # TAPO_PASSWORD=타포앱비밀번호
        echo # TAPO_DEVICE_IP_거실=192.168.1.101
        echo # TAPO_DEVICE_IP_침실=192.168.1.102
        echo.
        echo # ── RTSP 카메라 (선택) ────────────────────────
        echo # RTSP_CAMERA_URL=rtsp://admin:비번@192.168.1.200:554
    ) > .env
    echo     .env 파일 생성 완료!
    echo     [중요] .env 파일을 열어서 OPENAI_API_KEY를 입력해주세요.
) else (
    echo     기존 .env 파일 유지.
)

:: ── 8. DB 초기화 ──────────────────────────────────────────────────────────────
echo.
echo [8/8] 데이터베이스 초기화 중...
python init_db.py
if errorlevel 1 (
    echo [경고] DB 초기화 실패. 'python init_db.py'를 직접 실행해보세요.
) else (
    echo     DB 초기화 완료.
)

:: ── 완료 메시지 ───────────────────────────────────────────────────────────────
echo.
echo ╔══════════════════════════════════════════════════════════════╗
echo ║   설치 완료!                                                 ║
echo ╠══════════════════════════════════════════════════════════════╣
echo ║   다음 단계:                                                 ║
echo ║                                                              ║
echo ║   1. .env 파일에 OPENAI_API_KEY 입력 (필수)                  ║
echo ║      notepad .env                                            ║
echo ║                                                              ║
echo ║   2. JARVIS 실행                                             ║
echo ║      python voice_assistant.py                               ║
echo ║                                                              ║
echo ║   3. 카메라 행동 감지 실행 (선택)                            ║
echo ║      python jarvis_watch.py --show                           ║
echo ║                                                              ║
echo ║   4. 얼굴 인식 설치 (선택, C++ 빌드 도구 필요)               ║
echo ║      install_face_recognition.bat                            ║
echo ╚══════════════════════════════════════════════════════════════╝
echo.
pause
