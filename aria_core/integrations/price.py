"""
최저가 조회 — 네이버 쇼핑 검색 API (공식, 무료).

발급 (5분, 무료):
  1. https://developers.naver.com/apps → 애플리케이션 등록
  2. '검색' API 선택 → Client ID/Secret 발급
  3. .env에 추가:
       NAVER_CLIENT_ID=...
       NAVER_CLIENT_SECRET=...

일 25,000회 무료 — 개인 사용엔 사실상 무제한.
쿠팡을 포함한 자동 '주문'은 공식 API가 없어 지원하지 않는다 (약관/결제 리스크).
"""
from __future__ import annotations

# Canonical integration shared by server and desktop adapters.

import json
import logging
import os
import re
import urllib.parse
import urllib.request

logger = logging.getLogger("price_checker")

_API_URL = "https://openapi.naver.com/v1/search/shop.json"


def is_configured() -> bool:
    return bool(
        os.getenv("NAVER_CLIENT_ID", "").strip()
        and os.getenv("NAVER_CLIENT_SECRET", "").strip()
    )


def get_lowest_price(query: str) -> dict | None:
    """
    상품 검색 → 최저가 항목 반환.
    {"title", "price", "mall", "link"} / 실패·미설정 시 None.
    """
    query = (query or "").strip()
    if not query or not is_configured():
        return None

    try:
        url = _API_URL + "?" + urllib.parse.urlencode({
            "query": query,
            "display": 8,
            "sort": "sim",  # 유사도순에서 최저가 선택 (asc는 액세서리 오염이 심함)
        })
        req = urllib.request.Request(url, headers={
            "X-Naver-Client-Id": os.getenv("NAVER_CLIENT_ID", "").strip(),
            "X-Naver-Client-Secret": os.getenv("NAVER_CLIENT_SECRET", "").strip(),
        })
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        logger.warning("네이버 쇼핑 검색 실패: %s", e)
        return None

    items = data.get("items") or []
    priced = [
        i for i in items
        if str(i.get("lprice", "")).isdigit() and int(i["lprice"]) > 0
    ]
    if not priced:
        return None

    best = min(priced, key=lambda i: int(i["lprice"]))
    title = re.sub(r"<[^>]+>", "", str(best.get("title") or "")).strip()
    return {
        "title": title,
        "price": int(best["lprice"]),
        "mall": str(best.get("mallName") or "").strip(),
        "link": str(best.get("link") or "").strip(),
    }
