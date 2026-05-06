"""
시맨틱 인텐트 라우터.

정규식·키워드로 못 잡는 자연어 변형을 임베딩 유사도로 잡는다.
sentence-transformers 미설치 시 graceful fallback (항상 None 반환).

사용법:
    from apps.server.nlp.semantic_router import get_router
    intent, score = get_router().route("나갈 준비 됐어 뭐 챙겨야 해")
    # → ("leave_home_checklist", 0.87)
"""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np

logger = logging.getLogger("semantic_router")

# 인텐트별 예시 문장 (다양한 표현 커버용)
_INTENT_EXAMPLES: dict[str, list[str]] = {
    "today_briefing": [
        "오늘 브리핑 해줘",
        "오늘 일정 요약해줘",
        "아침 체크해줘",
        "오늘 뭐 있어",
        "오늘 하루 정리해줘",
        "오늘 일정 알려줘",
        "지금 체크해줘",
        "아리아 브리핑",
    ],
    "leave_home_checklist": [
        "나갈 준비해줘",
        "외출 브리핑",
        "집 나가기 전에 뭐 챙겨야 해",
        "출근 준비",
        "나가는데 뭐 확인해야 해",
        "외출 전 체크해줘",
        "나가려고 하는데",
        "출발 브리핑",
    ],
    "sleep_briefing": [
        "자기 전 정리해줘",
        "취침 브리핑",
        "잠들기 전 체크",
        "오늘 하루 마무리",
        "슬슬 자려고 하는데",
        "잘 시간 됐어",
        "내일 준비해줘",
        "취침 전 확인",
    ],
    "weather_query": [
        "오늘 날씨 어때",
        "밖에 날씨 어떠냐",
        "우산 필요해",
        "비 와",
        "날씨 좀 알려줘",
        "오늘 기온이 어때",
        "덥냐 춥냐",
        "내일 날씨는",
    ],
    "memory_query": [
        "나에 대해 뭐 알아",
        "내 취향 알아",
        "나 기억하는 거 있어",
        "내 정보 뭐 있어",
        "나에 대해 기억하는 게 뭐야",
        "내 습관 알아",
        "내 정보 보여줘",
        "나에 대해 알고 있는 거",
    ],
    "memory_forget": [
        "나에 대한 기억 다 지워줘",
        "기억 초기화해줘",
        "내 정보 삭제해줘",
        "다 잊어줘",
        "나에 대해 기억하는 거 다 지워",
        "개인정보 삭제",
    ],
    "now_time": [
        "지금 몇 시야",
        "몇 시야",
        "현재 시간 알려줘",
        "시간이 어떻게 돼",
        "지금 시각이 몇 시야",
    ],
    "wake_recommend": [
        "오늘 몇 시에 일어나야 해",
        "내일 언제 깨워줘",
        "기상 시간 추천해줘",
        "몇 시에 자면 좋아",
        "알람 언제로 맞춰야 해",
        "내일 몇 시 기상",
        "깨워줘",
    ],
    "condition_check": [
        "너무 피곤해",
        "컨디션이 안 좋아",
        "기운이 없어",
        "몸이 안 좋아",
        "지쳤어",
        "힘들어",
        "잠을 못 잤어",
        "피곤한데 뭐 하면 좋아",
    ],
    "replan_day": [
        "오늘 일정 다시 짜줘",
        "일정 재조정해줘",
        "할 일 다시 정리해줘",
        "오늘 계획 바꿔줘",
        "일정 다시 맞춰줘",
        "스케줄 재배치해줘",
        "밀린 일 정리해줘",
    ],
    "event_add": [
        "내일 오후 3시에 병원 예약해줘",
        "다음 주 월요일 회의 추가해줘",
        "이번 주 금요일에 약속 잡아줘",
        "오늘 저녁 7시 친구 만남 추가",
        "3월 15일에 면접 있어",
        "다음 달 치과 예약해줘",
        "내일 미팅 일정 넣어줘",
        "스케줄에 추가해줘",
    ],
    "event_query": [
        "오늘 일정 뭐야",
        "내일 뭐 있어",
        "이번 주 스케줄 알려줘",
        "다음 주 일정 확인해줘",
        "이번 달 일정 있어",
        "오늘 약속 있어",
        "일정 확인해줘",
    ],
    "event_delete": [
        "내일 약속 취소해줘",
        "오늘 회의 지워줘",
        "병원 예약 취소",
        "금요일 일정 삭제해줘",
        "약속 취소됐어",
        "일정 없애줘",
        "미팅 취소해줘",
    ],
    "task_add": [
        "우유 사야 해",
        "청구서 내야 하는 거 기억해줘",
        "운동화 주문해야 해",
        "이거 잊지 말고 챙겨줘",
        "할 일에 추가해줘",
        "숙제 제출해야 해",
        "보고서 보내야 하는데 기억해줘",
        "오늘 해야 할 거 넣어줘",
    ],
    "task_query": [
        "할 일 뭐 있어",
        "오늘 뭐 해야 해",
        "할 일 목록 보여줘",
        "남은 할 일 알려줘",
        "체크리스트 보여줘",
        "아직 못 한 거 뭐야",
    ],
    "task_done": [
        "운동 완료했어",
        "청소 다 했어",
        "숙제 끝냈어",
        "약 샀어",
        "회의 다녀왔어",
        "처리 완료",
        "다 했어",
        "끝났어",
    ],
    "relative_alarm": [
        "30분 뒤에 알려줘",
        "1시간 후에 깨워줘",
        "20분 있다가 알람",
        "2시간 뒤 알림",
        "10분 후에 타이머",
        "잠깐 있다가 알려줘",
    ],
}

