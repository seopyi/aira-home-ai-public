"""Runtime path and environment helpers shared by server and desktop code."""

from __future__ import annotations

import os
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def pc_assistant_home() -> Path:
    configured = os.getenv("ARIA_PC_ASSISTANT_HOME", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return PROJECT_ROOT / "apps" / "pc-assistant"


def env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def data_dir() -> Path:
    override = os.getenv("ARIA_DATA_DIR", "").strip()
    if override:
        path = Path(override).expanduser().resolve()
    else:
        path = pc_assistant_home() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def env_paths() -> list[Path]:
    # Match the desktop precedence so a native server and web client resolve
    # the same existing settings and storage. Process environment wins.
    base = pc_assistant_home()
    return list(dict.fromkeys([base / ".env", base / ".env.local", PROJECT_ROOT / ".env", PROJECT_ROOT / ".env.local"]))


def load_runtime_env() -> None:
    from dotenv import load_dotenv

    for path in env_paths():
        load_dotenv(path, override=False)
    from .ai_policy import enforce_free_environment
    enforce_free_environment()
