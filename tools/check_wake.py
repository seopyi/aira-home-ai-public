"""Verify wake readiness and one real spoken call without saving audio or DB rows."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "apps" / "pc-assistant"), str(ROOT)]

from audio_input import choose_input_stream_config, VAD_COMPATIBLE_SAMPLE_RATES
from config import CHANNELS, INPUT_DEVICE, SAMPLE_RATE, VOICE_ACCESS_MODE, WAKE_SPEAKER_GATE, WAKE_SPEAKER_MIN_SIM
from voice_profiles import VoiceProfileManager
from wake_word_listener import WakeWordListener


def main() -> int:
    parser = argparse.ArgumentParser(description='마이크에 "아리아"라고 말해 웨이크워드 확인')
    parser.add_argument("--seconds", type=float, default=30)
    args = parser.parse_args()
    try:
        cfg = choose_input_stream_config(INPUT_DEVICE, requested_samplerate=SAMPLE_RATE,
                                        channels=CHANNELS, candidate_samplerates=VAD_COMPATIBLE_SAMPLE_RATES)
    except Exception as exc:
        print(f"마이크를 사용할 수 없습니다: {exc}")
        return 1
    print(f"마이크: {cfg.device_name} · {cfg.samplerate}Hz", flush=True)
    profiles = VoiceProfileManager()
    def verify(audio, rate):
        if not profiles.has_profiles or VOICE_ACCESS_MODE == "off":
            return True
        match = profiles.identify_detailed(audio, rate,
            required_user_id=profiles.owner_user_id if VOICE_ACCESS_MODE == "owner" else None,
            threshold_override=WAKE_SPEAKER_MIN_SIM, min_window_ratio=0.34)
        print(f"화자 확인: {match.accepted} · 유사도 {match.similarity:.0%}", flush=True)
        return {"accepted": match.accepted, "user_id": match.user_id}
    heard = threading.Event()
    def on_wake(payload):
        print(f"감지 성공: {payload['text']} · 이어진 명령: {payload.get('command_text') or '(없음)'}", flush=True)
        heard.set()
    listener = WakeWordListener(on_wake, verify_speaker=verify if WAKE_SPEAKER_GATE else None)
    listener.start()
    try:
        deadline = time.monotonic() + 60
        while not listener.is_ready:
            if listener.error:
                print(listener.error, flush=True)
                return 1
            if time.monotonic() >= deadline:
                print("모델/마이크 준비 시간이 초과되었습니다.", flush=True)
                return 1
            time.sleep(0.1)
        print(f'준비 완료. {args.seconds:g}초 안에 "아리아"라고 말하세요.', flush=True)
        if heard.wait(max(1, min(args.seconds, 60))):
            return 0
        print("호출을 감지하지 못했습니다. 마이크 입력, 거리, 화자 등록을 확인하세요.", flush=True)
        return 2
    except KeyboardInterrupt:
        return 130
    finally:
        listener.stop()


if __name__ == "__main__":
    raise SystemExit(main())
