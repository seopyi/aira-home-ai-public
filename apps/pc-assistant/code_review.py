"""
AI Daily Manager - JARVIS 스타일 음성 비서
마이크 → Whisper API (STT) → GPT-4o-mini → 텍스트 출력 + 캘린더 연동

실행: python voice_assistant.py
필요: OPENAI_API_KEY 환경변수 또는 .env 파일

크로스플랫폼: Windows / Linux(라즈베리파이)
 - 설정은 config.py에서 관리 (하드웨어 경로 등)
 - 소스 코드 배포 → 이식 시 pip install + config 수정만 하면 됨
"""

# ========== [PEP 8 import 순서] ==========
# 1그룹: 표준 라이브러리 (Python 내장)
import json
import logging
import os
import random
import re          # 정규식 - 텍스트 패턴 매칭 (로컬 룰 엔진에서 핵심 역할)
import sys
import tempfile
import time
import io          # BytesIO 등 메모리 스트림 - TTS 응답을 파일 없이 바로 재생할 때 사용
from datetime import datetime, timedelta
from pathlib import Path  # os.path보다 직관적인 경로 조작 (/ 연산자로 경로 결합 가능)

# 2그룹: 서드파티 라이브러리 (pip install로 설치)
import numpy as np       # 수치 연산 - 오디오 데이터는 numpy 배열로 다룸
import webrtcvad          # Google의 VAD(Voice Activity Detection) - 사람 음성 구간만 감지
from dotenv import load_dotenv  # .env 파일의 환경변수를 os.environ에 로드

# .env 로드: 아래 OpenAI 클라이언트 등이 환경변수(OPENAI_API_KEY)를 참조하므로
# 서드파티 import 직후, 로컬 모듈 import 전에 실행
load_dotenv()

import sounddevice as sd  # 마이크 입력 / 스피커 출력 (PortAudio 바인딩)
import soundfile as sf     # WAV 파일 읽기/쓰기 (libsndfile 바인딩)
from openai import OpenAI  # OpenAI API 클라이언트 (Whisper STT, GPT, TTS)

from config import (
    CHANNELS,
    GPT_MODEL,
    HOME_ADDRESS,
    INPUT_DEVICE,
    MAX_HISTORY_PAIRS,
    RECORD_SECONDS,
    SAMPLE_RATE,
    SYSTEM_PROMPT,
    TTS_ENABLED,
    TEMP_FILENAME,
    TTS_MODEL,
    TTS_VOICE,
    WHISPER_MODEL,
    OUTPUT_DEVICE,
    WHISPER1_USD_PER_MIN,
    TTS1_USD_PER_1K_CHAR,
)
from db.calendar import (
    add_event,
    add_task,
    add_alarm,
    complete_task,
    delete_event,
    delete_task,
    format_events_for_gpt,
    format_tasks_for_gpt,
    list_events,
    list_tasks,
)
from wake_planner import recommend_wake_time, generate_wake_message
from day_planner import is_day_plan, plan_from_text
from route_calculator import (
    get_route_times,
    format_route_times_message,
    calculate_departure_time,
    parse_transport_hint,
)
from weather_client import get_weather_brief
from home_location import set_home_from_address, get_current_home_address, get_current_grid


# ========== 로깅 설정 ==========
# getLogger("이름") → 싱글톤 패턴: 같은 이름이면 어디서든 동일 객체 반환
#   logging.getLogger("assistant") 를 여러 번 호출해도 매번 같은 로거가 돌아옴
#   → 모듈 간에 로거를 공유할 수 있는 이유
logger = logging.getLogger("assistant")          # 일반 로그 (INFO 이상)
error_logger = logging.getLogger("assistant_error")  # 에러 전용 (ERROR 이상)

# ── 핸들러 중복 등록 방지 가드 ──
# 모듈이 여러 번 import 되더라도 핸들러가 2중, 3중으로 붙지 않도록 체크
# ⚠ 개선 여지: error_logger.handlers도 별도로 체크하면 더 안전함
if not logger.handlers:
    logger.setLevel(logging.INFO)
    error_logger.setLevel(logging.ERROR)

    # __file__ = 현재 파일 경로 → .parent = 이 파일이 있는 폴더
    # / "logs" → Path 객체는 / 연산자로 경로를 이어붙일 수 있음
    _log_dir = Path(__file__).parent / "logs"
    # mkdir(parents=True)  → 중간 폴더도 함께 생성
    # mkdir(exist_ok=True) → 이미 존재해도 에러 없이 넘어감
    _log_dir.mkdir(parents=True, exist_ok=True)

    # Formatter 예약 키워드: %(asctime)s=시각, %(levelname)s=레벨, %(message)s=내용
    # 이 외에도 %(filename)s, %(lineno)d, %(funcName)s 등 다양한 키워드가 있음
    _fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")

    # ── FileHandler: 파일이 없으면 자동 생성, 이미 있으면 append(덧붙이기) ──
    # 단, 폴더가 없으면 에러 → 그래서 위에서 mkdir로 미리 만들어둠
    # ⚠ 개선 여지: RotatingFileHandler를 쓰면 파일 크기 초과 시 자동 분할 (장기 운영 시 유용)
    fh = logging.FileHandler(_log_dir / "assistant.log", encoding="utf-8")
    fh.setLevel(logging.INFO)   # INFO 이상(INFO, WARNING, ERROR, CRITICAL) 기록
    fh.setFormatter(_fmt)

    eh = logging.FileHandler(_log_dir / "error.log", encoding="utf-8")
    eh.setLevel(logging.ERROR)  # ERROR 이상(ERROR, CRITICAL)만 기록
    eh.setFormatter(_fmt)

    # StreamHandler: 콘솔(터미널)에 출력하는 핸들러
    sh = logging.StreamHandler(sys.stdout)
    sh.setLevel(logging.INFO)
    sh.setFormatter(_fmt)

    # ── 핸들러 → 로거에 등록 ──
    # logger: 파일(assistant.log) + 콘솔 둘 다 출력
    # error_logger: 에러 파일(error.log)에만 출력
    # ⚠ 참고: 하나의 로거에 레벨이 다른 핸들러를 붙여 통합하는 방법도 있음
    #   → logger.error("문제") 하면 fh + eh 양쪽에 다 기록되게 할 수 있음
    logger.addHandler(fh)
    logger.addHandler(sh)
    error_logger.addHandler(eh)

