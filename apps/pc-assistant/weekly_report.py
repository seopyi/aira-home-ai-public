"""Compatibility adapter for shared weekly and monthly reports."""

import _aria_core_compat  # noqa: F401

from aria_core.reports.weekly import *  # noqa: F401,F403


if __name__ == "__main__":
    import runpy

    runpy.run_module("aria_core.reports.weekly", run_name="__main__")
