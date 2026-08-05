"""
시맨틱 기억 검색 — 로컬 임베딩 기반, API 비용 0원.

현재 대화와 '관련 있는' 기억만 골라 GPT 프롬프트에 주입한다.
(기존: 최근 15개 무조건 주입 → 변경: 관련 top-k만 주입 = 토큰 절약 + 정확도 향상)

임베딩 백엔드 자동 선택:
  1. sentence-transformers (intfloat/multilingual-e5-small, ~120M) — 설치돼 있으면
     pip install sentence-transformers   # torch 포함 ~2GB, N100/맥미니 CPU로 충분
  2. 해시 문자 n-gram 코사인 — 의존성 0, 폴백 (품질은 낮지만 짧은 한국어 사실엔 쓸만함)

임베딩은 memory_embeddings 테이블에 캐시 — 기억당 1회만 계산.
환경변수:
  MEMORY_EMBED_BACKEND = auto | e5 | ngram
  MEMORY_EMBED_MODEL   = intfloat/multilingual-e5-small
  MEMORY_MIN_SIM       = 백엔드별 기본값 재정의 (e5: 0.80, ngram: 0.12)
"""
from __future__ import annotations

import hashlib
import logging
import os

import numpy as np

from aria_core.db.connection import Q, fetchall, get_conn

logger = logging.getLogger("memory_search")

_BACKEND: tuple[str, object] | None = None
_NGRAM_DIM = 512
_TABLE_READY = False


# ─────────────────────────────────────────────
# 임베딩 백엔드
# ─────────────────────────────────────────────

def _load_backend() -> tuple[str, object]:
    global _BACKEND
    if _BACKEND is not None:
        return _BACKEND

    preferred = os.getenv("MEMORY_EMBED_BACKEND", "auto").strip().lower()
    if preferred in ("auto", "e5"):
        try:
            from sentence_transformers import SentenceTransformer
            model_name = os.getenv("MEMORY_EMBED_MODEL", "intfloat/multilingual-e5-small")
            logger.info("임베딩 모델 로딩: %s", model_name)
            model = SentenceTransformer(model_name)
            _BACKEND = ("e5", model)
            return _BACKEND
        except Exception as e:
            if preferred == "e5":
                logger.warning("e5 백엔드 로드 실패 → ngram 폴백: %s", e)

    _BACKEND = ("ngram", None)
    logger.info("임베딩 백엔드: 해시 n-gram (sentence-transformers 미설치)")
    return _BACKEND


def _ngram_vector(text: str) -> np.ndarray:
    t = "".join((text or "").lower().split())
    vec = np.zeros(_NGRAM_DIM, dtype=np.float32)
    for n in (2, 3):
        for i in range(len(t) - n + 1):
            gram = t[i:i + n]
            h = int(hashlib.md5(gram.encode()).hexdigest()[:8], 16) % _NGRAM_DIM
            vec[h] += 1.0
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm > 0 else vec


def embed_text(text: str, *, is_query: bool = False) -> np.ndarray:
    """정규화된 float32 임베딩 반환."""
    backend, model = _load_backend()
    if backend == "e5":
        # e5 계열은 query:/passage: 접두사를 요구함
        prefix = "query: " if is_query else "passage: "
        vec = model.encode([prefix + (text or "")], normalize_embeddings=True)[0]  # type: ignore[union-attr]
        return np.asarray(vec, dtype=np.float32)
    return _ngram_vector(text)


# ─────────────────────────────────────────────
# 임베딩 캐시
# ─────────────────────────────────────────────

def _ensure_table() -> None:
    global _TABLE_READY
    if _TABLE_READY:
        return
    conn = get_conn()
    conn.cursor().execute(Q("""
        CREATE TABLE IF NOT EXISTS memory_embeddings (
            memory_id       TEXT PRIMARY KEY,
            backend         TEXT NOT NULL,
            mem_updated_at  TEXT,
            vector          BLOB NOT NULL
        )
    """))
    conn.commit()
    conn.close()
    _TABLE_READY = True


# ─────────────────────────────────────────────
# 검색
# ─────────────────────────────────────────────

def search_memories(
    user_id: str,
    query: str,
    top_k: int = 5,
    min_sim: float | None = None,
) -> list[dict]:
    """
    query와 의미적으로 관련 있는 활성 기억 top-k 반환 (similarity 필드 포함).
    관련 기억이 없으면 빈 리스트 — 호출부에서 최근순 폴백을 쓰면 된다.
    """
    query = (query or "").strip()
    if not query:
        return []

    _ensure_table()
    backend, _ = _load_backend()

    conn = get_conn()
    rows = fetchall(conn.cursor().execute(
        Q("SELECT id, category, key, value, updated_at FROM user_memory "
          "WHERE user_id=? AND is_active=1 ORDER BY updated_at DESC LIMIT 500"),
        [user_id],
    ))
    if not rows:
        conn.close()
        return []

    ids = [r["id"] for r in rows]
    placeholders = ",".join("?" * len(ids))
    cached = {
        c["memory_id"]: c
        for c in fetchall(conn.cursor().execute(
            Q(f"SELECT memory_id, backend, mem_updated_at, vector FROM memory_embeddings "
              f"WHERE memory_id IN ({placeholders})"),
            ids,
        ))
    }

    vectors: list[np.ndarray] = []
    to_store: list[tuple[str, str, str, bytes]] = []
    for r in rows:
        c = cached.get(r["id"])
        if c and c["backend"] == backend and c["mem_updated_at"] == r["updated_at"]:
            vec = np.frombuffer(bytes(c["vector"]), dtype=np.float32)
        else:
            vec = embed_text(f"{r['key']}: {r['value']}")
            to_store.append((r["id"], backend, r["updated_at"], vec.tobytes()))
        vectors.append(vec)

    if to_store:
        cur = conn.cursor()
        for mid, be, upd, blob in to_store:
            cur.execute(
                Q("INSERT OR REPLACE INTO memory_embeddings "
                  "(memory_id, backend, mem_updated_at, vector) VALUES (?,?,?,?)"),
                [mid, be, upd, blob],
            )
        conn.commit()
    conn.close()

    if min_sim is None:
        env_sim = os.getenv("MEMORY_MIN_SIM", "").strip()
        if env_sim:
            min_sim = float(env_sim)
        else:
            min_sim = 0.80 if backend == "e5" else 0.12

    query_vec = embed_text(query, is_query=True)
    sims = np.stack(vectors) @ query_vec

    order = np.argsort(-sims)
    results: list[dict] = []
    for idx in order[: max(top_k, 0)]:
        if float(sims[idx]) < min_sim:
            continue
        row = dict(rows[idx])
        row["similarity"] = round(float(sims[idx]), 4)
        results.append(row)
    return results
