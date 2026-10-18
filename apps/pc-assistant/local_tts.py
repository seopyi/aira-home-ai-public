"""
로컬 TTS - macOS 기본 음성 또는 edge-tts (무료)

macOS에서는 LOCAL_TTS_ENGINE=macos/auto일 때 say로 합성하고,
선택된 스피커의 샘플레이트에 맞춰 재생한다.

OpenAI TTS API 대신 사용 → TTS 비용 $0
인터넷 연결 필요 (Microsoft 서버 사용, 단 API 키 불필요)

한국어 음성:
  ko-KR-SunHiNeural  : 여성 (기본, 자연스럽고 따뜻함)
  ko-KR-InJoonNeural : 남성 (차분하고 신뢰감)

설치:
  pip install edge-tts

pyttsx3 폴백 (오프라인, Windows SAPI 음성):
  pip install pyttsx3
  → 한국어 음성은 Windows 언어 설정에서 한국어 TTS 설치 필요
"""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import tempfile
import threading

from config import LOCAL_TTS_ENGINE, MACOS_TTS_RATE, MACOS_TTS_VOICE
from audio_input import audio_device_session, refresh_audio_devices

logger = logging.getLogger("assistant.local_tts")

DEFAULT_VOICE = "ko-KR-SunHiNeural"
_PLAYBACK_ACTIVE = threading.Event()


def _uses_macos_tts() -> bool:
    return LOCAL_TTS_ENGINE == "macos" or (
        LOCAL_TTS_ENGINE == "auto" and sys.platform == "darwin"
    )


