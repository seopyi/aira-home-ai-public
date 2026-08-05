"""
Q&A 시맨틱 캐시 — 임베딩 기반.

GPT가 답변한 내용을 벡터로 저장하고, 의미가 유사한 질문이 오면
GPT 없이 캐시 답변을 반환한다.

유사도 판단: sentence-transformers 코사인 유사도
  - 미설치 시 TF-IDF로 자동 fallback (기존 동작 유지)

시간에 민감한 질문(날씨, 현재 시간, 일정 조회)은 캐시 제외.
"""
from __future__ import annotations

import re
import uuid
import logging
from datetime import datetime
from typing import Optional

import numpy as np

from aria_core.db.connection import get_conn, Q, fetchall

logger = logging.getLogger("qa_cache")

# 임베딩 유사도 임계값
_EMBED_THRESHOLD = 0.80
# fallback TF-IDF 임계값 (sentence-transformers 미설치 시)
_TFIDF_THRESHOLD = 0.82

# 캐싱 금지 패턴 — 실시간/개인 데이터
_NO_CACHE = re.compile(
    r"날씨|기온|오늘\s*일정|내일\s*일정|이번주\s*일정|다음주\s*일정"
    r"|지금\s*몇\s*시|현재\s*시간|주가|환율|오늘\s*뭐|오늘\s*바빠"
)

# 싱글턴 — 모델을 한 번만 로드
_encoder = None


def _get_encoder():
    global _encoder
    if _encoder is not None:
        return _encoder
    try:
        from sentence_transformers import SentenceTransformer
        _encoder = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
        logger.info("sentence-transformers 모델 로드 완료")
    except ImportError:
        logger.warning("sentence-transformers 미설치 → TF-IDF fallback (pip install sentence-transformers)")
    except Exception:
        logger.exception("sentence-transformers 로드 실패")
    return _encoder


def _embed(text: str) -> Optional[np.ndarray]:
    enc = _get_encoder()
    if enc is None:
        return None
    try:
        vec = enc.encode(text, normalize_embeddings=True)
        return np.asarray(vec, dtype=np.float32)
    except Exception:
        logger.exception("임베딩 실패")
        return None


def _vec_to_blob(vec: np.ndarray) -> bytes:
    return vec.astype(np.float32).tobytes()


def _blob_to_vec(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=np.float32)


def _is_cacheable(text: str) -> bool:
    return not bool(_NO_CACHE.search(text))


def _ensure_table() -> None:
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(Q("""
        CREATE TABLE IF NOT EXISTS qa_cache (
            id          TEXT PRIMARY KEY,
            question    TEXT NOT NULL,
            answer      TEXT NOT NULL,
            category    TEXT DEFAULT 'general',
            embedding   BLOB,
            hit_count   INTEGER DEFAULT 0,
            created_at  TEXT NOT NULL,
            last_hit_at TEXT
        )
    """))
    # 기존 테이블에 embedding 컬럼이 없으면 추가 (마이그레이션)
    try:
        cur.execute(Q("ALTER TABLE qa_cache ADD COLUMN embedding BLOB"))
    except Exception:
        pass  # 이미 있으면 무시
    conn.commit()
    conn.close()


# ── 공개 API ──────────────────────────────────────────────────────────────────

