"""Explicit, retryable registration through the running server's validated API."""
import argparse
import json
from pathlib import Path
import sys
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aria_core.content.lifestyle_reset import reset_practices, revise_period_description


def install(base_url: str, user_id: str, apply: bool = False) -> dict:
    with urlopen(base_url.rstrip('/') + '/api/goals?' + urlencode({"user_id": user_id, "status": "", "include_archived": "true"}), timeout=10) as response:
        existing = {row.get("source_ref"): row for row in json.load(response) if row.get("source") == "api"}
    created, preserved = [], []
    for body in reset_practices(user_id):
        if body["source_ref"] in existing:
            preserved.append(body["title"])
            continue  # Re-running must not overwrite edits made on the phone.
        if apply:
            request = Request(base_url.rstrip('/') + '/api/goals', method='POST',
                              data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
            with urlopen(request, timeout=10) as response:
                row = json.load(response)
                assert row["user_id"] == user_id and row["description"] == body["description"]
        created.append(body["title"])
    return {"applied": apply, "user_id": user_id, "created" if apply else "to_create": created, "existing_preserved": preserved}


def revise_period(base_url: str, user_id: str, apply: bool = False) -> dict:
    """Move the existing plan, preserving IDs, records and other mobile edits."""
    base_url = base_url.rstrip('/')
    query = urlencode({"user_id": user_id, "status": "", "include_archived": "true"})
    with urlopen(base_url + '/api/goals?' + query, timeout=10) as response:
        rows = json.load(response)
    desired = reset_practices(user_id)
    existing = {}
    for body in desired:
        matches = [row for row in rows if row.get("source") == "api" and row.get("source_ref") == body["source_ref"]]
        if len(matches) != 1:
            raise ValueError("기간을 바꿀 기존 실천을 하나로 확인할 수 없어요: " + body["title"])
        existing[body["source_ref"]] = matches[0]
    updated, preserved = [], []
    for body in desired:
        row = existing[body["source_ref"]]
        changes = {key: body[key] for key in ("starts_on", "ends_on") if row.get(key) != body[key]}
        description = revise_period_description(row["source_ref"], row.get("description") or "")
        if description != (row.get("description") or ""):
            changes["description"] = description
        if not changes:
            preserved.append(row["title"])
            continue
        if apply:
            url = base_url + '/api/goals/' + quote(row["id"], safe='') + '?' + urlencode({"user_id": user_id})
            request = Request(url, method='PATCH', data=json.dumps(changes).encode(), headers={"Content-Type": "application/json"})
            with urlopen(request, timeout=10) as response:
                result = json.load(response)
            if result.get("id") != row["id"] or any(result.get(key) != value for key, value in changes.items()):
                raise RuntimeError("저장 결과를 확인하지 못했어요: " + row["title"])
        updated.append({"id": row["id"], "title": row["title"], "fields": sorted(changes)})
    return {"applied": apply, "user_id": user_id, "updated" if apply else "to_update": updated, "unchanged": preserved}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--server', default='http://127.0.0.1:8000')
    parser.add_argument('--user', default='default')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--revise-period', action='store_true', help='기존 실천의 기간과 알려진 날짜 설명만 변경')
    args = parser.parse_args()
    action = revise_period if args.revise_period else install
    print(json.dumps(action(args.server, args.user, args.apply), ensure_ascii=False, indent=2))
