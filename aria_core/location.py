"""
집 주소/위치 관리 모듈.

사용자가 말한 집 주소를 정규화하고,
카카오 로컬 API로 주소를 좌표로 바꾼 뒤
기상청 격자(nx, ny)와 함께 저장한다.

저장된 집 정보는 날씨, 출발 시간 추천, 서버 API에서
공통 기준 위치로 사용한다.
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional, Tuple

import requests

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover - optional dependency fallback
    def load_dotenv(*_args, **_kwargs):
        return False

from aria_core.runtime_config import data_dir, env_paths, env_int

for _env_path in env_paths():
    load_dotenv(_env_path)

KAKAO_REST_API_KEY = os.getenv("KAKAO_REST_API_KEY", "")

HOME_ADDRESS = os.getenv("HOME_ADDRESS", "서울시")
KMA_NX = env_int("KMA_NX", 60)
KMA_NY = env_int("KMA_NY", 127)

DATA_DIR = data_dir()
HOME_FILE = DATA_DIR / "home_location.json"


@dataclass
class HomeLocation:
    address: str
    lat: float
    lon: float
    nx: int
    ny: int

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _latlon_to_xy(lat: float, lon: float) -> Tuple[int, int]:
    """위도/경도를 기상청 동네예보 격자 좌표(nx, ny)로 변환한다."""
    earth_radius_km = 6371.00877
    grid_km = 5.0
    slat1 = 30.0
    slat2 = 60.0
    origin_lon = 126.0
    origin_lat = 38.0
    origin_x = 43
    origin_y = 136

    deg_to_rad = math.pi / 180.0

    re = earth_radius_km / grid_km
    slat1_rad = slat1 * deg_to_rad
    slat2_rad = slat2 * deg_to_rad
    origin_lon_rad = origin_lon * deg_to_rad
    origin_lat_rad = origin_lat * deg_to_rad

    sn = math.tan(math.pi * 0.25 + slat2_rad * 0.5) / math.tan(math.pi * 0.25 + slat1_rad * 0.5)
    sn = math.log(math.cos(slat1_rad) / math.cos(slat2_rad)) / math.log(sn)
    sf = math.tan(math.pi * 0.25 + slat1_rad * 0.5)
    sf = (sf**sn) * math.cos(slat1_rad) / sn
    ro = math.tan(math.pi * 0.25 + origin_lat_rad * 0.5)
    ro = re * sf / (ro**sn)

    ra = math.tan(math.pi * 0.25 + lat * deg_to_rad * 0.5)
    ra = re * sf / (ra**sn)
    theta = lon * deg_to_rad - origin_lon_rad
    if theta > math.pi:
        theta -= 2.0 * math.pi
    if theta < -math.pi:
        theta += 2.0 * math.pi
    theta *= sn

    x = ra * math.sin(theta) + origin_x
    y = ro - ra * math.cos(theta) + origin_y
    return int(x + 0.5), int(y + 0.5)


def _clean_address_text(address: str) -> str:
    cleaned = (address or "").strip()
    if not cleaned:
        return ""

    cleaned = re.sub(r"[\n\r\t]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = re.sub(r"^(저희\s*집은|우리\s*집은|집\s*주소는|집은)\s*", "", cleaned)
    cleaned = re.sub(r"(으로\s*해줘|로\s*해줘|로\s*저장해줘|라고\s*기억해줘|로\s*기억해줘)$", "", cleaned)
    cleaned = re.sub(r"(야|이야|입니다|이에요|예요|이요|요)[.!?\s]*$", "", cleaned)
    cleaned = cleaned.strip(" ,")
    return cleaned


def _pick_best_address(doc: dict) -> str:
    road = ((doc.get("road_address") or {}) if isinstance(doc.get("road_address"), dict) else {})
    if road.get("address_name"):
        return str(road["address_name"])
    address_info = ((doc.get("address") or {}) if isinstance(doc.get("address"), dict) else {})
    if address_info.get("address_name"):
        return str(address_info["address_name"])
    if doc.get("address_name"):
        return str(doc["address_name"])
    return ""


def _geocode_with_kakao(address: str) -> Optional[tuple[str, float, float]]:
    """카카오 로컬 API로 주소를 정규화하고 (주소명, 위도, 경도)를 반환한다."""
    if not KAKAO_REST_API_KEY:
        return None

    url = "https://dapi.kakao.com/v2/local/search/address.json"
    headers = {"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"}
    params = {"query": address}
    try:
        response = requests.get(url, headers=headers, params=params, timeout=5)
        response.raise_for_status()
        data = response.json()
        docs = data.get("documents", [])
        if not docs:
            return None
        doc = docs[0]
        normalized_address = _pick_best_address(doc) or address
        lon = float(doc["x"])
        lat = float(doc["y"])
        return normalized_address, lat, lon
    except Exception:
        return None


def _keyword_search_with_kakao(query: str) -> Optional[tuple[str, float, float]]:
    """카카오 키워드 검색으로 장소명/역명 등을 좌표로 바꾼다."""
    if not KAKAO_REST_API_KEY:
        return None

    url = "https://dapi.kakao.com/v2/local/search/keyword.json"
    headers = {"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"}
    params = {"query": query}
    try:
        response = requests.get(url, headers=headers, params=params, timeout=5)
        response.raise_for_status()
        data = response.json()
        docs = data.get("documents", [])
        if not docs:
            return None
        doc = docs[0]
        name = str(doc.get("place_name") or doc.get("address_name") or query).strip()
        lon = float(doc["x"])
        lat = float(doc["y"])
        return name or query, lat, lon
    except Exception:
        return None


def search_place_candidates(
    query: str,
    *,
    near_lat: float | None = None,
    near_lon: float | None = None,
    radius_m: int = 30000,
    limit: int = 8,
) -> list[dict[str, object]]:
    """카카오 키워드/주소 검색 후보를 지도 후보 목록으로 반환한다."""
    cleaned_query = _clean_address_text(query)
    if not cleaned_query or not KAKAO_REST_API_KEY:
        return []

    headers = {"Authorization": f"KakaoAK {KAKAO_REST_API_KEY}"}
    candidates: list[dict[str, object]] = []
    seen: set[tuple[str, str]] = set()

    def add_candidate(doc: dict, source: str) -> None:
        try:
            lon = float(doc["x"])
            lat = float(doc["y"])
        except Exception:
            return

        name = str(doc.get("place_name") or _pick_best_address(doc) or doc.get("address_name") or cleaned_query).strip()
        address = str(doc.get("road_address_name") or doc.get("address_name") or _pick_best_address(doc) or "").strip()
        key = (name, f"{lat:.6f},{lon:.6f}")
        if not name or key in seen:
            return
        seen.add(key)

        distance_raw = doc.get("distance")
        try:
            distance_m = int(distance_raw) if distance_raw not in (None, "") else None
        except Exception:
            distance_m = None

        candidates.append({
            "name": name,
            "address": address,
            "lat": lat,
            "lon": lon,
            "category": str(doc.get("category_name") or "").strip(),
            "source": source,
            "distance_m": distance_m,
        })

    keyword_param_sets: list[dict[str, object]] = []
    if near_lat is not None and near_lon is not None:
        keyword_param_sets.append({
            "query": cleaned_query,
            "size": min(max(limit, 1), 15),
            "x": near_lon,
            "y": near_lat,
            "radius": max(1, min(radius_m, 20000)),
            "sort": "distance",
        })
    keyword_param_sets.append({"query": cleaned_query, "size": min(max(limit, 1), 15)})

    for idx, keyword_params in enumerate(keyword_param_sets):
        try:
            response = requests.get(
                "https://dapi.kakao.com/v2/local/search/keyword.json",
                headers=headers,
                params=keyword_params,
                timeout=5,
            )
            response.raise_for_status()
            source = "kakao_keyword_near" if idx == 0 and len(keyword_param_sets) > 1 else "kakao_keyword"
            for doc in response.json().get("documents", [])[:limit]:
                add_candidate(doc, source)
        except Exception:
            pass

    try:
        response = requests.get(
            "https://dapi.kakao.com/v2/local/search/address.json",
            headers=headers,
            params={"query": cleaned_query, "size": min(max(limit, 1), 15)},
            timeout=5,
        )
        response.raise_for_status()
        for doc in response.json().get("documents", [])[:limit]:
            add_candidate(doc, "kakao_address")
    except Exception:
        pass

    return candidates[:limit]


def save_home_location(location: HomeLocation) -> None:
    HOME_FILE.write_text(
        json.dumps(location.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def load_home_location() -> Optional[HomeLocation]:
    if not HOME_FILE.exists():
        return None
    try:
        data = json.loads(HOME_FILE.read_text(encoding="utf-8"))
        return HomeLocation(
            address=str(data.get("address", "")).strip(),
            lat=float(data.get("lat", 0.0)),
            lon=float(data.get("lon", 0.0)),
            nx=int(data.get("nx", 0)),
            ny=int(data.get("ny", 0)),
        )
    except Exception:
        return None


def resolve_address_to_location(address: str) -> Optional[HomeLocation]:
    cleaned_address = _clean_address_text(address)
    if not cleaned_address:
        return None

    geocoded = _geocode_with_kakao(cleaned_address)
    if not geocoded:
        return None

    normalized_address, lat, lon = geocoded
    nx, ny = _latlon_to_xy(lat, lon)
    return HomeLocation(
        address=normalized_address,
        lat=lat,
        lon=lon,
        nx=nx,
        ny=ny,
    )


def resolve_place_to_location(query: str) -> Optional[HomeLocation]:
    """주소 검색 후 실패하면 키워드 검색으로 장소/역명까지 좌표화한다."""
    cleaned_query = _clean_address_text(query)
    if not cleaned_query:
        return None

    geocoded = _geocode_with_kakao(cleaned_query) or _keyword_search_with_kakao(cleaned_query)
    if not geocoded:
        return None

    normalized_name, lat, lon = geocoded
    nx, ny = _latlon_to_xy(lat, lon)
    return HomeLocation(
        address=normalized_name,
        lat=lat,
        lon=lon,
        nx=nx,
        ny=ny,
    )


def resolve_reference_location(
    address: Optional[str] = None,
    *,
    use_saved_home: bool = True,
) -> Optional[HomeLocation]:
    if address and address.strip():
        resolved = resolve_address_to_location(address)
        if resolved:
            return resolved

    if use_saved_home:
        saved = load_home_location()
        if saved and saved.address:
            return saved

    fallback_address = (HOME_ADDRESS or "").strip()
    if not fallback_address:
        return None

    fallback_nx = int(KMA_NX or 0)
    fallback_ny = int(KMA_NY or 0)
    return HomeLocation(
        address=fallback_address,
        lat=0.0,
        lon=0.0,
        nx=fallback_nx,
        ny=fallback_ny,
    )


def set_home_from_address(address: str) -> str:
    """주소를 집 기준 위치로 저장하고 결과 메시지를 반환한다."""
    cleaned_address = _clean_address_text(address)
    if not cleaned_address:
        return "집 주소를 제대로 이해하지 못했어요. '우리 집은 부천시 ○○동'처럼 말해 줄래요?"

    location = resolve_address_to_location(cleaned_address)
    if not location:
        return "말씀해 주신 주소를 지도에서 못 찾겠어요. 조금 더 구체적으로 말해 줄래요?"

    save_home_location(location)
    return (
        f"집 위치를 '{location.address}'로 저장해 뒀어요. "
        f"위도는 {location.lat:.5f}, 경도는 {location.lon:.5f}이고, "
        f"기상청 격자는 nx={location.nx}, ny={location.ny}예요."
    )


def get_current_home_location() -> Optional[HomeLocation]:
    return resolve_reference_location(None, use_saved_home=True)


def get_current_home_address() -> str:
    location = get_current_home_location()
    if location and location.address:
        return location.address
    return (HOME_ADDRESS or "").strip()


def get_current_grid() -> Optional[Tuple[int, int]]:
    location = get_current_home_location()
    if not location or not location.nx or not location.ny:
        return None
    return location.nx, location.ny


def get_current_home_latlon() -> Optional[Tuple[float, float]]:
    location = get_current_home_location()
    if not location:
        return None
    if not location.lat and not location.lon:
        return None
    return location.lat, location.lon


def describe_current_home_location() -> Optional[str]:
    location = get_current_home_location()
    if not location or not location.address:
        return None
    if location.lat or location.lon:
        return (
            f"지금 집 위치는 '{location.address}'이고, "
            f"위도 {location.lat:.5f}, 경도 {location.lon:.5f}, "
            f"기상청 격자 nx={location.nx}, ny={location.ny}예요."
        )
    if location.nx and location.ny:
        return (
            f"지금 집 위치는 '{location.address}'이고, "
            f"기상청 격자 nx={location.nx}, ny={location.ny} 기준으로 쓰고 있어요."
        )
    return f"지금 집 위치는 '{location.address}'로 기억하고 있어요."
