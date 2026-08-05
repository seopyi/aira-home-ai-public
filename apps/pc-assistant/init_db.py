"""Compatibility and CLI entry point for canonical database bootstrap."""

import _aria_core_compat  # noqa: F401

from aria_core.db.bootstrap import init_db

__all__ = ["init_db"]


if __name__ == "__main__":
    init_db()
