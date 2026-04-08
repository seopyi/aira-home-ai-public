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

from fastapi import FastAPI, Form, Query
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
    <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px">
      <h1>AI Daily Manager</h1>
      <a href="/usage" style="font-size:.85rem;padding:7px 14px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--text);text-decoration:none">AI 사용량 →</a>
    </div>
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


# ──────────────────────────────────────────────────────────────────────────────
# /usage  AI 사용량 대시보드
# ──────────────────────────────────────────────────────────────────────────────

_TYPE_LABEL = {
    "gpt":       ("GPT",       "#2563eb"),
    "stt_api":   ("STT API",   "#d97706"),
    "stt_local": ("STT 로컬",   "#16a34a"),
    "tts_api":   ("TTS API",   "#7c3aed"),
    "tts_local": ("TTS 로컬",   "#16a34a"),
}

_PERIOD_LABEL = {
    "today": "오늘",
    "week":  "이번 주",
    "month": "이번 달",
    "all":   "전체",
}


def _fmt_krw(v: float) -> str:
    return f"{int(v):,}원"


def _fmt_sec(v: float) -> str:
    if v >= 60:
        return f"{v/60:.1f}분"
    return f"{v:.1f}초"


def _usage_page(period: str) -> str:
    from db.usage_log import get_stats, get_recent_calls, get_session_summary

    stats    = get_stats(period)
    sessions = get_session_summary(period)
    calls    = get_recent_calls(limit=200, period=period)

    # ── 요약 카드 ────────────────────────────────────────────────────────────
    total_krw   = stats.get("total_krw", 0.0)
    total_usd   = stats.get("total_usd", 0.0)
    gpt_krw     = stats.get("gpt_krw", 0.0)
    stt_krw     = stats.get("stt_krw", 0.0)
    tts_krw     = stats.get("tts_krw", 0.0)
    saved_krw   = stats.get("saved_krw", 0.0)
    sess_cnt    = stats.get("session_count", 0)
    call_cnt    = stats.get("call_count", 0)
    in_tok      = stats.get("input_tokens", 0)
    out_tok     = stats.get("output_tokens", 0)
    audio_sec   = stats.get("audio_seconds", 0.0)
    txt_chars   = stats.get("text_chars", 0)

    # ── 탭 HTML ──────────────────────────────────────────────────────────────
    tabs_html = "".join(
        f'<a href="/usage?period={p}" class="tab{"  tab-active" if p == period else ""}">'
        f'{lbl}</a>'
        for p, lbl in _PERIOD_LABEL.items()
    )

    # ── 세션 테이블 ──────────────────────────────────────────────────────────
    if sessions:
        sess_rows = "".join(
            f"<tr>"
            f"<td>{s.get('started_at','')[:19].replace('T',' ')}</td>"
            f"<td class='mono'>{s.get('session_id','')[:20]}</td>"
            f"<td>{s.get('calls',0)}</td>"
            f"<td class='num'>{int(s.get('tokens',0)):,}</td>"
            f"<td class='num cost'>{_fmt_krw(s.get('krw',0.0))}</td>"
            f"<td class='muted small'>{(s.get('user_text') or '')[:40]}</td>"
            f"</tr>"
            for s in sessions
        )
    else:
        sess_rows = "<tr><td colspan='6' class='muted'>데이터 없음</td></tr>"

    # ── 원시 호출 테이블 ─────────────────────────────────────────────────────
    if calls:
        def _call_row(c: dict) -> str:
            ct = c.get("call_type", "")
            lbl, color = _TYPE_LABEL.get(ct, (ct, "#6b7280"))
            badge = f'<span class="badge" style="background:{color}">{lbl}</span>'

            detail = ""
            if ct == "gpt":
                detail = f"in {c.get('input_tokens',0):,} / out {c.get('output_tokens',0):,} tok"
            elif ct in ("stt_api", "stt_local"):
                detail = _fmt_sec(c.get("audio_seconds", 0.0))
            elif ct in ("tts_api", "tts_local"):
                detail = f"{c.get('text_chars',0):,} chars"

            cost_str = _fmt_krw(c.get("krw", 0.0)) if c.get("krw", 0.0) > 0 else '<span class="free">무료</span>'
            return (
                f"<tr>"
                f"<td>{c.get('recorded_at','')[:19].replace('T',' ')}</td>"
                f"<td>{badge}</td>"
                f"<td class='mono small'>{c.get('session_id','')[:16]}</td>"
                f"<td class='muted small'>{detail}</td>"
                f"<td class='num'>{cost_str}</td>"
                f"<td class='muted small'>{(c.get('user_text') or '')[:30]}</td>"
                f"</tr>"
            )

        call_rows = "".join(_call_row(c) for c in calls)
    else:
        call_rows = "<tr><td colspan='6' class='muted'>데이터 없음</td></tr>"

    period_lbl = _PERIOD_LABEL.get(period, period)

    return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width,initial-scale=1"/>
  <title>AI 사용량 대시보드</title>
  <style>
    :root{{
      --bg:#f0f4ff; --card:#fff; --text:#111827; --muted:#6b7280;
      --line:#e5e7eb; --accent:#2563eb; --green:#16a34a; --red:#dc2626;
    }}
    *{{box-sizing:border-box;margin:0;padding:0}}
    body{{font-family:"Pretendard","Noto Sans KR",sans-serif;background:var(--bg);color:var(--text);padding:24px 16px}}
    .wrap{{max-width:1200px;margin:0 auto}}
    h1{{font-size:1.5rem;margin-bottom:4px}}
    .subtitle{{color:var(--muted);font-size:.85rem;margin-bottom:20px}}
    nav.tabs{{display:flex;gap:8px;margin-bottom:20px;flex-wrap:wrap}}
    a.tab{{padding:8px 18px;border-radius:999px;border:1px solid var(--line);
           background:var(--card);color:var(--text);text-decoration:none;font-size:.9rem;transition:.15s}}
    a.tab:hover{{border-color:var(--accent);color:var(--accent)}}
    a.tab-active{{background:var(--accent);color:#fff;border-color:var(--accent)}}
    .home-link{{float:right;font-size:.85rem;color:var(--muted);text-decoration:none;padding:6px 12px;
                border:1px solid var(--line);border-radius:8px;background:var(--card)}}
    .home-link:hover{{border-color:var(--accent);color:var(--accent)}}

    /* 요약 카드 그리드 */
    .summary-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:16px;margin-bottom:24px}}
    .card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px}}
    .card-label{{font-size:.78rem;color:var(--muted);margin-bottom:6px;text-transform:uppercase;letter-spacing:.04em}}
    .card-value{{font-size:1.7rem;font-weight:700;line-height:1}}
    .card-sub{{font-size:.8rem;color:var(--muted);margin-top:4px}}
    .card-accent{{border-left:4px solid var(--accent)}}
    .card-green{{border-left:4px solid var(--green)}}

    /* 세부 분류 */
    .breakdown{{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}}
    .bk-item{{font-size:.82rem;padding:4px 10px;border-radius:6px;background:#f3f4f6}}
    .bk-gpt{{background:#dbeafe;color:#1d4ed8}}
    .bk-stt{{background:#fef3c7;color:#92400e}}
    .bk-tts{{background:#ede9fe;color:#5b21b6}}

    /* 테이블 공통 */
    .section{{margin-bottom:32px}}
    .section-title{{font-size:1rem;font-weight:600;margin-bottom:10px;color:var(--text)}}
    .tbl-wrap{{overflow-x:auto}}
    table{{width:100%;border-collapse:collapse;font-size:.85rem}}
    th{{background:#f9fafb;color:var(--muted);font-weight:600;padding:10px 12px;
        text-align:left;border-bottom:2px solid var(--line);white-space:nowrap}}
    td{{padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:middle}}
    tr:last-child td{{border-bottom:none}}
    tr:hover td{{background:#f9fafb}}
    .num{{text-align:right;font-variant-numeric:tabular-nums}}
    .mono{{font-family:monospace;font-size:.78rem;color:var(--muted)}}
    .small{{font-size:.8rem}}
    .muted{{color:var(--muted)}}
    .cost{{font-weight:600;color:var(--accent)}}
    .free{{color:var(--green);font-weight:600}}

    /* 배지 */
    .badge{{display:inline-block;padding:2px 8px;border-radius:999px;
            font-size:.75rem;font-weight:600;color:#fff;white-space:nowrap}}
  </style>
</head>
<body>
<div class="wrap">
  <div style="display:flex;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:4px">
    <h1>AI 사용량 대시보드</h1>
    <a href="/" class="home-link">캘린더로</a>
  </div>
  <div class="subtitle">OpenAI API 실제 비용 + 로컬 모델 절감액 — {period_lbl} 기준</div>

  <nav class="tabs">{tabs_html}</nav>

  <!-- 요약 카드 -->
  <div class="summary-grid">
    <div class="card card-accent">
      <div class="card-label">총 비용 ({period_lbl})</div>
      <div class="card-value">{_fmt_krw(total_krw)}</div>
      <div class="card-sub">${total_usd:.4f} USD</div>
      <div class="breakdown">
        <span class="bk-item bk-gpt">GPT {_fmt_krw(gpt_krw)}</span>
        <span class="bk-item bk-stt">STT {_fmt_krw(stt_krw)}</span>
        <span class="bk-item bk-tts">TTS {_fmt_krw(tts_krw)}</span>
      </div>
    </div>

    <div class="card card-green">
      <div class="card-label">로컬 모드 절감액</div>
      <div class="card-value" style="color:var(--green)">{_fmt_krw(saved_krw)}</div>
      <div class="card-sub">edge-tts · faster-whisper 사용분</div>
    </div>

    <div class="card">
      <div class="card-label">대화 세션</div>
      <div class="card-value">{sess_cnt}<span style="font-size:1rem;font-weight:400">회</span></div>
      <div class="card-sub">API 호출 총 {call_cnt}건</div>
    </div>

    <div class="card">
      <div class="card-label">GPT 토큰</div>
      <div class="card-value">{int(in_tok+out_tok):,}</div>
      <div class="card-sub">입력 {in_tok:,} / 출력 {out_tok:,}</div>
    </div>

    <div class="card">
      <div class="card-label">STT 오디오</div>
      <div class="card-value">{_fmt_sec(audio_sec)}</div>
      <div class="card-sub">처리된 총 음성 길이</div>
    </div>

    <div class="card">
      <div class="card-label">TTS 문자</div>
      <div class="card-value">{int(txt_chars):,}</div>
      <div class="card-sub">합성된 총 글자 수</div>
    </div>
  </div>

  <!-- 세션별 내역 -->
  <div class="section">
    <div class="section-title">대화 세션별 비용</div>
    <div class="tbl-wrap">
      <table>
        <thead>
          <tr>
            <th>시간</th><th>세션 ID</th><th>호출</th><th>토큰</th><th>비용</th><th>발화 내용</th>
          </tr>
        </thead>
        <tbody>{sess_rows}</tbody>
      </table>
    </div>
  </div>

  <!-- 원시 호출 내역 -->
  <div class="section">
    <div class="section-title">호출 상세 내역</div>
    <div class="tbl-wrap">
      <table>
        <thead>
          <tr>
            <th>시간</th><th>유형</th><th>세션</th><th>상세</th><th>비용</th><th>발화</th>
          </tr>
        </thead>
        <tbody>{call_rows}</tbody>
      </table>
    </div>
  </div>
</div>
</body>
</html>"""


@app.get("/usage", response_class=HTMLResponse)
def usage_dashboard(period: str = Query(default="today")):
    if period not in ("today", "week", "month", "all"):
        period = "today"
    return _usage_page(period)


@app.get("/api/usage/stats")
def api_usage_stats(period: str = Query(default="today")):
    """모바일 앱용 JSON 통계 엔드포인트."""
    from db.usage_log import get_stats
    if period not in ("today", "week", "month", "all"):
        period = "today"
    return get_stats(period)
