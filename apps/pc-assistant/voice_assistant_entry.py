from __future__ import annotations

import os
import shutil

from app_runtime import app_home, app_path, data_dir, logs_dir, resource_path


def _copy_if_missing(relative_path: str) -> None:
    src = resource_path(relative_path)
    dst = app_path(relative_path)
    if not src.exists() or dst.exists():
        return
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.resolve() == dst.resolve():
        return
    shutil.copy2(src, dst)


def bootstrap_runtime() -> None:
    app_home().mkdir(parents=True, exist_ok=True)
    data_dir()
    logs_dir()
    os.chdir(app_home())
    _copy_if_missing(".env.example")
    _copy_if_missing(".env.desktop.example")
    env_target = app_path(".env")
    if not env_target.exists():
        desktop_example = app_path(".env.desktop.example")
        generic_example = app_path(".env.example")
        if desktop_example.exists():
            shutil.copy2(desktop_example, env_target)
        elif generic_example.exists():
            shutil.copy2(generic_example, env_target)


def main() -> None:
    bootstrap_runtime()

    from init_db import init_db
    from voice_assistant import main as run_voice_assistant

    init_db()
    run_voice_assistant()


if __name__ == "__main__":
    main()
