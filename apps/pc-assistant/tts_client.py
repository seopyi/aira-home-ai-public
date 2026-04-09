from __future__ import annotations

import io
import logging

from openai import OpenAI

from config import (
    LOCAL_TTS_VOICE,
    OUTPUT_DEVICE,
    TTS_MODEL,
    TTS_VOICE,
    TTS1_USD_PER_1K_CHAR,
    USE_LOCAL_TTS,
)


logger = logging.getLogger("tts_client")


def speak_tts(client: OpenAI | None, text: str, session_id: str | None = None) -> None:
    if not text:
        return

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

    chars = len(text)
    tts_usd = (chars / 1000.0) * TTS1_USD_PER_1K_CHAR
    logger.info("TTS API usage: chars=%d usd=%.6f", chars, tts_usd)
    try:
        from db.usage_log import log_tts

        log_tts(session_id, chars, is_local=False)
    except Exception:
        pass

    if client is None:
        raise RuntimeError("OpenAI TTS client is not available.")

    import sounddevice as sd
    import soundfile as sf

    audio_resp = client.audio.speech.create(
        model=TTS_MODEL,
        voice=TTS_VOICE,
        input=text,
        response_format="wav",
    )
    audio_bytes = audio_resp.read()
    data, samplerate = sf.read(io.BytesIO(audio_bytes), dtype="float32")
    sd.play(data, samplerate, device=OUTPUT_DEVICE)
    sd.wait()
