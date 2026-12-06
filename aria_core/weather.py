"""
기상청 기반 날씨 조회 모듈.

- 저장된 집 위치 또는 임의 주소를 기준으로 조회할 수 있다.
- 현재 실황(getUltraSrtNcst)과 단기 예보(getVilageFcst)를 함께 사용한다.
- 기존 코드와의 호환을 위해 get_weather_brief()는 문자열을 반환한다.
"""

from __future__ import annotations

import datetime as dt
import os
import xml.etree.ElementTree as ET
from typing import Optional

import requests

from aria_core.location import HomeLocation, resolve_reference_location
from aria_core.runtime_config import env_int
from aria_core.time_utils import now_local, now_iso

KMA_API_KEY = os.getenv("KMA_API_KEY", "")
KMA_NX = env_int("KMA_NX", 60)
KMA_NY = env_int("KMA_NY", 127)

CURRENT_BASE_URL = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getUltraSrtNcst"
FORECAST_BASE_URL = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst"
FORECAST_BASE_TIMES = (2, 5, 8, 11, 14, 17, 20, 23)


def _fallback_location() -> HomeLocation:
    return HomeLocation(address="기본 위치", lat=0.0, lon=0.0, nx=int(KMA_NX or 0), ny=int(KMA_NY or 0))


def _resolve_weather_location(address: Optional[str] = None, user_id: Optional[str] = None) -> HomeLocation:
    if address and address.strip():
        resolved = resolve_reference_location(address, use_saved_home=False)
        if resolved:
            return resolved
    resolved = resolve_reference_location(None, use_saved_home=True, user_id=user_id)
    if resolved:
        return resolved
    return _fallback_location()


def _get_current_base_datetime(now: dt.datetime) -> tuple[str, str]:
    base_date = now.date()
    hour = now.hour
    minute = now.minute

    if minute < 40:
        hour -= 1
        if hour < 0:
            hour = 23
            base_date -= dt.timedelta(days=1)

    return base_date.strftime("%Y%m%d"), f"{hour:02d}00"


def _get_forecast_base_datetime(now: dt.datetime) -> tuple[str, str]:
    base_date = now.date()
    candidate_hour = None

    for hour in FORECAST_BASE_TIMES:
        if now.hour > hour or (now.hour == hour and now.minute >= 10):
            candidate_hour = hour

    if candidate_hour is None:
        base_date -= dt.timedelta(days=1)
        candidate_hour = FORECAST_BASE_TIMES[-1]

    return base_date.strftime("%Y%m%d"), f"{candidate_hour:02d}00"


def _request_items(url: str, *, base_date: str, base_time: str, nx: int, ny: int) -> list[dict[str, str]]:
    if not KMA_API_KEY:
        return []

    params = {
        "serviceKey": KMA_API_KEY,
        "numOfRows": "1000",
        "pageNo": "1",
        "dataType": "XML",
        "base_date": base_date,
        "base_time": base_time,
        "nx": str(nx),
        "ny": str(ny),
    }

    try:
        response = requests.get(url, params=params, timeout=5)
        response.raise_for_status()
    except Exception:
        return []

    try:
        root = ET.fromstring(response.content)
    except Exception:
        return []

    items: list[dict[str, str]] = []
    for elem in root.iter("item"):
        item_dict: dict[str, str] = {}
        for child in elem:
            if child.text is not None:
                item_dict[child.tag] = child.text
        if item_dict:
            items.append(item_dict)
    return items


def _precip_type_label(pty: Optional[int]) -> Optional[str]:
    mapping = {
        0: None,
        1: "비",
        2: "비나 눈",
        3: "눈",
        5: "빗방울",
        6: "빗방울이나 눈날림",
        7: "눈날림",
    }
    return mapping.get(int(pty or 0), None)


def _sky_label(sky: Optional[int]) -> Optional[str]:
    mapping = {
        1: "맑은 편이고",
        3: "구름이 많은 편이고",
        4: "흐린 편이고",
    }
    return mapping.get(int(sky or 0), None)


def _safe_float(value: object) -> Optional[float]:
    if value in (None, "", "강수없음"):
        return None
    try:
        return float(
            str(value)
            .replace("mm", "")
            .replace("cm", "")
            .replace("미만", "")
            .replace("~", "")
            .strip()
        )
    except Exception:
        return None


