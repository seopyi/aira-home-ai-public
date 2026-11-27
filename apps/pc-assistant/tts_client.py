from __future__ import annotations

import io
import logging
import re
import time

from openai import OpenAI
from audio_input import audio_device_session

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
    text = re.sub(r"[\U0001f000-\U0001faff\u2600-\u27bf\ufe0e\ufe0f\u200d]", "", text)
    return text.strip()


def speak_tts(client: OpenAI | None, text: str, session_id: str | None = None) -> None:
    if not text:
        return
    from aria_core.home_audio import home_audio_allowed
    if not home_audio_allowed():
        logger.info("Home speech suppressed by away mode")
        return
    text = _strip_for_voice(text)

    from aria_core.ai_policy import paid_ai_allowed
    if USE_LOCAL_TTS or not paid_ai_allowed():
        import local_tts

        started = time.monotonic()
        success = local_tts.speak(text, voice=LOCAL_TTS_VOICE, output_device=OUTPUT_DEVICE)
        elapsed_ms = int((time.monotonic()-started)*1000)
        logger.info("TTS completed: success=%s total_ms=%s text_chars=%s", success, elapsed_ms, len(text))
        if success:
            try:
                from db.usage_log import log_tts

                log_tts(session_id, len(text), is_local=True, latency_ms=elapsed_ms)
            except Exception:
                pass
            return
        logger.warning("Local TTS failed. Paid fallback is disabled.")

    if not paid_ai_allowed():
        raise RuntimeError("로컬 음성 출력에 실패했어요. 유료 API 호출은 차단되어 있어요.")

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
    with audio_device_session():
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
