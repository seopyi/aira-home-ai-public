"""
간단 웹 대시보드 (FastAPI)
- 일정/할일 조회
- 일정/할일 추가
- GPT 사용량/비용 모니터링 (관리자용)

실행: python -m uvicorn web_app:app --reload
"""

from datetime import datetime, timedelta
from pathlib import Path
import os
import re

from fastapi import FastAPI, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse

from config import (
    GPT4O_MINI_INPUT_USD_PER_1K,
    GPT4O_MINI_OUTPUT_USD_PER_1K,
    USD_TO_KRW,
)
from db.calendar import add_event, add_task, list_events, list_tasks
from init_db import init_db
from weather_client import get_weather_brief
from home_location import get_current_home_address, get_current_grid

app = FastAPI(title="AI Daily Manager Web")

# React Native 앱에서 직접 호출할 수 있도록 CORS 허용
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# REST API 라우터 마운트 (/api/*)
from api_router import api_router
app.include_router(api_router)


@app.on_event("startup")
def _startup():
    init_db()
    # 이벤트 알림 스케줄러 (30분/10분 전 FCM 푸시)
    try:
        from event_reminder import start_reminder_thread
        start_reminder_thread()
    except Exception as e:
        import logging
        logging.getLogger("web_app").warning("event_reminder 시작 실패: %s", e)
    # 주간/일일 리포트 스케줄러
    try:
        from weekly_report_scheduler import start_scheduler_thread
        start_scheduler_thread()
    except Exception as e:
        import logging
        logging.getLogger("web_app").warning("report_scheduler 시작 실패: %s", e)


@app.get("/health")
def health():
    return {"status": "ok"}


def _read_gpt_usage_from_logs():
    """
    voice_assistant.py에서 남기는 로그
    'GPT call usage: input=.. output=.. total=..' 를 파싱해서
    누적 토큰 수와 대략적인 비용을 계산.
    """
    log_path = Path(__file__).parent / "logs" / "assistant.log"
    if not log_path.exists():
        return {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "usd": 0.0,
            "krw": 0.0,
        }

    input_tokens = 0
    output_tokens = 0
    total_tokens = 0

    pattern = re.compile(r"GPT call usage: input=(\d+) output=(\d+) total=(\d+)")

    try:
        with log_path.open("r", encoding="utf-8") as f:
            for line in f:
                m = pattern.search(line)
                if not m:
                    continue
                try:
                    i = int(m.group(1))
                    o = int(m.group(2))
                    t = int(m.group(3))
                except ValueError:
                    continue
                input_tokens += i
                output_tokens += o
                total_tokens += t
    except Exception:
        # 로그가 깨졌거나 읽기 오류가 나더라도 앱 전체가 죽지 않도록 보호
        return {
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "usd": 0.0,
            "krw": 0.0,
        }

    usd = (
        (input_tokens / 1000.0) * GPT4O_MINI_INPUT_USD_PER_1K
        + (output_tokens / 1000.0) * GPT4O_MINI_OUTPUT_USD_PER_1K
    )
    krw = usd * USD_TO_KRW

    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "usd": usd,
        "krw": krw,
    }


def _read_audio_usage_from_logs():
    """
    STT(Whisper) / TTS(tts-1) 사용량을 assistant.log에서 파싱.
    - STT: 'STT usage: seconds=.. minutes=.. usd=..'
    - TTS: 'TTS usage: chars=.. usd=..'
    """
    log_path = Path(__file__).parent / "logs" / "assistant.log"
    if not log_path.exists():
        return {
            "stt_seconds": 0.0,
            "stt_minutes": 0.0,
            "stt_usd": 0.0,
            "stt_krw": 0.0,
            "tts_chars": 0,
            "tts_usd": 0.0,
            "tts_krw": 0.0,
            "total_usd": 0.0,
            "total_krw": 0.0,
        }

    stt_seconds = 0.0
    stt_minutes = 0.0
    stt_usd = 0.0
    tts_chars = 0
    tts_usd = 0.0

    p_stt = re.compile(r"STT usage: seconds=([0-9.]+)\s+minutes=([0-9.]+)\s+usd=([0-9.]+)")
    p_tts = re.compile(r"TTS usage: chars=(\d+)\s+usd=([0-9.]+)")

    try:
        with log_path.open("r", encoding="utf-8") as f:
            for line in f:
                m1 = p_stt.search(line)
                if m1:
                    try:
                        stt_seconds += float(m1.group(1))
                        stt_minutes += float(m1.group(2))
                        stt_usd += float(m1.group(3))
                    except ValueError:
                        pass
                    continue
                m2 = p_tts.search(line)
                if m2:
                    try:
                        tts_chars += int(m2.group(1))
                        tts_usd += float(m2.group(2))
                    except ValueError:
                        pass
    except Exception:
        return {
            "stt_seconds": 0.0,
            "stt_minutes": 0.0,
            "stt_usd": 0.0,
            "stt_krw": 0.0,
            "tts_chars": 0,
            "tts_usd": 0.0,
            "tts_krw": 0.0,
            "total_usd": 0.0,
            "total_krw": 0.0,
        }

    stt_krw = stt_usd * USD_TO_KRW
    tts_krw = tts_usd * USD_TO_KRW
    total_usd = stt_usd + tts_usd
    total_krw = total_usd * USD_TO_KRW

    return {
        "stt_seconds": stt_seconds,
        "stt_minutes": stt_minutes,
        "stt_usd": stt_usd,
        "stt_krw": stt_krw,
        "tts_chars": tts_chars,
        "tts_usd": tts_usd,
        "tts_krw": tts_krw,
        "total_usd": total_usd,
        "total_krw": total_krw,
    }


