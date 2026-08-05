"""
Wake-word listener for the voice assistant.

It continuously monitors microphone input, runs lightweight transcription only
when speech is detected, and triggers the callback when a wake phrase is found.
If the user says a command together with the wake phrase, the trailing command
is forwarded so the main assistant can continue naturally.
"""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from collections import deque
from difflib import SequenceMatcher
from typing import Any, Callable, Optional

import numpy as np
import sounddevice as sd
import webrtcvad

from audio_input import (
    VAD_COMPATIBLE_SAMPLE_RATES,
    choose_input_stream_config,
    resample_audio,
)
from config import (
    CHANNELS,
    INPUT_DEVICE,
    SAMPLE_RATE,
    WAKE_DEBUG_TRANSCRIPTS,
    WAKE_STT_BEAM_SIZE,
    WAKE_STT_MODEL,
)

logger = logging.getLogger("wake_word")

DEFAULT_KEYWORDS = [
    "아리아",
    "아리야",
    "아리아야",
    "야 아리아",
    "야 아리야",
    "헤이 아리아",
    "헤이 아리야",
    "하이 아리아",
    "aria",
    "hey aria",
]

WAKE_ALIASES = [
    "아리아",
    "아리야",
    "아리아야",
    "야 아리아",
    "야 아리야",
    "헤이 아리아",
    "헤이 아리야",
    "하이 아리아",
    "aria",
    "hey aria",
    "hi aria",
]

COOLDOWN_SECONDS = 2.0

_FRAME_MS = 20
_SPEECH_THRESHOLD = 2
_SILENCE_THRESHOLD = 10
_MAX_CAPTURE_FRAMES = 180
_OVERLAP_FRAMES = 32
_RMS_THRESHOLD = 0.0024
_LEAD_IN_FRAMES = 10
_MIN_SPEECH_SECONDS = 0.16
_FUZZY_MATCH_THRESHOLD = 0.82
# "아리야"가 정식 별칭이 된 뒤로는 wake-only 우회 경로를 엄격하게 —
# 이 경로가 낮으면 아무 3~7자 소리(음악, TV, 혼잣말)에 오탐한다.
_WAKE_ONLY_MATCH_THRESHOLD = 0.86
_SHORT_COMMANDS = {
    "네",
    "응",
    "아니",
    "아냐",
    "안녕",
    "잘자",
    "꺼",
    "켜",
    "멈춰",
    "정지",
    "취소",
    "다시",
    "계속",
    "잠깐",
    "bye",
    "hi",
    "hey",
    "stop",
}
_COMMAND_HINT_RE = re.compile(
    r"(알람|일정|날씨|시간|타이머|브리핑|메모|루틴|음악|볼륨|불|조명|"
    r"검색|추천|확인|기록|저장|정리|추가|삭제|설정|예약|계산|번역|"
    r"켜|꺼|열어|닫아|말해|알려|보여|찾아|줘|해|어때|뭐야|뭐해|뭐지|"
    r"왜|언제|어디|누구|가능해|될까|맞아|알아|괜찮아)$"
)