def _safe_int(value: object) -> Optional[int]:
    try:
        return int(float(str(value)))
    except Exception:
        return None


def _format_target_label(target_dt: dt.datetime, reference_dt: dt.datetime) -> str:
    delta_days = (target_dt.date() - reference_dt.date()).days
    if delta_days == 0:
        day_label = "오늘"
    elif delta_days == 1:
        day_label = "내일"
    elif delta_days == 2:
        day_label = "모레"
    else:
        day_label = f"{target_dt.month}월 {target_dt.day}일"

    hour = target_dt.hour
    minute = target_dt.minute
    ampm = "오전" if hour < 12 else "오후"
    hour12 = hour % 12 or 12
    if minute == 0:
        return f"{day_label} {ampm} {hour12}시"
    return f"{day_label} {ampm} {hour12}시 {minute}분"


def _parse_current_conditions(items: list[dict[str, str]]) -> dict[str, object]:
    data: dict[str, object] = {
        "temperature_c": None,
        "humidity": None,
        "rain_1h_mm": None,
        "precip_type": None,
        "wind_speed_mps": None,
    }

    for item in items:
        category = item.get("category")
        value = item.get("obsrValue")
        if category == "T1H":
            data["temperature_c"] = _safe_float(value)
        elif category == "REH":
            data["humidity"] = _safe_float(value)
        elif category == "RN1":
            data["rain_1h_mm"] = _safe_float(value)
        elif category == "PTY":
            data["precip_type"] = _safe_int(value)
        elif category == "WSD":
            data["wind_speed_mps"] = _safe_float(value)

    return data


def _group_forecast_items(items: list[dict[str, str]]) -> dict[dt.datetime, dict[str, str]]:
    grouped: dict[dt.datetime, dict[str, str]] = {}
    tzinfo = now_local().tzinfo
    for item in items:
        fcst_date = item.get("fcstDate")
        fcst_time = item.get("fcstTime")
        category = item.get("category")
        value = item.get("fcstValue")
        if not fcst_date or not fcst_time or not category:
            continue
        try:
            bucket_time = dt.datetime.strptime(f"{fcst_date}{fcst_time}", "%Y%m%d%H%M").replace(tzinfo=tzinfo)
        except Exception:
            continue
        grouped.setdefault(bucket_time, {})[category] = value or ""
    return grouped


def _select_forecast_bucket(
    grouped: dict[dt.datetime, dict[str, str]],
    *,
    target_dt: dt.datetime,
) -> Optional[tuple[dt.datetime, dict[str, str]]]:
    candidates = sorted(grouped.items(), key=lambda pair: pair[0])
    for forecast_dt, payload in candidates:
        if forecast_dt >= target_dt:
            return forecast_dt, payload
    if candidates:
        return candidates[-1]
    return None


def _compose_current_summary(data: dict[str, object]) -> str:
    parts: list[str] = []

    temp_c = _safe_float(data.get("temperature_c"))
    humidity = _safe_float(data.get("humidity"))
    rain_1h = _safe_float(data.get("rain_1h_mm"))
    precip_type = _safe_int(data.get("precip_type"))
    wind_speed = _safe_float(data.get("wind_speed_mps"))

    if temp_c is not None:
        parts.append(f"기온은 {temp_c:.1f}도 정도예요")

    precip_label = _precip_type_label(precip_type)
    if precip_label:
        parts.append(f"지금은 {precip_label}이 오는 상태예요")
    elif rain_1h is not None and rain_1h > 0:
        parts.append(f"최근 1시간 강수량은 {rain_1h:.1f}밀리미터 정도예요")
    else:
        parts.append("비는 오지 않고 있어요")

    if humidity is not None:
        parts.append(f"습도는 {humidity:.0f}% 정도예요")
    if wind_speed is not None and wind_speed >= 6:
        parts.append(f"바람은 초속 {wind_speed:.1f}미터 정도로 조금 느껴질 수 있어요")

    return ", ".join(parts) + "."


