"""로그인·기기 등록 경로의 IP별 요청 횟수 제한 (메모리, 고정 창 + 슬라이딩).

서버는 맥미니 한 대·프로세스 하나로 돌아 메모리로 충분하다. 재시작하면 횟수가 초기화된다.
Cloudflare 터널을 거쳐 오면 모든 요청의 출발지가 127.0.0.1이므로, `CF-Connecting-IP`(Cloudflare가
실제 접속 IP로 덮어쓰는 머리글)를 먼저 본다. 터널 없이 이 Mac에서 직접 온 요청은 원래 신뢰하는 쪽이다.
"""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

from fastapi import Request
from fastapi.responses import JSONResponse


def client_ip(request: Request) -> str:
    forwarded = request.headers.get("cf-connecting-ip", "").strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"


@dataclass
class RateLimiter:
    limit: int
    window_seconds: float
    clock: Callable[[], float] = time.monotonic
    _hits: dict[str, deque] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def hit(self, key: str) -> float | None:
        """한 번 센다. 허용이면 None, 넘었으면 다시 시도할 수 있을 때까지 남은 초."""
        now = self.clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self.window_seconds:
                hits.popleft()
            if len(hits) >= self.limit:
                return max(0.0, self.window_seconds - (now - hits[0]))
            hits.append(now)
            if len(self._hits) > 10_000:  # 많은 IP로 메모리를 채우지 못하게 빈 항목을 정리한다
                for stale in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window_seconds]:
                    self._hits.pop(stale, None)
            return None

    def check(self, request: Request, bucket: str) -> JSONResponse | None:
        """넘었으면 돌려줄 429 응답, 아니면 None."""
        retry_after = self.hit(f"{bucket}:{client_ip(request)}")
        if retry_after is None:
            return None
        return JSONResponse(
            status_code=429,
            headers={"Retry-After": str(max(1, math.ceil(retry_after)))},
            content={"detail": "요청이 너무 잦아요. 잠시 뒤 다시 해 주세요.", "error": "rate_limited"},
        )

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


# 로그인·등록은 사람이 버튼을 누르는 속도면 충분하다. nonce는 로그인 한 번에 하나씩 쓰므로 조금 넉넉히.
LOGIN_LIMITER = RateLimiter(limit=10, window_seconds=5 * 60)
NONCE_LIMITER = RateLimiter(limit=30, window_seconds=5 * 60)