def _synth_macos_pcm(text: str, *, timeout: float = 30):
    import soundfile as sf

    with tempfile.TemporaryDirectory(prefix="aria-tts-") as temp_dir:
        path = os.path.join(temp_dir, "speech.aiff")
        subprocess.run(
            ["/usr/bin/say", "-v", MACOS_TTS_VOICE, "-r", str(MACOS_TTS_RATE), "-o", path],
            input=text,
            text=True,
            check=True,
            timeout=timeout,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        pcm, samplerate = sf.read(path, dtype="float32")
        return pcm, int(samplerate)


def _play_pcm(pcm, samplerate: int, output_device=None) -> bool:
    if _play_pcm_once(pcm, samplerate, output_device):
        return True
    # Close the failed playback session before refreshing PortAudio. In a
    # server TTS process there may be no wake listener to trigger recovery.
    if refresh_audio_devices():
        return _play_pcm_once(pcm, samplerate, output_device)
    return False


@audio_device_session()
def _play_pcm_once(pcm, samplerate: int, output_device=None) -> bool:
    import sounddevice as sd
    from audio_input import resample_audio

    try:
        from aria_core.home_audio import guard_playback, home_audio_allowed
        if not home_audio_allowed():
            return True
        info = sd.query_devices(output_device, "output")
        output_rate = int(info["default_samplerate"])
        sd.check_output_settings(device=output_device, samplerate=output_rate, channels=1)
        audio = resample_audio(pcm, samplerate, output_rate)
        _PLAYBACK_ACTIVE.set()
        with guard_playback(stop) as allowed:
            if not allowed:return True
            sd.play(audio, output_rate, device=output_device, blocking=True)
        logger.info("TTS playback complete: device=%s samplerate=%s", info["name"], output_rate)
        return True
    except Exception:
        logger.exception("TTS 스피커 재생 실패")
        return False
    finally:
        _PLAYBACK_ACTIVE.clear()


async def _edge_tts_bytes(text: str, voice: str) -> bytes:
    """edge-tts로 텍스트 → MP3 바이트 (비동기)"""
    import edge_tts
    communicate = edge_tts.Communicate(text, voice)
    chunks: list[bytes] = []
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            chunks.append(chunk["data"])
    return b"".join(chunks)


def speak(
    text: str,
    voice: str = DEFAULT_VOICE,
    output_device=None,
) -> bool:
    """
    선택한 로컬 엔진으로 합성하고 지정 스피커로 재생한다.
    macos/auto(macOS)는 오프라인 say, 그 외 기본 경로는 edge-tts다.
    합성이나 재생이 실패하면 False를 반환한다.
    """
    if not text or not text.strip():
        return True
    from aria_core.home_audio import home_audio_allowed
    if not home_audio_allowed():return True

    if _uses_macos_tts():
        try:
            pcm, samplerate = _synth_macos_pcm(text)
            return _play_pcm(pcm, samplerate, output_device)
        except Exception:
            logger.exception("macOS 음성 합성 실패")
            return False

    if LOCAL_TTS_ENGINE == "pyttsx3":
        return _speak_pyttsx3(text)

    # ── edge-tts 시도 ─────────────────────────────────────────────────────
    try:
        import edge_tts  # noqa: F401 (importable 확인용)
    except ImportError:
        logger.warning("edge-tts 미설치 → pip install edge-tts")
        return _speak_pyttsx3(text)

    try:
        # 새 이벤트 루프로 비동기 실행 (동기 컨텍스트에서 호출)
        loop = asyncio.new_event_loop()
        try:
            mp3_bytes = loop.run_until_complete(_edge_tts_bytes(text, voice))
        finally:
            loop.close()

        if not mp3_bytes:
            logger.warning("edge-tts: 빈 오디오 반환")
            return _speak_pyttsx3(text)

        return _play_mp3_bytes(mp3_bytes, output_device)

    except Exception:
        logger.exception("edge-tts 합성 오류 → pyttsx3 폴백")
        return _speak_pyttsx3(text)


def synth_pcm(text: str, voice: str = DEFAULT_VOICE, *, timeout: float = 30):
    """
    로컬 엔진 합성 결과를 재생하지 않고 (float32 numpy, samplerate)로 반환.
    풀듀플렉스 경로에서 AEC 참조 신호로 쓰기 위함. 실패 시 None.
    """
    if not text or not text.strip():
        return None
    try:
        if _uses_macos_tts():
            return _synth_macos_pcm(text, timeout=timeout)
        loop = asyncio.new_event_loop()
        try:
            mp3_bytes = loop.run_until_complete(asyncio.wait_for(_edge_tts_bytes(text, voice), timeout=timeout))
        finally:
            loop.close()
        if not mp3_bytes:
            return None

        import soundfile as sf
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
                tmp_path = tmp.name
                tmp.write(mp3_bytes)
            data, samplerate = sf.read(tmp_path, dtype="float32")
            if getattr(data, "ndim", 1) > 1:
                data = data.mean(axis=1)
            return data, int(samplerate)
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass
    except Exception:
        logger.exception("synth_pcm 실패")
        return None


def stop() -> None:
    """현재 재생 중인 TTS가 있으면 즉시 중단."""
    try:
        import sounddevice as sd

        sd.stop()
    except Exception:
        pass
    _PLAYBACK_ACTIVE.clear()


def _play_mp3_bytes(mp3_bytes: bytes, output_device=None) -> bool:
    """MP3 바이트를 sounddevice로 재생."""
    import soundfile as sf

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
            tmp_path = tmp.name
            tmp.write(mp3_bytes)

        data, samplerate = sf.read(tmp_path, dtype="float32")
        return _play_pcm(data, int(samplerate), output_device)

    except Exception:
        _PLAYBACK_ACTIVE.clear()
        logger.exception("MP3 디코딩 실패")
        return False

    finally:
        _PLAYBACK_ACTIVE.clear()
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except Exception:
                pass


def _speak_pyttsx3(text: str) -> bool:
    """pyttsx3 폴백 TTS (오프라인, Windows SAPI 음성)."""
    try:
        import pyttsx3
    except ImportError:
        logger.error("pyttsx3 미설치 → pip install pyttsx3")
        return False

    try:
        engine = pyttsx3.init()
        # 한국어 음성 있으면 선택
        voices = engine.getProperty("voices")
        for v in voices:
            if "korean" in v.name.lower() or "ko" in (v.id or "").lower():
                engine.setProperty("voice", v.id)
                break
        engine.setProperty("rate", 175)
        engine.say(text)
        engine.runAndWait()
        return True
    except Exception:
        logger.exception("pyttsx3 오류")
        return False


def list_voices() -> None:
    """사용 가능한 edge-tts 한국어 음성 출력 (디버그용)."""
    async def _list():
        import edge_tts
        voices = await edge_tts.list_voices()
        ko_voices = [v for v in voices if v["Locale"].startswith("ko")]
        for v in ko_voices:
            print(f"  {v['ShortName']:35s}  {v['Gender']}  {v['FriendlyName']}")

    try:
        asyncio.run(_list())
    except ImportError:
        print("edge-tts 미설치: pip install edge-tts")


if __name__ == "__main__":
    print("=== 한국어 edge-tts 음성 목록 ===")
    list_voices()
    print("\n=== 테스트 재생 ===")
    speak("안녕하세요. 저는 아리아입니다. 오늘도 좋은 하루 되세요.")
