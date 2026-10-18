from __future__ import annotations

import math
import os

import numpy as np


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw)
    except ValueError:
        return default


_ENABLE_NOISE_SUPPRESSION = _env_bool("STT_NOISE_SUPPRESSION", True)
_NOISE_REDUCTION_STRENGTH = min(0.95, max(0.0, _env_float("STT_NOISE_REDUCTION_STRENGTH", 0.62)))
_PRE_EMPHASIS = min(0.95, max(0.0, _env_float("STT_PRE_EMPHASIS", 0.18)))
_TARGET_PEAK = min(0.95, max(0.35, _env_float("STT_TARGET_PEAK", 0.82)))
_MAX_GAIN = min(8.0, max(1.0, _env_float("STT_MAX_GAIN", 4.0)))


def to_mono_float(audio_data: np.ndarray) -> np.ndarray:
    arr = np.asarray(audio_data, dtype=np.float32)
    if arr.ndim > 1:
        arr = arr.mean(axis=1)
    if arr.size == 0:
        return arr
    arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
    return np.clip(arr, -1.0, 1.0).astype(np.float32, copy=False)


def is_impulsive_noise(audio_data: np.ndarray) -> bool:
    """Conservatively reject sparse clicks in a short, unamplified VAD frame."""
    arr = np.asarray(audio_data, dtype=np.float32)
    if arr.size < 2:
        return False
    peak = float(np.max(np.abs(arr)))
    if peak < 0.006:
        return False
    rms = float(np.sqrt(np.mean(arr ** 2)))
    return peak / max(rms, 1e-6) >= 6.0 and float(np.mean(np.abs(arr) >= peak * 0.25)) <= 0.12


def _suppress_clicks(arr: np.ndarray, sample_rate: int) -> np.ndarray:
    cleaned = arr.copy()
    frame_size = max(1, int(sample_rate * 0.02))
    for start in range(0, arr.size, frame_size):
        frame = arr[start : start + frame_size]
        if is_impulsive_noise(frame):
            rms = float(np.sqrt(np.mean(frame ** 2)))
            mask = np.abs(frame) >= max(0.006, rms * 3.0)
            cleaned[start : start + frame.size][mask] *= 0.25
    return cleaned


def audio_quality_stats(audio_data: np.ndarray, sample_rate: int) -> dict[str, float]:
    arr = to_mono_float(audio_data)
    if arr.size == 0:
        return {
            "duration_sec": 0.0,
            "rms": 0.0,
            "peak": 0.0,
            "noise_floor": 0.0,
            "snr_db": 0.0,
            "activity": 0.0,
            "clipping": 0.0,
        }

    rms = float(np.sqrt(np.mean(arr ** 2)))
    peak = float(np.max(np.abs(arr)))
    clipping = float(np.mean(np.abs(arr) >= 0.98))

    frame = max(160, int(sample_rate * 0.02))
    usable = arr[: (arr.size // frame) * frame]
    if usable.size >= frame:
        framed = usable.reshape(-1, frame)
        frame_rms = np.sqrt(np.mean(framed ** 2, axis=1) + 1e-12)
        noise_floor = float(np.percentile(frame_rms, 20))
        active_rms = float(np.percentile(frame_rms, 80))
        activity_gate = max(0.006, noise_floor * 2.0)
        activity = float(np.mean(frame_rms >= activity_gate))
    else:
        noise_floor = rms
        active_rms = peak
        activity = 1.0 if rms >= 0.006 else 0.0

    snr_db = 20.0 * math.log10((active_rms + 1e-6) / (noise_floor + 1e-6))
    return {
        "duration_sec": arr.size / float(sample_rate or 16000),
        "rms": rms,
        "peak": peak,
        "noise_floor": noise_floor,
        "snr_db": snr_db,
        "activity": activity,
        "clipping": clipping,
    }


def _spectral_gate(arr: np.ndarray, sample_rate: int) -> np.ndarray:
    if arr.size < int(sample_rate * 0.25):
        return arr

    frame_len = 1024 if sample_rate >= 16000 else 512
    hop = frame_len // 2
    if arr.size < frame_len:
        return arr

    pad = frame_len
    padded = np.pad(arr, (pad, pad), mode="constant")
    n_frames = 1 + (padded.size - frame_len) // hop
    window = np.hanning(frame_len).astype(np.float32)

    spectra: list[np.ndarray] = []
    energies: list[float] = []
    for idx in range(n_frames):
        start = idx * hop
        frame = padded[start : start + frame_len] * window
        spec = np.fft.rfft(frame)
        spectra.append(spec)
        energies.append(float(np.mean(frame ** 2)))

    if not spectra:
        return arr

    energy_arr = np.asarray(energies)
    quiet_count = max(3, int(len(energy_arr) * 0.20))
    quiet_idx = np.argsort(energy_arr)[:quiet_count]
    noise_mag = np.median([np.abs(spectra[i]) for i in quiet_idx], axis=0)

    out = np.zeros_like(padded, dtype=np.float32)
    weight = np.zeros_like(padded, dtype=np.float32)
    floor_ratio = 0.18
    for idx, spec in enumerate(spectra):
        mag = np.abs(spec)
        phase = np.exp(1j * np.angle(spec))
        cleaned_mag = mag - (noise_mag * _NOISE_REDUCTION_STRENGTH)
        cleaned_mag = np.maximum(cleaned_mag, mag * floor_ratio)
        cleaned = np.fft.irfft(cleaned_mag * phase, n=frame_len).astype(np.float32)
        start = idx * hop
        out[start : start + frame_len] += cleaned * window
        weight[start : start + frame_len] += window ** 2

    out = out / np.maximum(weight, 1e-6)
    return out[pad : pad + arr.size].astype(np.float32, copy=False)


def enhance_for_stt(audio_data: np.ndarray, sample_rate: int) -> np.ndarray:
    arr = to_mono_float(audio_data)
    if arr.size == 0:
        return arr

    if _ENABLE_NOISE_SUPPRESSION:
        arr = _suppress_clicks(arr, sample_rate)

    arr = arr - float(np.mean(arr))

    if _PRE_EMPHASIS > 0 and arr.size > 1:
        emphasized = arr.copy()
        emphasized[1:] = emphasized[1:] - (_PRE_EMPHASIS * emphasized[:-1])
        arr = emphasized

    if _ENABLE_NOISE_SUPPRESSION:
        arr = _spectral_gate(arr, sample_rate)

    rms = float(np.sqrt(np.mean(arr ** 2))) if arr.size else 0.0
    gate = max(0.0025, rms * 0.10)
    arr = np.where(np.abs(arr) < gate, arr * 0.30, arr)

    peak = float(np.max(np.abs(arr))) if arr.size else 0.0
    if peak > 1e-6:
        arr = arr * min(_MAX_GAIN, _TARGET_PEAK / peak)

    fade = min(160, arr.size // 8)
    if fade > 1:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        arr[:fade] *= ramp
        arr[-fade:] *= ramp[::-1]

    return np.clip(arr, -1.0, 1.0).astype(np.float32, copy=False)
