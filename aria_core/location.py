"""
집 주소/위치 관리 모듈.

사용자가 말한 집 주소를 정규화하고,
카카오 로컬 API로 주소를 좌표로 바꾼 뒤
기상청 격자(nx, ny)와 함께 저장한다.

저장된 집 정보는 날씨, 출발 시간 추천, 서버 API에서
기준 위치로 사용한다. 집은 사용자마다 따로 저장한다 (`aria_core/db/user_places.py`).
`user_id`를 주지 않으면 소유자(`ARIA_OWNER_USER_ID`, 기본 `default`)의 집이다.
환경 변수 `HOME_ADDRESS`·`KMA_NX/NY`는 소유자의 기본값이라 다른 사용자에게는 쓰지 않는다.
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
# 예전 공유 파일. 지금은 init_db가 한 번 DB로 옮길 때만 읽는다.
HOME_FILE = DATA_DIR / "home_location.json"
LEGACY_PLACE_MEMORY_FILE = DATA_DIR / "place_memory.json"


def normalize_place_alias(text: str) -> str:
    """장소 별칭 비교용: 소문자, 공백·기호 제거."""
    text = (text or "").lower()
    text = re.sub(r"\s+", "", text)
    return re.sub(r"[^\w가-힣]", "", text)


def _user(user_id: Optional[str]) -> str:
    from aria_core.db.user_places import owner_user_id
    return str(user_id).strip() if user_id and str(user_id).strip() else owner_user_id()


def _is_owner(user_id: str) -> bool:
    from aria_core.db.user_places import owner_user_id
    return user_id == owner_user_id()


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


def save_home_location(location: HomeLocation, user_id: Optional[str] = None) -> None:
    from aria_core.db.user_places import save_home
    save_home(_user(user_id), address=location.address, lat=location.lat, lon=location.lon,
              nx=location.nx, ny=location.ny)


def load_home_location(user_id: Optional[str] = None) -> Optional[HomeLocation]:
    from aria_core.db.user_places import get_home
    try:
        row = get_home(_user(user_id))
    except Exception:
        return None
    if not row:
        return None
    return HomeLocation(
        address=str(row.get("address") or "").strip(),
        lat=float(row.get("lat") or 0.0),
        lon=float(row.get("lon") or 0.0),
        nx=int(row.get("nx") or 0),
        ny=int(row.get("ny") or 0),
    )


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
    user_id: Optional[str] = None,
) -> Optional[HomeLocation]:
    if address and address.strip():
        resolved = resolve_address_to_location(address)
        if resolved:
            return resolved

    user = _user(user_id)
    if use_saved_home:
        saved = load_home_location(user)
        if saved and saved.address:
            return saved

    if not _is_owner(user):
        # 환경 변수의 집 주소는 소유자 것이다. 다른 사용자에게 알려 주지 않는다.
        return None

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


def set_home_from_address(address: str, user_id: Optional[str] = None) -> str:
    """주소를 집 기준 위치로 저장하고 결과 메시지를 반환한다."""
    cleaned_address = _clean_address_text(address)
    if not cleaned_address:
        return "집 주소를 제대로 이해하지 못했어요. '우리 집은 부천시 ○○동'처럼 말해 줄래요?"

    location = resolve_address_to_location(cleaned_address)
    if not location:
        return "말씀해 주신 주소를 지도에서 못 찾겠어요. 조금 더 구체적으로 말해 줄래요?"

    save_home_location(location, user_id)
    return (
        f"집 위치를 '{location.address}'로 저장해 뒀어요. "
        f"위도는 {location.lat:.5f}, 경도는 {location.lon:.5f}이고, "
        f"기상청 격자는 nx={location.nx}, ny={location.ny}예요."
    )


def get_current_home_location(user_id: Optional[str] = None) -> Optional[HomeLocation]:
    return resolve_reference_location(None, use_saved_home=True, user_id=user_id)


def get_current_home_address(user_id: Optional[str] = None) -> str:
    location = get_current_home_location(user_id)
    if location and location.address:
        return location.address
    return (HOME_ADDRESS or "").strip() if _is_owner(_user(user_id)) else ""


def get_current_grid(user_id: Optional[str] = None) -> Optional[Tuple[int, int]]:
    location = get_current_home_location(user_id)
    if not location or not location.nx or not location.ny:
        return None
    return location.nx, location.ny


def get_current_home_latlon(user_id: Optional[str] = None) -> Optional[Tuple[float, float]]:
    location = get_current_home_location(user_id)
    if not location:
        return None
    if not location.lat and not location.lon:
        return None
    return location.lat, location.lon


def describe_current_home_location(user_id: Optional[str] = None) -> Optional[str]:
    location = get_current_home_location(user_id)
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