def record_audio(duration_sec: int = RECORD_SECONDS) -> Path:
    """
    마이크로부터 오디오를 녹음하고 WAV 파일로 저장 (고정 길이).

    → record_audio_vad()의 폴백(fallback) 역할
      VAD는 알고리즘이 복잡해서 마이크 드라이버 충돌이나 외부 라이브러리 에러가
      발생할 수 있으므로, 단순 고정 녹음 함수를 보험으로 남겨둠

    타입힌트 -> Path: 이 함수가 Path 객체를 반환한다는 것을 명시 (협업 시 오해 방지)
    """
    print(f"\n🎤 {duration_sec}초 동안 말씀해 주세요... (녹음 중)")
    audio_data = sd.rec(
        # ── 총 샘플 수 = 초 × 초당 샘플 수 ──
        # 예: 5초 × 44100Hz = 220,500개 샘플. 정수여야 하므로 int() 변환
        int(duration_sec * SAMPLE_RATE),
        samplerate=SAMPLE_RATE,
        channels=CHANNELS,
        dtype=np.float32,
        # ── 왜 float32인가? ──
        # 1) 정밀도: int16 = 65,536단계 vs float32 = 약 1,600만 단계 (2^24 유효비트)
        #    int16은 '계단식'이라 미세한 소리가 깎여나감 (양자화 오류)
        # 2) 오디오 약속: float32 사용 시 -1.0 ~ 1.0 범위로 정규화(Normalization)됨
        #    이 범위가 디지털 오디오의 표준이고 sounddevice가 자동으로 맞춰줌
        # 3) AI 모델 호환: Whisper 등 딥러닝 모델은 내부 연산이 모두 실수(float)
        #    int16을 보내도 결국 float로 변환 → 처음부터 float32면 변환 비용 없음
        # 4) 이 함수는 VAD(webrtcvad)를 안 쓰므로 int16 변환이 불필요
        device=INPUT_DEVICE,  # config에서 지정 (None이면 OS 기본 장치)
    )
    sd.wait()  # 녹음이 끝날 때까지 블로킹 대기
    print("   ✓ 녹음 완료. 처리 중...")

    # ── numpy 배열 → WAV 파일로 저장하는 이유 ──
    # audio_data는 숫자 배열일 뿐, 샘플레이트/채널 수 등의 메타데이터가 없음
    # .wav 파일은 헤더에 이 메타데이터를 포함 → Whisper API가 올바르게 해석 가능
    # 대안: io.BytesIO로 메모리에서 바로 전송 가능 (실제로 speak_tts에서는 이 방식 사용)
    # 여기서 파일 방식을 쓰는 이유: 디버깅 편의 + 라이브러리 호환성
    # ⚠ 참고: 고정 파일명(TEMP_FILENAME)이라 동시 실행 시 충돌 가능
    #   → tempfile.NamedTemporaryFile을 쓰면 해결됨
    tmp_file = Path(tempfile.gettempdir()) / TEMP_FILENAME
    sf.write(tmp_file, audio_data, SAMPLE_RATE)
    return tmp_file


def record_audio_vad(
    max_duration: int = 20,
    silence_duration: float = 2.0,
    vad_aggressiveness: int = 2,
) -> Path:
    """
    VAD(Voice Activity Detection) 기반 녹음.

    동작 흐름:
      마이크 → float32 (20ms 프레임) → int16 PCM 변환 → webrtcvad 판정
      말하는 중 → 계속 녹음
      침묵 시작 → 타이머 시작
      침묵 2초 이상 → 녹음 종료

    Args:
        max_duration: 최대 녹음 시간 (초). 아무리 길어도 이 시간 후 자동 종료
        silence_duration: 침묵 판정 기준 (초). 이 시간만큼 조용하면 녹음 종료
        vad_aggressiveness: 0~3 (높을수록 공격적 = 더 많은 소리를 '비음성'으로 판정)
    """
    print("\n🎤 말씀하시면 됩니다. (잠깐 생각하는 정도의 침묵은 괜찮아요)")

    vad = webrtcvad.Vad(vad_aggressiveness)
    audio_frames: list[bytes] = []
    silence_start: float | None = None
    start_time = time.time()

    # webrtcvad는 정확히 10/20/30ms 프레임만 허용 → 20ms 선택 (권장값)
    frame_duration = 0.02  # 20ms
    frame_size = int(SAMPLE_RATE * frame_duration)  # 20ms에 해당하는 샘플 개수
    block_duration = frame_duration  # 메인 루프 sleep 간격 (= 프레임 길이와 동일)

    def callback(indata, frames, time_info, status):
        # nonlocal: 바깥 함수의 변수를 '수정'할 때 필요
        #   audio_frames는 리스트라 .append()는 수정이 아닌 '내부 조작'이므로 사실 불필요
        #   silence_start는 값 자체를 재대입(= None, = now)하므로 반드시 필요
        nonlocal audio_frames, silence_start
        if status:
            print(status, file=sys.stderr)

        # ── float32 → int16 PCM 변환 ──
        # sounddevice는 float32(-1.0~1.0)로 데이터를 주지만
        # webrtcvad는 int16 PCM 바이트만 입력으로 받음 (안 맞으면 에러)
        # 변환: float32 × 32767 → int16 범위(-32768~32767)로 스케일링
        pcm16 = (indata * 32767).astype(np.int16).tobytes()

        is_speech = vad.is_speech(pcm16, SAMPLE_RATE)
        audio_frames.append(pcm16)
        now = time.time()
        if not is_speech:
            if silence_start is None:
                silence_start = now   # 침묵 시작 시각 기록
        else:
            silence_start = None      # 말 감지 → 침묵 타이머 리셋

    try:
        with sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            # float32로 받아서 callback 내부에서 int16으로 직접 변환
            # (sounddevice 기본값이 float32이고, webrtcvad용 변환은 우리가 직접 처리)
            dtype="float32",
            device=INPUT_DEVICE,
            blocksize=frame_size,  # 20ms 분량씩 callback 호출
            callback=callback,
        ):
            while True:
                sd.sleep(int(block_duration * 1000))
                now = time.time()
                # 종료 조건 1: 침묵이 silence_duration(2초) 이상 지속
                #   단, 최소 1초는 들어봐야 함 (녹음 시작 직후 끊기는 것 방지)
                if (
                    silence_start is not None
                    and (now - silence_start) >= silence_duration
                    and (now - start_time) > 1.0
                ):
                    break
                # 종료 조건 2: 최대 녹음 시간 초과
                if (now - start_time) >= max_duration:
                    break
    except Exception as e:
        # ── 폴백 전략: VAD 실패 시 고정 길이 녹음으로 대체 ──
        # 마이크 드라이버 충돌, webrtcvad 에러 등 예상치 못한 상황 대비
        print(f"   ⚠ VAD 녹음 중 오류: {e} (고정 {RECORD_SECONDS}초 녹음으로 대체)")
        return record_audio(RECORD_SECONDS)

    if not audio_frames:
        print("   ⚠ 녹음된 내용이 없습니다. (고정 녹음으로 재시도)")
        return record_audio(RECORD_SECONDS)

    # ── PCM16 바이트 → float32 numpy 배열로 역변환 ──
    # callback에서 webrtcvad용으로 int16 바이트로 쌓았으므로
    # Whisper에 넘기려면 다시 float32로 변환해야 함
    # / 32767.0: int16 범위 → -1.0~1.0 정규화
    pcm_bytes = b"".join(audio_frames)
    audio_data = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32767.0
    print("   ✓ 녹음 종료. 처리 중...")

    tmp_file = Path(tempfile.gettempdir()) / TEMP_FILENAME
    sf.write(tmp_file, audio_data, SAMPLE_RATE)
    return tmp_file


def transcribe_with_whisper(client: OpenAI, audio_path: Path) -> str:
    """Whisper API로 음성을 텍스트로 변환"""
    # 오디오 길이 기반으로 STT 비용 추정 (whisper-1: $0.006 / 분)
    try:
        info = sf.info(str(audio_path))
        seconds = info.frames / float(info.samplerate or SAMPLE_RATE)
    except Exception:
        seconds = 0.0

    minutes = seconds / 60.0
    stt_usd = minutes * WHISPER1_USD_PER_MIN
    if seconds > 0:
        logger.info(
            "STT usage: seconds=%.3f minutes=%.3f usd=%.6f", seconds, minutes, stt_usd
        )

    with open(audio_path, "rb") as f:
        transcript = client.audio.transcriptions.create(
            model=WHISPER_MODEL,
            file=f,
            response_format="text",
        )
    return transcript.text if hasattr(transcript, "text") else str(transcript)


