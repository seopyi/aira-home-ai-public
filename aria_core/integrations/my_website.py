"""Read My website's existing API without running crawlers or paid AI."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import json
import logging
import os
import re
import time
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from aria_core.time_utils import APP_TIMEZONE, now_local

logger = logging.getLogger(__name__)
_cache: dict[tuple[str, str], tuple[float, dict]] = {}
_MAX_RESPONSE_BYTES = 4 * 1024 * 1024


def website_url() -> str | None:
    if os.getenv("MY_WEBSITE_ENABLED", "true").lower() in {"false", "0", "off"}:
        return None
    return _public_link(os.getenv("MY_WEBSITE_URL", "http://127.0.0.1:3000").strip().rstrip("/"))


def _read(endpoint: str) -> dict | None:
    base = website_url()
    if base is None:
        return None
    key = (base, endpoint)
    previous = _cache.get(key)
    if previous and time.monotonic() - previous[0] < 30:
        return previous[1]
    try:
        request = Request(base + endpoint, headers={"Accept": "application/json"}, method="GET")
        with urlopen(request, timeout=3) as response:
            content = response.read(_MAX_RESPONSE_BYTES + 1)
        if len(content) > _MAX_RESPONSE_BYTES:
            raise ValueError("snapshot too large")
        payload = json.loads(content)
        if not isinstance(payload, dict):
            raise ValueError("invalid snapshot")
        _cache[key] = (time.monotonic(), payload)
        return payload
    except Exception as exc:
        logger.warning("My website read unavailable: endpoint=%s error=%s", endpoint, type(exc).__name__)
        return None


def _rows(data: dict, key: str) -> list[dict]:
    value = data.get(key)
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _checked_at(value: object) -> str:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo:
            parsed = parsed.astimezone(APP_TIMEZONE)
        return f"{parsed.month}월 {parsed.day}일 {parsed.hour}시 {parsed.minute}분"
    except (TypeError, ValueError):
        return "확인 시각 미상"


def website_status_text() -> str:
    dashboard = _read("/api/dashboard")
    if not dashboard:
        return "My website에 연결하지 못했어요. 웹사이트가 실행 중인지 확인해 주세요."
    mode = dashboard.get("mode")
    if mode not in {"live", "partial"}:
        return "My website는 응답하지만 수집기가 오프라인 상태예요. 최신 데이터 현황을 확인할 수 없어요."
    sources = _rows(dashboard, "sources")
    healthy = sum(source.get("state") == "정상" for source in sources)
    states: dict[str, int] = {}
    for source in sources:
        if source.get("state") != "정상":
            state = str(source.get("state") or "상태 미상")
            states[state] = states.get(state, 0) + 1
    parts = [f"My website 조회 시각은 {_checked_at(dashboard.get('generatedAt'))}예요."]
    parts.append(f"수집 출처 {len(sources)}개 중 {healthy}개가 정상이에요.")
    if states:
        parts.append("나머지는 " + ", ".join(f"{state} {count}개" for state, count in states.items()) + "예요.")
    parts.append(f"현재 화면에 신호 {_count(dashboard, 'signals')}건과 행사 {_count(dashboard, 'events')}건이 있어요.")
    trading = _read("/api/trading/portfolio")
    if trading and trading.get("mode") in {"market-paper", "paper", "simulation"}:
        primary = next((account for account in _rows(trading, "accounts") if account.get("id") == "main"), None)
        if primary:
            state = {"running": "실행 중", "paused": "일시 정지", "stopped": "중지"}.get(primary.get("status"), "상태 미상")
            parts.append(f"모의매매는 {state}이고 주 모의계좌의 보유 포지션은 {_count(primary, 'positions')}개예요. 실제 통장 잔액과는 별개예요.")
        else:
            parts.append("모의계좌 데이터는 응답했지만 주 모의계좌 상태는 확인하지 못했어요.")
    elif trading is None:
        parts.append("모의매매 현황은 현재 조회하지 못했어요.")
    return " ".join(parts)


def _count(data: dict, key: str) -> int:
    return len(_rows(data, key))


def _event_dates(event: dict) -> tuple[date, date] | None:
    matches = re.findall(r"(20\d{2})\D+(\d{1,2})\D+(\d{1,2})", str(event.get("dateLabel") or ""))
    try:
        dates = [date(int(year), int(month), int(day)) for year, month, day in matches]
    except ValueError:
        return None
    return (dates[0], dates[-1]) if dates else None


def _window(query: str) -> tuple[date, date]:
    today = now_local().date()
    if "내일" in query:
        day = today + timedelta(days=1)
        return day, day
    if "오늘" in query:
        return today, today
    if "다음주" in query.replace(" ", ""):
        start = today - timedelta(days=today.weekday()) + timedelta(days=7)
        return start, start + timedelta(days=6)
    if "이번주" in query.replace(" ", ""):
        return today, today + timedelta(days=6 - today.weekday())
    return today, today + timedelta(days=30)


# Conservative interests for the personal feed. Unknown topics are omitted rather
# than presented as personalized recommendations. No model calls are needed.
_PERSONAL_TOPICS = re.compile(
    r"인공지능|\bAI\b|개발|프로그래밍|소프트웨어|파이썬|python|코딩|로봇|반도체|"
    r"테크|기술|IT\b|금융|투자|경제|주식|자본시장|핀테크|"
    r"청년|주거|주택|임대|지원금|장려금|취업|채용|창업", re.I,
)
_EXCLUDED_TOPICS = re.compile(r"웨딩|결혼|혼수|신혼|wedding|bridal", re.I)


def _personally_relevant(item: dict, *, signal: bool = False) -> bool:
    # Match the item itself, not a broadly named source that may carry unrelated ads.
    fields = ("title", "summary") if signal else ("name", "category")
    text = " ".join(str(item.get(key) or "") for key in fields)
    return not _EXCLUDED_TOPICS.search(text) and bool(_PERSONAL_TOPICS.search(text))


def event_candidates(dashboard: dict, query: str, *, relevant_only: bool = False) -> list[dict]:
    start, end = _window(query)
    only_seminars = "세미나" in query
    only_free = "무료" in query
    results = []
    for event in _rows(dashboard, "events"):
        if _EXCLUDED_TOPICS.search(str(event.get("name") or "") + " " + str(event.get("category") or "")):
            continue
        if relevant_only and not _personally_relevant(event):
            continue
        dates = _event_dates(event)
        if not dates or dates[1] < start or dates[0] > end:
            continue
        topic = f"{event.get('name', '')} {event.get('category', '')} {event.get('source', '')}"
        if only_seminars and not re.search(r"세미나|심포지엄|포럼|컨퍼런스|conference|symposium|자본시장연구원", topic, re.I):
            continue
        price = str(event.get("price") or "")
        if only_free and not re.match(r"^(?:무료(?:$|[ (,])|0\s*원(?:$|[ (,])|free$)", price, re.I):
            continue
        if only_free and re.search(r"미확인|확인 필요|여부", price):
            continue
        results.append(event)
    return sorted(results, key=lambda event: _event_dates(event)[0])


def events_text(query: str) -> str:
    dashboard = _read("/api/dashboard")
    if not dashboard or dashboard.get("mode") not in {"live", "partial"}:
        return "My website의 최신 행사 데이터를 조회하지 못했어요."
    candidates = event_candidates(dashboard, query, relevant_only="추천" in query)
    label = "무료 세미나·컨퍼런스" if "무료" in query and "세미나" in query else "세미나·컨퍼런스" if "세미나" in query else "행사"
    if not candidates:
        return f"현재 My website에 수집된 정보에서는 요청한 기간에 해당하는 {label}를 확인하지 못했어요."
    parts = [f"My website에서 확인한 {label}는 {len(candidates)}건이에요. 가까운 일정부터 알려드릴게요."]
    for event in candidates[:3]:
        parts.append(f"{event.get('dateLabel')}, {event.get('name')}. 장소는 {event.get('place') or '미확인'}. 비용은 {event.get('price') or '미확인'}.")
        url = str(event.get("officialUrl") or "")
        if urlsplit(url).scheme in {"http", "https"}:
            parts.append(f"[공식 행사 안내]({url})")
    return " ".join(parts)


def briefing_addition() -> str:
    dashboard = _read("/api/dashboard")
    if not dashboard or dashboard.get("mode") not in {"live", "partial"}:
        return ""
    candidates = event_candidates(dashboard, "이번 주 세미나", relevant_only=True)
    if not candidates:
        return ""
    event = candidates[0]
    return f"참고할 외부 일정으로 {event.get('dateLabel')} '{event.get('name')}'가 있어요. 참석 일정으로 등록된 것은 아니며 비용은 {event.get('price') or '미확인'}예요."


def _display_text(value: object, limit: int = 400) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _public_link(value: object) -> str | None:
    text = _display_text(value, 2048)
    try:
        url = urlsplit(text)
        if url.scheme in {"http", "https"} and url.hostname and not url.username and not url.password:
            return text
    except ValueError:
        pass
    return None


def _snapshot_time(value: object) -> str | None:
    try:
        parsed = datetime.fromisoformat(_display_text(value).replace("Z", "+00:00"))
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=APP_TIMEZONE)).isoformat(timespec="seconds")
    except ValueError:
        return None


def site_snapshot() -> dict:
    """Stable, read-only mobile contract; do not forward the upstream dashboard."""
    result = {
        "id": "my-website", "name": "My website", "status": "unavailable",
        "message": "사이트에 연결하지 못했어요. 잠시 후 다시 확인해 주세요.",
        "checked_at": now_local().replace(tzinfo=APP_TIMEZONE).isoformat(timespec="seconds"),
        "source_updated_at": None, "counts": None,
        "sources": [], "events": [], "signals": [],
    }
    if os.getenv("MY_WEBSITE_ENABLED", "true").lower() in {"false", "0", "off"}:
        result.update(status="disabled", message="이 사이트의 연동이 꺼져 있어요.")
        return result
    dashboard = _read("/api/dashboard")
    if dashboard is None:
        return result
    result["source_updated_at"] = _snapshot_time(dashboard.get("generatedAt"))
    if dashboard.get("mode") == "offline":
        result.update(status="offline", message="사이트는 연결됐지만 수집기가 오프라인이에요.")
        return result
    if dashboard.get("mode") not in {"live", "partial"}:
        result["message"] = "사이트의 응답 형식을 확인해야 해요."
        return result

    sources = _rows(dashboard, "sources")
    events = _rows(dashboard, "events")
    signals = [item for item in _rows(dashboard, "signals") if _personally_relevant(item, signal=True)]
    upcoming = event_candidates(dashboard, "행사", relevant_only=True)
    healthy = sum(source.get("state") == "정상" for source in sources)
    partial = dashboard.get("mode") == "partial" or healthy < len(sources)
    result.update(
        status="partial" if partial else "connected",
        message=("일부 소식은 갱신이 지연될 수 있어요." if healthy < len(sources)
                 else "일부 데이터가 아직 준비되지 않았어요." if partial
                 else "개발·AI·금융·주거 지원 관련 소식을 골랐어요."),
        counts={"sources_total": len(sources), "sources_healthy": healthy,
                "events_total": len(events), "upcoming_events": len(upcoming), "signals_total": len(signals)},
    )
    for index, source in enumerate(sources[:100]):
        count = source.get("itemCount")
        result["sources"].append({
            "id": f"source-{index}", "name": _display_text(source.get("name")) or "이름 없는 출처",
            "state": _display_text(source.get("state")) or "상태 미확인",
            "last_checked": _display_text(source.get("lastChecked")) or None,
            "item_count": count if isinstance(count, int) and not isinstance(count, bool) and count >= 0 else None,
        })
    result["sources"].sort(key=lambda source: source["state"] == "정상")
    for index, event in enumerate(upcoming[:20]):
        result["events"].append({
            "id": f"event-{index}", "name": _display_text(event.get("name")) or "이름 없는 행사",
            "source": _display_text(event.get("source")), "category": _display_text(event.get("category")),
            "date_label": _display_text(event.get("dateLabel")),
            "place": _display_text(event.get("place")) or "장소 미확인",
            "price": _display_text(event.get("price")) or "비용 미확인",
            "uncertainty": _display_text(event.get("uncertainty"), 800),
            "official_url": _public_link(event.get("officialUrl")),
        })
    for index, signal in enumerate(signals[:8]):
        result["signals"].append({
            "id": f"signal-{index}", "title": _display_text(signal.get("title")) or "제목 없는 항목",
            "summary": _display_text(signal.get("summary"), 1000),
            "updated_at": _display_text(signal.get("updatedAt")),
        })
    return result
