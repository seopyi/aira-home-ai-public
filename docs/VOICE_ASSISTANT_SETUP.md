# Voice Assistant Setup Guide

## What This Desktop App Is

`apps/pc-assistant` is the desktop voice client.

It handles:

- microphone input
- wake word listening
- local STT and TTS
- sending the real assistant request to the FastAPI server

The packaging-friendly desktop entrypoint is now:

- `apps/pc-assistant/voice_assistant_entry.py`

That wrapper does three things before the assistant starts:

1. prepares `data/` and `logs/`
2. creates a local `.env` from the bundled template when needed
3. initializes the SQLite database automatically

## Recommended Runtime Mode

For real use, the easiest setup is:

- desktop client: microphone + speaker + wake word
- server: reasoning, planning, agenda, assistant response

Recommended `.env` values:

```env
USE_REMOTE_SERVER=true
ARIA_SERVER_URL=http://127.0.0.1:8000
USE_LOCAL_STT=true
LOCAL_STT_MODEL=base
USE_LOCAL_TTS=true
LOCAL_TTS_VOICE=ko-KR-SunHiNeural
TTS_ENABLED=true
INPUT_DEVICE=default
OUTPUT_DEVICE=default
DATABASE_URL=
```

In this mode, the desktop client usually does not need `OPENAI_API_KEY`.
If you disable remote server mode or disable local STT/TTS, then the desktop client may need its own API key.

## How To Run From Source

From the repo root:

```powershell
python -m uvicorn apps.server.main:app --host 127.0.0.1 --port 8000
```

In another terminal:

```powershell
cd apps/pc-assistant
python voice_assistant_entry.py
```

Or use the helper:

```powershell
run-pc-assistant.bat
```

## Audio Device Setup

The desktop client can now read device settings from `.env`.

Examples:

```env
INPUT_DEVICE=default
OUTPUT_DEVICE=default
```

```env
INPUT_DEVICE=1
OUTPUT_DEVICE=3
```

To inspect device indexes:

```powershell
cd apps/pc-assistant
python list_audio_devices.py
```

## What Happens On Startup

On startup, the client:

1. loads `.env` from the desktop app folder first
2. initializes local SQLite in `data/calendar.db` when needed
3. prints a startup banner
4. tries to start wake word listening

If wake word support cannot start, the app should still stay usable in Enter-key fallback mode.

## Important Limits

- `faster-whisper` models may download on first use if the model is not already cached.
- `edge-tts` needs network access. If it fails, the app tries to fall back to `pyttsx3`.
- If the FastAPI server is not running, the desktop client can still launch, but full assistant reasoning may not be available in the recommended remote-server mode.
