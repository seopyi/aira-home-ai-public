from __future__ import annotations

import time

import numpy as np
import sounddevice as sd

from audio_input import VAD_COMPATIBLE_SAMPLE_RATES, choose_input_stream_config
from config import CHANNELS, INPUT_DEVICE, SAMPLE_RATE


def main() -> None:
    cfg = choose_input_stream_config(
        INPUT_DEVICE,
        requested_samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        candidate_samplerates=VAD_COMPATIBLE_SAMPLE_RATES,
    )
    frame_size = int(cfg.samplerate * 0.05)
    print(f"input device: {cfg.device_name}")
    print(f"samplerate: {cfg.samplerate}")
    print(f"channels: {cfg.channels}")
    print("reading microphone RMS for 5 seconds...")

    started_at = time.time()
    with sd.InputStream(
        samplerate=cfg.samplerate,
        channels=cfg.channels,
        dtype="float32",
        device=cfg.device,
        blocksize=frame_size,
    ) as stream:
        while time.time() - started_at < 5.0:
            data, overflowed = stream.read(frame_size)
            mono = np.asarray(data, dtype=np.float32)
            if mono.ndim > 1:
                mono = mono[:, 0]
            rms = float(np.sqrt(np.mean(mono**2))) if mono.size else 0.0
            peak = float(np.max(np.abs(mono))) if mono.size else 0.0
            print(f"rms={rms:.5f} peak={peak:.5f} overflow={overflowed}")


if __name__ == "__main__":
    main()