class WakeWordListener:
    """Background wake-word detector."""

    def __init__(
        self,
        on_wake: Callable[..., None],
        keywords: list[str] | None = None,
        vad_aggressiveness: int = 2,
        cooldown: float = COOLDOWN_SECONDS,
        verify_speaker: Callable[[np.ndarray, int], bool] | None = None,
    ):
        self._on_wake = on_wake
        self._keywords = [self._normalize_text(k) for k in (keywords or DEFAULT_KEYWORDS)]
        self._vad_aggressiveness = vad_aggressiveness
        self._cooldown = cooldown
        # 화자 게이트: (audio_16k, sample_rate) -> 주인/등록자 목소리면 True.
        # None이면 게이트 비활성 (기존 동작 유지).
        self._verify_speaker = verify_speaker

        self._running = False
        self._last_triggered_at = 0.0
        self._paused_until = 0.0
        self._model = None
        self._model_lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._audio_queue: queue.Queue[bytes] = queue.Queue()

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        logger.info("WakeWordListener start: keywords=%s", self._keywords)

    def stop(self) -> None:
        self._running = False
        if self._thread:
            self._thread.join(timeout=3.0)
        logger.info("WakeWordListener stop")

    def pause(self, duration: float) -> None:
        until = time.time() + max(0.0, duration)
        self._paused_until = max(self._paused_until, until)
        self._last_triggered_at = max(self._last_triggered_at, until - self._cooldown)
        self._drain_audio_queue()

    def resume(self, cooldown: float = 0.0) -> None:
        until = time.time() + max(0.0, cooldown)
        self._paused_until = until
        self._last_triggered_at = until - self._cooldown
        self._drain_audio_queue()

    def _drain_audio_queue(self) -> None:
        while True:
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break

    def _normalize_text(self, text: str) -> str:
        text = (text or "").lower().strip()
        text = re.sub(r"[^\w\u3131-\u318e\uac00-\ud7a3\s]", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    def _compact_text(self, text: str) -> str:
        return self._normalize_text(text).replace(" ", "")

    def _tail_after_compact_index(self, normalized: str, compact_end: int) -> str | None:
        compact_idx = 0
        for idx, ch in enumerate(normalized):
            if ch == " ":
                continue
            compact_idx += 1
            if compact_idx >= compact_end:
                tail = normalized[idx + 1 :].strip(" ,.!?")
                return tail or None
        return None

    def _extract_command_after_keyword(self, text: str) -> tuple[str | None, str | None]:
        normalized = self._normalize_text(text)
        compact = self._compact_text(text)

        # 긴 별칭 먼저 — "아리아야"가 "아리아"보다 먼저 매칭되어야 꼬리 명령이 깨지지 않는다
        for alias in sorted(WAKE_ALIASES, key=len, reverse=True):
            norm_alias = self._normalize_text(alias)
            alias_compact = norm_alias.replace(" ", "")

            if normalized.startswith(norm_alias):
                command = normalized[len(norm_alias):].strip(" ,.!?") or None
                return alias, command

            idx = compact.find(alias_compact)
            if idx == -1:
                continue

            tail = self._tail_after_compact_index(normalized, idx + len(alias_compact))
            if tail:
                return alias, tail

        return None, None

    def _looks_like_command_text(self, text: str | None, match_score: float = 0.0) -> bool:
        normalized = self._normalize_text(text or "")
        if not normalized:
            return False
        if re.fullmatch(r"[ㄱ-ㅎㅏ-ㅣ\s]+", normalized):
            return False

        compact = normalized.replace(" ", "")
        if compact in _SHORT_COMMANDS or compact.lower() in _SHORT_COMMANDS:
            return True
        if re.search(r"\d", normalized):
            return True
        if _COMMAND_HINT_RE.search(normalized):
            return True
        if len(normalized.split()) >= 2 and len(compact) >= 3:
            return True

        return match_score >= 0.92 and len(compact) >= 3

    def _has_direct_keyword_hit(self, text: str, keyword: str) -> bool:
        normalized = self._normalize_text(text)
        compact_text = normalized.replace(" ", "")
        compact_keyword = self._normalize_text(keyword).replace(" ", "")
        if not compact_text or not compact_keyword:
            return False
        return (
            normalized.startswith(self._normalize_text(keyword))
            or compact_text.startswith(compact_keyword)
            or compact_keyword in compact_text
        )

    def _play_activation_sound(self) -> None:
        try:
            sr = 44100
            # 두 음 연속 (낮은음 → 높은음) — 부드러운 웨이크 확인음
            def tone(freq: float, duration: float, fade: float = 0.015) -> np.ndarray:
                t = np.linspace(0, duration, int(sr * duration), endpoint=False)
                wave = 0.22 * np.sin(2 * np.pi * freq * t)
                fade_samples = int(sr * fade)
                wave[:fade_samples] *= np.linspace(0, 1, fade_samples)
                wave[-fade_samples:] *= np.linspace(1, 0, fade_samples)
                return wave.astype(np.float32)
            sound = np.concatenate([tone(660, 0.07), np.zeros(int(sr * 0.03), dtype=np.float32), tone(880, 0.10)])
            sd.play(sound, samplerate=sr, blocking=True)
        except Exception:
            pass

    def _dispatch_wake(self, payload: dict[str, Any]) -> None:
        self._play_activation_sound()
        try:
            self._on_wake(payload)
        except TypeError:
            self._on_wake()

    def _keyword_score(self, text: str, keyword: str) -> float:
        normalized = self._normalize_text(text)
        compact_text = normalized.replace(" ", "")
        compact_keyword = self._normalize_text(keyword).replace(" ", "")
        if not compact_text or not compact_keyword:
            return 0.0

        if compact_keyword in compact_text:
            return 1.0

        best = SequenceMatcher(None, compact_text, compact_keyword).ratio()
        klen = len(compact_keyword)
        for window_len in {max(1, klen - 1), klen, klen + 1}:
            if len(compact_text) < window_len:
                continue
            for start in range(0, len(compact_text) - window_len + 1):
                candidate = compact_text[start : start + window_len]
                ratio = SequenceMatcher(None, candidate, compact_keyword).ratio()
                if ratio > best:
                    best = ratio

        if normalized.startswith(self._normalize_text(keyword)):
            best = max(best, 0.96)
        elif compact_text.startswith(compact_keyword):
            best = max(best, 0.93)

        return best

    def _match_keyword(self, text: str) -> tuple[str | None, float]:
        normalized = self._normalize_text(text)
        candidates = list(dict.fromkeys(self._keywords + [self._normalize_text(x) for x in WAKE_ALIASES]))
        best_keyword = None
        best_score = 0.0
        for candidate in candidates:
            score = self._keyword_score(text, candidate)
            if score > best_score:
                best_keyword = candidate
                best_score = score
        if best_score >= _FUZZY_MATCH_THRESHOLD:
            if best_keyword and self._has_direct_keyword_hit(normalized, best_keyword):
                return best_keyword, best_score
            if self._looks_like_wake_only_phrase(normalized):
                return best_keyword, best_score
            logger.info(
                "Wake fuzzy match rejected without direct alias hit: text=%r keyword=%r score=%.3f",
                normalized,
                best_keyword,
                best_score,
            )
            return None, best_score
        return None, best_score

    def _looks_like_wake_only_phrase(self, text: str) -> bool:
        normalized = self._normalize_text(text)
        if not normalized:
            return False
        tokens = normalized.split()
        if len(tokens) > 3:
            return False
        compact = normalized.replace(" ", "")
        # 아리아(3) ~ 헤이아리아(5) 범위만 허용. 2자 이하는 노이즈, 8자 이상은 명령문
        return 3 <= len(compact) <= 7

    def _get_model(self):
        with self._model_lock:
            if self._model is None:
                try:
                    from faster_whisper import WhisperModel

                    logger.info("Loading faster-whisper %s for wake word...", WAKE_STT_MODEL)
                    self._model = WhisperModel(
                        WAKE_STT_MODEL,
                        device="cpu",
                        compute_type="int8",
                    )
                    logger.info("Wake-word model ready")
                except ImportError:
                    logger.error("faster-whisper not installed: pip install faster-whisper")
                    return None
                except Exception:
                    logger.exception("Failed to load wake-word model")
                    return None
        return self._model

    def _prepare_audio(self, audio: np.ndarray) -> np.ndarray:
        arr = np.asarray(audio, dtype=np.float32)
        if arr.size == 0:
            return arr

        arr = arr - float(np.mean(arr))
        rms = float(np.sqrt(np.mean(arr ** 2)))
        gate = max(0.002, rms * 0.12)
        arr = np.where(np.abs(arr) < gate, arr * 0.45, arr)

        peak = float(np.max(np.abs(arr)))
        if peak > 1e-6:
            arr = arr * min(3.0, 0.9 / peak)

        return np.clip(arr, -1.0, 1.0)

    def _analyze_signal(self, audio: np.ndarray, sample_rate: int) -> dict[str, float]:
        arr = np.asarray(audio, dtype=np.float32)
        if arr.size == 0:
            return {
                "duration": 0.0,
                "rms": 0.0,
                "zcr": 1.0,
                "flatness": 1.0,
                "crest": 99.0,
                "activity": 0.0,
            }

        duration = arr.size / float(sample_rate)
        rms = float(np.sqrt(np.mean(arr ** 2))) if arr.size else 0.0
        peak = float(np.max(np.abs(arr))) if arr.size else 0.0
        crest = peak / (rms + 1e-6)
        zcr = float(np.mean(arr[:-1] * arr[1:] < 0)) if arr.size > 1 else 1.0

        window = np.hanning(arr.size)
        spectrum = np.abs(np.fft.rfft(arr * window)) + 1e-8
        flatness = float(np.exp(np.mean(np.log(spectrum))) / np.mean(spectrum))
        activity_gate = max(0.015, rms * 0.65)
        activity = float(np.mean(np.abs(arr) >= activity_gate))

        return {
            "duration": duration,
            "rms": rms,
            "zcr": zcr,
            "flatness": flatness,
            "crest": crest,
            "activity": activity,
        }

    def _looks_like_speech(self, audio: np.ndarray, sample_rate: int) -> bool:
        stats = self._analyze_signal(audio, sample_rate)
        if stats["duration"] < _MIN_SPEECH_SECONDS:
            return False
        if stats["rms"] < 0.0045 and stats["activity"] < 0.12:
            return False
        if stats["activity"] < 0.08:
            return False
        if stats["zcr"] > 0.27 and stats["flatness"] > 0.70:
            return False
        if stats["crest"] > 7.5 and stats["duration"] < 0.35:
            return False
        return True

    def _run(self) -> None:
        model = self._get_model()
        if model is None:
            logger.error("WakeWordListener stopped because model did not load")
            return

        try:
            stream_config = choose_input_stream_config(
                INPUT_DEVICE,
                requested_samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                candidate_samplerates=VAD_COMPATIBLE_SAMPLE_RATES,
            )
        except Exception:
            logger.exception("WakeWordListener stopped because input stream config did not resolve")
            return

        actual_sample_rate = int(stream_config.samplerate)
        vad = webrtcvad.Vad(self._vad_aggressiveness)
        frame_size = int(actual_sample_rate * _FRAME_MS / 1000)

        speech_frames: list[bytes] = []
        overlap_buffer: list[bytes] = []
        lead_in_buffer: deque[bytes] = deque(maxlen=_LEAD_IN_FRAMES)
        consecutive_speech = 0
        consecutive_silence = 0
        in_speech = False
        noise_floor = _RMS_THRESHOLD

        def audio_callback(indata, frames, time_info, status):
            if not self._running:
                return
            pcm16 = (indata * 32767).astype(np.int16).tobytes()
            self._audio_queue.put(pcm16)

        try:
            with sd.InputStream(
                samplerate=actual_sample_rate,
                channels=stream_config.channels,
                dtype="float32",
                device=stream_config.device,
                blocksize=frame_size,
                callback=audio_callback,
            ):
                logger.info(
                    "Wake-word microphone stream started. device=%s samplerate=%s channels=%s",
                    stream_config.device_name,
                    actual_sample_rate,
                    stream_config.channels,
                )
                while self._running:
                    try:
                        pcm16 = self._audio_queue.get(timeout=0.1)
                    except queue.Empty:
                        continue

                    if time.time() < self._paused_until:
                        speech_frames = []
                        overlap_buffer = []
                        lead_in_buffer.clear()
                        consecutive_speech = 0
                        consecutive_silence = 0
                        in_speech = False
                        continue

                    frame = np.frombuffer(pcm16, dtype=np.int16).astype(np.float32) / 32767.0
                    frame_rms = float(np.sqrt(np.mean(frame ** 2))) if frame.size else 0.0

                    if not in_speech:
                        observed = min(frame_rms, noise_floor * 2.5 if noise_floor > 0 else frame_rms)
                        noise_floor = (noise_floor * 0.985) + (observed * 0.015)
                        lead_in_buffer.append(pcm16)

                    speech_gate = max(_RMS_THRESHOLD, noise_floor * 1.35)
                    keepalive_gate = max(_RMS_THRESHOLD * 0.7, noise_floor * 1.1)
                    vad_speech = vad.is_speech(pcm16, actual_sample_rate)
                    is_speech = (vad_speech and frame_rms >= speech_gate) or (
                        in_speech and frame_rms >= keepalive_gate
                    )

                    if is_speech:
                        consecutive_speech += 1
                        consecutive_silence = 0
                        if consecutive_speech >= _SPEECH_THRESHOLD:
                            if not in_speech:
                                speech_frames = list(lead_in_buffer)
                            in_speech = True
                        if in_speech:
                            speech_frames.append(pcm16)
                    else:
                        consecutive_silence += 1
                        consecutive_speech = 0
                        if in_speech:
                            speech_frames.append(pcm16)

                    if in_speech and (
                        consecutive_silence >= _SILENCE_THRESHOLD
                        or len(speech_frames) >= _MAX_CAPTURE_FRAMES
                    ):
                        combined = overlap_buffer + speech_frames
                        self._process_speech(model, combined, sample_rate=actual_sample_rate)
                        overlap_buffer = speech_frames[-_OVERLAP_FRAMES:]
                        speech_frames = []
                        in_speech = False
                        consecutive_speech = 0
                        consecutive_silence = 0
        except Exception:
            logger.exception("Wake-word microphone stream error")

    def _process_speech(self, model, frames: list[bytes], *, sample_rate: int) -> None:
        if time.time() < self._paused_until:
            return

        if time.time() - self._last_triggered_at < self._cooldown:
            return

        if len(frames) < 5:
            return

        try:
            pcm_bytes = b"".join(frames)
            audio = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32767.0
            if sample_rate != SAMPLE_RATE:
                audio = resample_audio(audio, sample_rate, SAMPLE_RATE)
            audio = self._prepare_audio(audio)
            if not self._looks_like_speech(audio, SAMPLE_RATE):
                logger.debug("Wake segment rejected as non-speech")
                return

            segments, _ = model.transcribe(
                audio,
                language="ko",
                beam_size=max(1, WAKE_STT_BEAM_SIZE),
                vad_filter=False,
                condition_on_previous_text=False,
                temperature=0.0,
            )
            text = " ".join(seg.text.strip() for seg in segments).strip()
            if not text:
                return

            normalized = self._normalize_text(text)
            if WAKE_DEBUG_TRANSCRIPTS:
                print(f"  [wake stt] {normalized!r}", flush=True)
            logger.debug("Wake-word candidate: %r", normalized)

            matched_kw, match_score = self._match_keyword(normalized)
            alias, command_text = self._extract_command_after_keyword(normalized)
            if matched_kw is None:
                matched_kw = alias

            if matched_kw is None and self._looks_like_wake_only_phrase(normalized):
                best_alias = None
                best_alias_score = 0.0
                for alias_candidate in WAKE_ALIASES:
                    alias_score = self._keyword_score(normalized, alias_candidate)
                    if alias_score > best_alias_score:
                        best_alias = alias_candidate
                        best_alias_score = alias_score
                if best_alias_score >= _WAKE_ONLY_MATCH_THRESHOLD:
                    matched_kw = self._normalize_text(best_alias)
                    match_score = best_alias_score

            if matched_kw is None:
                return

            # ── 화자 게이트: 키워드가 맞아도 등록된 목소리가 아니면 무시 ──────
            if self._verify_speaker is not None:
                try:
                    if not self._verify_speaker(audio, SAMPLE_RATE):
                        logger.info(
                            "Wake rejected by speaker gate: text=%r score=%.3f",
                            normalized, match_score,
                        )
                        return
                except Exception:
                    logger.debug("Speaker gate error; allowing wake", exc_info=True)

            carry_over_text = command_text if self._looks_like_command_text(command_text, match_score) else None
            if command_text and not carry_over_text:
                logger.info(
                    "Wake carry-over rejected as unreliable: text=%r score=%.3f",
                    command_text,
                    match_score,
                )

            self._last_triggered_at = time.time()
            payload = {
                "text": normalized,
                "matched_keyword": matched_kw,
                "command_text": carry_over_text,
                "match_score": round(match_score, 3),
            }
            print(f"  [wake heard] {normalized!r}", flush=True)
            logger.info("Wake word detected: %s | payload=%r", matched_kw, payload)
            threading.Thread(
                target=self._dispatch_wake,
                args=(payload,),
                daemon=True,
            ).start()
        except Exception:
            logger.exception("Wake-word processing error")
