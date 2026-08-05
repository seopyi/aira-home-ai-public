from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_home() -> Path:
    override = os.getenv("ARIA_PC_ASSISTANT_HOME", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def bundle_root() -> Path:
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return app_home()
    return Path(__file__).resolve().parent


def project_root() -> Path:
    if is_frozen():
        return app_home()
    return Path(__file__).resolve().parents[2]


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def app_path(*parts: str) -> Path:
    return app_home().joinpath(*parts)


def resource_path(*parts: str) -> Path:
    return bundle_root().joinpath(*parts)


def data_dir() -> Path:
    return ensure_dir(app_path("data"))


def logs_dir() -> Path:
    return ensure_dir(app_path("logs"))


def env_paths() -> list[Path]:
    candidates = [
        app_path(".env"),
        app_path(".env.local"),
    ]
    if not is_frozen():
        root = project_root()
        candidates.extend(
            [
                root / ".env",
                root / ".env.local",
            ],
        )

    unique: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate.resolve()) if candidate.exists() else str(candidate)
        if key in seen:
            continue
        seen.add(key)
        unique.append(candidate)
    return unique
