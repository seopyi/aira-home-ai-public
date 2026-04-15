from __future__ import annotations

import sys
from dataclasses import dataclass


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


def play_beep() -> None:
    profile = get_desktop_platform_profile()
    if profile.os_id == "windows":
        try:
            import winsound

            winsound.MessageBeep()
            return
        except Exception:
            pass
    _terminal_bell()


def play_wake_ack(
    mode: str | None,
    text: str | None,
    *,
    output_device=None,
    local_tts_voice: str | None = None,
) -> None:
    normalized_mode = (mode or "beep").strip().lower()
    if normalized_mode == "none":
        return

    if normalized_mode == "beep":
        play_beep()
        return

    if normalized_mode != "tts":
        play_beep()
        return

    def _speak_ack() -> None:
        try:
            import local_tts

            local_tts.speak(
                text or "네",
                voice=local_tts_voice,
                output_device=output_device,
            )
        except Exception:
            play_beep()

    import threading

    threading.Thread(target=_speak_ack, daemon=True).start()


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
    raw = sys.stdin.readline().strip().lower()
    return raw if raw else "enter"