def save_qa(question: str, answer: str, category: str = "general") -> None:
    """GPT 답변과 그 임베딩을 캐시에 저장한다."""
    if not _is_cacheable(question) or not question.strip() or not answer.strip():
        return
    _ensure_table()

    embedding_blob: Optional[bytes] = None
    vec = _embed(question)
    if vec is not None:
        embedding_blob = _vec_to_blob(vec)

    conn = get_conn()
    conn.cursor().execute(
        Q("""
            INSERT OR IGNORE INTO qa_cache
                (id, question, answer, category, embedding, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """),
        (str(uuid.uuid4()), question.strip(), answer.strip(),
         category, embedding_blob, datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()
    logger.debug("QA 캐시 저장: %r", question[:60])


def find_cached(question: str) -> Optional[str]:
    """
    의미가 유사한 기존 질문을 찾아 답변을 반환한다.
    없거나 유사도 미달이면 None.
    """
    if not _is_cacheable(question):
        return None

    _ensure_table()
    conn = get_conn()
    rows = fetchall(conn.cursor().execute(
        Q("SELECT id, question, answer, embedding FROM qa_cache")
    ))
    conn.close()

    if not rows:
        return None

    # ── 임베딩 기반 유사도 ────────────────────────────────────────────────
    query_vec = _embed(question)
    if query_vec is not None:
        best_id, best_answer, best_score = None, None, 0.0
        for row in rows:
            if not row.get("embedding"):
                continue
            stored_vec = _blob_to_vec(row["embedding"])
            # 이미 normalize_embeddings=True 로 저장했으므로 dot = cosine sim
            score = float(np.dot(query_vec, stored_vec))
            if score > best_score:
                best_score = score
                best_id = row["id"]
                best_answer = row["answer"]

        if best_score >= _EMBED_THRESHOLD and best_id:
            _record_hit(best_id)
            logger.info("QA 캐시 히트 (임베딩 %.3f): %r", best_score, question[:60])
            return best_answer

    # ── TF-IDF fallback (sentence-transformers 없거나 embedding 없는 구행) ──
    return _find_cached_tfidf(question, rows)


def _find_cached_tfidf(question: str, rows: list[dict]) -> Optional[str]:
    """sentence-transformers 없을 때 TF-IDF 코사인 유사도로 검색."""
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
    except ImportError:
        return None

    stored = [r["question"] for r in rows]
    corpus = stored + [question]
    try:
        vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), min_df=1)
        tfidf = vec.fit_transform(corpus)
        sims = cosine_similarity(tfidf[-1:], tfidf[:-1])[0]
        best_idx = int(np.argmax(sims))
        best_score = float(sims[best_idx])
    except Exception:
        return None

    if best_score < _TFIDF_THRESHOLD:
        return None

    hit = rows[best_idx]
    _record_hit(hit["id"])
    logger.info("QA 캐시 히트 (TF-IDF %.3f): %r", best_score, question[:60])
    return hit["answer"]


def _record_hit(row_id: str) -> None:
    try:
        conn = get_conn()
        conn.cursor().execute(
            Q("UPDATE qa_cache SET hit_count = hit_count + 1, last_hit_at = ? WHERE id = ?"),
            (datetime.now().isoformat(), row_id),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass


def backfill_embeddings() -> int:
    """
    embedding 컬럼이 비어있는 기존 행에 임베딩을 채워 넣는다.
    서버 시작 시 한 번 호출하면 구 캐시도 시맨틱 검색 대상이 됨.
    반환값: 업데이트된 행 수.
    """
    _ensure_table()
    conn = get_conn()
    rows = fetchall(conn.cursor().execute(
        Q("SELECT id, question FROM qa_cache WHERE embedding IS NULL")
    ))
    conn.close()

    updated = 0
    for row in rows:
        vec = _embed(row["question"])
        if vec is None:
            continue
        try:
            conn = get_conn()
            conn.cursor().execute(
                Q("UPDATE qa_cache SET embedding = ? WHERE id = ?"),
                (_vec_to_blob(vec), row["id"]),
            )
            conn.commit()
            conn.close()
            updated += 1
        except Exception:
            pass

    if updated:
        logger.info("QA 캐시 임베딩 백필 완료: %d건", updated)
    return updated


def list_top(limit: int = 20) -> list[dict]:
    """캐시 히트 순 상위 항목 반환 (관리용)."""
    _ensure_table()
    conn = get_conn()
    rows = fetchall(conn.cursor().execute(
        Q("""
            SELECT question, answer, hit_count, created_at
            FROM qa_cache ORDER BY hit_count DESC LIMIT ?
        """),
        [limit],
    ))
    conn.close()
    return rows
