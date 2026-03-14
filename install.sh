#!/bin/bash
# JARVIS AI Daily Manager - Linux/Raspberry Pi 원클릭 설치 스크립트
# 지원: Ubuntu 20.04+, Debian 11+, Raspberry Pi OS (64-bit 권장)

set -e   # 오류 발생 시 즉시 중단

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo ""
echo -e "${CYAN}╔══════════════════════════════════════════════════════════════╗${NC}"
echo -e "${CYAN}║   JARVIS AI Daily Manager - Linux 원클릭 설치 스크립트       ║${NC}"
echo -e "${CYAN}║   Ubuntu/Debian/Raspberry Pi OS 기준                         ║${NC}"
echo -e "${CYAN}╚══════════════════════════════════════════════════════════════╝${NC}"
echo ""

# ── 0. 루트 여부 확인 ──────────────────────────────────────────────────────────
if [[ $EUID -eq 0 ]]; then
    echo -e "${YELLOW}[경고] root로 실행 중이에요. 일반 사용자로 실행하는 게 더 안전해요.${NC}"
    echo "       계속하려면 Enter, 취소는 Ctrl+C"
    read -r
fi

# ── 1. Python 3.10+ 확인 ────────────────────────────────────────────────────────
echo -e "${BLUE}[1/9] Python 버전 확인 중...${NC}"
if command -v python3 &>/dev/null; then
    PYVER=$(python3 --version 2>&1 | awk '{print $2}')
    PYMAJOR=$(echo "$PYVER" | cut -d. -f1)
    PYMINOR=$(echo "$PYVER" | cut -d. -f2)
    echo -e "      Python $PYVER 확인됨."
    if [[ "$PYMAJOR" -lt 3 ]] || [[ "$PYMAJOR" -eq 3 && "$PYMINOR" -lt 10 ]]; then
        echo -e "${YELLOW}[경고] Python 3.10 이상을 권장해요. (현재: $PYVER)${NC}"
    fi
else
    echo -e "${RED}[오류] python3가 없어요. 설치 중...${NC}"
    sudo apt-get update -qq
    sudo apt-get install -y python3 python3-pip python3-venv
fi

# ── 2. 시스템 의존성 (오디오/카메라) ─────────────────────────────────────────
echo ""
echo -e "${BLUE}[2/9] 시스템 패키지 설치 중 (오디오/OpenCV/카메라)...${NC}"
sudo apt-get update -qq
sudo apt-get install -y \
    portaudio19-dev \
    python3-pyaudio \
    python3-dev \
    libsndfile1 \
    ffmpeg \
    libopenblas-dev \
    liblapack-dev \
    libatlas-base-dev \
    libjpeg-dev \
    libpng-dev \
    libtiff-dev \
    libavcodec-dev \
    libavformat-dev \
    libswscale-dev \
    libv4l-dev \
    libxvidcore-dev \
    libx264-dev \
    libgtk-3-dev \
    --no-install-recommends -qq 2>/dev/null || true
echo -e "      완료."

# ── 3. pip 업그레이드 ────────────────────────────────────────────────────────
echo ""
echo -e "${BLUE}[3/9] pip 업그레이드 중...${NC}"
python3 -m pip install --upgrade pip --quiet
echo -e "      완료."

# ── 4. 가상환경 생성 ─────────────────────────────────────────────────────────
echo ""
echo -e "${BLUE}[4/9] 가상환경 확인 중...${NC}"
if [ ! -d "venv" ]; then
    echo "      venv 폴더 없음 → 가상환경 생성 중..."
    python3 -m venv venv
    echo "      가상환경 생성 완료."
else
    echo "      기존 venv 폴더 발견 → 재사용."
fi
# 가상환경 활성화
source venv/bin/activate
echo "      가상환경 활성화됨."
pip install --upgrade pip --quiet

# ── 5. 호스트 패키지 설치 (requirements/host.txt) ────────────────────────────
echo ""
echo -e "${BLUE}[5/9] 패키지 설치 중 (requirements/host.txt)... (시간이 걸릴 수 있어요)${NC}"
pip install -r requirements/base.txt --quiet
echo "      base 완료."

# webrtcvad (가끔 빌드 실패)
pip install "webrtcvad>=2.0.10" --quiet 2>/dev/null || \
    pip install webrtcvad-wheels --quiet 2>/dev/null || \
    echo -e "      ${YELLOW}[경고] webrtcvad 설치 실패. 웨이크워드 감지 기능이 제한될 수 있어요.${NC}"

pip install "sounddevice>=0.4.6" "pyttsx3>=2.90" "resemblyzer>=0.1.3" --quiet 2>/dev/null || true

# ── 6. OpenCV + MediaPipe ────────────────────────────────────────────────────
echo ""
echo -e "${BLUE}[6/9] OpenCV + MediaPipe 설치 중...${NC}"
ARCH=$(uname -m)
if [[ "$ARCH" == "aarch64" ]] || [[ "$ARCH" == "armv7l" ]]; then
    echo "      ARM 아키텍처 감지 → opencv-contrib-python-headless 사용"
    pip install opencv-contrib-python-headless --quiet 2>/dev/null || \
        pip install "opencv-python>=4.8.0" --quiet 2>/dev/null || true
else
    pip install "opencv-python>=4.8.0" --quiet 2>/dev/null || true
fi
pip install "mediapipe>=0.10.0" --quiet 2>/dev/null || \
    echo -e "      ${YELLOW}[경고] MediaPipe 설치 실패.${NC}"
