"""
NLP 모델 학습 및 저장.

사용법:
  python -m apps.server.nlp.model_trainer          # 기본 학습
  python -m apps.server.nlp.model_trainer --eval   # 평가 포함
"""
from __future__ import annotations

import argparse
import pickle
from pathlib import Path

from .training_data import get_augmented_data

MODEL_PATH = Path(__file__).parent / "model.pkl"


def _load_training_dependencies():
    try:
        from sklearn.naive_bayes import MultinomialNB
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.pipeline import Pipeline
        from sklearn.model_selection import cross_val_score
        import numpy as np
    except ImportError as exc:
        raise RuntimeError(
            "NLP 학습 기능을 쓰려면 scikit-learn과 numpy가 필요해요. "
            "서버 기본 실행과 규칙 기반 NLP에는 필요 없습니다."
        ) from exc
    return MultinomialNB, TfidfVectorizer, Pipeline, cross_val_score, np


def train(evaluate: bool = False) -> dict:
    """
    학습 데이터로 Naive Bayes 모델을 학습하고 저장한다.

    Returns:
        {"ok": True, "samples": N, "classes": [...], "cv_score": 0.95}
    """
    MultinomialNB, TfidfVectorizer, Pipeline, cross_val_score, np = _load_training_dependencies()

    data = get_augmented_data()
    X = [text for text, _ in data]
    y = [intent for _, intent in data]

    model = Pipeline([
        ("tfidf", TfidfVectorizer(
            analyzer="char_wb",
            ngram_range=(2, 4),
            min_df=1,
            sublinear_tf=True,
        )),
        ("clf", MultinomialNB(alpha=0.3)),
    ])

    result: dict = {
        "ok": True,
        "samples": len(X),
        "classes": list(set(y)),
    }

    if evaluate:
        scores = cross_val_score(model, X, y, cv=5, scoring="accuracy")
        result["cv_score"] = float(np.mean(scores))
        result["cv_std"] = float(np.std(scores))
        print(f"[NLP] Cross-validation accuracy: {result['cv_score']:.3f} ± {result['cv_std']:.3f}")

    model.fit(X, y)

    with open(MODEL_PATH, "wb") as f:
        pickle.dump(model, f)

    print(f"[NLP] Model saved → {MODEL_PATH} ({len(X)} samples, {len(set(y))} intents)")
    return result


def add_sample(text: str, intent: str) -> None:
    """
    GPT가 처리한 케이스를 학습 데이터에 자동으로 추가한다.
    training_data.py 파일을 직접 수정한다.
    """
    training_file = Path(__file__).parent / "training_data.py"
    content = training_file.read_text(encoding="utf-8")

    new_line = f'    ("{text}",{" " * max(1, 40 - len(text))}Intent.{intent.upper()}),\n'

    insert_marker = "    # ── query (일반 조회)"
    if new_line.strip() not in content and insert_marker in content:
        content = content.replace(insert_marker, new_line + "    " + insert_marker.strip())
        training_file.write_text(content, encoding="utf-8")
        print(f"[NLP] Added sample: '{text}' → {intent}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--eval", action="store_true", help="Run cross-validation")
    args = parser.parse_args()
    train(evaluate=args.eval)
