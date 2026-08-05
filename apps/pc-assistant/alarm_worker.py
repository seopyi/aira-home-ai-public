"""Compatibility and CLI entry point for the canonical alarm worker."""

import _aria_core_compat  # noqa: F401

from aria_core.alarms.worker import *  # noqa: F401,F403


if __name__ == "__main__":
    run_loop()
