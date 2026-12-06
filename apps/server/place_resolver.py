from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher
from typing import Any


from aria_core.db import user_places
from aria_core.location import HomeLocation, normalize_place_alias, search_place_candidates

AUTO_SELECT_SCORE = 74.0
AUTO_SELECT_GAP = 12.0
STRONG_AUTO_SELECT_SCORE = 88.0


@dataclass
class ResolvedPlace:
    name: str
    address: str
    lat: float
    lon: float
    category: str = ""
    source: str = ""
    distance_m: int | None = None
    score: float = 0.0
    confidence: float = 0.0
    alias: str = ""
    reasons: list[str] | None = None

    @property
    def label(self) -> str:
        return self.name or self.address

    def to_location(self) -> HomeLocation:
        return HomeLocation(address=self.label, lat=self.lat, lon=self.lon, nx=0, ny=0)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_normalize = normalize_place_alias


def _region_tokens(text: str) -> set[str]:
    tokens = set()
    for token in re.findall(r"[가-힣A-Za-z0-9]+", text or ""):
        if len(token) >= 2 and re.search(r"(시|군|구|동|읍|면|역|점|본점)$", token):
            tokens.add(token)
    return tokens


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> int:
    earth_m = 6371008.8
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return int(earth_m * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)))


def _memory_records(user_id: str) -> list[dict[str, Any]]:
    """이 사용자가 기억시킨 장소만 (사용자별 DB, aria_core/db/user_places.py)."""
    try:
        return user_places.list_places(user_id)
    except Exception:
        return []


def remember_place(user_id: str, alias: str, place: ResolvedPlace) -> None:
    alias_key = _normalize(alias)
    if not alias_key or not place.label:
        return
    user_places.upsert_place(user_id, alias_key, {
        "alias": alias,
        "name": place.name,
        "address": place.address,
        "lat": place.lat,
        "lon": place.lon,
        "category": place.category,
        "source": "auto_resolved",
    })


def _memory_candidates(query: str, user_id: str) -> list[dict[str, Any]]:
    normalized_query = _normalize(query)
    candidates: list[dict[str, Any]] = []
    for record in _memory_records(user_id):
        alias = str(record.get("alias") or "")
        name = str(record.get("name") or "")
        if not alias and not name:
            continue
        normalized_alias = _normalize(alias)
        normalized_name = _normalize(name)
        if (
            normalized_query == normalized_alias
            or normalized_query == normalized_name
            or normalized_query in normalized_alias
            or normalized_query in normalized_name
            or normalized_alias in normalized_query
        ):
            try:
                candidates.append({
                    "name": name or alias,
                    "address": str(record.get("address") or ""),
                    "lat": float(record.get("lat")),
                    "lon": float(record.get("lon")),
                    "category": str(record.get("category") or ""),
                    "source": "memory",
                    "distance_m": None,
                    "alias": alias,
                    "use_count": int(record.get("use_count") or 0),
                })
            except Exception:
                continue
    return candidates


def _score_candidate(
    query: str,
    candidate: dict[str, Any],
    *,
    origin: HomeLocation | None,
    total_candidates: int,
) -> ResolvedPlace:
    name = str(candidate.get("name") or "").strip()
    address = str(candidate.get("address") or "").strip()
    category = str(candidate.get("category") or "").strip()
    source = str(candidate.get("source") or "").strip()
    alias = str(candidate.get("alias") or "").strip()
    lat = float(candidate.get("lat") or 0.0)
    lon = float(candidate.get("lon") or 0.0)
    distance = candidate.get("distance_m")
    if distance is None and origin and origin.lat and origin.lon:
        distance = _distance_m(float(origin.lat), float(origin.lon), lat, lon)

    normalized_query = _normalize(query)
    normalized_name = _normalize(name)
    normalized_address = _normalize(address)
    searchable = f"{normalized_name}{normalized_address}"

    reasons: list[str] = []
    score = 0.0
    similarity = SequenceMatcher(None, normalized_query, normalized_name).ratio() if normalized_name else 0.0
    score += similarity * 38.0
    if normalized_query and normalized_query == normalized_name:
        score += 28.0
        reasons.append("exact_name")
    elif normalized_query and normalized_query in searchable:
        score += 22.0
        reasons.append("name_contains_query")
        if query.strip().endswith("역"):
            score += 12.0
            reasons.append("station_name_match")
    elif normalized_name and normalized_name in normalized_query:
        score += 14.0
        reasons.append("query_contains_name")

    region_hits = _region_tokens(query) & _region_tokens(f"{name} {address}")
    if region_hits:
        score += 12.0
        reasons.append("region_hint")

    if source == "memory":
        score += 24.0 + min(float(candidate.get("use_count") or 0) * 2.0, 10.0)
        reasons.append("remembered_alias")
    elif source in {"kakao_keyword", "kakao_keyword_near"}:
        score += 7.0
    elif source == "kakao_address":
        score += 5.0

    if distance is not None:
        distance_i = int(distance)
        if distance_i <= 3000:
            score += 18.0
            reasons.append("very_near_home")
        elif distance_i <= 10000:
            score += 14.0
            reasons.append("near_home")
        elif distance_i <= 30000:
            score += 8.0
            reasons.append("same_area")
        elif distance_i > 100000:
            score -= 8.0
            reasons.append("far_away")
    else:
        distance_i = None

    if total_candidates == 1:
        score += 5.0
        reasons.append("single_candidate")

    score = max(0.0, min(score, 100.0))
    return ResolvedPlace(
        name=name,
        address=address,
        lat=lat,
        lon=lon,
        category=category,
        source=source,
        distance_m=distance_i,
        score=round(score, 2),
        confidence=round(score / 100.0, 3),
        alias=alias,
        reasons=reasons,
    )


def resolve_place(
    query: str,
    *,
    user_id: str = "default",
    origin: HomeLocation | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    query = (query or "").strip()
    if not query:
        return {"status": "not_found", "query": query, "candidates": []}

    near_lat = float(origin.lat) if origin and origin.lat else None
    near_lon = float(origin.lon) if origin and origin.lon else None

    raw_candidates = _memory_candidates(query, user_id)
    raw_candidates.extend(
        search_place_candidates(
            query,
            near_lat=near_lat,
            near_lon=near_lon,
            limit=max(limit * 2, 8),
        )
    )

    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for candidate in raw_candidates:
        key = f"{candidate.get('name')}:{float(candidate.get('lat') or 0):.6f}:{float(candidate.get('lon') or 0):.6f}"
        if key in seen:
            continue
        seen.add(key)
        deduped.append(candidate)

    if not deduped:
        return {"status": "not_found", "query": query, "candidates": []}

    scored = [
        _score_candidate(query, candidate, origin=origin, total_candidates=len(deduped))
        for candidate in deduped
    ]
    scored.sort(key=lambda item: item.score, reverse=True)
    top = scored[0]
    second_score = scored[1].score if len(scored) > 1 else 0.0
    gap = top.score - second_score

    status = "needs_confirmation"
    top_name_starts_query = _normalize(str(top.name or "")).startswith(_normalize(query))
    if (
        top.score >= STRONG_AUTO_SELECT_SCORE
        or (top.score >= 84.0 and top_name_starts_query)
        or (top.score >= AUTO_SELECT_SCORE and gap >= AUTO_SELECT_GAP)
    ):
        status = "resolved"
        remember_place(user_id, query, top)

    return {
        "status": status,
        "query": query,
        "selected": top.to_dict() if status == "resolved" else None,
        "candidates": [candidate.to_dict() for candidate in scored[:limit]],
        "confidence": top.confidence,
        "score_gap": round(gap, 2),
    }