CALENDAR_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "add_event",
            "description": "일정 추가",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "일정 제목"},
                    "start_at": {"type": "string", "description": "시작 ISO8601 (예: 2025-02-10T14:00:00)"},
                    "end_at": {"type": "string", "description": "종료 ISO8601"},
                    "location": {"type": "string", "description": "장소"},
                },
                "required": ["title", "start_at", "end_at"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_task",
            "description": "할일 추가",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "할일 제목"},
                    "due_at": {"type": "string", "description": "마감일시 ISO8601 (필요시)"},
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_events",
            "description": "일정 검색",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "검색 키워드 (제목 포함 여부)"},
                    "start_date": {"type": "string", "description": "시작 ISO8601 (선택)"},
                    "end_date": {"type": "string", "description": "종료 ISO8601 (선택)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_event",
            "description": "일정 삭제",
            "parameters": {
                "type": "object",
                "properties": {
                    "event_id": {"type": "string", "description": "일정 ID"},
                },
                "required": ["event_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_task",
            "description": "할일 삭제",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "할일 ID"},
                },
                "required": ["task_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_tasks",
            "description": "할일 검색",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "검색 키워드 (제목 포함 여부)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "complete_task",
            "description": "할일 완료",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "string", "description": "할일 ID"},
                },
                "required": ["task_id"],
            },
        },
    },
]


def _get_calendar_context() -> str:
    """오늘+내일 일정과 할일을 GPT용 텍스트로."""
    today = datetime.now().strftime("%Y-%m-%d")
    tomorrow = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")
    day_after = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")

    events = list_events(start_date=today + "T00:00:00", end_date=day_after + "T23:59:59")
    tasks = list_tasks(include_completed=False)

    ev_text = format_events_for_gpt(events)
    tk_text = format_tasks_for_gpt(tasks)
    return f"[오늘·내일 일정]\n{ev_text}\n\n[할일]\n{tk_text}"


def _needs_calendar_context(user_text: str) -> bool:
    """일정/할일 관련 질문에만 캘린더 컨텍스트 붙이기."""
    kw = ("일정", "스케줄", "할일", "할 일", "미팅", "회의", "약속", "알람", "예약", "출발", "시간", "오늘", "내일")
    return any(k in user_text for k in kw)


def _select_tools(user_text: str):
    """요청 유형에 따라 필요한 도구만 보냄."""
    text = user_text.strip()
    has_add = any(k in text for k in ("추가", "등록", "잡아", "넣어"))
    has_del = any(k in text for k in ("삭제", "제거", "취소", "없애"))
    has_done = any(k in text for k in ("완료", "끝냈", "끝냄", "끝났"))
    has_calendar = _needs_calendar_context(text)

    tools = []
    if has_add:
        tools.extend([CALENDAR_TOOLS[0], CALENDAR_TOOLS[1]])
    if has_del:
        tools.extend([CALENDAR_TOOLS[2], CALENDAR_TOOLS[3], CALENDAR_TOOLS[4], CALENDAR_TOOLS[5]])
    if has_done:
        tools.append(CALENDAR_TOOLS[6])
    if has_calendar and not tools:
        # 조회/판단만 필요한 경우 (도구는 없어도 됨)
        tools = []
    # 중복 제거 (name 기준)
    seen = set()
    uniq = []
    for t in tools:
        name = t["function"]["name"]
        if name not in seen:
            seen.add(name)
            uniq.append(t)
    return uniq


def _format_korean_time(dt: datetime) -> str:
    """2026-02-10T09:00:00 -> '오전 9시', '오후 3시 30분' 형태로 변환."""
    hour = dt.hour
    minute = dt.minute
    ampm = "오전" if hour < 12 else "오후"
    h12 = hour % 12
    if h12 == 0:
        h12 = 12
    if minute == 0:
        return f"{ampm} {h12}시"
    return f"{ampm} {h12}시 {minute}분"


_FOCUS_KEYWORDS = (
    "운동",
    "헬스",
    "러닝",
    "조깅",
    "공부",
    "스터디",
    "과제",
    "숙제",
    "알바",
    "근무",
    "업무",
    "일하기",
    "일할",
    "프로젝트",
    "코딩",
    "개발",
)


def _is_focus_work_title(title: str) -> bool:
    """집중도가 높은 '일/공부/운동' 계열 일정인지 간단히 판별."""
    text = (title or "").strip()
    return any(k in text for k in _FOCUS_KEYWORDS)


def _format_events_for_speech(events: list, base_date: datetime) -> str:
    """사용자에게 읽어줄 때 쓰는 일정 요약 텍스트 (TTS 친화적)."""
    if not events:
        day = "오늘"  # 기본
        today = datetime.now().date()
        if base_date.date() > today:
            day = "내일"
        return f"{day}은(는) 아직 일정이 없어요."

    lines: list[str] = []
    parsed_events: list[tuple[dict, datetime, datetime]] = []

    for e in events:
        start = datetime.fromisoformat(e["start_at"])
        end = datetime.fromisoformat(e["end_at"])
        title = e.get("title") or "일정"
        where = e.get("location")
        s_txt = _format_korean_time(start)
        e_txt = _format_korean_time(end)
        if where:
            lines.append(f"{s_txt}부터 {e_txt}까지 '{title}' 일정이 {where}에서 있습니다.")
        else:
            lines.append(f"{s_txt}부터 {e_txt}까지 '{title}' 일정이 있습니다.")
        parsed_events.append((e, start, end))

    # === 연속/겹치는 일정 가드: 준비 시간이 거의 없거나 겹치는 경우 경고 문장 추가 ===
    if len(parsed_events) >= 2:
        tight_msgs: list[str] = []
        # events는 start_at 기준으로 정렬되어 있다고 가정
        for (prev_e, _prev_start, prev_end), (cur_e, cur_start, _cur_end) in zip(
            parsed_events, parsed_events[1:]
        ):
            gap_min = (cur_start - prev_end).total_seconds() / 60.0
            prev_title = prev_e.get("title") or "이전 일정"
            cur_title = cur_e.get("title") or "다음 일정"

            if gap_min < 0:
                # 시간이 겹치는 일정
                tight_msgs.append(
                    f"'{prev_title}' 일정과 '{cur_title}' 일정의 시간이 서로 겹쳐 있습니다. "
                    "실제로 가능한 조합인지 한 번 더 확인해 보시는 게 좋겠습니다."
                )
            elif 0 <= gap_min <= 10:
                # 준비 시간이 거의 없는 백투백 일정
                tight_msgs.append(
                    f"또한 '{prev_title}' 일정과 '{cur_title}' 일정 사이 준비 시간이 약 {int(gap_min)}분밖에 없습니다. "
                    "이동이나 정리 시간을 고려해 일정을 조금 띄워 두는 것도 좋겠습니다."
                )

        if tight_msgs:
            lines.append("\n".join(tight_msgs))

    return "\n".join(lines)