def _normalize_dt(dt_str: str | None) -> str | None:
    if not dt_str:
        return None
    s = dt_str.strip()
    if len(s) == 16:
        return s + ":00"
    return s


def _page(
    events,
    tasks,
    message: str = "",
    usage: dict | None = None,
    weather: str | None = None,
    home_info: dict | None = None,
) -> str:
    def _ev_row(e):
        loc = f" @ {e['location']}" if e.get("location") else ""
        return (
            f"<tr><td>{e['start_at']}</td><td>{e['end_at']}</td>"
            f"<td>{e['title']}{loc}</td></tr>"
        )

    def _tk_row(t):
        due = t.get("due_at") or "-"
        return f"<tr><td>{t['title']}</td><td>{due}</td></tr>"

    ev_rows = "".join(_ev_row(e) for e in events) or "<tr><td colspan='3'>일정이 없습니다.</td></tr>"
    tk_rows = "".join(_tk_row(t) for t in tasks) or "<tr><td colspan='2'>할일이 없습니다.</td></tr>"

    usage_html = ""
    if usage is not None:
        g = usage.get("gpt", {})
        a = usage.get("audio", {})
        usage_html = f"""
      <div class="card">
        <h3>AI 사용량 (관리자용)</h3>
        <div class="muted">gpt-4o-mini 채팅 + whisper-1 STT + tts-1 기준, 로그 기반 누적 추정치입니다.</div>
        <h4>GPT (채팅)</h4>
        <p>총 입력 토큰: {g.get("input_tokens", 0):,}</p>
        <p>총 출력 토큰: {g.get("output_tokens", 0):,}</p>
        <p>총 토큰: {g.get("total_tokens", 0):,}</p>
        <p>추정 비용: 약 ${g.get("usd", 0.0):.4f} USD (≈ {int(g.get("krw", 0.0)): ,} 원)</p>
        <h4>STT (Whisper)</h4>
        <p>총 오디오 길이: 약 {a.get("stt_minutes", 0.0):.2f} 분</p>
        <p>추정 비용: 약 ${a.get("stt_usd", 0.0):.4f} USD (≈ {int(a.get("stt_krw", 0.0)): ,} 원)</p>
        <h4>TTS (tts-1)</h4>
        <p>총 문자 수: {a.get("tts_chars", 0):,} chars</p>
        <p>추정 비용: 약 ${a.get("tts_usd", 0.0):.4f} USD (≈ {int(a.get("tts_krw", 0.0)): ,} 원)</p>
        <hr />
        <p><strong>AI 전체 추정 비용:</strong> 약 ${usage.get("total_usd", 0.0):.4f} USD (≈ {int(usage.get("total_krw", 0.0)): ,} 원)</p>
      </div>"""

    weather_html = ""
    if weather or home_info:
        addr = (home_info or {}).get("address") or "-"
        nx = (home_info or {}).get("nx")
        ny = (home_info or {}).get("ny")
        grid_txt = f"nx={nx}, ny={ny}" if nx and ny else "격자 좌표가 아직 설정되지 않았습니다."
        weather_txt = weather or "날씨 정보를 불러오지 못했습니다."
        weather_html = f"""
      <div class="card">
        <h3>날씨 요약 (향후 5시간)</h3>
        <div class="muted">기상청 단기예보 기준, 현재 집 위치를 기준으로 한 동네예보입니다.</div>
        <p><strong>집 주소:</strong> {addr}</p>
        <p><strong>격자 좌표:</strong> {grid_txt}</p>
        <p>{weather_txt}</p>
      </div>"""

    return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>AI Daily Manager</title>
  <style>
    :root {{ --bg:#f6f7fb; --card:#ffffff; --text:#111827; --muted:#6b7280; --line:#e5e7eb; --accent:#2563eb; }}
    body {{ font-family: "Pretendard", "Noto Sans KR", sans-serif; background:var(--bg); color:var(--text); margin:0; }}
    .wrap {{ max-width: 1100px; margin: 24px auto; padding: 0 16px; }}
    h1 {{ margin: 8px 0 16px; }}
    .grid {{ display: grid; gap: 16px; grid-template-columns: 1fr; }}
    .card {{ background:var(--card); border:1px solid var(--line); border-radius: 12px; padding: 16px; }}
    .muted {{ color: var(--muted); }}
    table {{ width:100%; border-collapse: collapse; font-size: 14px; }}
    th, td {{ border-bottom:1px solid var(--line); padding: 8px; text-align:left; }}
    th {{ color: var(--muted); font-weight: 600; }}
    form {{ display:grid; gap:8px; grid-template-columns: 1fr 1fr; }}
    form .full {{ grid-column: 1 / -1; }}
    input, button {{ padding:10px; border:1px solid var(--line); border-radius:8px; font-size:14px; }}
    button {{ background: var(--accent); color: white; border: none; cursor: pointer; }}
    .msg {{ margin: 8px 0; color: var(--accent); }}
    @media (min-width: 1024px) {{ .grid {{ grid-template-columns: 2fr 1fr; }} }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>AI Daily Manager</h1>
    <div class="muted">간단 웹 대시보드 (일정/할일)</div>
    {f"<div class='msg'>{message}</div>" if message else ""}
    <div class="grid">
      <div class="card">
        <h3>일정</h3>
        <table>
          <thead><tr><th>시작</th><th>끝</th><th>제목</th></tr></thead>
          <tbody>{ev_rows}</tbody>
        </table>
      </div>
      <div class="card">
        <h3>일정 추가</h3>
        <form method="post" action="/events">
          <input class="full" name="title" placeholder="제목" required />
          <input name="start_at" type="datetime-local" required />
          <input name="end_at" type="datetime-local" required />
          <input class="full" name="location" placeholder="장소 (선택)" />
          <button class="full" type="submit">추가</button>
        </form>
      </div>
      <div class="card">
        <h3>할일</h3>
        <table>
          <thead><tr><th>제목</th><th>마감</th></tr></thead>
          <tbody>{tk_rows}</tbody>
        </table>
      </div>
      <div class="card">
        <h3>할일 추가</h3>
        <form method="post" action="/tasks">
          <input class="full" name="title" placeholder="할일" required />
          <input class="full" name="due_at" type="datetime-local" />
          <button class="full" type="submit">추가</button>
        </form>
      </div>
      {weather_html}
      {usage_html}
    </div>
  </div>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def index(message: str = ""):
    now = datetime.now()
    start = now.strftime("%Y-%m-%d") + "T00:00:00"
    end = (now + timedelta(days=7)).strftime("%Y-%m-%d") + "T23:59:59"
    events = list_events(start_date=start, end_date=end)
    tasks = list_tasks(include_completed=False)
    gpt_usage = _read_gpt_usage_from_logs()
    audio_usage = _read_audio_usage_from_logs()
    total_usd = gpt_usage["usd"] + audio_usage["total_usd"]
    total_krw = gpt_usage["krw"] + audio_usage["total_krw"]
    usage = {
        "gpt": gpt_usage,
        "audio": audio_usage,
        "total_usd": total_usd,
        "total_krw": total_krw,
    }
    weather = get_weather_brief(hours_ahead=5)
    grid = get_current_grid()
    home_info = {
        "address": get_current_home_address(),
        "nx": grid[0] if grid else None,
        "ny": grid[1] if grid else None,
    }
    return _page(events, tasks, message, usage, weather, home_info)


@app.post("/events")
def create_event(
    title: str = Form(...),
    start_at: str = Form(...),
    end_at: str = Form(...),
    location: str | None = Form(None),
):
    add_event(
        user_id="default",
        title=title,
        start_at=_normalize_dt(start_at),
        end_at=_normalize_dt(end_at),
        location=location or None,
    )
    return RedirectResponse(url="/?message=일정이%20추가되었습니다", status_code=303)


@app.post("/tasks")
def create_task(
    title: str = Form(...),
    due_at: str | None = Form(None),
):
    add_task(
        user_id="default",
        title=title,
        due_at=_normalize_dt(due_at),
    )
    return RedirectResponse(url="/?message=할일이%20추가되었습니다", status_code=303)
