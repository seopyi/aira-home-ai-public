"""
음악 재생 모듈 (yt-dlp + mpv).

설치:
    pip install yt-dlp ytmusicapi
    mpv 윈도우 버전: https://mpv.io/installation/
    환경변수 PATH에 mpv.exe 위치 추가

ytmusicapi 인증 (YouTube Music Premium 계정):
    python -m ytmusicapi browser  # 브라우저 헤더 붙여넣기
    → ytmusic_auth.json 생성됨

사용:
    from music_player import play, pause, resume, stop, volume
    play("소주한잔 임창정")
    pause()
    volume(70)
"""
from __future__ import annotations

import json
import logging
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from aria_core.runtime_config import PROJECT_ROOT

logger = logging.getLogger("music_player")

# mpv IPC 소켓 경로 (Windows는 named pipe)
_IPC_PATH = r"\\.\pipe\mpvsocket" if os.name == "nt" else "/tmp/mpvsocket"
_PC_ASSET_DIR = Path(os.getenv("ARIA_PC_ASSISTANT_HOME", "").strip()).expanduser() if os.getenv("ARIA_PC_ASSISTANT_HOME", "").strip() else PROJECT_ROOT / "apps" / "pc-assistant"
_AUTH_PATH = Path(os.getenv("YTMUSIC_AUTH_PATH", "").strip()).expanduser() if os.getenv("YTMUSIC_AUTH_PATH", "").strip() else _PC_ASSET_DIR / "ytmusic_auth.json"

_mpv_proc: subprocess.Popen | None = None
_mpv_lock = threading.Lock()


# ─────────────────────────────────────────────
# 검색
# ─────────────────────────────────────────────

def _search_video_id(query: str) -> str | None:
    """ytmusicapi로 검색 → videoId 반환. 실패 시 None."""
    try:
        from ytmusicapi import YTMusic
        auth = str(_AUTH_PATH) if _AUTH_PATH.exists() else None
        yt = YTMusic(auth)
        results = yt.search(query, filter="songs", limit=3)
        if results:
            return results[0].get("videoId")
    except Exception as e:
        logger.warning("ytmusicapi 검색 실패: %s", e)
    return None


def _ytdlp_audio_url(query_or_url: str) -> str | None:
    """yt-dlp로 오디오 스트림 URL 추출."""
    try:
        target = query_or_url if query_or_url.startswith("http") else f"ytsearch1:{query_or_url}"
        cmd = ["yt-dlp", "-f", "bestaudio", "-g", "--no-playlist", target]

        # ytmusicapi 쿠키 파일이 있으면 사용
        cookie_override = os.getenv("YTMUSIC_COOKIES_PATH", "").strip()
        cookie_path = Path(cookie_override).expanduser() if cookie_override else _PC_ASSET_DIR / "ytmusic_cookies.txt"
        if cookie_path.exists():
            cmd += ["--cookies", str(cookie_path)]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        url = result.stdout.strip().splitlines()[0] if result.stdout.strip() else None
        return url
    except Exception as e:
        logger.warning("yt-dlp URL 추출 실패: %s", e)
        return None


# ─────────────────────────────────────────────
# 재생 제어
# ─────────────────────────────────────────────

def _send_ipc(command: dict) -> bool:
    """mpv IPC 소켓으로 명령 전송."""
    try:
        if os.name == "nt":
            # Windows named pipe
            import win32file  # type: ignore
            handle = win32file.CreateFile(
                _IPC_PATH,
                win32file.GENERIC_READ | win32file.GENERIC_WRITE,
                0, None, win32file.OPEN_EXISTING, 0, None,
            )
            data = (json.dumps(command) + "\n").encode()
            win32file.WriteFile(handle, data)
            win32file.CloseHandle(handle)
        else:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(0.1)
                sock.connect(_IPC_PATH)
                sock.sendall((json.dumps(command) + "\n").encode())
        return True
    except Exception as e:
        logger.debug("IPC 명령 실패: %s", e)
        return False