# ========== 사람 같은 가드 응답 (노이즈/에러/인사 등) ==========
_GUARD_RESPONSES = {
    "noise": [
        "잘 못 알아들었어요. 한 번만 더 말씀해 주실래요?",
        "어? 제가 놓친 것 같아요. 다시 한 번 말해 주세요.",
        "음… 잘 안 들렸어요. 조금만 더 분명하게 말씀해 주시면 될 것 같아요.",
        "혹시 한 번만 더 말해 주실 수 있을까요? 제가 잘 못 들은 것 같아요.",
    ],
    "error": [
        "어, 지금 뭔가 막혔네요. 잠시 후에 다시 말씀해 주시면 될 것 같아요.",
        "음, 처리하다가 꼬인 것 같아요. 잠깐 뒤에 다시 시도해 주실래요?",
        "아, 이번에는 제가 실수했나 봐요. 조금 있다가 다시 말씀해 주세요.",
    ],
    "greeting_morning": [
        "좋은 아침이에요! 오늘 하루도 잘 보내시죠.",
        "안녕하세요! 오늘 일정 잘 챙겨 보실 거죠?",
    ],
    "greeting_afternoon": [
        "안녕하세요! 오늘 하루 어땠어요?",
        "반가워요! 뭐 도와드릴까요?",
    ],
    "greeting_evening": [
        "안녕하세요! 오늘 하루 고생 많으셨어요.",
        "반가워요! 푹 쉬고 내일도 파이팅이에요.",
    ],
    "greeting_general": [
        "안녕하세요! 뭐라도 도와드릴까요?",
        "네, 괜찮아요. 편하게 말씀해 주세요.",
        "반가워요! 일정이든 할일이든 얘기해 주세요.",
    ],
    "thanks": [
        "천만에요! 또 필요하시면 말씀해 주세요.",
        "뭘요! 도움이 됐다니 다행이에요.",
        "고맙다니 제가 더 고마워요. 또 부르세요!",
    ],
    "bye": [
        "네, 잘 가세요! 오늘 하루도 화이팅이에요.",
        "그럼 또 불러 주세요. 좋은 하루 되세요!",
    ],
}


def _get_guard_response(category: str) -> str:
    """카테고리별 사람 같은 가드 응답 1개를 랜덤 반환."""
    options = _GUARD_RESPONSES.get(category, _GUARD_RESPONSES["noise"])
    return random.choice(options)


def _is_valid_user_text(text: str) -> bool:
    """STT 결과가 의미 있는 발화인지 간단히 검사 (노이즈 필터)."""
    if not text:
        return False
    t = text.strip()
    if len(t) < 2:
        return False
    # 한글이 하나도 없으면 (you, a, z 등) 노이즈로 간주
    if not re.search(r"[가-힣]", t):
        return False
    return True


def _handle_today_events(text: str) -> str:
    base = datetime.now()
    if "내일" in text:
        base = base + timedelta(days=1)
    start = base.strftime("%Y-%m-%d") + "T00:00:00"
    end = base.strftime("%Y-%m-%d") + "T23:59:59"
    events = list_events(start_date=start, end_date=end)
    return _format_events_for_speech(events, base)


def _handle_task_list(text: str) -> str:
    tasks = list_tasks(include_completed=False)
    return format_tasks_for_gpt(tasks)


def _handle_daily_summary(text: str) -> str:
    """오늘(또는 지정된 날짜) 기준으로 간단한 하루 회고 요약."""
    base = datetime.now()
    # "내일 하루 정리" 같은 표현이 들어오면 날짜를 조정
    if "내일" in text:
        base = base + timedelta(days=1)
    elif "어제" in text:
        base = base - timedelta(days=1)

    day_label = "오늘"
    today = datetime.now().date()
    if base.date() == today - timedelta(days=1):
        day_label = "어제"
    elif base.date() == today + timedelta(days=1):
        day_label = "내일"

    date_str = base.strftime("%Y-%m-%d")
    start = f"{date_str}T00:00:00"
    end = f"{date_str}T23:59:59"

    events = list_events(start_date=start, end_date=end)

    now = datetime.now()
    past_events = []
    future_events = []
    for e in events:
        try:
            e_start = datetime.fromisoformat(e["start_at"])
            e_end = datetime.fromisoformat(e["end_at"])
        except Exception:
            continue
        if e_end < now:
            past_events.append(e)
        elif e_start > now:
            future_events.append(e)

    # 할일은 완료/미완료 기준으로 요약
    tasks = list_tasks(include_completed=True)
    completed_tasks = [t for t in tasks if t.get("is_completed")]
    pending_tasks = [t for t in tasks if not t.get("is_completed")]

    ev_total = len(events)
    ev_past = len(past_events)
    ev_future = len(future_events)
    t_total = len(tasks)
    t_done = len(completed_tasks)
    t_pending = len(pending_tasks)

    parts: list[str] = []
    if ev_total > 0:
        parts.append(
            f"{day_label}은(는) 총 {ev_total}개 일정이 있었고, {ev_past}개는 이미 지나갔고 "
            f"{ev_future}개가 남아 있어요."
        )
    else:
        parts.append(f"{day_label}은(는) 일정이 없었어요.")

    if t_total > 0:
        parts.append(
            f"할일은 {t_total}개 중 {t_done}개 끝냈고, {t_pending}개가 남아 있어요."
        )
    else:
        parts.append("할일은 없었어요.")

    parts.append("남은 일정이랑 할일 같이 정리해 보고 싶으면 말해 주세요.")
    return " ".join(parts)


def _handle_weekly_summary(text: str) -> str:
    """이번 주 일정/집중 작업 시간 간단 요약."""
    today = datetime.now().date()
    # 월요일을 주 시작으로 계산
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)

    start = f"{monday.strftime('%Y-%m-%d')}T00:00:00"
    end = f"{sunday.strftime('%Y-%m-%d')}T23:59:59"

    events = list_events(start_date=start, end_date=end)

    total_minutes = 0
    focus_minutes = 0
    for e in events:
        try:
            s = datetime.fromisoformat(e["start_at"])
            ed = datetime.fromisoformat(e["end_at"])
        except Exception:
            continue
        dur = max(0, int((ed - s).total_seconds() / 60))
        total_minutes += dur
        if _is_focus_work_title(e.get("title") or ""):
            focus_minutes += dur

    ev_count = len(events)
    total_hours = total_minutes / 60.0
    focus_hours = focus_minutes / 60.0
    avg_focus_per_day = focus_hours / 7.0 if focus_hours > 0 else 0.0

    if ev_count == 0:
        return "이번 주엔 아직 일정이 없어요. 이번 주 목표 한두 개 정해 보는 것도 좋을 것 같아요."

    msg = (
        f"이번 주는 총 {ev_count}개 일정이 있고, 전체 약 {total_hours:.1f}시간이에요. "
        f"운동·공부·일 같은 집중 작업은 약 {focus_hours:.1f}시간, 하루 평균 {avg_focus_per_day:.1f}시간 정도예요. "
        "너무 벅차면 일부는 다음 주로 미루거나 휴식 시간 좀 더 넣어 보세요."
    )
    return msg


def _handle_leave_home_checklist(text: str) -> str:
    """
    집을 나가기 전, 꼭 확인하면 좋은 것들을 한 번에 되물어 주는 가드.
    - 오늘 남은 일정 중 가장 가까운 일정을 보고 간단히 리마인드
    - 지갑/핸드폰/열쇠/교통카드/가스/창문 등 기본 체크리스트 안내

    카메라 연동이 붙으면:
    - 현관 근처 사람 감지, 외출복/가방 여부 등을 보고 이 함수를 호출하는 식으로 확장할 수 있다.
    """
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    start = now.isoformat(timespec="seconds")
    end = f"{today_str}T23:59:59"

    events = list_events(start_date=start, end_date=end)
    next_event = None
    next_start_dt: datetime | None = None

    for e in events:
        try:
            s = datetime.fromisoformat(e["start_at"])
        except Exception:
            continue
        if s < now:
            continue
        if next_start_dt is None or s < next_start_dt:
            next_start_dt = s
            next_event = e

    parts: list[str] = []

    if next_event and next_start_dt is not None:
        t_txt = _format_korean_time(next_start_dt)
        title = next_event.get("title") or "일정"
        where = next_event.get("location") or ""
        if where:
            parts.append(
                f"오늘 {t_txt}에 '{title}' 일정이 {where}에서 예정되어 있어요. "
                "출발 시간은 여유 있게 잡으셨는지도 한 번 생각해 보시면 좋겠어요."
            )
        else:
            parts.append(
                f"오늘 {t_txt}에 '{title}' 일정이 예정되어 있어요. "
                "집을 나가기 전에 시간 여유가 괜찮은지도 같이 확인해 보세요."
            )

    parts.append(
        "이제 집을 나가기 전에 지갑, 교통카드나 현금, 휴대폰, 열쇠는 다 챙기셨는지 한 번만 더 확인해 주세요."
    )
    parts.append(
        "가스 밸브, 창문, 전기 제품은 꺼져 있는지, 에어컨이나 난방은 괜찮은지도 같이 점검해 주시면 좋아요."
    )
    # 날씨 기반 추가 안내 (기상청 API가 설정되어 있을 때만)
    weather_msg = get_weather_brief(hours_ahead=5)
    if weather_msg:
        parts.append(weather_msg)
    else:
        parts.append("우산이나 보조 배터리, 이어폰, 약이 필요하면 지금 챙겨 두는 게 좋고요.")

    return " ".join(parts)


