"""
로컬 TTS - edge-tts 기반 (무료, Microsoft Azure 음성)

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
import tempfile
import threading

logger = logging.getLogger("local_tts")

DEFAULT_VOICE = "ko-KR-SunHiNeural"
_PLAYBACK_ACTIVE = threading.Event()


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
    edge-tts로 텍스트를 합성 후 sounddevice로 재생.

    실패 시 pyttsx3로 폴백.
    모두 실패하면 False 반환 → 호출자가 OpenAI TTS 폴백 처리 가능.
    """
    if not text or not text.strip():
        return True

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


def synth_pcm(text: str, voice: str = DEFAULT_VOICE):
    """
    edge-tts 합성 결과를 재생하지 않고 (float32 numpy, samplerate)로 반환.
    풀듀플렉스 경로에서 AEC 참조 신호로 쓰기 위함. 실패 시 None.
    """
    if not text or not text.strip():
        return None
    try:
        loop = asyncio.new_event_loop()
        try:
            mp3_bytes = loop.run_until_complete(_edge_tts_bytes(text, voice))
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
    import sounddevice as sd
    import soundfile as sf

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
            tmp_path = tmp.name
            tmp.write(mp3_bytes)

        data, samplerate = sf.read(tmp_path, dtype="float32")
        _PLAYBACK_ACTIVE.set()
        sd.play(data, samplerate, device=output_device)
        sd.wait()
        _PLAYBACK_ACTIVE.clear()
        return True

    except Exception:
        _PLAYBACK_ACTIVE.clear()
        logger.exception("MP3 재생 실패 → pyttsx3 폴백")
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