def _kill_mpv() -> None:
    global _mpv_proc
    with _mpv_lock:
        if _mpv_proc and _mpv_proc.poll() is None:
            _mpv_proc.terminate()
            try:
                _mpv_proc.wait(timeout=3)
            except Exception:
                _mpv_proc.kill()
        _mpv_proc = None


def play(query: str) -> tuple[bool, str]:
    """
    노래 검색 후 재생.
    반환: (성공 여부, 메시지)
    """
    _kill_mpv()

    # 1. ytmusicapi로 검색
    video_id = _search_video_id(query)
    if video_id:
        target_url = f"https://music.youtube.com/watch?v={video_id}"
        logger.info("ytmusicapi 검색 성공: %s → %s", query, video_id)
    else:
        target_url = None

    # 2. yt-dlp로 오디오 스트림 URL 추출
    audio_url = _ytdlp_audio_url(target_url or query)
    if not audio_url:
        return False, f"'{query}' 검색 결과를 찾지 못했어요."

    # 3. mpv로 재생
    cmd = [
        "mpv",
        "--no-video",
        "--really-quiet",
        f"--input-ipc-server={_IPC_PATH}",
        audio_url,
    ]
    try:
        with _mpv_lock:
            global _mpv_proc
            _mpv_proc = subprocess.Popen(cmd)
        logger.info("mpv 재생 시작: %s", query)
        return True, f"'{query}' 재생할게요! 🎵"
    except FileNotFoundError:
        return False, "mpv가 설치되지 않았어요. PATH에 mpv.exe를 추가해주세요."
    except Exception as e:
        return False, f"재생 중 오류가 생겼어요: {e}"


def pause() -> tuple[bool, str]:
    ok = _send_ipc({"command": ["set_property", "pause", True]})
    return ok, "일시정지했어요." if ok else "재생 중인 음악이 없어요."


def resume() -> tuple[bool, str]:
    ok = _send_ipc({"command": ["set_property", "pause", False]})
    return ok, "다시 재생할게요! 🎵" if ok else "재생 중인 음악이 없어요."


def stop() -> tuple[bool, str]:
    _kill_mpv()
    return True, "음악을 껐어요."


def volume(level: int) -> tuple[bool, str]:
    """볼륨 설정 (0~100)."""
    level = max(0, min(100, level))
    ok = _send_ipc({"command": ["set_property", "volume", level]})
    if not ok:
        # mpv IPC 없으면 OS 시스템 볼륨 조절
        if os.name == "nt":
            try:
                from ctypes import cast, POINTER
                from comtypes import CLSCTX_ALL  # type: ignore
                from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume  # type: ignore
                devices = AudioUtilities.GetSpeakers()
                interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                vol = cast(interface, POINTER(IAudioEndpointVolume))
                vol.SetMasterVolumeLevelScalar(level / 100.0, None)
                return True, f"볼륨을 {level}%로 설정했어요."
            except Exception:
                pass
        else:
            # macOS: osascript로 시스템 볼륨
            try:
                subprocess.run(
                    ["osascript", "-e", f"set volume output volume {level}"],
                    check=True, capture_output=True, timeout=3,
                )
                return True, f"볼륨을 {level}%로 설정했어요."
            except Exception:
                pass
    return ok, f"볼륨을 {level}%로 설정했어요." if ok else "볼륨 조절에 실패했어요."


def volume_up(step: int = 10) -> tuple[bool, str]:
    ok = _send_ipc({"command": ["add", "volume", step]})
    return ok, f"볼륨을 {step}% 올렸어요." if ok else "재생 중인 음악이 없어요."


def volume_down(step: int = 10) -> tuple[bool, str]:
    ok = _send_ipc({"command": ["add", "volume", -step]})
    return ok, f"볼륨을 {step}% 낮췄어요." if ok else "재생 중인 음악이 없어요."


def is_playing() -> bool:
    global _mpv_proc
    with _mpv_lock:
        return bool(_mpv_proc and _mpv_proc.poll() is None)