def _handle_condition_check(text: str) -> str:
    """
    '오늘 너무 피곤해', '어제 잠 4시간밖에 못 잤어' 같은 말을 했을 때
    오늘 일정 강도를 가볍게 조정하도록 제안하는 로컬 가드.
    """
    # 수면 시간 힌트 추출 (예: '4시간', '4 시간밖에')
    sleep_hours: float | None = None
    m = re.search(r"(\d+(?:\.\d+)?)\s*시간", text)
    if m:
        try:
            sleep_hours = float(m.group(1))
        except Exception:
            sleep_hours = None

    today = datetime.now().strftime("%Y-%m-%d")
    start = f"{today}T00:00:00"
    end = f"{today}T23:59:59"
    events = list_events(start_date=start, end_date=end)

    focus_minutes = 0
    for e in events:
        title = e.get("title") or ""
        if not _is_focus_work_title(title):
            continue
        try:
            s = datetime.fromisoformat(e["start_at"])
            ed = datetime.fromisoformat(e["end_at"])
        except Exception:
            continue
        focus_minutes += max(0, int((ed - s).total_seconds() / 60))

    focus_hours = focus_minutes / 60.0

    # 메시지 구성
    base_msg_parts: list[str] = []
    if sleep_hours is not None:
        base_msg_parts.append(f"어제 {sleep_hours:.1f}시간 정도 주무신 거로 이해했어요.")

    if focus_hours == 0:
        base_msg_parts.append(
            "오늘은 운동·공부·일 같은 집중 작업 일정은 없어요. "
            "무리하지 말고 가볍게 정리하거나 휴식 위주로 보내도 괜찮아요."
        )
    elif focus_hours <= 6:
        base_msg_parts.append(
            f"오늘 집중 작업 시간은 합쳐서 약 {focus_hours:.1f}시간 정도네요. "
            "컨디션 봐가면서 중요한 거 위주로만 차분히 하시면 될 것 같아요."
        )
    elif focus_hours <= 10:
        base_msg_parts.append(
            f"오늘 집중 작업이 약 {focus_hours:.1f}시간이라 꽤 긴 편이에요. "
            "컨디션이 안 좋으면 덜 중요한 건 내일로 미뤄도 괜찮아요."
        )
    else:
        base_msg_parts.append(
            f"오늘 집중 작업이 약 {focus_hours:.1f}시간이라 꽤 빡빡해요. "
            "가능하면 일부는 줄이거나 나눠서 하고, 중간중간 휴식 꼭 넣어 주세요."
        )

    base_msg_parts.append("어떤 걸 줄이거나 옮기면 좋을지 같이 보면서 고민해 줄게요.")
    return " ".join(base_msg_parts)
def _handle_relative_alarm(text: str) -> str:
    m = re.search(r"(\d+)\s*(분|시간)\s*(뒤|후)", text)
    if not m:
        return "음, 시간이 잘 안 잡혀서요. '30분 뒤에 알려줘'처럼 말해 주시면 될 것 같아요."
    amount = int(m.group(1))
    unit = m.group(2)
    from datetime import timedelta  # 지역 import로 토큰/가독성 절충

    delta = timedelta(minutes=amount) if unit == "분" else timedelta(hours=amount)
    now = datetime.now()
    trigger_at = (now + delta).isoformat(timespec="seconds")
    title = text  # 사용자가 말한 문장 전체를 제목으로 저장
    add_alarm(user_id="default", trigger_at=trigger_at, title=title, alarm_type="relative")
    return f"{amount}{unit} 뒤에 알람을 설정했어요."


def _handle_wake_recommend(text: str) -> str:
    base = datetime.now()
    if "모레" in text:
        base = base + timedelta(days=2)
    elif "내일" in text:
        base = base + timedelta(days=1)

    # 이동 시간(분) 힌트 추출: "30분 걸려", "30분 거리" 등
    commute_minutes = 30
    m = re.search(r"(\d+)\s*분.*(걸려|거리|가는데)", text)
    if m:
        try:
            commute_minutes = int(m.group(1))
        except Exception:
            commute_minutes = 30

    wake_time, first_event = recommend_wake_time(
        base,
        commute_minutes=commute_minutes,
        prep_minutes=40,   # 기본 준비 시간 40분
        buffer_minutes=10, # 여유 10분
    )
    if not wake_time or not first_event:
        return "그 날엔 아직 일정이 없어서 기상 시간 추천이 어렵네요. 일정 먼저 넣어 주시면 계산해 드릴게요."

    # 전날 마지막 일정과의 수면 시간 계산 (수면 부족 가드)
    prev_day = base - timedelta(days=1)
    prev_str = prev_day.strftime("%Y-%m-%d")
    prev_start = f"{prev_str}T00:00:00"
    prev_end = f"{prev_str}T23:59:59"
    prev_events = list_events(start_date=prev_start, end_date=prev_end)
    last_end = None
    for e in prev_events:
        try:
            e_dt = datetime.fromisoformat(e["end_at"])
            if (last_end is None) or (e_dt > last_end):
                last_end = e_dt
        except Exception:
            continue

    msg = generate_wake_message(wake_time, first_event, base)

    if last_end is not None:
        sleep_hours = (wake_time - last_end).total_seconds() / 3600.0
        if sleep_hours < 5:
            msg += f" 다만 이전 일정 기준으로 예상 수면 시간이 약 {sleep_hours:.1f}시간이라 조금 부족할 수 있어요. 가능하다면 조금 더 늦게 일어나거나, 오늘 일정을 줄이는 것도 고려해 보세요."

    logger.info(
        "Wake recommendation used (local). day=%s wake_time=%s title=%s",
        base.strftime("%Y-%m-%d"),
        wake_time,
        first_event.get("title"),
    )
    return msg


def _handle_duplicate_events(text: str) -> str:
    """오늘 중복 일정이 있으면 각 그룹에서 하나씩 삭제."""
    today = datetime.now().strftime("%Y-%m-%d")
    start = today + "T00:00:00"
    end = today + "T23:59:59"
    events = list_events(start_date=start, end_date=end)
    if not events:
        return "오늘은 일정이 없어요."

    from collections import defaultdict

    groups: dict[tuple, list[dict]] = defaultdict(list)
    for e in events:
        key = (
            e.get("title"),
            e.get("start_at"),
            e.get("end_at"),
            e.get("location"),
        )
        groups[key].append(e)

    deleted_titles: list[str] = []
    for key, items in groups.items():
        if len(items) >= 2:
            target = items[0]
            delete_event(target["id"])
            deleted_titles.append(target.get("title") or "일정")

    if not deleted_titles:
        return "오늘은 중복된 일정이 없어요."

    # 중복된 제목은 한 번만 보여주기
    unique_titles = sorted(set(deleted_titles))
    titles_txt = ", ".join(f"'{t}'" for t in unique_titles)
    return f"오늘 중복된 일정 중에서 {titles_txt}에서 각각 하나씩 정리해 뒀어요."


