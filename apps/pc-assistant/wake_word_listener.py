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
from types import SimpleNamespace

import numpy as np
import sounddevice as sd
import webrtcvad

from audio_input import (
    VAD_COMPATIBLE_SAMPLE_RATES,
    audio_device_session,
    choose_input_stream_config,
    refresh_audio_devices,
    resample_audio,
)
from audio_enhancement import is_impulsive_noise
from config import (
    CHANNELS,
    INPUT_DEVICE,
    SAMPLE_RATE,
    WAKE_DEBUG_TRANSCRIPTS,
    WAKE_STT_BEAM_SIZE,
    WAKE_STT_BACKEND,
    WAKE_STT_MODEL,
)

logger = logging.getLogger("assistant.wake_word")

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
_AUDIO_STALL_TIMEOUT = 5.0
_MIN_SPEECH_SECONDS = 0.16
_FUZZY_MATCH_THRESHOLD = 0.82
_SHORT_COMMANDS = {
    "네",
    "응",
    "예",
    "어",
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
    "고마워",
    "고맙습니다",
    "감사합니다",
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


def extract_wake_phrase(text: str) -> tuple[str | None, str | None]:
    """Split a leading call from its command without treating mentions as calls."""
    normalized = re.sub(r"[^\w\u3131-\u318e\uac00-\ud7a3\s]", " ", (text or "").lower())
    normalized = re.sub(r"\s+", " ", normalized).strip()
    normalized = re.sub(
        r"^(?:(?:야|헤이|하이|hey|hi|저기|어|아|음|요)\s+){1,2}"
        r"(?=(?:아리아야|아리야|아리아|aria))", "", normalized,
    )
    for alias in sorted(WAKE_ALIASES, key=len, reverse=True):
        pattern = r"\s*".join(re.escape(char) for char in alias if not char.isspace())
        match = re.match(pattern, normalized)
        if match is None:
            continue
        tail = normalized[match.end():]
        command = tail.strip() or None
        # Keep joined Korean commands (아리아내일일정알려줘), while rejecting
        # unrelated names such as Ariadne/아리아드네 that share the prefix.
        if tail and not tail[0].isspace():
            compact = tail.replace(" ", "")
            if not (_COMMAND_HINT_RE.search(tail) or compact in _SHORT_COMMANDS
                    or re.match(r"(?:오늘|내일|모레|지금|[0-9])", tail)):
                continue
        return alias, command
    return None, None


class _SharedLocalWakeModel:
    """Reuse the command model already warmed on Apple Silicon, with CPU recovery."""

    def transcribe(self, audio, **kwargs):
        import local_stt

        # Do not bias similar quiet names toward the trigger. Command decoding
        # retains its existing prompt and shares the same loaded local model.
        text = local_stt._transcribe_mlx(audio, kwargs.get("language", "ko"), initial_prompt="")
        if text is not None:
            return [SimpleNamespace(text=text)], None
        logger.warning("Wake MLX transcription failed; using local CPU speech model")
        return local_stt._get_model().transcribe(audio, **kwargs)


class WakeWordListener:
    """Background wake-word detector."""

    def __init__(
        self,
        on_wake: Callable[..., None],
        keywords: list[str] | None = None,
        vad_aggressiveness: int = 2,
        cooldown: float = COOLDOWN_SECONDS,
        verify_speaker: Callable[[np.ndarray, int], bool | dict[str, Any]] | None = None,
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
        self._audio_queue: queue.Queue[bytes] = queue.Queue(maxsize=250)
        self._ready = threading.Event()
        self.error: str | None = None
        self._last_reported_error: str | None = None
        self._needs_audio_refresh = False

    @property
    def is_ready(self) -> bool:
        return self._ready.is_set() and self._running

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self) -> None:
        if self._running:
            return
        if self._thread and self._thread.is_alive():
            raise RuntimeError("웨이크워드 스레드가 아직 종료 중이에요.")
        if self._needs_audio_refresh and not refresh_audio_devices():
            return
        self._drain_audio_queue()
        self._ready.clear()
        self.error = None
        self._running = True
        self._thread = threading.Thread(target=self._run_guarded, daemon=True)
        self._thread.start()
        logger.info("WakeWordListener start: keywords=%s", self._keywords)

    def stop(self) -> None:
        self._running = False
        self._ready.clear()
        if self._thread:
            self._thread.join(timeout=10.0)
        logger.info("WakeWordListener stop")

    def _run_guarded(self) -> None:
        try:
            self._run()
        except Exception as exc:
            self.error = str(exc)
            logger.exception("Wake listener failed")
        finally:
            self._running = False
            self._ready.clear()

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
        return extract_wake_phrase(text)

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
        if keyword in WAKE_ALIASES:
            return extract_wake_phrase(text)[0] is not None
        normalized = self._normalize_text(text)
        compact_text = normalized.replace(" ", "")
        compact_keyword = self._normalize_text(keyword).replace(" ", "")
        if not compact_text or not compact_keyword:
            return False
        return (
            normalized.startswith(self._normalize_text(keyword))
            or compact_text.startswith(compact_keyword)
        )

    @audio_device_session()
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
        alias, _ = extract_wake_phrase(normalized)
        if alias:
            return alias, 1.0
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
            if self._looks_like_wake_only_phrase(normalized) and self._compact_text(normalized).startswith(
                ("아리", "야아리", "헤이아리", "하이아리", "aria", "heyaria", "hiaria")
            ):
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
        return bool(re.fullmatch(r"(?:(?:야|헤이|하이|hey|hi))?(?:아리아야|아리야|아리아|aria)[아야]?", compact))

    def _get_model(self):
        with self._model_lock:
            if self._model is None:
                try:
                    if WAKE_STT_BACKEND in {"auto", "mlx"}:
                        import local_stt
                        if local_stt._use_mlx():
                            self._model = _SharedLocalWakeModel()
                            logger.info("Wake-word model ready: shared local MLX command model")
                            return self._model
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
            arr = arr * min(8.0, 0.9 / peak)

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

    @audio_device_session()
    def _run(self) -> None:
        model = self._get_model()
        if model is None:
            self.error = "웨이크워드 모델을 불러오지 못했어요. 인터넷 연결과 faster-whisper 설치를 확인해 주세요."
            logger.error("WakeWordListener stopped because model did not load")
            return
        if not self._running:
            return

        try:
            stream_config = choose_input_stream_config(
                INPUT_DEVICE,
                requested_samplerate=SAMPLE_RATE,
                channels=CHANNELS,
                candidate_samplerates=VAD_COMPATIBLE_SAMPLE_RATES,
            )
        except Exception as exc:
            self._needs_audio_refresh = True
            self.error = f"마이크 설정 실패: {exc}"
            if self.error != self._last_reported_error:
                logger.warning(self.error)
                self._last_reported_error = self.error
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
        last_audio_at = time.monotonic()

        def audio_callback(indata, frames, time_info, status):
            nonlocal last_audio_at
            if not self._running:
                return
            last_audio_at = time.monotonic()
            mono = np.asarray(indata, dtype=np.float32)
            if mono.ndim > 1:
                mono = mono.mean(axis=1)
            pcm16 = (np.clip(mono, -1, 1) * 32767).astype(np.int16).tobytes()
            if self._audio_queue.full():
                try:
                    self._audio_queue.get_nowait()
                except queue.Empty:
                    pass
            try:
                self._audio_queue.put_nowait(pcm16)
            except queue.Full:
                pass

        try:
            with sd.InputStream(
                samplerate=actual_sample_rate,
                channels=stream_config.channels,
                dtype="float32",
                device=stream_config.device,
                blocksize=frame_size,
                callback=audio_callback,
            ) as stream:
                self._ready.set()
                self._needs_audio_refresh = False
                self._last_reported_error = None
                logger.info(
                    "Wake-word microphone stream started. device=%s samplerate=%s channels=%s",
                    stream_config.device_name,
                    actual_sample_rate,
                    stream_config.channels,
                )
                while self._running:
                    if not stream.active:
                        raise RuntimeError("마이크 연결이 끊겨 입력 스트림이 멈췄어요.")
                    if time.monotonic() - last_audio_at >= _AUDIO_STALL_TIMEOUT:
                        raise RuntimeError("마이크 입력이 5초 동안 도착하지 않았어요. 장치를 다시 연결합니다.")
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
                    is_speech = (
                        vad_speech
                        and frame_rms >= (keepalive_gate if in_speech else speech_gate)
                        and not is_impulsive_noise(frame)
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
        except Exception as exc:
            self._needs_audio_refresh = True
            self.error = f"마이크 스트림 실패: {exc}"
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
            raw_audio = audio.copy()
            audio = self._prepare_audio(audio)
            if not self._looks_like_speech(audio, SAMPLE_RATE):
                logger.debug("Wake segment rejected as non-speech")
                return

            transcription_started = time.monotonic()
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
            logger.info(
                "Wake segment: matched=%s score=%.3f duration=%.2f raw_rms=%.4f stt_ms=%s",
                bool(matched_kw), match_score, raw_audio.size / SAMPLE_RATE,
                float(np.sqrt(np.mean(raw_audio ** 2))),
                int((time.monotonic() - transcription_started) * 1000),
            )
            alias, command_text = self._extract_command_after_keyword(normalized)
            if matched_kw is None:
                return

            # ── 화자 게이트: 키워드가 맞아도 등록된 목소리가 아니면 무시 ──────
            speaker_user_id = None
            if self._verify_speaker is not None:
                try:
                    speaker_result = self._verify_speaker(audio, SAMPLE_RATE)
                    accepted = speaker_result.get("accepted", False) if isinstance(speaker_result, dict) else bool(speaker_result)
                    if not accepted:
                        logger.info(
                            "Wake rejected by speaker gate: text=%r score=%.3f",
                            normalized, match_score,
                        )
                        return
                    if isinstance(speaker_result, dict):
                        speaker_user_id = speaker_result.get("user_id")
                except Exception:
                    logger.exception("Speaker gate error; rejecting wake")
                    return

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
                "speaker_user_id": speaker_user_id,
            }
            if carry_over_text:
                # The small wake model only detects the call. The command model
                # gets the original clip, with cleanup applied exactly once.
                payload["command_audio"] = raw_audio
            print(f"  [wake heard] {normalized!r}", flush=True)
            logger.info("Wake word detected: %s | text=%r command=%r score=%.3f speaker=%s", matched_kw, normalized, carry_over_text, match_score, speaker_user_id)
            threading.Thread(
                target=self._dispatch_wake,
                args=(payload,),
                daemon=True,
            ).start()
        except Exception:
            logger.exception("Wake-word processing error")
