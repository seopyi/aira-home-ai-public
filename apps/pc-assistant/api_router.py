"""Compatibility exports for the server-owned API router."""

import _aria_core_compat  # noqa: F401

from apps.server.api_router import api_router

__all__ = ["api_router"]
