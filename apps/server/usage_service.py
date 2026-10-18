from __future__ import annotations

import html
import uuid
from datetime import datetime, timedelta
from typing import Any

from aria_core.model_config import (
    GPT4O_MINI_INPUT_USD_PER_1K,
    GPT_MODEL,
    LOCAL_STT_MODEL,
    LOCAL_TTS_VOICE,
    GPT4O_MINI_OUTPUT_USD_PER_1K,
    TTS1_USD_PER_1K_CHAR,
    TTS_MODEL,
    USD_TO_KRW,
    WHISPER1_USD_PER_MIN,
    WHISPER_MODEL,
)
from aria_core.db.connection import Q, fetchall, fetchone, get_conn, is_postgres, now_iso


PERIODS = {
    "today": "Today",
    "week": "7 Days",
    "month": "30 Days",
    "all": "All",
}

CALL_LABELS = {
    "llm_local": "Local AI",
    "gpt": "GPT",
    "stt_api": "STT API",
    "stt_local": "STT Local",
    "tts_api": "TTS API",
    "tts_local": "TTS Local",
}

FEATURE_BY_CALL_TYPE = {
    "gpt": "pc_fallback_chat",
    "stt_api": "speech_to_text",
    "stt_local": "speech_to_text",
    "tts_api": "text_to_speech",
    "tts_local": "text_to_speech",
}

MODEL_BY_CALL_TYPE = {
    "gpt": GPT_MODEL,
    "stt_api": WHISPER_MODEL,
    "stt_local": f"faster-whisper/{LOCAL_STT_MODEL}",
    "tts_api": TTS_MODEL,
    "tts_local": f"edge-tts/{LOCAL_TTS_VOICE}",
}

_SCHEMA_READY = False


def _safe_period(period: str) -> str:
    return period if period in PERIODS else "today"


def _since_iso(period: str) -> str:
    period = _safe_period(period)
    now = datetime.now()
    if period == "today":
        return now.strftime("%Y-%m-%d") + "T00:00:00"
    if period == "week":
        return (now - timedelta(days=7)).isoformat(timespec="seconds")
    if period == "month":
        return (now - timedelta(days=30)).isoformat(timespec="seconds")
    return "2000-01-01T00:00:00"