def _handle_now_time(text: str) -> str:
    """현재 시각 알려주기."""
    now = datetime.now()
    t_txt = _format_korean_time(now)
    return f"지금은 {t_txt}예요."


def _handle_weather_query(text: str) -> str:
    """
    '오늘/지금 날씨 알려줘' 같은 요청을 기상청 API 기반으로 처리.
    - 기본 기준: 현재 저장된 집 위치(home_location.json) 또는 HOME_ADDRESS
    """
    addr = get_current_home_address()
    brief = get_weather_brief(hours_ahead=5)
    if not brief:
        return (
            f"{addr} 기준으로 날씨 정보를 가져오지 못했어요. "
            "잠시 후에 다시 한 번만 물어봐 줄래요?"
        )

    return f"지금은 {addr} 기준으로 봤을 때, {brief}"


def _handle_set_home_location(text: str) -> str:
    """
    사용자가 집 위치를 말해 줄 때:
    예: "우리 집은 부천시 원미구야", "집은 서울시 강남구야"

    전체 문장에서 주소 부분을 추출해서 set_home_from_address로 넘긴다.
    """
    # "우리 집은", "집은", "집 주소는" 등 패턴 이후를 주소로 간주
    m = re.search(r"(우리\s*집은|집\s*주소는|집은)\s*(.+)", text)
    if m:
        addr = m.group(2)
    else:
        # 패턴이 안 맞으면 전체 문장에서 '집은' 이후를 대략적으로 잘라서 사용
        parts = re.split(r"집은", text, maxsplit=1)
        addr = parts[1] if len(parts) == 2 else text

    # 1차: '현재/지금/오늘/날씨' 같은 키워드 이전까지만 주소로 사용
    # 예: "서울시야 현재 날씨는 어때?" -> "서울시야"
    addr = addr.strip()
    splitter = re.search(r"(현재|지금|오늘|날씨)", addr)
    if splitter:
        addr = addr[: splitter.start()].strip()

    # 2차: 문장 중간의 '야 ' / '이야 ' 뒤는 잘라낸다
    # 예: "서울시야 오늘 날씨는" -> "서울시"
    m_end = re.search(r"(야|이야)\s", addr)
    if m_end:
        addr = addr[: m_end.start()].strip()

    # 3차: 끝에 붙는 조사/어미(야, 이야, 입니다 등) 대략 제거
    addr = re.sub(r"(야|이야|입니다|에요|예요)[.!?]*$", "", addr).strip()

    if not addr:
        return "집 위치를 잘 못 알아들었어요. '우리 집은 부천시 ○○동이야'처럼 말해 줄래요?"

    msg = set_home_from_address(addr)

    # 한 문장 안에서 날씨까지 같이 물어본 경우:
    # 예: "우리집은 서울시야, 현재 날씨는 어때?"
    if "날씨" in text:
        brief = get_weather_brief(hours_ahead=5)
        if brief:
            # 새로 저장된 주소 기준으로 날씨 안내
            addr_now = get_current_home_address()
            msg += f" 그리고 지금은 {addr_now} 기준으로 봤을 때, {brief}"

    return msg


def _handle_home_location_query(text: str) -> str:
    """
    "지금 우리집이 어디라고?", "집이 어디야?", "집 주소 뭐였지?" 같은 질문에
    현재 저장된 집 주소(및 격자 좌표)를 알려주는 핸들러.
    """
    addr = get_current_home_address()
    grid = get_current_grid()

    if not addr:
        return (
            "아직 집 주소를 제대로 저장해 두지 않았어요. "
            "'우리 집은 경기도 부천시 ○○동이야'처럼 한 번만 알려줄래요?"
        )

    if grid:
        nx, ny = grid
        return (
            f"지금은 집 위치를 '{addr}'로 기억하고 있고, "
            f"기상청 격자 좌표는 nx={nx}, ny={ny}로 저장해 뒀어요."
        )

    return (
        f"지금은 집 위치를 '{addr}'로 기억하고 있어요. "
        "격자 좌표는 아직 정확히 계산되지 않아서, 나중에 한 번 더 집 주소를 자세히 알려주면 다시 맞춰 볼게요."


)

def _handle_transport_selection(text: str) -> str:
    """
    사용자가 교통수단을 선택했을 때, 오늘 가장 가까운 일정의 출발 시간을 추천.
    예: "차로 갈게" → 오늘 일정 중 가장 가까운 것 찾아서 출발 시간 추천
    """
    transport = parse_transport_hint(text)
    if not transport:
        return "어떤 교통수단으로 가실 건가요? 도보, 차, 대중교통 중에 말씀해 주세요."
    
    now = datetime.now()
    today_str = now.strftime("%Y-%m-%d")
    start = now.isoformat(timespec="seconds")
    end = f"{today_str}T23:59:59"
    
    events = list_events(start_date=start, end_date=end)
    if not events:
        return "오늘 남은 일정이 없어서 출발 시간 추천이 어렵네요."
    
    # 가장 가까운 일정 찾기
    next_event = None
    next_start_dt: datetime | None = None
    
    for e in events:
        try:
            s = datetime.fromisoformat(e["start_at"])
        except Exception:
            continue
        if s < now:
            continue
        if next_start_dt is None or s < next_start_dt:
            next_start_dt = s
            next_event = e
    
    if not next_event or not next_start_dt:
        return "오늘 남은 일정이 없어서 출발 시간 추천이 어렵네요."
    
    # 이동 시간 계산 (location이 있으면 힌트 파싱, 없으면 기본값)
    location = next_event.get("location") or ""
    route_times = get_route_times(
        origin=HOME_ADDRESS,
        destination=location,
        user_text=text,
    )
    
    commute_min = route_times.get(transport, 30)
    
    # 출발 시간 계산
    dep_iso, dep_korean = calculate_departure_time(
        next_event["start_at"],
        commute_minutes=commute_min,
        prep_minutes=10,
    )
    
    if not dep_korean:
        return "출발 시간을 계산하는 중 문제가 생겼어요."
    
    title = next_event.get("title") or "일정"
    event_time = _format_korean_time(next_start_dt)
    
    transport_name = {"walking": "도보", "driving": "차", "transit": "대중교통"}.get(transport, "그 교통수단")
    
    # 지금 시간 기준으로 늦었는지 체크
    now_dt = datetime.now()
    dep_dt = datetime.fromisoformat(dep_iso) if dep_iso else None
    
    parts = []
    if dep_dt and dep_dt < now_dt:
        parts.append(
            f"지금 시간 기준으로는 {dep_korean}에 출발해야 하는데, 이미 시간이 지나서 약간 늦을 수 있어요. "
            "가능하면 빠르게 준비하시거나 일정 시간을 조정하는 것도 고려해 보세요."
        )
    else:
        parts.append(
            f"'{title}' 일정({event_time})까지 {transport_name}로 약 {commute_min}분 걸리니까, "
            f"{dep_korean}쯤 출발하시면 여유 있을 것 같아요."
        )
    
    return " ".join(parts)


