from __future__ import annotations

import sys
from pathlib import Path


SERVER_DIR = Path(__file__).resolve().parent
REPO_ROOT = SERVER_DIR.parents[1]
PC_ASSISTANT_DIR = REPO_ROOT / "apps" / "pc-assistant"


def ensure_pc_assistant_on_path() -> Path:
    pc_path = str(PC_ASSISTANT_DIR)
    if pc_path not in sys.path:
        sys.path.insert(0, pc_path)
    return PC_ASSISTANT_DIR