def _has_column(table: str, column: str) -> bool:
    conn = get_conn()
    cur = conn.cursor()
    try:
        if is_postgres():
            cur.execute(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_name = %s AND column_name = %s
                """,
                (table, column),
            )
            return cur.fetchone() is not None
        cur.execute(f"PRAGMA table_info({table})")
        return column in {row[1] for row in cur.fetchall()}
    finally:
        conn.close()


def ensure_usage_schema() -> None:
    global _SCHEMA_READY
    if _SCHEMA_READY:
        return

    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            Q(
                """
                CREATE TABLE IF NOT EXISTS api_usage_logs (
                    id TEXT PRIMARY KEY,
                    recorded_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP),
                    session_id TEXT,
                    call_type TEXT NOT NULL,
                    input_tokens INTEGER DEFAULT 0,
                    output_tokens INTEGER DEFAULT 0,
                    total_tokens INTEGER DEFAULT 0,
                    audio_seconds REAL DEFAULT 0.0,
                    text_chars INTEGER DEFAULT 0,
                    usd REAL DEFAULT 0.0,
                    krw REAL DEFAULT 0.0,
                    user_text TEXT
                )
                """
            )
        )
        conn.commit()
    finally:
        conn.close()

    extra_columns = {
        "user_id": "TEXT NOT NULL DEFAULT 'default'",
        "feature": "TEXT NOT NULL DEFAULT 'unknown'",
        "model": "TEXT",
        "request_status": "TEXT NOT NULL DEFAULT 'success'",
        "latency_ms": "INTEGER DEFAULT 0",
        "error_message": "TEXT",
    }
    for column, sql_type in extra_columns.items():
        if _has_column("api_usage_logs", column):
            continue
        conn = get_conn()
        cur = conn.cursor()
        try:
            if is_postgres():
                cur.execute(f"ALTER TABLE api_usage_logs ADD COLUMN IF NOT EXISTS {column} {sql_type}")
            else:
                cur.execute(f"ALTER TABLE api_usage_logs ADD COLUMN {column} {sql_type}")
            conn.commit()
        except Exception:
            conn.rollback()
        finally:
            conn.close()

    index_statements = [
        "CREATE INDEX IF NOT EXISTS idx_api_usage_recorded ON api_usage_logs(recorded_at)",
        "CREATE INDEX IF NOT EXISTS idx_api_usage_user ON api_usage_logs(user_id, recorded_at)",
        "CREATE INDEX IF NOT EXISTS idx_api_usage_feature ON api_usage_logs(feature, recorded_at)",
        "CREATE INDEX IF NOT EXISTS idx_api_usage_type ON api_usage_logs(call_type)",
    ]
    conn = get_conn()
    cur = conn.cursor()
    try:
        for statement in index_statements:
            cur.execute(statement)
        conn.commit()
    finally:
        conn.close()

    backfill_usage_metadata()
    _SCHEMA_READY = True


def backfill_usage_metadata() -> None:
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            Q(
                """
                UPDATE api_usage_logs
                SET feature = CASE call_type
                    WHEN 'gpt' THEN ?
                    WHEN 'stt_api' THEN ?
                    WHEN 'stt_local' THEN ?
                    WHEN 'tts_api' THEN ?
                    WHEN 'tts_local' THEN ?
                    ELSE call_type
                END
                WHERE feature IS NULL OR feature = '' OR feature = 'unknown'
                """
            ),
            (
                FEATURE_BY_CALL_TYPE["gpt"],
                FEATURE_BY_CALL_TYPE["stt_api"],
                FEATURE_BY_CALL_TYPE["stt_local"],
                FEATURE_BY_CALL_TYPE["tts_api"],
                FEATURE_BY_CALL_TYPE["tts_local"],
            ),
        )
        cur.execute(
            Q(
                """
                UPDATE api_usage_logs
                SET model = CASE call_type
                    WHEN 'gpt' THEN ?
                    WHEN 'stt_api' THEN ?
                    WHEN 'stt_local' THEN ?
                    WHEN 'tts_api' THEN ?
                    WHEN 'tts_local' THEN ?
                    ELSE 'unknown'
                END
                WHERE model IS NULL OR model = '' OR model = 'unknown'
                """
            ),
            (
                MODEL_BY_CALL_TYPE["gpt"],
                MODEL_BY_CALL_TYPE["stt_api"],
                MODEL_BY_CALL_TYPE["stt_local"],
                MODEL_BY_CALL_TYPE["tts_api"],
                MODEL_BY_CALL_TYPE["tts_local"],
            ),
        )
        conn.commit()
    except Exception:
        conn.rollback()
    finally:
        conn.close()


def estimate_gpt_cost(input_tokens: int, output_tokens: int) -> tuple[float, float]:
    usd = (
        (input_tokens / 1000.0) * GPT4O_MINI_INPUT_USD_PER_1K
        + (output_tokens / 1000.0) * GPT4O_MINI_OUTPUT_USD_PER_1K
    )
    return usd, usd * USD_TO_KRW


def log_gpt_usage(
    *,
    user_id: str,
    feature: str,
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    session_id: str | None = None,
    user_text: str | None = None,
    latency_ms: int = 0,
    request_status: str = "success",
    error_message: str | None = None,
    is_local: bool = False,
) -> None:
    ensure_usage_schema()
    total_tokens = input_tokens + output_tokens
    usd, krw = (0.0, 0.0) if is_local else estimate_gpt_cost(input_tokens, output_tokens)
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(
            Q(
                """
                INSERT INTO api_usage_logs
                    (id, recorded_at, session_id, call_type, user_id, feature, model,
                     input_tokens, output_tokens, total_tokens, usd, krw,
                     request_status, latency_ms, error_message, user_text)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """
            ),
            (
                str(uuid.uuid4()),
                now_iso(),
                session_id or "",
                "llm_local" if is_local else "gpt",
                user_id or "default",
                feature or "unknown",
                model or "",
                int(input_tokens or 0),
                int(output_tokens or 0),
                int(total_tokens or 0),
                float(usd),
                float(krw),
                request_status or "success",
                int(latency_ms or 0),
                (error_message or "")[:500],
                (user_text or "")[:300],
            ),
        )
        conn.commit()
    except Exception:
        conn.rollback()
    finally:
        conn.close()


def _rows(sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    ensure_usage_schema()
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(Q(sql), params)
        return fetchall(cur)
    finally:
        conn.close()


def _row(sql: str, params: tuple[Any, ...]) -> dict[str, Any]:
    ensure_usage_schema()
    conn = get_conn()
    cur = conn.cursor()
    try:
        cur.execute(Q(sql), params)
        return fetchone(cur) or {}
    finally:
        conn.close()


def get_usage_dashboard_data(period: str = "today", limit: int = 200) -> dict[str, Any]:
    period = _safe_period(period)
    since = _since_iso(period)
    safe_limit = max(1, min(int(limit or 200), 500))

    summary = _row(
        """
        SELECT
            COUNT(*) AS call_count,
            COUNT(DISTINCT user_id) AS user_count,
            COUNT(DISTINCT session_id) AS session_count,
            COALESCE(SUM(input_tokens), 0) AS input_tokens,
            COALESCE(SUM(output_tokens), 0) AS output_tokens,
            COALESCE(SUM(total_tokens), 0) AS total_tokens,
            COALESCE(SUM(audio_seconds), 0.0) AS audio_seconds,
            COALESCE(SUM(text_chars), 0) AS text_chars,
            COALESCE(SUM(usd), 0.0) AS total_usd,
            COALESCE(SUM(krw), 0.0) AS total_krw,
            COALESCE(AVG(latency_ms), 0.0) AS avg_latency_ms,
            COALESCE(SUM(CASE WHEN request_status != 'success' THEN 1 ELSE 0 END), 0) AS failed_count,
            COALESCE(SUM(CASE WHEN call_type = 'gpt' THEN krw ELSE 0 END), 0.0) AS gpt_krw,
            COALESCE(SUM(CASE WHEN call_type = 'stt_api' THEN krw ELSE 0 END), 0.0) AS stt_krw,
            COALESCE(SUM(CASE WHEN call_type = 'tts_api' THEN krw ELSE 0 END), 0.0) AS tts_krw,
            COALESCE(SUM(CASE WHEN call_type = 'stt_local' THEN audio_seconds / 60.0 * ? * ? ELSE 0 END), 0.0)
              + COALESCE(SUM(CASE WHEN call_type = 'tts_local' THEN text_chars / 1000.0 * ? * ? ELSE 0 END), 0.0)
              AS saved_krw
        FROM api_usage_logs
        WHERE recorded_at >= ?
        """,
        (WHISPER1_USD_PER_MIN, USD_TO_KRW, TTS1_USD_PER_1K_CHAR, USD_TO_KRW, since),
    )
    by_user = _rows(
        """
        SELECT
            user_id,
            COUNT(*) AS call_count,
            COALESCE(SUM(total_tokens), 0) AS total_tokens,
            COALESCE(SUM(usd), 0.0) AS total_usd,
            COALESCE(SUM(krw), 0.0) AS total_krw,
            COALESCE(AVG(latency_ms), 0.0) AS avg_latency_ms,
            MAX(recorded_at) AS last_seen_at
        FROM api_usage_logs
        WHERE recorded_at >= ?
        GROUP BY user_id
        ORDER BY total_krw DESC, total_tokens DESC
        LIMIT 50
        """,
        (since,),
    )
    by_feature = _rows(
        """
        SELECT
            feature,
            COUNT(*) AS call_count,
            COALESCE(SUM(total_tokens), 0) AS total_tokens,
            COALESCE(SUM(krw), 0.0) AS total_krw,
            COALESCE(AVG(latency_ms), 0.0) AS avg_latency_ms
        FROM api_usage_logs
        WHERE recorded_at >= ?
        GROUP BY feature
        ORDER BY total_krw DESC, total_tokens DESC
        LIMIT 50
        """,
        (since,),
    )
    by_model = _rows(
        """
        SELECT
            COALESCE(NULLIF(model, ''), 'unknown') AS model,
            COUNT(*) AS call_count,
            COALESCE(SUM(input_tokens), 0) AS input_tokens,
            COALESCE(SUM(output_tokens), 0) AS output_tokens,
            COALESCE(SUM(total_tokens), 0) AS total_tokens,
            COALESCE(SUM(krw), 0.0) AS total_krw
        FROM api_usage_logs
        WHERE recorded_at >= ?
        GROUP BY COALESCE(NULLIF(model, ''), 'unknown')
        ORDER BY total_krw DESC, total_tokens DESC
        LIMIT 50
        """,
        (since,),
    )
    recent = _rows(
        """
        SELECT
            recorded_at, user_id, feature, model, call_type, input_tokens,
            output_tokens, total_tokens, krw, request_status, latency_ms,
            error_message, user_text
        FROM api_usage_logs
        WHERE recorded_at >= ?
        ORDER BY recorded_at DESC
        LIMIT ?
        """,
        (since, safe_limit),
    )
    return {
        "period": period,
        "period_label": PERIODS[period],
        "since": since,
        "generated_at": now_iso(),
        "summary": summary,
        "by_user": by_user,
        "by_feature": by_feature,
        "by_model": by_model,
        "recent": recent,
    }


def _fmt_int(value: Any) -> str:
    return f"{int(value or 0):,}"


def _fmt_krw(value: Any) -> str:
    return f"{int(float(value or 0)):,} KRW"


def _fmt_usd(value: Any) -> str:
    return f"${float(value or 0):.4f}"


def _esc(value: Any) -> str:
    return html.escape(str(value or ""))


def _bar(width: float) -> str:
    safe_width = max(3.0, min(width, 100.0))
    return f"<span class='bar'><span style='width:{safe_width:.1f}%'></span></span>"


def build_usage_dashboard_html(period: str = "today") -> str:
    data = get_usage_dashboard_data(period=period)
    summary = data["summary"]
    total_krw = float(summary.get("total_krw") or 0)
    max_user_cost = max([float(row.get("total_krw") or 0) for row in data["by_user"]] or [1.0])
    max_feature_cost = max([float(row.get("total_krw") or 0) for row in data["by_feature"]] or [1.0])

    tabs = "".join(
        f"<a class='tab {'active' if key == data['period'] else ''}' href='/server/admin/usage?period={key}'>{label}</a>"
        for key, label in PERIODS.items()
    )

    def user_row(row: dict[str, Any]) -> str:
        krw = float(row.get("total_krw") or 0)
        return (
            "<tr>"
            f"<td class='strong'>{_esc(row.get('user_id'))}</td>"
            f"<td>{_fmt_int(row.get('call_count'))}</td>"
            f"<td>{_fmt_int(row.get('total_tokens'))}</td>"
            f"<td>{_fmt_krw(krw)} {_bar((krw / max_user_cost) * 100 if max_user_cost else 0)}</td>"
            f"<td>{int(float(row.get('avg_latency_ms') or 0))} ms</td>"
            f"<td class='muted'>{_esc(str(row.get('last_seen_at') or '')[:19]).replace('T', ' ')}</td>"
            "</tr>"
        )

    def feature_row(row: dict[str, Any]) -> str:
        krw = float(row.get("total_krw") or 0)
        return (
            "<tr>"
            f"<td class='strong'>{_esc(row.get('feature'))}</td>"
            f"<td>{_fmt_int(row.get('call_count'))}</td>"
            f"<td>{_fmt_int(row.get('total_tokens'))}</td>"
            f"<td>{_fmt_krw(krw)} {_bar((krw / max_feature_cost) * 100 if max_feature_cost else 0)}</td>"
            f"<td>{int(float(row.get('avg_latency_ms') or 0))} ms</td>"
            "</tr>"
        )

    def model_row(row: dict[str, Any]) -> str:
        return (
            "<tr>"
            f"<td class='strong'>{_esc(row.get('model'))}</td>"
            f"<td>{_fmt_int(row.get('call_count'))}</td>"
            f"<td>{_fmt_int(row.get('input_tokens'))}</td>"
            f"<td>{_fmt_int(row.get('output_tokens'))}</td>"
            f"<td>{_fmt_int(row.get('total_tokens'))}</td>"
            f"<td>{_fmt_krw(row.get('total_krw'))}</td>"
            "</tr>"
        )

    def recent_row(row: dict[str, Any]) -> str:
        status = str(row.get("request_status") or "success")
        badge_class = "ok" if status == "success" else "fail"
        label = CALL_LABELS.get(str(row.get("call_type") or ""), str(row.get("call_type") or "unknown"))
        return (
            "<tr>"
            f"<td class='muted'>{_esc(str(row.get('recorded_at') or '')[:19]).replace('T', ' ')}</td>"
            f"<td>{_esc(row.get('user_id'))}</td>"
            f"<td>{_esc(row.get('feature'))}</td>"
            f"<td>{_esc(row.get('model'))}</td>"
            f"<td><span class='pill'>{_esc(label)}</span></td>"
            f"<td>{_fmt_int(row.get('total_tokens'))}</td>"
            f"<td>{_fmt_krw(row.get('krw'))}</td>"
            f"<td><span class='status {badge_class}'>{_esc(status)}</span></td>"
            f"<td>{int(float(row.get('latency_ms') or 0))} ms</td>"
            f"<td class='muted clamp'>{_esc(row.get('user_text') or row.get('error_message'))}</td>"
            "</tr>"
        )

    user_rows = "".join(user_row(row) for row in data["by_user"]) or "<tr><td colspan='6' class='muted'>No usage yet</td></tr>"
    feature_rows = "".join(feature_row(row) for row in data["by_feature"]) or "<tr><td colspan='5' class='muted'>No usage yet</td></tr>"
    model_rows = "".join(model_row(row) for row in data["by_model"]) or "<tr><td colspan='6' class='muted'>No usage yet</td></tr>"
    recent_rows = "".join(recent_row(row) for row in data["recent"]) or "<tr><td colspan='10' class='muted'>No usage yet</td></tr>"

    fail_count = int(summary.get("failed_count") or 0)
    call_count = int(summary.get("call_count") or 0)
    error_rate = (fail_count / call_count * 100) if call_count else 0.0

    return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta http-equiv="refresh" content="5" />
  <title>ARIA Ops Usage</title>
  <style>
    :root {{
      --bg:#f6f3ee; --surface:#fffdfa; --panel:#ffffff; --text:#1f2937;
      --muted:#6b7280; --line:#e5ded3; --accent:#2563eb; --green:#138a5b;
      --amber:#b7791f; --red:#c2410c; --ink:#111827;
    }}
    * {{ box-sizing:border-box; }}
    body {{ margin:0; background:var(--bg); color:var(--text); font-family:Arial, "Noto Sans KR", sans-serif; }}
    .wrap {{ max-width:1280px; margin:0 auto; padding:28px 18px 48px; }}
    header {{ display:flex; justify-content:space-between; align-items:flex-start; gap:16px; margin-bottom:18px; }}
    h1 {{ margin:0; font-size:28px; letter-spacing:0; }}
    .subtitle {{ margin-top:6px; color:var(--muted); font-size:14px; }}
    .tabs {{ display:flex; gap:8px; flex-wrap:wrap; margin:18px 0 22px; }}
    .tab {{ display:inline-flex; align-items:center; min-height:36px; padding:0 14px; border:1px solid var(--line); border-radius:8px; background:var(--surface); color:var(--text); text-decoration:none; font-size:14px; }}
    .tab.active {{ background:var(--ink); color:white; border-color:var(--ink); }}
    .api-link {{ color:var(--muted); text-decoration:none; border:1px solid var(--line); background:var(--surface); border-radius:8px; padding:9px 12px; font-size:13px; }}
    .header-actions {{ display:flex; gap:8px; align-items:center; flex-wrap:wrap; justify-content:flex-end; }}
    .refresh-note {{ color:var(--muted); font-size:12px; width:100%; text-align:right; }}
    .metrics {{ display:grid; grid-template-columns:repeat(6, minmax(0, 1fr)); gap:12px; margin-bottom:18px; }}
    .metric {{ background:var(--panel); border:1px solid var(--line); border-radius:8px; padding:14px; min-height:104px; }}
    .label {{ color:var(--muted); font-size:12px; text-transform:uppercase; }}
    .value {{ margin-top:8px; font-size:24px; font-weight:700; color:var(--ink); }}
    .sub {{ margin-top:5px; color:var(--muted); font-size:13px; }}
    .section {{ margin-top:18px; }}
    .section h2 {{ font-size:17px; margin:0 0 10px; }}
    .table-wrap {{ overflow-x:auto; background:var(--panel); border:1px solid var(--line); border-radius:8px; }}
    table {{ width:100%; border-collapse:collapse; font-size:13px; min-width:760px; }}
    th, td {{ padding:10px 12px; border-bottom:1px solid var(--line); text-align:left; vertical-align:middle; white-space:nowrap; }}
    th {{ color:var(--muted); background:#faf8f5; font-weight:600; }}
    tr:last-child td {{ border-bottom:0; }}
    .strong {{ font-weight:700; color:var(--ink); }}
    .muted {{ color:var(--muted); }}
    .pill {{ display:inline-flex; align-items:center; min-height:24px; padding:0 8px; border-radius:999px; background:#e8f0ff; color:#1d4ed8; font-weight:700; font-size:12px; }}
    .status {{ display:inline-flex; align-items:center; min-height:24px; padding:0 8px; border-radius:999px; font-weight:700; font-size:12px; }}
    .status.ok {{ background:#e9f7ef; color:var(--green); }}
    .status.fail {{ background:#fff0e8; color:var(--red); }}
    .bar {{ display:inline-block; margin-left:8px; width:86px; height:6px; background:#eee7dc; border-radius:999px; overflow:hidden; vertical-align:middle; }}
    .bar span {{ display:block; height:100%; background:var(--accent); border-radius:999px; }}
    .grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:18px; }}
    .clamp {{ max-width:340px; overflow:hidden; text-overflow:ellipsis; }}
    @media (max-width: 980px) {{ .metrics {{ grid-template-columns:repeat(2, minmax(0,1fr)); }} .grid2 {{ grid-template-columns:1fr; }} }}
    @media (max-width: 560px) {{ header {{ display:block; }} .api-link {{ display:inline-flex; margin-top:12px; }} .metrics {{ grid-template-columns:1fr; }} h1 {{ font-size:24px; }} }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>ARIA Ops Usage</h1>
        <div class="subtitle">User-by-user AI token usage, feature cost, model mix, errors, and latency.</div>
      </div>
      <div class="header-actions">
        <a class="api-link" href="/server/admin/usage.json?period={data['period']}">JSON API</a>
        <div class="refresh-note">Auto-refreshes every 5s · Updated {_esc(str(data.get("generated_at") or "")[:19]).replace("T", " ")}</div>
      </div>
    </header>

    <nav class="tabs">{tabs}</nav>

    <section class="metrics">
      <div class="metric"><div class="label">Total Cost</div><div class="value">{_fmt_krw(total_krw)}</div><div class="sub">{_fmt_usd(summary.get("total_usd"))}</div></div>
      <div class="metric"><div class="label">Total Tokens</div><div class="value">{_fmt_int(summary.get("total_tokens"))}</div><div class="sub">in {_fmt_int(summary.get("input_tokens"))} / out {_fmt_int(summary.get("output_tokens"))}</div></div>
      <div class="metric"><div class="label">Users</div><div class="value">{_fmt_int(summary.get("user_count"))}</div><div class="sub">{_fmt_int(summary.get("session_count"))} sessions</div></div>
      <div class="metric"><div class="label">Calls</div><div class="value">{_fmt_int(call_count)}</div><div class="sub">{error_rate:.1f}% error rate</div></div>
      <div class="metric"><div class="label">Avg Latency</div><div class="value">{int(float(summary.get("avg_latency_ms") or 0))} ms</div><div class="sub">AI request time</div></div>
      <div class="metric"><div class="label">Local Saved</div><div class="value">{_fmt_krw(summary.get("saved_krw"))}</div><div class="sub">estimated STT/TTS saving</div></div>
    </section>

    <div class="grid2">
      <section class="section">
        <h2>Users</h2>
        <div class="table-wrap"><table><thead><tr><th>User</th><th>Calls</th><th>Tokens</th><th>Cost</th><th>Latency</th><th>Last Seen</th></tr></thead><tbody>{user_rows}</tbody></table></div>
      </section>
      <section class="section">
        <h2>Features</h2>
        <div class="table-wrap"><table><thead><tr><th>Feature</th><th>Calls</th><th>Tokens</th><th>Cost</th><th>Latency</th></tr></thead><tbody>{feature_rows}</tbody></table></div>
      </section>
    </div>

    <section class="section">
      <h2>Models</h2>
      <div class="table-wrap"><table><thead><tr><th>Model</th><th>Calls</th><th>Input</th><th>Output</th><th>Total</th><th>Cost</th></tr></thead><tbody>{model_rows}</tbody></table></div>
    </section>

    <section class="section">
      <h2>Recent Requests</h2>
      <div class="table-wrap"><table><thead><tr><th>Time</th><th>User</th><th>Feature</th><th>Model</th><th>Type</th><th>Tokens</th><th>Cost</th><th>Status</th><th>Latency</th><th>Text/Error</th></tr></thead><tbody>{recent_rows}</tbody></table></div>
    </section>
  </div>
</body>
</html>"""