_THRESHOLD = 0.72   # 이 이하면 None 반환 (GPT로 넘김)


class SemanticRouter:
    def __init__(self) -> None:
        self._encoder = None
        # intent_name → list of normalized embedding vectors
        self._index: dict[str, np.ndarray] = {}
        self._ready = False
        self._load()

    def _load(self) -> None:
        try:
            from sentence_transformers import SentenceTransformer
            self._encoder = SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
        except ImportError:
            logger.warning("sentence-transformers 미설치 → 시맨틱 라우터 비활성")
            return
        except Exception:
            logger.exception("시맨틱 라우터 모델 로드 실패")
            return

        for intent, examples in _INTENT_EXAMPLES.items():
            vecs = self._encoder.encode(examples, normalize_embeddings=True)
            self._index[intent] = np.asarray(vecs, dtype=np.float32)

        self._ready = True
        logger.info("시맨틱 라우터 준비 완료: %d개 인텐트", len(self._index))

    def route(self, text: str) -> tuple[Optional[str], float]:
        """
        텍스트를 가장 유사한 인텐트로 매핑한다.

        Returns
        -------
        (intent_name, score)  or  (None, 0.0) if below threshold / not ready
        """
        if not self._ready or self._encoder is None:
            return None, 0.0

        try:
            query_vec = self._encoder.encode(text, normalize_embeddings=True)
            query_vec = np.asarray(query_vec, dtype=np.float32)

            best_intent: Optional[str] = None
            best_score = 0.0

            for intent, vecs in self._index.items():
                # 예시 문장 중 가장 높은 유사도
                sims = np.dot(vecs, query_vec)
                score = float(np.max(sims))
                if score > best_score:
                    best_score = score
                    best_intent = intent

            if best_score < _THRESHOLD:
                logger.debug("시맨틱 라우터 미스: best=%s score=%.3f", best_intent, best_score)
                return None, best_score

            logger.info("시맨틱 라우터 히트: %s (%.3f) ← %r", best_intent, best_score, text[:50])
            return best_intent, best_score

        except Exception:
            logger.exception("시맨틱 라우팅 오류")
            return None, 0.0


# 프로세스당 싱글턴
_router: Optional[SemanticRouter] = None


def get_router() -> SemanticRouter:
    global _router
    if _router is None:
        _router = SemanticRouter()
    return _router