def _handle_greeting(text: str) -> str:
    """인사에 대한 사람 같은 응답 (시간대별)."""
    now = datetime.now()
    hour = now.hour
    if 5 <= hour < 12:
        return _get_guard_response("greeting_morning")
    if 12 <= hour < 18:
        return _get_guard_response("greeting_afternoon")
    if 18 <= hour or hour < 2:
        return _get_guard_response("greeting_evening")
    return _get_guard_response("greeting_general")


def _handle_thanks(text: str) -> str:
    """감사 표현에 대한 자연스러운 응답."""
    return _get_guard_response("thanks")


def _handle_bye(text: str) -> str:
    """작별 인사에 대한 자연스러운 응답."""
    return _get_guard_response("bye")


RULES = [
    # 인사/일상 (우선 매칭, 단 순수 인사만 - 일정/할일 포함 시 제외)
    {
        "name": "greeting",
        "pattern": r"^(안녕|하이|헬로|반가워|뭐해|잘\s*지내|오랜만)",
        "exclude": ("일정", "할일", "스케줄", "약속", "미팅", "회의"),
        "handler": _handle_greeting,
    },
    {
        "name": "thanks",
        "pattern": r"(고마워|감사해|땡큐|thanks|감사합니다|고맙습니다)",
        "handler": _handle_thanks,
    },
    {
        "name": "bye",
        "pattern": r"(잘\s*가|바이|종료|나갈게|다음에)",
        "handler": _handle_bye,
    },
    {
        "name": "now_time",
        "pattern": r"(지금|현재).*(몇시|시간)|몇시야|몇 시야",
        "handler": _handle_now_time,
    },
    {
        "name": "weather_query",
        "pattern": r"(오늘|지금).*(날씨|기온)|날씨(가|는|좀|어때|어떄| 어떠냐| 알려줘)|기온이",
        # 집 위치 설정 문장과 섞여 있으면 이 규칙은 건너뛰고,
        # set_home_location 쪽에서 주소+날씨를 한 번에 처리하도록 한다.
        "exclude": ("우리집", "우리 집", "집은", "집 주소"),
        "handler": _handle_weather_query,
    },
    {
        "name": "set_home_location",
        "pattern": r"(우리\s*집은|집\s*주소는|집은)",
        "handler": _handle_set_home_location,
    },
    {
        "name": "home_location_query",
        "pattern": r"(우리\s*집.*어디|우리집이\s*어디|집이\s*어디|집\s*주소.*뭐였지|집\s*주소.*어디)",
        "handler": _handle_home_location_query,
    },
    {
        "name": "daily_summary",
        "pattern": r"(오늘|어제|내일).*(정리|요약|리뷰|회고)|하루\s*(정리|요약|리뷰|회고)",
        "handler": _handle_daily_summary,
    },
    {
        "name": "weekly_summary",
        "pattern": r"(이번주|이번 주).*(정리|요약|리포트|리뷰|회고)",
        "handler": _handle_weekly_summary,
    },
    {
        "name": "leave_home_checklist",
        "pattern": r"(외출|나갈|집\s*나가|출근|학교\s*가).*(준비|체크|점검|확인)|외출\s*준비",
        "handler": _handle_leave_home_checklist,
    },
    {
        "name": "condition_check",
        "pattern": r"(너무\s*피곤|컨디션이\s*안좋|기운이\s*없|지쳤어|잠을\s*.*\s*시간|잠을\s*못잤)",
        "handler": _handle_condition_check,
    },
    {
        "name": "duplicate_events_delete",
        "pattern": r"(중복|겹치).*(일정)",
        "handler": _handle_duplicate_events,
    },
    {
        "name": "relative_alarm",
        "pattern": r"\d+\s*(분|시간)\s*(뒤|후)",
        "handler": _handle_relative_alarm,
    },
    {
        "name": "wake_recommend",
        "pattern": r"(오늘|내일).*(깨워|기상|알람)",
        "handler": _handle_wake_recommend,
    },
    {
        "name": "today_events_simple",
        "pattern": r"(오늘|내일).*(일정|스케줄|약속|미팅|회의)",
        "exclude": ("브리핑", "요약", "정리", "삭제", "중복", "겹치"),
        "handler": _handle_today_events,
    },
    {
        "name": "task_list",
        "pattern": r"(할일|할 일)",
        "handler": _handle_task_list,
    },
    {
        "name": "transport_selection",
        "pattern": r"(차로|도보로|대중교통으로|지하철|버스).*(갈게|갈래|가|갈|타고)",
        "handler": _handle_transport_selection,
    },
]


def _local_fast_response(user_text: str) -> str | None:
    """LLM 없이 로컬로 빠르게 응답 가능한 케이스 (RULES 기반)."""
    text = user_text.strip()
    if not text:
        return None

    for rule in RULES:
        if not re.search(rule["pattern"], text):
            continue
        excludes = rule.get("exclude", ())
        if excludes and any(k in text for k in excludes):
            continue
        try:
            result = rule["handler"](text)
            logger.info("Rule %s handled text=%r result=%r", rule["name"], text, result)
            return result
        except Exception as e:
            error_logger.exception("Rule %s failed: %s", rule["name"], e)
            return _get_guard_response("error")

    return None