def _compose_forecast_summary(
    payload: dict[str, str],
    *,
    target_dt: dt.datetime,
    reference_dt: dt.datetime,
) -> str:
    temp_c = _safe_float(payload.get("TMP"))
    humidity = _safe_float(payload.get("REH"))
    pop = _safe_int(payload.get("POP"))
    precip_type = _safe_int(payload.get("PTY"))
    sky = _safe_int(payload.get("SKY"))
    precip_amount = payload.get("PCP") or ""

    prefix = _format_target_label(target_dt, reference_dt)
    parts = [f"{prefix}쯤에는"]

    if temp_c is not None:
        parts.append(f"기온이 {temp_c:.1f}도 정도고")

    precip_label = _precip_type_label(precip_type)
    sky_label = _sky_label(sky)
    if precip_label:
        parts.append(f"{precip_label} 가능성이 있어요")
    elif sky_label:
        parts.append(f"하늘은 {sky_label}")

    if pop is not None:
        parts.append(f"강수 확률은 {pop}% 정도예요")

    if precip_amount and precip_amount != "강수없음":
        parts.append(f"예상 강수량은 {precip_amount}예요")

    if humidity is not None:
        parts.append(f"습도는 {humidity:.0f}% 안팎이에요")

    if len(parts) == 1:
        parts.append("지금 기준으로 큰 날씨 변화는 없을 전망이에요")

    sentence = ", ".join(parts).replace(",,", ",")
    if not sentence.endswith("."):
        sentence += "."
    return sentence


def get_weather_report(
    hours_ahead: int = 0,
    address: Optional[str] = None,
    *,
    location: Optional[HomeLocation] = None,
    user_id: Optional[str] = None,
) -> Optional[dict[str, object]]:
    reference_dt = now_local()
    safe_hours = max(0, int(hours_ahead))
    target_dt = reference_dt + dt.timedelta(hours=safe_hours)
    if location is None:
        location = _resolve_weather_location(address, user_id)
    nx = location.nx or int(KMA_NX or 0)
    ny = location.ny or int(KMA_NY or 0)
    if not nx or not ny:
        return None

    if safe_hours <= 0:
        base_date, base_time = _get_current_base_datetime(reference_dt)
        items = _request_items(
            CURRENT_BASE_URL,
            base_date=base_date,
            base_time=base_time,
            nx=nx,
            ny=ny,
        )
        if not items:
            return None
        current_data = _parse_current_conditions(items)
        summary = _compose_current_summary(current_data)
        return {
            "ok": True,
            "source": "current",
            "address": location.address,
            "nx": nx,
            "ny": ny,
            "hours_ahead": 0,
            "queried_at": now_iso(),
            "target_at": reference_dt.isoformat(timespec="seconds"),
            "summary": summary,
            **current_data,
        }

    base_date, base_time = _get_forecast_base_datetime(reference_dt)
    items = _request_items(
        FORECAST_BASE_URL,
        base_date=base_date,
        base_time=base_time,
        nx=nx,
        ny=ny,
    )
    if not items:
        return None

    grouped = _group_forecast_items(items)
    selected = _select_forecast_bucket(grouped, target_dt=target_dt)
    if not selected:
        return None

    forecast_dt, payload = selected
    summary = _compose_forecast_summary(payload, target_dt=forecast_dt, reference_dt=reference_dt)
    return {
        "ok": True,
        "source": "forecast",
        "address": location.address,
        "nx": nx,
        "ny": ny,
        "hours_ahead": safe_hours,
        "queried_at": now_iso(),
        "target_at": forecast_dt.isoformat(timespec="seconds"),
        "summary": summary,
        "temperature_c": _safe_float(payload.get("TMP")),
        "humidity": _safe_float(payload.get("REH")),
        "rain_probability": _safe_int(payload.get("POP")),
        "precip_type": _safe_int(payload.get("PTY")),
        "precip_amount": payload.get("PCP") or "",
        "sky": _safe_int(payload.get("SKY")),
    }


def get_weather_brief(
    hours_ahead: int = 0,
    address: Optional[str] = None,
    *,
    location: Optional[HomeLocation] = None,
) -> Optional[str]:
    """기존 호출부 호환용 간단 문자열 응답."""
    report = get_weather_report(hours_ahead=hours_ahead, address=address, location=location)
    if not report:
        return None
    return str(report.get("summary") or "").strip() or None


if __name__ == "__main__":
    for horizon in (0, 2, 8):
        report = get_weather_report(hours_ahead=horizon)
        print(f"[{horizon}h] {report}")
