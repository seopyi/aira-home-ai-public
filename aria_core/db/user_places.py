"""사용자별 집 위치와 장소 기억.

전에는 `home_location.json`(집 하나를 모두가 공유)과 `place_memory.json`(사용자별 키가 있지만
파일 하나)에 있었다. 여러 사람이 쓰면 친구가 "우리 집은 ○○"이라고 말하는 순간 주인의 집 위치가
바뀌므로 DB 테이블 두 개로 옮겼다.

- `user_home_locations`: 사용자마다 집 하나.
- `user_places`: 사용자 + 별칭(정규화)마다 장소 하나.
- 기존 파일은 `import_legacy_files()`가 서버 시작(`init_db`) 때 가져온다. 집 파일은 소유자
  (`ARIA_OWNER_USER_ID`, 기본 `default`)의 것으로, 장소 파일은 파일 안의 사용자 키 그대로 옮긴다.
  이미 DB에 있는 값은 덮어쓰지 않으므로 여러 번 돌려도 된다. 파일은 지우지 않고 백업으로 둔다.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from aria_core.db.connection import Q, fetchall, fetchone, get_conn

DEFAULT_OWNER_USER_ID = "default"


def owner_user_id() -> str:
    return os.getenv("ARIA_OWNER_USER_ID", "").strip() or DEFAULT_OWNER_USER_ID


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _execute(sql: str, params: tuple) -> int:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q(sql), params)
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def _query(sql: str, params: tuple) -> list[dict]:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(Q(sql), params)
        return fetchall(cur)
    finally:
        conn.close()


# ── 집 위치 ──

def get_home(user_id: str) -> dict | None:
    rows = _query("SELECT address, lat, lon, nx, ny FROM user_home_locations WHERE user_id = ?", (user_id,))
    return rows[0] if rows else None


def save_home(user_id: str, *, address: str, lat: float, lon: float, nx: int, ny: int,
              overwrite: bool = True) -> bool:
    conflict = ("DO UPDATE SET address = excluded.address, lat = excluded.lat, lon = excluded.lon,"
                " nx = excluded.nx, ny = excluded.ny, updated_at = excluded.updated_at") if overwrite else "DO NOTHING"
    return _execute(
        "INSERT INTO user_home_locations (user_id, address, lat, lon, nx, ny, updated_at)"
        f" VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (user_id) {conflict}",
        (user_id, address, float(lat), float(lon), int(nx), int(ny), _now()),
    ) > 0


# ── 장소 기억 ──

def list_places(user_id: str) -> list[dict]:
    return _query(
        "SELECT alias, name, address, lat, lon, category, source, created_at, last_used_at, use_count"
        " FROM user_places WHERE user_id = ? ORDER BY last_used_at DESC",
        (user_id,),
    )


def get_place(user_id: str, alias_key: str) -> dict | None:
    rows = _query("SELECT * FROM user_places WHERE user_id = ? AND alias_key = ?", (user_id, alias_key))
    return rows[0] if rows else None


def upsert_place(user_id: str, alias_key: str, record: dict[str, Any], *, overwrite: bool = True) -> None:
    """같은 별칭이 있으면 내용을 바꾸고 사용 횟수를 1 올린다 (overwrite=False면 그대로 둔다)."""
    now = _now()
    values = (
        user_id, alias_key, str(record.get("alias") or ""), str(record.get("name") or ""),
        str(record.get("address") or ""), float(record.get("lat") or 0.0), float(record.get("lon") or 0.0),
        str(record.get("category") or ""), str(record.get("source") or "auto_resolved"),
        str(record.get("created_at") or now), str(record.get("last_used_at") or now),
        int(record.get("use_count") or 1),
    )
    conflict = (
        "DO UPDATE SET alias = excluded.alias, name = excluded.name, address = excluded.address,"
        " lat = excluded.lat, lon = excluded.lon, category = excluded.category, source = excluded.source,"
        " last_used_at = excluded.last_used_at, use_count = user_places.use_count + 1"
    ) if overwrite else "DO NOTHING"
    _execute(
        "INSERT INTO user_places (user_id, alias_key, alias, name, address, lat, lon, category, source,"
        " created_at, last_used_at, use_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
        f" ON CONFLICT (user_id, alias_key) {conflict}",
        values,
    )


# ── 기존 파일 가져오기 ──

def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    except Exception:
        return None


def import_legacy_files(home_file: Path, place_file: Path, normalize_alias) -> dict[str, int]:
    """기존 파일을 DB로 옮긴다. DB에 이미 있으면 건드리지 않는다. 옮긴 개수를 돌려준다."""
    imported = {"home": 0, "places": 0}
    home = _read_json(home_file)
    if isinstance(home, dict) and str(home.get("address") or "").strip():
        try:
            if save_home(owner_user_id(), address=str(home["address"]).strip(), lat=float(home.get("lat") or 0),
                         lon=float(home.get("lon") or 0), nx=int(home.get("nx") or 0), ny=int(home.get("ny") or 0),
                         overwrite=False):
                imported["home"] = 1
        except (TypeError, ValueError):
            pass
    places = _read_json(place_file)
    if isinstance(places, dict):
        for user_id, user_data in places.items():
            records = user_data.get("places") if isinstance(user_data, dict) else None
            for record in records if isinstance(records, list) else []:
                if not isinstance(record, dict):
                    continue
                alias_key = normalize_alias(str(record.get("alias") or ""))
                if not alias_key or get_place(str(user_id), alias_key) is not None:
                    continue
                try:
                    upsert_place(str(user_id), alias_key, record, overwrite=False)
                    imported["places"] += 1
                except (TypeError, ValueError):
                    continue
    return imported
