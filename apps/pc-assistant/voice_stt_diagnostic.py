from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf

import local_stt
from audio_enhancement import audio_quality_stats, enhance_for_stt
from audio_input import VAD_COMPATIBLE_SAMPLE_RATES, choose_input_stream_config
from config import CHANNELS, INPUT_DEVICE, LOCAL_STT_MODEL, SAMPLE_RATE
from stt_corrections import correct_stt_text, user_corrections_path


def _record_to_temp(seconds: float) -> Path:
    stream_config = choose_input_stream_config(
        INPUT_DEVICE,
        requested_samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        candidate_samplerates=VAD_COMPATIBLE_SAMPLE_RATES,
    )
    print(
        f"recording {seconds:.1f}s | device={stream_config.device} "
        f"{stream_config.device_name!r} | {stream_config.samplerate}Hz"
    )
    audio = sd.rec(
        int(seconds * stream_config.samplerate),
        samplerate=stream_config.samplerate,
        channels=stream_config.channels,
        dtype=np.float32,
        device=stream_config.device,
    )
    sd.wait()
    path = Path(tempfile.gettempdir()) / "aria_stt_diagnostic.wav"
    sf.write(path, audio, stream_config.samplerate)
    return path


def _transcribe(path: Path) -> str:
    local_stt.set_model_size(LOCAL_STT_MODEL)
    text = local_stt.transcribe(path)
    return "" if text is None else text


def _show_audio_quality(path: Path) -> None:
    audio, sr = sf.read(str(path), dtype="float32")
    before = audio_quality_stats(audio, int(sr or SAMPLE_RATE))
    enhanced = enhance_for_stt(audio, int(sr or SAMPLE_RATE))
    after = audio_quality_stats(enhanced, int(sr or SAMPLE_RATE))
    print(f"quality before: snr={before['snr_db']:.1f}dB rms={before['rms']:.4f} "
          f"activity={before['activity']:.2f} clipping={before['clipping']:.4f}")
    print(f"quality after : snr={after['snr_db']:.1f}dB rms={after['rms']:.4f} "
          f"activity={after['activity']:.2f} clipping={after['clipping']:.4f}")
    print(f"verdict       : {_quality_verdict(before, after)}")


def _quality_verdict(before: dict[str, float], after: dict[str, float]) -> str:
    snr = after["snr_db"]
    clipping = max(before["clipping"], after["clipping"])
    activity = before["activity"]

    if clipping >= 0.005:
        return "bad - mic gain is too high or audio is clipping; lower input gain."
    if snr >= 20.0:
        return "excellent - noise should rarely be the main STT problem."
    if snr >= 12.0:
        return "good - usable for Korean commands, minor errors may remain."
    if snr >= 7.0:
        return "fair - recognition will be fragile; move closer or reduce room noise."
    if activity <= 0.05:
        return "quiet - little speech detected; check mic device, gain, or distance."
    return "poor - background noise is too close to speech; headset/near-field mic recommended."


def _show_text(text: str) -> None:
    corrected = correct_stt_text(text)
    print(f"raw       : {text}")
    print(f"corrected : {corrected}")


def _load_user_corrections() -> dict:
    path = user_corrections_path()
    if not path.exists():
        return {"phrases": {}, "words": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"phrases": {}, "words": {}}
    if not isinstance(data, dict):
        return {"phrases": {}, "words": {}}
    data.setdefault("phrases", {})
    data.setdefault("words", {})
    return data


def _add_correction(pair: str, *, word: bool = False) -> None:
    if "=" not in pair:
        raise SystemExit("--add expects wrong=right")
    wrong, right = [part.strip() for part in pair.split("=", 1)]
    if not wrong or not right:
        raise SystemExit("--add expects non-empty wrong=right")

    data = _load_user_corrections()
    bucket = "words" if word else "phrases"
    data.setdefault(bucket, {})[wrong] = right

    path = user_corrections_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"saved {bucket} correction: {wrong!r} => {right!r}")
    print(f"path: {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Diagnose ARIA Korean STT and correction behavior.")
    parser.add_argument("--text", help="Show correction output for a text sample.")
    parser.add_argument("--wav", type=Path, help="Transcribe an existing WAV/audio file.")
    parser.add_argument("--record", type=float, help="Record N seconds, then transcribe.")
    parser.add_argument("--quality-only", action="store_true", help="Only measure audio quality; skip STT model loading.")
    parser.add_argument("--add", help="Add a user correction as wrong=right.")
    parser.add_argument("--word", action="store_true", help="With --add, store as a single-word correction.")
    parser.add_argument("--path", action="store_true", help="Print the user correction JSON path.")
    args = parser.parse_args()

    if args.path:
        print(user_corrections_path())

    if args.add:
        _add_correction(args.add, word=args.word)

    if args.text:
        _show_text(args.text)

    audio_path: Path | None = None
    if args.wav:
        audio_path = args.wav
    elif args.record:
        audio_path = _record_to_temp(args.record)

    if audio_path:
        _show_audio_quality(audio_path)
        if not args.quality_only:
            raw = _transcribe(audio_path)
            _show_text(raw)


if __name__ == "__main__":
    main()
