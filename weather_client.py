"""
기상청 초단기실황/단기예보 API 래퍼

- 지금은 "초단기실황(getUltraSrtNcst)" 를 사용해서
  현재 시점의 기온(T1H) / 습도(REH) / 강수(RN1, PTY) 등을 요약해서 돌려준다.

주의:
- .env에 KMA_API_KEY, KMA_NX, KMA_NY를 설정해야 합니다.
"""

from __future__ import annotations

import datetime as dt
from typing import Optional

import requests
import xml.etree.ElementTree as ET

from config import KMA_API_KEY, KMA_NX, KMA_NY
from home_location import get_current_grid


BASE_URL = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getUltraSrtNcst"


def _get_base_datetime(now: dt.datetime) -> tuple[str, str]:
    """
    기상청 초단기실황(getUltraSrtNcst) base_date, base_time 계산.

    - 문서 기준:
      * base_time 은 정시 단위(00, 01, ..., 23)
      * '발표 시각+10분' 이후부터 조회 가능
      * 일반적으로 현재 시각의 40분 이전이면 직전 시각, 이후면 현재 시각을 사용해도 무방
    """
    base_date = now.date()
    hour = now.hour
    minute = now.minute

    if minute < 40:
        hour -= 1
        if hour < 0:
            hour = 23
            base_date = base_date - dt.timedelta(days=1)

    return base_date.strftime("%Y%m%d"), f"{hour:02d}00"


def _request_ultra_srt_ncst(base_date: str, base_time: str, nx: int, ny: int) -> list[dict]:
    """기상청 초단기실황 API 호출 후 item 리스트 반환 (실패 시 빈 리스트)."""
    if not KMA_API_KEY:
        return []

    params = {
        "serviceKey": KMA_API_KEY,
        "numOfRows": "1000",
        "pageNo": "1",
        "dataType": "XML",  # 샘플 코드와 동일하게 XML 사용
        "base_date": base_date,
        "base_time": base_time,
        "nx": str(nx),
        "ny": str(ny),
    }
    try:
        resp = requests.get(BASE_URL, params=params, timeout=5)
        resp.raise_for_status()
        text = resp.content
    except Exception:
        return []

    try:
        root = ET.fromstring(text)
    except Exception:
        return []

    items: list[dict] = []
    for elem in root.iter("item"):
        item_dict: dict[str, str] = {}
        for child in elem:
            item_dict[child.tag] = child.text
        if item_dict:
            items.append(item_dict)
    return items


def get_weather_brief(hours_ahead: int = 5) -> Optional[str]:
    """
    현재 시각 기준 초단기실황을 사용해
    - 현재 기온(T1H)
    - 1시간 누적 강수량(RN1)
    - 강수 형태(PTY)
    등을 한국어 한 문장으로 요약해서 반환.

    NOTE: hours_ahead 파라미터는 현재 버전에서는 사용하지 않고,
    항상 "지금 기준"의 실황만 본다.
    """
    now = dt.datetime.now()
    # 집 위치가 home_location.json에 저장되어 있으면 그 격자를 우선 사용
    grid = get_current_grid()
    nx = grid[0] if grid else KMA_NX
    ny = grid[1] if grid else KMA_NY
    base_date, base_time = _get_base_datetime(now)
    items = _request_ultra_srt_ncst(base_date, base_time, nx, ny)
    if not items:
        return None

    # 초단기실황은 base_date/base_time 시각의 관측값만 있으므로,
    # items 전체에서 category별 최신 값을 하나씩 모은다.

    temp_c: Optional[float] = None  # T1H: 기온
    rn1: Optional[float] = None  # RN1: 1시간 누적 강수량
    reh: Optional[float] = None  # REH: 습도
    pty: Optional[int] = None  # PTY: 강수 형태

    for it in items:
        try:
            category = it["category"]
            value = it["obsrValue"]
        except KeyError:
            continue

        try:
            if category == "T1H":
                temp_c = float(value)
            elif category == "RN1":
                rn1 = float(value)
            elif category == "REH":
                reh = float(value)
            elif category == "PTY":
                pty = int(value)
        except Exception:
            continue

    if temp_c is None and rn1 is None and reh is None and pty is None:
        return None

    # 기온 문장
    parts: list[str] = []
    if temp_c is not None:
        parts.append(f"지금 기온은 약 {temp_c:.1f}도 정도예요. ")

    # 강수 문장
    if rn1 is not None or pty is not None:
        if pty and pty > 0:
            # PTY 코드: 1 비, 2 비/눈, 3 눈, 5 빗방울, 6 빗방울/눈날림, 7 눈날림 등
            if pty in (1, 5):
                parts.append("지금 비가 오고 있어서, 우산을 챙기는 게 좋아요. ")
            elif pty in (2, 6):
                parts.append("비와 눈이 함께 내리고 있어서, 우산과 겉옷을 잘 챙겨 주세요. ")
            elif pty in (3, 7):
                parts.append("지금 눈이 오고 있어서, 미끄럽지 않게 조심해서 다니세요. ")
            else:
                parts.append("지금 강수 형태가 감지되고 있어요. 우산을 챙기면 안전하겠습니다. ")
        elif rn1 is not None and rn1 > 0:
            parts.append("최근 1시간 사이에 비가 조금 왔어요. 우산을 챙기면 좋겠어요. ")
        else:
            parts.append("지금은 비가 오고 있진 않은 것 같아요. ")

    # 습도 문장
    if reh is not None:
        parts.append(f"습도는 대략 {reh:.0f}% 정도예요. ")

    return "".join(parts).strip()


if __name__ == "__main__":
    """
    기상청 단기예보 원시 JSON 샘플을 터미널에서 직접 확인하고 싶을 때 사용.

    사용법:
      python weather_client.py

    - KMA_API_KEY, KMA_NX, KMA_NY가 .env 또는 환경변수에 설정되어 있어야 합니다.
    """
    now = dt.datetime.now()
    base_date, base_time = _get_base_datetime(now)
    grid = get_current_grid()
    nx = grid[0] if grid else KMA_NX
    ny = grid[1] if grid else KMA_NY
    print(f"[DEBUG] base_date={base_date}, base_time={base_time}, nx={nx}, ny={ny}")
    items = _request_ultra_srt_ncst(base_date, base_time, nx, ny)
    print(f"[DEBUG] total items: {len(items)}")
    for it in items:
        print(
            f"baseDate={it.get('baseDate')} "
            f"baseTime={it.get('baseTime')} "
            f"category={it.get('category')} "
            f"obsrValue={it.get('obsrValue')}"
        )

