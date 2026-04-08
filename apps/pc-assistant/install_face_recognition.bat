@echo off
chcp 65001 >nul
echo.
echo ╔══════════════════════════════════════════════╗
echo ║  JARVIS - face_recognition 설치 스크립트     ║
echo ║  (Windows 전용, 관리자 권한 불필요)           ║
echo ╚══════════════════════════════════════════════╝
echo.

:: Python 확인
python --version >nul 2>&1
if errorlevel 1 (
    echo [오류] Python이 설치되어 있지 않거나 PATH에 없습니다.
    pause
    exit /b 1
)

echo [1/3] cmake 설치 중...
pip install cmake
if errorlevel 1 (
    echo [오류] cmake 설치 실패.
    echo       Visual Studio Build Tools가 필요할 수 있습니다.
    echo       https://visualstudio.microsoft.com/visual-cpp-build-tools/
    pause
    exit /b 1
)

echo.
echo [2/3] dlib 설치 중... (시간이 걸릴 수 있어요, 5~10분)
pip install dlib
if errorlevel 1 (
    echo.
    echo [오류] dlib 설치 실패.
    echo.
    echo [해결 방법 A - 미리 빌드된 wheel 사용]
    echo   1. https://github.com/sachadee/Dlib 에서 본인 Python 버전에 맞는 .whl 다운로드
    echo   2. pip install dlib-19.xx.x-cpXX-cpXX-win_amd64.whl
    echo.
    echo [해결 방법 B - Visual Studio Build Tools 설치 후 재시도]
    echo   https://visualstudio.microsoft.com/visual-cpp-build-tools/
    echo   "C++ 빌드 도구" 워크로드 선택 후 설치
    echo.
    pause
    exit /b 1
)

echo.
echo [3/3] face_recognition 설치 중...
pip install face_recognition
if errorlevel 1 (
    echo [오류] face_recognition 설치 실패.
    pause
    exit /b 1
)

echo.
echo ╔══════════════════════════════════════════════╗
echo ║  ✅ 설치 완료!                                ║
echo ║                                              ║
echo ║  다음 단계:                                   ║
echo ║    1. python face_registrar.py               ║
echo ║       (얼굴 등록 - 최초 1회)                  ║
echo ║    2. python jarvis_watch.py --show          ║
echo ║       (JARVIS 실행)                           ║
echo ╚══════════════════════════════════════════════╝
echo.
pause
