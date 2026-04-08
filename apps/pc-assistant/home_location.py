"""
집 주소/위치 관리 모듈

플로우:
- 사용자: "우리 집은 부천시 원미구야"
- STT → 이 문자열을 그대로 address로 받아서
  1) 카카오 로컬 API로 지오코딩 (위도/경도)
  2) 기상청 동네예보 격자(nx, ny)로 변환 (DFS 알고리즘)
  3) data/home_location.json 에 저장

weather_client / 기타 모듈은 이 정보를 사용해서
HOME 기준 날씨/격자를 활용할 수 있다.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import requests
from dotenv import load_dotenv
import os

from config import HOME_ADDRESS

load_dotenv()

KAKAO_REST_API_KEY = os.getenv("KAKAO_REST_API_KEY", "")

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
HOME_FILE = DATA_DIR / "home_location.json"


@dataclass
class HomeLocation:
    address: str
    lat: float
    lon: float
    nx: int
    ny: int


def _latlon_to_xy(lat: float, lon: float) -> Tuple[int, int]:
    """
    위도/경도를 기상청 동네예보 격자 좌표(nx, ny)로 변환.
    - 기상청에서 공개한 DFS 좌표 변환 알고리즘을 파이썬으로 옮긴 것.
    """
    RE = 6371.00877  # 지구 반경(km)
    GRID = 5.0  # 격자 간격(km)
    SLAT1 = 30.0
    SLAT2 = 60.0
    OLON = 126.0
    OLAT = 38.0
    XO = 43
    YO = 136

    DEGRAD = math.pi / 180.0

    re = RE / GRID
    slat1 = SLAT1 * DEGRAD
    slat2 = SLAT2 * DEGRAD
    olon = OLON * DEGRAD
    olat = OLAT * DEGRAD

    sn = math.tan(math.pi * 0.25 + slat2 * 0.5) / math.tan(math.pi * 0.25 + slat1 * 0.5)
    sn = math.log(math.cos(slat1) / math.cos(slat2)) / math.log(sn)
    sf = math.tan(math.pi * 0.25 + slat1 * 0.5)
    sf = (sf**sn) * math.cos(slat1) / sn
    ro = math.tan(math.pi * 0.25 + olat * 0.5)
    ro = re * sf / (ro**sn)

    ra = math.tan(math.pi * 0.25 + lat * DEGRAD * 0.5)
    ra = re * sf / (ra**sn)
    theta = lon * DEGRAD - olon
    if theta > math.pi:
        theta -= 2.0 * math.pi
    if theta < -math.pi:
        theta += 2.0 * math.pi
    theta *= sn

    x = ra * math.sin(theta) + XO
    y = ro - ra * math.cos(theta) + YO

    return int(x + 0.5), int(y + 0.5)


def _geocode_with_kakao(address: str) -> Optional[Tuple[float, float]]:
    """
    카카오 로컬 API로 주소 → (lat, lon) 변환.
    - .env에 KAKAO_REST_API_KEY 필요.
    """
    if not KAKAO_REST_API_KEY:
        return None

    url = "https://dapi.kakao.com/v2/local/search/address.json"
    headers = {"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"}
    params = {"query": address}
    try:
        resp = requests.get(url, headers=headers, params=params, timeout=5)
        resp.raise_for_status()
        data = resp.json()
        docs = data.get("documents", [])
        if not docs:
            return None
        doc = docs[0]
        x = float(doc["x"])  # lon
        y = float(doc["y"])  # lat
        return y, x
    except Exception:
        return None


def save_home_location(loc: HomeLocation) -> None:
    HOME_FILE.write_text(
        json.dumps(
            {
                "address": loc.address,
                "lat": loc.lat,
                "lon": loc.lon,
                "nx": loc.nx,
                "ny": loc.ny,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def load_home_location() -> Optional[HomeLocation]:
    if not HOME_FILE.exists():
        return None
    try:
        data = json.loads(HOME_FILE.read_text(encoding="utf-8"))
        return HomeLocation(
            address=data.get("address", ""),
            lat=float(data.get("lat", 0.0)),
            lon=float(data.get("lon", 0.0)),
            nx=int(data.get("nx", 0)),
            ny=int(data.get("ny", 0)),
        )
    except Exception:
        return None


def set_home_from_address(address: str) -> str:
    """
    주소 문자열을 받아서:
    - 카카오 지오코딩 → 위도/경도
    - DFS 알고리즘 → nx, ny
    - home_location.json에 저장
    """
    addr = address.strip()
    if not addr:
        return "집 주소를 제대로 이해하지 못했어요. '우리 집은 부천시 ○○동'처럼 말해 줄래요?"

    geocoded = _geocode_with_kakao(addr)
    if not geocoded:
        return "말씀해 주신 주소를 지도에서 못 찾겠어요. 조금 더 구체적으로 말해 줄래요?"

    lat, lon = geocoded
    nx, ny = _latlon_to_xy(lat, lon)
    loc = HomeLocation(address=addr, lat=lat, lon=lon, nx=nx, ny=ny)
    save_home_location(loc)

    return (
        f"집 위치를 '{addr}'로 설정해 뒀어요. "
        f"기상청 기준 격자는 nx={nx}, ny={ny}라서 앞으로 이 위치 날씨를 기준으로 안내해 줄게요."
    )


def get_current_home_address() -> str:
    loc = load_home_location()
    if loc and loc.address:
        return loc.address
    return HOME_ADDRESS


def get_current_grid() -> Optional[Tuple[int, int]]:
    loc = load_home_location()
    if not loc or not loc.nx or not loc.ny:
        return None
    return loc.nx, loc.ny