echo "      완료."

# ── 7. faster-whisper (base.txt에 포함, 확인만) ───────────────────────────────
echo ""
echo -e "${BLUE}[7/9] faster-whisper 설치 확인 중...${NC}"
python3 -c "import faster_whisper; print('      faster-whisper OK')" 2>/dev/null || \
    echo -e "      ${YELLOW}[경고] faster-whisper 미설치. OpenAI Whisper API 폴백 사용.${NC}"

# ── 8. .env 파일 생성 ────────────────────────────────────────────────────────
echo ""
echo -e "${BLUE}[8/9] 환경 설정 파일 (.env) 확인 중...${NC}"
if [ ! -f ".env" ]; then
    echo "      .env 파일 없음 → 템플릿 생성 중..."
    cat > .env << 'EOF'
# JARVIS AI Daily Manager - 환경 설정
# 이 파일은 절대 Git에 커밋하지 마세요!

# ── OpenAI API 키 (필수) ──────────────────────────
OPENAI_API_KEY=sk-여기에_OpenAI_API_키_입력

# ── 집 주소 (날씨/경로 계산용) ──────────────────
HOME_ADDRESS=서울시 강남구

# ── 기상청 날씨 API (선택) ──────────────────────
# KMA_API_KEY=발급키
# KMA_NX=60
# KMA_NY=127

# ── Telegram 알림 (선택) ─────────────────────────
# TELEGRAM_BOT_TOKEN=
# TELEGRAM_CHAT_ID=

# ── TP-Link Tapo 스마트 플러그 (선택) ─────────────
# TAPO_USERNAME=타포계정@이메일.com
# TAPO_PASSWORD=타포앱비밀번호
# TAPO_DEVICE_IP_거실=192.168.1.101
# TAPO_DEVICE_IP_침실=192.168.1.102

# ── RTSP 카메라 (선택) ───────────────────────────
# RTSP_CAMERA_URL=rtsp://admin:비번@192.168.1.200:554

# ── 오디오 장치 (라즈베리파이 USB 마이크/스피커) ───
# INPUT_DEVICE=plughw:1,0
# OUTPUT_DEVICE=plughw:0,0
EOF
    echo "      .env 파일 생성 완료!"
    echo -e "      ${YELLOW}[중요] nano .env 로 OPENAI_API_KEY를 입력해주세요.${NC}"
else
    echo "      기존 .env 파일 유지."
fi

# ── 9. DB 초기화 ─────────────────────────────────────────────────────────────
echo ""
echo -e "${BLUE}[9/9] 데이터베이스 초기화 중...${NC}"
python3 init_db.py && echo "      DB 초기화 완료." || \
    echo -e "      ${YELLOW}[경고] DB 초기화 실패. 'python3 init_db.py' 직접 실행해보세요.${NC}"

# ── 부팅 자동 실행 설정 (선택) ───────────────────────────────────────────────
echo ""
echo -e "${YELLOW}[선택] 부팅 시 자동 실행 설정하시겠어요? (y/N): ${NC}"
read -r AUTO_START
if [[ "$AUTO_START" =~ ^[Yy]$ ]]; then
    SERVICE_FILE="/etc/systemd/system/jarvis.service"
    VENV_PYTHON="$SCRIPT_DIR/venv/bin/python3"
    sudo tee "$SERVICE_FILE" > /dev/null << EOF
[Unit]
Description=JARVIS AI Daily Manager
After=network.target sound.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$SCRIPT_DIR
ExecStart=$VENV_PYTHON $SCRIPT_DIR/voice_assistant.py
Restart=on-failure
RestartSec=10
Environment=DISPLAY=:0

[Install]
WantedBy=multi-user.target
EOF
    sudo systemctl daemon-reload
    sudo systemctl enable jarvis.service
    echo -e "      ${GREEN}자동 실행 설정 완료! (systemctl start jarvis)${NC}"
fi

# ── 완료 메시지 ───────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}╔══════════════════════════════════════════════════════════════╗${NC}"
echo -e "${GREEN}║   설치 완료!                                                 ║${NC}"
echo -e "${GREEN}╠══════════════════════════════════════════════════════════════╣${NC}"
echo -e "${GREEN}║   다음 단계:                                                 ║${NC}"
echo -e "${GREEN}║                                                              ║${NC}"
echo -e "${GREEN}║   1. .env 파일에 OPENAI_API_KEY 입력 (필수)                  ║${NC}"
echo -e "${GREEN}║      nano .env                                               ║${NC}"
echo -e "${GREEN}║                                                              ║${NC}"
echo -e "${GREEN}║   2. 가상환경 활성화 후 JARVIS 실행                           ║${NC}"
echo -e "${GREEN}║      source venv/bin/activate                                ║${NC}"
echo -e "${GREEN}║      python voice_assistant.py                               ║${NC}"
echo -e "${GREEN}║                                                              ║${NC}"
echo -e "${GREEN}║   3. 카메라 행동 감지 실행 (선택)                            ║${NC}"
echo -e "${GREEN}║      python jarvis_watch.py --show                           ║${NC}"
echo -e "${GREEN}║                                                              ║${NC}"
echo -e "${GREEN}║   4. 오디오 장치 확인                                        ║${NC}"
echo -e "${GREEN}║      python list_audio_devices.py                            ║${NC}"
echo -e "${GREEN}╚══════════════════════════════════════════════════════════════╝${NC}"
echo ""
