"""Compatibility import for the server-owned ``/api`` router.

The desktop web entry point historically imported ``api_router`` from this
directory. Keep that launch contract while the desktop application is converted
to an installed package.
"""
from __future__ import annotations

import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
repo_path = str(REPO_ROOT)
if repo_path not in sys.path:
    sys.path.insert(0, repo_path)

from apps.server.api_router import api_router  # noqa: E402

__all__ = ["api_router"]
