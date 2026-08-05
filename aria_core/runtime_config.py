"""Runtime path and environment helpers shared by server and desktop code."""

from __future__ import annotations

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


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
        pc_home = os.getenv("ARIA_PC_ASSISTANT_HOME", "").strip()
        path = Path(pc_home).expanduser().resolve() / "data" if pc_home else PROJECT_ROOT / "apps" / "pc-assistant" / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def env_paths() -> list[Path]:
    candidates = [PROJECT_ROOT / ".env", PROJECT_ROOT / ".env.local"]
    pc_home = os.getenv("ARIA_PC_ASSISTANT_HOME", "").strip()
    if pc_home:
        base = Path(pc_home).expanduser().resolve()
        candidates = [base / ".env", base / ".env.local", *candidates]
    return candidates
