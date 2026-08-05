"""Compatibility imports for the canonical `aria_core.time_utils` module."""

from __future__ import annotations

import _aria_core_compat  # noqa: F401

import sys
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from aria_core.time_utils import (  # noqa: E402
    APP_TIMEZONE,
    APP_TIMEZONE_NAME,
    now_iso,
    now_kst,
    now_local,
)

__all__ = ["APP_TIMEZONE", "APP_TIMEZONE_NAME", "now_iso", "now_kst", "now_local"]