def _run_tool(name: str, args: dict, user_text: str = "") -> str:
    """도구 실행 후 결과 문자열 반환."""
    try:
        if name == "add_event":
            add_event(
                user_id="default",
                title=args["title"],
                start_at=args["start_at"],
                end_at=args["end_at"],
                location=args.get("location"),
            )
            base_msg = f"일정 '{args['title']}' 추가해 뒀어요."
            
            # location이 있으면 이동 시간 계산 + 출발 시간 추천
            location = args.get("location")
            if location:
                route_times = get_route_times(
                    origin=HOME_ADDRESS,
                    destination=location,
                    user_text=user_text,
                )
                route_msg = format_route_times_message(route_times)
                base_msg += " " + route_msg
                
                # 교통수단이 이미 선택되었으면 출발 시간까지 추천
                selected = route_times.get("selected")
                if selected and args.get("start_at"):
                    commute_min = route_times.get(selected, 30)
                    dep_iso, dep_korean = calculate_departure_time(
                        args["start_at"],
                        commute_minutes=commute_min,
                        prep_minutes=10,
                    )
                    if dep_korean:
                        base_msg += f" 그럼 {dep_korean}쯤 출발하시면 여유 있을 것 같아요."
            
            return base_msg
        if name == "add_task":
            add_task(user_id="default", title=args["title"], due_at=args.get("due_at"))
            return f"할일 '{args['title']}' 추가해 뒀어요."
        if name == "find_events":
            query = (args.get("query") or "").strip().lower()
            if not query:
                return "검색어가 비었습니다."
            now = datetime.now()
            start = args.get("start_date") or (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
            end = args.get("end_date") or (now + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%S")
            events = list_events(start_date=start, end_date=end)
            matched = [e for e in events if query in (e.get("title") or "").lower()]
            if not matched:
                return "일치하는 일정이 없습니다."
            lines = []
            for e in matched:
                lines.append(
                    f"- id={e['id']} | {e['start_at'][:16]}~{e['end_at'][:16]} | {e['title']}"
                )
            return "검색 결과:\n" + "\n".join(lines)
        if name == "delete_event":
            delete_event(args["event_id"])
            return "일정 삭제해 뒀어요."
        if name == "delete_task":
            delete_task(args["task_id"])
            return "할일 삭제해 뒀어요."
        if name == "find_tasks":
            query = (args.get("query") or "").strip().lower()
            if not query:
                return "검색어가 비었습니다."
            tasks = list_tasks(include_completed=True)
            matched = [t for t in tasks if query in (t.get("title") or "").lower()]
            if not matched:
                return "일치하는 할일이 없습니다."
            lines = []
            for t in matched:
                due = t.get("due_at")[:16] if t.get("due_at") else "-"
                lines.append(f"- id={t['id']} | {due} | {t['title']}")
            return "검색 결과:\n" + "\n".join(lines)
        if name == "complete_task":
            complete_task(args["task_id"])
            return "할일 완료 처리해 뒀어요."
    except Exception as e:
        return f"실행 중 오류: {e}"
    return "알 수 없는 도구입니다."


def get_gpt_response(client: OpenAI, history: list[dict], user_text: str) -> tuple[str, list[dict]]:
    """GPT-4o-mini로 응답 생성 (캘린더 연동, function calling, day planner)"""
    # 1) 하루 계획 인텐트면 전용 플로우 (GPT 1회 + 로컬 스케줄러)
    if is_day_plan(user_text):
        base_date = datetime.now()
        if "모레" in user_text:
            base_date = base_date + timedelta(days=2)
        elif "내일" in user_text:
            base_date = base_date + timedelta(days=1)
        answer = plan_from_text(client, user_text, base_date=base_date)
        new_history = history[-(MAX_HISTORY_PAIRS * 2):] + [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": answer},
        ]
        logger.info("Day plan handled via day_planner. user_text=%r answer=%r", user_text, answer)
        return answer, new_history

    # 2) 로컬 룰로 처리 가능한 경우
    local_answer = _local_fast_response(user_text)
    if local_answer is not None:
        new_history = history[-(MAX_HISTORY_PAIRS * 2):] + [
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": local_answer},
        ]
        logger.info("Local response selected. user_text=%r answer=%r", user_text, local_answer)
        return local_answer, new_history

    system_content = SYSTEM_PROMPT
    if _needs_calendar_context(user_text):
        calendar_ctx = _get_calendar_context()
        system_content = f"{SYSTEM_PROMPT}\n\n{calendar_ctx}"

    messages = [{"role": "system", "content": system_content}]
    max_items = MAX_HISTORY_PAIRS * 2
    trimmed = history[-max_items:] if len(history) > max_items else history
    messages.extend(trimmed)
    messages.append({"role": "user", "content": user_text})

    tools = _select_tools(user_text)
    while True:
        response = client.chat.completions.create(
            model=GPT_MODEL,
            messages=messages,
            tools=tools if tools else None,
            tool_choice="auto" if tools else None,
        )
        usage = getattr(response, "usage", None)
        if usage:
            logger.info(
                "GPT call usage: input=%s output=%s total=%s",
                getattr(usage, "prompt_tokens", None) or getattr(usage, "input_tokens", None),
                getattr(usage, "completion_tokens", None) or getattr(usage, "output_tokens", None),
                getattr(usage, "total_tokens", None),
            )

        msg = response.choices[0].message

        if not msg.tool_calls:
            answer = msg.content or ""
            new_history = trimmed + [
                {"role": "user", "content": user_text},
                {"role": "assistant", "content": answer},
            ]
            logger.info("GPT response used. user_text=%r answer=%r", user_text, answer)
            return answer, new_history

        tool_names = [tc.function.name for tc in msg.tool_calls]
        logger.info("GPT requested tools: %s", tool_names)

        messages.append(msg)
        for tc in msg.tool_calls:
            name = tc.function.name
            args = json.loads(tc.function.arguments)
            result = _run_tool(name, args, user_text=user_text)
            logger.info("Tool executed: %s args=%r result=%r", name, args, result)
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": result,
            })


def speak_tts(client: OpenAI, text: str) -> None:
    """TTS API로 텍스트를 음성으로 재생 (사운드디바이스로 직접 출력)"""
    # 입력 문자열 길이 기반으로 TTS 비용 추정 (tts-1: $0.015 / 1K chars)
    chars = len(text or "")
    tts_usd = (chars / 1000.0) * TTS1_USD_PER_1K_CHAR
    if chars > 0:
        logger.info("TTS usage: chars=%d usd=%.6f", chars, tts_usd)

    audio_resp = client.audio.speech.create(
        model=TTS_MODEL,
        voice=TTS_VOICE,
        input=text,
        response_format="wav",
    )
    # wav 바이트를 메모리에서 바로 디코딩해서 재생
    audio_bytes = audio_resp.read()  # HttpxBinaryResponseContent -> raw bytes
    data, samplerate = sf.read(io.BytesIO(audio_bytes), dtype="float32")
    sd.play(data, samplerate, device=OUTPUT_DEVICE)
    sd.wait()


def main():
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print("❌ OPENAI_API_KEY 환경변수를 설정해 주세요.")
        print("   Windows: set OPENAI_API_KEY=sk-...")
        print("   Linux:   export OPENAI_API_KEY=sk-...")
        print("   또는 .env 파일에 OPENAI_API_KEY=sk-... 추가")
        sys.exit(1)

    client = OpenAI(api_key=api_key)

    # DB 초기화 (없으면)
    try:
        from init_db import init_db
        init_db()
    except Exception:
        pass

    print("=" * 50)
    print("  🤖 AI Daily Manager - 음성 비서")
    print("  마이크 → Whisper → GPT → 텍스트 + 캘린더 연동")
    print("=" * 50)
    print("  Enter: 녹음 | q: 종료 | h: 대화 초기화")
    print("=" * 50)

    history: list[dict] = []

    while True:
        try:
            user_input = input("\n▶ Enter를 눌러 녹음 시작 (또는 q: 종료, h: 기억 초기화): ").strip().lower()
            if user_input == "q":
                print("👋 종료합니다.")
                break
            if user_input == "h":
                history = []
                print("   🧹 대화 기록이 초기화되었습니다.")
                continue

            # VAD 기반 자유 발화 녹음 (말이 끝날 때까지 듣기)
            audio_path = record_audio_vad()

            try:
                transcribed = transcribe_with_whisper(client, audio_path)
            finally:
                audio_path.unlink(missing_ok=True)

            if not transcribed or not transcribed.strip():
                print("   ⚠ 음성이 감지되지 않았습니다. 다시 시도해 주세요.")
                continue

            print(f"\n   📝 인식된 말: {transcribed}")
            logger.info("STT recognized text: %r", transcribed)

            # 노이즈 필터: 너무 짧거나 한글이 없는 등 의미 없는 경우
            if not _is_valid_user_text(transcribed):
                msg = _get_guard_response("noise")
                logger.info("User text filtered as noise. text=%r", transcribed)
                print(f"\n   🤖 AI 응답:\n   {msg}\n")
                if TTS_ENABLED:
                    try:
                        speak_tts(client, msg)
                    except Exception as tts_err:
                        print(f"   ⚠ TTS 재생 실패 (텍스트는 출력됨): {tts_err}")
                        error_logger.exception("TTS error (noise response)")
                continue

            answer, history = get_gpt_response(client, history, transcribed)
            print(f"\n   🤖 AI 응답:\n   {answer}\n")
            if TTS_ENABLED:
                try:
                    speak_tts(client, answer)
                except Exception as tts_err:
                    print(f"   ⚠ TTS 재생 실패 (텍스트는 출력됨): {tts_err}")
                    error_logger.exception("TTS error")

        except KeyboardInterrupt:
            print("\n👋 종료합니다.")
            break
        except Exception as e:
            print(f"   ❌ 오류: {e}")
            error_logger.exception("Unhandled error in main loop")


if __name__ == "__main__":
    main()

