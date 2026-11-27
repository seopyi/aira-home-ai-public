from __future__ import annotations

import sys
import logging
import subprocess
from dataclasses import dataclass
from functools import lru_cache


logger = logging.getLogger("assistant.desktop_platform")


@dataclass(frozen=True)
class DesktopPlatformProfile:
    os_id: str
    os_label: str
    supports_native_beep: bool
    startup_notes: tuple[str, ...]


def get_desktop_platform_profile() -> DesktopPlatformProfile:
    if sys.platform == "win32":
        return DesktopPlatformProfile(
            os_id="windows",
            os_label="Windows",
            supports_native_beep=True,
            startup_notes=("winsound beep", "startup folder or scheduled task"),
        )
    if sys.platform == "darwin":
        return DesktopPlatformProfile(
            os_id="macos",
            os_label="macOS",
            supports_native_beep=False,
            startup_notes=("terminal bell or local TTS", "launchd for always-on mode"),
        )
    if sys.platform.startswith("linux"):
        return DesktopPlatformProfile(
            os_id="linux",
            os_label="Linux",
            supports_native_beep=False,
            startup_notes=("terminal bell or local TTS", "systemd for always-on mode"),
        )
    return DesktopPlatformProfile(
        os_id="unknown",
        os_label=sys.platform,
        supports_native_beep=False,
        startup_notes=("terminal bell fallback",),
    )


def _terminal_bell() -> None:
    print("\a", end="", flush=True)


_MAC_PAUSE_MEDIA = """
ObjC.import("AppKit");
const runningApp = (id) =>
    $.NSRunningApplication.runningApplicationsWithBundleIdentifier(id).count > 0;
const pauseMedia = "document.querySelectorAll('audio,video').forEach(m => { if (!m.paused && !m.ended) m.pause(); }); void 0";
for (const id of ["com.apple.Music", "com.spotify.client", "com.google.Chrome", "com.apple.Safari"]) {
    if (!runningApp(id)) continue;
    try {
        const app = Application(id);
        if (id === "com.apple.Music" || id === "com.spotify.client") {
            if (app.playerState() === "playing") app.pause();
        } else {
            for (const win of app.windows()) {
                for (const tab of win.tabs()) {
                    try {
                        if (id === "com.google.Chrome") tab.execute({ javascript: pauseMedia });
                        else app.doJavaScript(pauseMedia, { in: tab });
                    } catch (error) {
                        if ([-1743, -2700].includes(error.errorNumber)) throw error;
                    }
                }
            }
        }
    } catch (error) {
        console.log(id + ": " + error.message);
    }
}
"""


def pause_media_for_wake() -> None:
    """Pause supported playback before the chime without toggling or launching apps."""
    from aria_core.integrations.music import pause

    pause()
    if sys.platform == "darwin":
        try:
            result = subprocess.run(
                ["/usr/bin/osascript", "-l", "JavaScript", "-e", _MAC_PAUSE_MEDIA],
                capture_output=True, text=True, errors="replace", timeout=0.4,
            )
            if result.returncode or result.stderr.strip():
                logger.debug("Some media could not be paused: %s", result.stderr.strip())
        except (OSError, subprocess.TimeoutExpired):
            logger.debug("Media pause could not complete before the chime", exc_info=True)


def play_beep(*, output_device=None) -> bool:
    from aria_core.home_audio import home_audio_allowed
    if not home_audio_allowed():return False
    profile = get_desktop_platform_profile()
    if profile.os_id == "windows":
        try:
            import winsound

            winsound.MessageBeep()
            return True
        except Exception:
            pass
    try:
        import numpy as np
        import local_tts

        rate = 16000
        duration = 0.16
        samples = np.arange(int(rate * duration), dtype=np.float32) / rate
        tone = (0.18 * np.sin(2 * np.pi * 880 * samples)).astype(np.float32)
        fade = int(rate * 0.01)
        tone[:fade] *= np.linspace(0, 1, fade)
        tone[-fade:] *= np.linspace(1, 0, fade)
        if local_tts._play_pcm(tone, rate, output_device):
            return home_audio_allowed()
    except Exception:
        logger.warning("Wake confirmation tone failed", exc_info=True)
    _terminal_bell()
    return False


@lru_cache(maxsize=4)
def _wake_ack_pcm(text: str, voice: str | None):
    import local_tts

    return local_tts.synth_pcm(text, voice=voice or local_tts.DEFAULT_VOICE, timeout=3.0)


@lru_cache(maxsize=1)
def _wake_chime_pcm():
    """A short glass-bell strike with a soft attack and fading overtones."""
    import numpy as np

    rate = 24000
    samples = np.arange(int(rate * .55), dtype=np.float32) / rate
    tone = np.zeros_like(samples)
    for frequency, strength, decay in ((1046.5, 1.0, .14), (2888.3, .16, .065), (5651.1, .035, .035)):
        tone += strength * np.sin(2 * np.pi * frequency * samples) * np.exp(-samples / decay)
    tone *= 1 - np.exp(-samples / .003)
    fade = int(rate * .025)
    tone[-fade:] *= np.linspace(1, 0, fade)
    tone *= .24 / float(np.max(np.abs(tone)))
    return tone.astype(np.float32), rate


def prepare_wake_ack(mode: str | None, text: str | None, *, local_tts_voice: str | None = None) -> None:
    """Prepare a short acknowledgement before opening the wake microphone."""
    normalized_mode = (mode or "beep").strip().lower()
    if normalized_mode == "chime":
        _wake_chime_pcm()
    elif normalized_mode == "tts":
        if _wake_ack_pcm(text or "네", local_tts_voice) is None:
            logger.warning("Wake confirmation speech unavailable; using speaker tone")


def play_wake_ack(
    mode: str | None,
    text: str | None,
    *,
    output_device=None,
    local_tts_voice: str | None = None,
) -> bool:
    from aria_core.home_audio import home_audio_allowed
    if not home_audio_allowed():return False
    normalized_mode = (mode or "beep").strip().lower()
    if normalized_mode == "none":
        return False

    if normalized_mode == "chime":
        try:
            import local_tts

            return bool(local_tts._play_pcm(*_wake_chime_pcm(), output_device)) and home_audio_allowed()
        except Exception:
            logger.warning("Wake chime failed", exc_info=True)
            return False

    if normalized_mode == "beep":
        return play_beep(output_device=output_device)

    if normalized_mode != "tts":
        return play_beep(output_device=output_device)

    def _speak_ack() -> bool:
        try:
            import local_tts

            prepared = _wake_ack_pcm(text or "네", local_tts_voice)
            success = prepared is not None and local_tts._play_pcm(*prepared, output_device)
            if not success:
                return play_beep(output_device=output_device)
            return home_audio_allowed()
        except Exception:
            return play_beep(output_device=output_device)

    # Finish the acknowledgement before command recording starts, so the
    # assistant does not transcribe its own reply as the user's command.
    return _speak_ack()


def poll_console_command() -> str | None:
    if sys.platform == "win32":
        import msvcrt

        if not msvcrt.kbhit():
            return None

        line_chars: list[str] = []
        while True:
            ch = msvcrt.getwche()
            if ch in ("\r", "\n"):
                print()
                break
            line_chars.append(ch)
        raw = "".join(line_chars).strip().lower()
        return raw if raw else "enter"

    import select

    rlist, _, _ = select.select([sys.stdin], [], [], 0)
    if not rlist:
        return None
    line = sys.stdin.readline()
    if line == "":
        return None
    raw = line.strip().lower()
    return raw if raw else "enter"
