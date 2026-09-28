from __future__ import annotations

import io
import logging
import re

from openai import OpenAI

from config import (
    LOCAL_TTS_VOICE,
    OUTPUT_DEVICE,
    TTS_MODEL,
    TTS_SPEED,
    TTS_VOICE,
    TTS1_USD_PER_1K_CHAR,
    USE_LOCAL_TTS,
)


logger = logging.getLogger("tts_client")


def _strip_for_voice(text: str) -> str:
    """TTS 전 마크다운 기호 제거 — 읽으면 어색한 것들만."""
    text = re.sub(r"\*{1,3}(.+?)\*{1,3}", r"\1", text)   # **굵게**, *기울임*
    text = re.sub(r"`{1,3}[^`]*`{1,3}", "", text)         # `코드`
    text = re.sub(r"^[-*•]\s+", "", text, flags=re.MULTILINE)  # - 목록
    text = re.sub(r"^#+\s+", "", text, flags=re.MULTILINE)     # ## 제목
    text = re.sub(r"\[(.+?)\]\(.+?\)", r"\1", text)        # [링크](url)
    return text.strip()


def speak_tts(client: OpenAI | None, text: str, session_id: str | None = None) -> None:
    if not text:
        return
    text = _strip_for_voice(text)

    if USE_LOCAL_TTS:
        import local_tts

        success = local_tts.speak(text, voice=LOCAL_TTS_VOICE, output_device=OUTPUT_DEVICE)
        if success:
            try:
                from db.usage_log import log_tts

                log_tts(session_id, len(text), is_local=True)
            except Exception:
                pass
            return
        logger.warning("Local TTS failed; falling back to OpenAI TTS.")

    if client is None:
        raise RuntimeError("OpenAI TTS client is not available.")

    chars = len(text)
    tts_usd = (chars / 1000.0) * TTS1_USD_PER_1K_CHAR
    logger.info("TTS API usage: chars=%d usd=%.6f", chars, tts_usd)
    try:
        from db.usage_log import log_tts

        log_tts(session_id, chars, is_local=False)
    except Exception:
        pass

    import sounddevice as sd
    import soundfile as sf

    audio_resp = client.audio.speech.create(
        model=TTS_MODEL,
        voice=TTS_VOICE,
        input=text,
        response_format="wav",
        speed=TTS_SPEED,
    )
    audio_bytes = audio_resp.read()
    data, samplerate = sf.read(io.BytesIO(audio_bytes), dtype="float32")
    sd.play(data, samplerate, device=OUTPUT_DEVICE)
    sd.wait()


def deliver_alert(text: str, client=None, fcm_title: str = "ARIA") -> None:
    """TTS + FCM 동시 발송 — proactive_alert / autonomous_triggers 공용."""
    try:
        speak_tts(client, text)
    except Exception as exc:
        logger.error("TTS alert failed: %s", exc)
    try:
        from fcm_sender import FCMSender
        FCMSender().send_notification(title=fcm_title, body=text)
    except Exception:
        pass
