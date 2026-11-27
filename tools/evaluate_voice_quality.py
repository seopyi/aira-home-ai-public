"""Offline Korean STT benchmark using synthesized speech and reproducible noise.

This measures the supplied fixtures, not real microphone/user accuracy. No audio
is played, recorded, uploaded, or sent to a paid service.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "apps/pc-assistant"), str(ROOT)]
import local_stt
from audio_input import resample_audio
from aria_core.text.domain import normalize_domain_text

PHRASES = {
    "library": "아리아 내일 오전 아홉 시에 도서관 일정 추가해 줘",
    "change": "아리아 도서관 일정 삭제하지 말고 오전 열 시로 바꿔 줘",
    "query": "아리아 이번 주에 잡힌 약속 좀 알려 줘",
    "alarm": "아리아 내일 오전 일곱 시 삼십 분에 깨워 줘",
    "task": "아리아 세탁은 끝냈으니까 완료 처리해 줘",
}
KEYS = {"library": ("내일", "오전9시", "도서관"), "change": ("삭제하지말고", "오전10시", "바꿔"),
        "query": ("이번주", "약속"), "alarm": ("내일", "오전7시30분", "깨워"), "task": ("세탁", "완료")}


def normalized(text):
    return re.sub(r"[^가-힣0-9a-z]", "", normalize_domain_text(text).lower())


def edit_distance(left, right):
    last = list(range(len(right)+1))
    for i, char in enumerate(left, 1):
        row = [i]
        for j, other in enumerate(right, 1):
            row.append(min(row[-1]+1, last[j]+1, last[j-1]+(char != other)))
        last = row
    return last[-1]


def keyboard(length, rng):
    noise = np.zeros(length, dtype=np.float32)
    for start in range(1000, length-200, 2800):
        width = int(rng.integers(40, 180))
        noise[start:start+width] += rng.normal(0, .20, width) * np.exp(-np.arange(width)/35)
    return noise


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--audio-dir", type=Path, default=Path("/tmp/aria-stt-quality"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--modes", default="raw,pipeline")
    parser.add_argument("--short-replies", action="store_true", help="Evaluate brief/quiet confirmations separately")
    parser.add_argument("--single-word-replies", action="store_true", help="Include individual affirmations and spoken menu choices")
    args = parser.parse_args(); args.audio_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic(); local_stt.preload()
    warmup = time.monotonic()-started; results = []
    rng = np.random.default_rng(20261004)
    phrases = {"confirm": "응 그렇게 해 줘", "decline": "아니 취소해 줘", "correction": "아니 오전 열 시로"} if args.short_replies else PHRASES
    keys = {"confirm": ("그렇게해",), "decline": ("아니", "취소"), "correction": ("아니", "오전10시")} if args.short_replies else KEYS
    if args.single_word_replies:
        if not args.short_replies:
            parser.error("--single-word-replies requires --short-replies")
        phrases = {**phrases, "yes": "응", "polite_yes": "네", "formal_yes": "예", "cancel": "취소", "choice": "두 번째 거"}
        keys = {**keys, "yes": ("응",), "polite_yes": ("네",), "formal_yes": ("예",), "cancel": ("취소",), "choice": ("두번째",)}
    for name, phrase in phrases.items():
        source = args.audio_dir / (name+".aiff")
        if not source.exists():
            subprocess.run(["say", "-v", "Yuna", "-r", "180", "-o", str(source), phrase], check=True)
        audio, sr = sf.read(source, dtype="float32")
        if audio.ndim > 1: audio = audio.mean(axis=1)
        audio = resample_audio(audio, sr, 16000)
        clicks = keyboard(len(audio), rng)
        fan = rng.normal(0, 1, len(audio)).astype(np.float32)
        fan = np.convolve(fan, np.ones(5)/5, mode="same").astype(np.float32)
        fan *= np.sqrt(np.mean(audio**2))/max(np.sqrt(np.mean(fan**2)), 1e-6) * .50
        variants = (("clean", audio), ("quiet", audio*.025)) if args.short_replies else (("clean", audio), ("keyboard", audio+clicks), ("fan_keyboard", audio+fan+clicks))
        for variant, sample in variants:
            sample = np.clip(sample, -.98, .98).astype(np.float32)
            path = args.audio_dir / (name+"-"+variant+".wav"); sf.write(path, sample, 16000)
            for mode in args.modes.split(","):
                began = time.monotonic()
                text = local_stt._transcribe_mlx(sample, "ko") if mode == "raw" else local_stt.transcribe(path)
                actual = normalized(text or ""); expected = normalized(phrase)
                row = {"phrase": name, "variant": variant, "mode": mode, "text": text,
                       "seconds": round(time.monotonic()-began, 3), "cer": round(edit_distance(expected, actual)/len(expected), 4),
                       "entities_correct": all(key in actual for key in keys[name])}
                results.append(row); print(json.dumps(row, ensure_ascii=False), flush=True)
    for variant, sample in (("silence", np.zeros(48000, dtype=np.float32)), ("keyboard_only", keyboard(48000, rng)),
                            ("fan_only", rng.normal(0, .008, 48000).astype(np.float32))):
        path = args.audio_dir / (variant+".wav"); sf.write(path, sample, 16000)
        began = time.monotonic(); text = local_stt.transcribe(path)
        results.append({"phrase": "noise_only", "variant": variant, "mode": "pipeline", "text": text,
                        "seconds": round(time.monotonic()-began, 3), "entities_correct": not bool(text)})
        print(json.dumps(results[-1], ensure_ascii=False), flush=True)
    summaries = {}
    for mode in args.modes.split(","):
        rows = [r for r in results if r["mode"] == mode and r["phrase"] != "noise_only"]
        summaries[mode] = {"samples":len(rows), "entities_correct":sum(r["entities_correct"] for r in rows),
                           "mean_cer":round(statistics.mean(r["cer"] for r in rows),4), "median_seconds":round(statistics.median(r["seconds"] for r in rows),3)}
    report = {"fixture": "macOS Yuna synthetic Korean; deterministic clicks and fan noise", "warmup_seconds":round(warmup,3), "summary":summaries, "results":results}
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")
    print(json.dumps(summaries, ensure_ascii=False))


if __name__ == "__main__": main()
