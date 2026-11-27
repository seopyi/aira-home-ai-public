"""Evaluate the real wake VAD/STT pipeline with offline synthesized fixtures.

The stream is replaced by prerecorded synthetic frames. No microphone is opened,
audio is not played, and recognized commands are not executed or stored in a DB.
This does not measure the owner's voice or the physical microphone.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "apps/pc-assistant"), str(ROOT)]
import local_tts
import wake_word_listener as wake
from audio_input import resample_audio


class SyntheticStream:
    active = True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def evaluate(model, audio: np.ndarray) -> dict:
    audio = np.concatenate([np.zeros(8000), audio, np.zeros(16000)]).astype(np.float32)
    packets = iter([(audio[i:i + 320] * 32767).astype(np.int16).tobytes()
                    for i in range(0, len(audio) - 319, 320)])
    heard = []
    listener = wake.WakeWordListener(heard.append, cooldown=0)
    listener._running = True

    def next_frame(**_):
        try:
            return next(packets)
        except StopIteration:
            listener._running = False
            return np.zeros(320, dtype=np.int16).tobytes()

    started = time.monotonic()
    with (
        patch.object(listener, "_get_model", return_value=model),
        patch.object(listener, "_dispatch_wake", side_effect=heard.append),
        patch.object(listener._audio_queue, "get", side_effect=next_frame),
        patch.object(wake, "choose_input_stream_config", return_value=SimpleNamespace(
            device=0, device_name="synthetic fixture", samplerate=16000, channels=1)),
        patch.object(wake.sd, "InputStream", return_value=SyntheticStream()),
    ):
        listener._run()
    return {"detected": bool(heard), "seconds": round(time.monotonic() - started, 3),
            "transcripts": [payload["text"] for payload in heard],
            "commands": [payload.get("command_text") for payload in heard]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--extended", action="store_true", help="Include conversational calls and misleading name mentions")
    args = parser.parse_args()
    model = wake.WakeWordListener(lambda *_: None)._get_model()
    if model is None:
        raise RuntimeError("Local wake model is unavailable")
    rng = np.random.default_rng(20261005)
    rows = []
    phrases = [("아리아", True), ("아리야", True),
               ("아리아 내일 일정 알려줘", True), ("마리아", False), ("말이야", False)]
    if args.extended:
        phrases += [("헤이 요 아리아", True), ("저기 아리아 내일 일정 알려줘", True),
                    ("아리아 내일 할 일 좀 알려줘", True), ("아리아드네", False),
                    ("그 사람이 아리아라고 불렀어", False), ("헤이 마리아", False),
                    ("아리랑 노래", False), ("내일 일정은 없어요", False)]
    for phrase, expected in phrases:
        pcm, sr = local_tts._synth_macos_pcm(phrase)
        pcm = resample_audio(pcm, sr, 16000)
        for variant in ("normal", "quiet", "keyboard_fan"):
            audio = pcm * (.025 if variant == "quiet" else .5)
            if variant == "keyboard_fan":
                audio = audio + rng.normal(0, .001, len(audio)).astype(np.float32)
                for pos in range(300, len(audio) - 80, 2700):
                    audio[pos:pos + 80] += rng.normal(0, .06, 80) * np.exp(-np.arange(80) / 15)
            row = {"phrase": phrase, "variant": variant, "expected": expected,
                   **evaluate(model, np.clip(audio, -.98, .98))}
            row["passed"] = row["detected"] == expected
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    for variant, audio in (("silence", np.zeros(32000)),
                           ("fan_only", rng.normal(0, .002, 32000)),
                           ("keyboard_only", np.zeros(32000))):
        if variant == "keyboard_only":
            for pos in range(300, len(audio) - 80, 2700):
                audio[pos:pos + 80] += rng.normal(0, .06, 80) * np.exp(-np.arange(80) / 15)
        row = {"phrase": "noise", "variant": variant, "expected": False, **evaluate(model, audio)}
        row["passed"] = not row["detected"]
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)
    report = {"fixture": "Offline macOS Korean speech, quiet scaling, seeded keyboard/fan noise",
              "physical_voice_verified": False, "passed": sum(row["passed"] for row in rows),
              "total": len(rows), "results": rows}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
