"""
사용자 커스텀 프로필 - AI 이름, 말투, 사용자 호칭 등 영구 저장

저장 위치: data/user_profile.json

사용 예시 (음성 명령):
    "앞으로 넌 알파야"                    → ai_name = "알파"
    "나를 민준이라고 불러줘"              → user_name = "민준"
    "반말로 해줘"                         → speech_style = "casual"
    "존댓말로 해줘"                       → speech_style = "formal"
    "앞으로 답변은 짧게 해줘"            → custom_instructions 추가
    "아까 추가한 지시사항 취소해줘"      → custom_instructions 제거

설정은 GPT 시스템 프롬프트에 실시간 반영됨.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Optional

from aria_core.runtime_config import data_dir

logger = logging.getLogger("user_profile")

PROFILE_PATH = data_dir() / "user_profile.json"

# ── 기본값 ──────────────────────────────────────────────────────────────────
_DEFAULTS: dict = {
    "ai_name": "아리아",
    "user_name": None,          # 사용자 호칭 (None = 설정 안 됨)
    "speech_style": os.getenv("ARIA_DEFAULT_SPEECH_STYLE", "formal"),   # "formal" | "casual"
    "custom_instructions": [],  # 추가 지시사항 목록
}


# ── 로드/저장 ─────────────────────────────────────────────────────────────────

def _load() -> dict:
    """프로필 파일 로드. 없으면 기본값 반환."""
    if not PROFILE_PATH.exists():
        return dict(_DEFAULTS)
    try:
        with open(PROFILE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        # 기본값에 없는 키가 추가됐을 경우 병합
        merged = dict(_DEFAULTS)
        merged.update(data)
        return merged
    except Exception:
        logger.exception("프로필 로드 실패 → 기본값 사용")
        return dict(_DEFAULTS)


def _save(profile: dict) -> None:
    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(PROFILE_PATH, "w", encoding="utf-8") as f:
        json.dump(profile, f, ensure_ascii=False, indent=2)


# ── 공개 API ─────────────────────────────────────────────────────────────────

def get_profile() -> dict:
    """현재 프로필 전체 반환"""
    return _load()


def update_preference(key: str, value: str) -> str:
    """
    GPT tool 호출 시 사용.

    key 종류:
        ai_name           → AI 이름 변경
        user_name         → 사용자 호칭 변경
        speech_style      → "formal" | "casual"
        add_instruction   → custom_instructions 에 항목 추가
        remove_instruction→ custom_instructions 에서 항목 제거 (부분 매칭)

    반환: 변경 내용 설명 문자열 (GPT가 그대로 사용자에게 전달)
    """
    profile = _load()

    if key == "ai_name":
        old = profile["ai_name"]
        profile["ai_name"] = value.strip()
        _save(profile)
        logger.info("ai_name: %r → %r", old, value)
        return f"이제부터 '{value}'(으)로 불러드릴게요!"

    elif key == "user_name":
        old = profile.get("user_name")
        profile["user_name"] = value.strip()
        _save(profile)
        logger.info("user_name: %r → %r", old, value)
        return f"알겠어요. 앞으로 '{value}'(이)라고 부를게요!"

    elif key == "speech_style":
        style = value.strip().lower()
        if style not in ("formal", "casual"):
            return "말투는 'formal'(존댓말) 또는 'casual'(반말)만 지원해요."
        profile["speech_style"] = style
        _save(profile)
        style_name = "반말" if style == "casual" else "존댓말"
        logger.info("speech_style: %r", style)
        return f"알겠어요! 앞으로 {style_name}로 할게{'요' if style == 'formal' else ''}."

    elif key == "add_instruction":
        instr = value.strip()
        if instr not in profile["custom_instructions"]:
            profile["custom_instructions"].append(instr)
            _save(profile)
        logger.info("add_instruction: %r", instr)
        return f"알겠어요. '{instr}' 규칙을 추가했어요."

    elif key == "remove_instruction":
        query = value.strip().lower()
        before = len(profile["custom_instructions"])
        profile["custom_instructions"] = [
            i for i in profile["custom_instructions"]
            if query not in i.lower()
        ]
        _save(profile)
        removed = before - len(profile["custom_instructions"])
        logger.info("remove_instruction: query=%r, removed=%d", query, removed)
        if removed:
            return f"관련 지시사항 {removed}개를 제거했어요."
        return "해당하는 지시사항을 찾지 못했어요."

    else:
        return f"'{key}'는 지원하지 않는 설정이에요."


def build_profile_prompt() -> str:
    """
    현재 프로필을 GPT 시스템 프롬프트 추가 블록으로 변환.
    SYSTEM_PROMPT 뒤에 이어붙여 사용.
    """
    p = _load()
    lines: list[str] = ["\n\n── 사용자 커스텀 설정 (최우선 적용) ──"]

    ai_name = p.get("ai_name") or "아리아"
    lines.append(f"당신의 이름은 '{ai_name}'입니다. 자기소개나 이름 물을 때 반드시 이 이름을 사용하세요.")

    user_name = p.get("user_name")
    if user_name:
        lines.append(f"사용자를 '{user_name}'(이)라고 불러주세요.")

    style = p.get("speech_style", "formal")
    if style == "casual":
        lines.append(
            "말투: 반말 사용. '~해', '~야', '~지', '~잖아' 형식으로 편하게 대화해. "
            "존댓말 절대 사용 금지."
        )
    else:
        lines.append("말투: 편안한 존댓말 (~해요, ~예요, ~죠) 유지.")

    instructions = p.get("custom_instructions", [])
    if instructions:
        lines.append("추가 지시사항 (반드시 따를 것):")
        for instr in instructions:
            lines.append(f"  - {instr}")

    # 생활 패턴 컨텍스트 (ARIA가 저장한 데이터 기반, 참고용)
    try:
        from db.user_patterns import format_habits_context
        habits = format_habits_context()
        if habits:
            lines.append(habits)
    except Exception:
        pass

    return "\n".join(lines)


def profile_summary() -> str:
    """현재 설정 요약 (사용자에게 보여줄 텍스트)"""
    p = _load()
    ai_name = p.get("ai_name") or "아리아"
    user_name = p.get("user_name") or "설정 안 됨"
    style = "반말" if p.get("speech_style") == "casual" else "존댓말"
    instrs = p.get("custom_instructions", [])

    lines = [
        f"AI 이름: {ai_name}",
        f"내 호칭: {user_name}",
        f"말투: {style}",
    ]
    if instrs:
        lines.append("추가 규칙: " + " / ".join(instrs))
    return " | ".join(lines)
