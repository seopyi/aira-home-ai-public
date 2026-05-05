"""
Q&A 시맨틱 캐시.

GPT가 답변한 내용을 저장하고, 유사한 질문이 오면 GPT 호출 없이 캐시를 반환한다.
유사도 판단은 TF-IDF + 코사인 유사도로 처리 (추가 비용 없음).

시간에 민감한 질문(날씨, 현재 시간, 일정 조회)은 캐시 제외.
"""
from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Optional

from db.connection import get_conn, Q, fetchall

# 캐시 유사도 임계값 (이 이상이면 캐시 히트)
_THRESHOLD = 0.82

# 캐싱 금지 패턴 — 시간·개인 데이터는 저장 안 함
_NO_CACHE = re.compile(
    r"날씨|기온|오늘\s*일정|내일\s*일정|이번주\s*일정|다음주\s*일정"
    r"|지금\s*몇\s*시|현재\s*시간|주가|환율|오늘\s*뭐|오늘\s*바빠"
)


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
            hit_count   INTEGER DEFAULT 0,
            created_at  TEXT NOT NULL,
            last_hit_at TEXT
        )
    """))
    conn.commit()
    conn.close()


def save_qa(question: str, answer: str, category: str = "general") -> None:
    """GPT 답변을 캐시에 저장한다."""
    if not _is_cacheable(question) or not question.strip() or not answer.strip():
        return
    _ensure_table()
    conn = get_conn()
    cur = conn.cursor()
    cur.execute(
        Q("INSERT OR IGNORE INTO qa_cache (id, question, answer, category, created_at) VALUES (?, ?, ?, ?, ?)"),
        (str(uuid.uuid4()), question.strip(), answer.strip(), category, datetime.now().isoformat()),
    )
    conn.commit()
    conn.close()


def find_cached(question: str) -> Optional[str]:
    """
    유사한 기존 질문을 찾아 답변을 반환한다.
    없거나 유사도 미달이면 None.
    """
    if not _is_cacheable(question):
        return None

    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
        import numpy as np
    except ImportError:
        return None

    _ensure_table()
    conn = get_conn()
    rows = fetchall(conn.cursor().execute(Q("SELECT id, question, answer FROM qa_cache")))
    conn.close()

    if not rows:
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

    if best_score < _THRESHOLD:
        return None

    hit = rows[best_idx]
    conn = get_conn()
    conn.cursor().execute(
        Q("UPDATE qa_cache SET hit_count = hit_count + 1, last_hit_at = ? WHERE id = ?"),
        (datetime.now().isoformat(), hit["id"]),
    )
    conn.commit()
    conn.close()
    return hit["answer"]


def list_top(limit: int = 20) -> list[dict]:
    """캐시 히트 순으로 상위 항목 반환 (관리용)."""
    _ensure_table()
    conn = get_conn()
    rows = fetchall(conn.cursor().execute(
        Q("SELECT question, answer, hit_count, created_at FROM qa_cache ORDER BY hit_count DESC LIMIT ?"),
        [limit],
    ))
    conn.close()
    return rows
