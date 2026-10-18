from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import logging
import threading
from typing import Iterable

import numpy as np
import sounddevice as sd


VAD_COMPATIBLE_SAMPLE_RATES = (16000, 32000, 48000, 8000)
logger = logging.getLogger("assistant.audio_input")
_device_lock = threading.RLock()
_active_audio_sessions = 0


@contextmanager
def audio_device_session():
    """Keep device indices/stream handles valid until recording or playback ends."""
    global _active_audio_sessions
    with _device_lock:
        _active_audio_sessions += 1
    try:
        yield
    finally:
        with _device_lock:
            _active_audio_sessions -= 1


def refresh_audio_devices() -> bool:
    """Re-enumerate hot-plugged devices only when this process owns no streams.

    sounddevice has no public device-refresh API. Keep its PortAudio lifecycle
    calls here: termination invalidates all device indices and stream handles.
    Callers must resolve the configured device name again after this succeeds.
    """
    with _device_lock:
        if _active_audio_sessions:
            return False
        if sd._initialized > 1:
            logger.warning("Audio device refresh deferred: PortAudio has multiple initialization owners")
            return False
        try:
            # Convenience play()/rec() retain a stopped stream until stop().
            if sd._initialized:
                sd.stop()
                sd._terminate()
            sd._initialize()
            logger.info("Audio device list refreshed after microphone failure")
            return True
        except Exception:
            logger.exception("Audio device list refresh failed")
            return False


@dataclass(frozen=True)
class InputStreamConfig:
    device: int | str | None
    samplerate: int
    channels: int
    device_name: str


def _iter_input_devices() -> list[tuple[int, dict]]:
    devices = sd.query_devices()
    if not devices:
        return []
    return [
        (idx, dict(info))
        for idx, info in enumerate(devices)
        if int(info.get("max_input_channels", 0) or 0) > 0
    ]


def _default_input_index() -> int | None:
    try:
        default_input = sd.default.device[0]
    except Exception:
        return None
    if isinstance(default_input, int) and default_input >= 0:
        return default_input

    try:
        hostapis = sd.query_hostapis()
    except Exception:
        return None
    for host in hostapis:
        idx = int(host.get("default_input_device", -1) or -1)
        if idx >= 0:
            return idx
    return None


def resolve_input_device(device_preference) -> tuple[int | str | None, dict]:
    input_devices = _iter_input_devices()
    if not input_devices:
        raise RuntimeError(
            "사용 가능한 입력 장치를 찾지 못했어요. macOS 마이크 권한과 블루투스 마이크 연결 상태를 먼저 확인해 주세요."
        )

    if device_preference in (None, "", "default", "None"):
        default_idx = _default_input_index()
        if default_idx is not None:
            for idx, info in input_devices:
                if idx == default_idx:
                    return idx, info
        idx, info = input_devices[0]
        return idx, info

    if isinstance(device_preference, int):
        for idx, info in input_devices:
            if idx == device_preference:
                return idx, info
        raise RuntimeError(f"입력 장치 번호 {device_preference} 를 찾지 못했어요.")

    wanted = str(device_preference).strip().lower()
    exact_match = None
    partial_match = None
    for idx, info in input_devices:
        name = str(info.get("name") or "")
        normalized = name.strip().lower()
        if normalized == wanted:
            exact_match = (idx, info)
            break
        if wanted in normalized and partial_match is None:
            partial_match = (idx, info)
    if exact_match:
        return exact_match
    if partial_match:
        return partial_match

    raise RuntimeError(f"입력 장치 {device_preference!r} 를 찾지 못했어요.")


def choose_input_stream_config(
    device_preference,
    *,
    requested_samplerate: int,
    channels: int = 1,
    candidate_samplerates: Iterable[int] | None = None,
) -> InputStreamConfig:
    device, info = resolve_input_device(device_preference)
    device_name = str(info.get("name") or device)
    max_channels = max(1, int(info.get("max_input_channels", 1) or 1))
    stream_channels = min(max_channels, max(1, int(channels or 1)))

    default_rate = int(float(info.get("default_samplerate") or requested_samplerate or 16000))
    candidates = []
    seen = set()
    for rate in list(candidate_samplerates or []) + [requested_samplerate, default_rate]:
        safe_rate = int(rate or 0)
        if safe_rate <= 0 or safe_rate in seen:
            continue
        seen.add(safe_rate)
        candidates.append(safe_rate)

    last_error: Exception | None = None
    for samplerate in candidates:
        try:
            sd.check_input_settings(
                device=device,
                samplerate=samplerate,
                channels=stream_channels,
            )
            return InputStreamConfig(
                device=device,
                samplerate=samplerate,
                channels=stream_channels,
                device_name=device_name,
            )
        except Exception as exc:
            last_error = exc

    if last_error:
        raise RuntimeError(
            f"입력 장치 {device_name} 를 열 수 없어요. 지원 샘플레이트를 다시 확인해 주세요. ({last_error})"
        ) from last_error

    raise RuntimeError(f"입력 장치 {device_name} 설정을 확인하지 못했어요.")


def resample_audio(audio: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    if arr.size == 0 or source_rate == target_rate:
        return arr.astype(np.float32, copy=False)

    duration = arr.size / float(source_rate)
    source_x = np.linspace(0.0, duration, num=arr.size, endpoint=False)
    target_size = max(1, int(round(duration * target_rate)))
    target_x = np.linspace(0.0, duration, num=target_size, endpoint=False)
    return np.interp(target_x, source_x, arr).astype(np.float32)
