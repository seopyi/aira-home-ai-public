"""Open the primary user's morning tabs on the opted-in home Mac."""
from __future__ import annotations

import logging
import os
import subprocess
import sys

from aria_core.db.home_mode import get_home_mode
from aria_core.integrations.my_website import website_url
from aria_core.runtime_config import data_dir
from aria_core.time_utils import now_local

logger = logging.getLogger(__name__)


def open_after_wake(user_id: str) -> None:
    if sys.platform != "darwin" or os.getenv("ARIA_HOME_WAKE_TABS", "").lower() != "true":
        return
    primary = os.getenv("ARIA_PRIMARY_USER_ID", "default").strip() or "default"
    if user_id != primary:
        return

    import fcntl

    try:
        if get_home_mode(user_id)["mode"] != "home":
            return
        with (data_dir() / "morning-tabs.txt").open("a+", encoding="utf-8") as receipts:
            fcntl.flock(receipts.fileno(), fcntl.LOCK_EX)
            receipts.seek(0)
            opened = set(receipts.read().splitlines())
            day = now_local().date().isoformat()
            tabs = (
                ("music", "https://music.youtube.com/", ["-g"]),
                ("site", website_url(), []),
            )
            for name, url, options in tabs:
                receipt = f"{day} {name}"
                if not url or receipt in opened or get_home_mode(user_id)["mode"] != "home":
                    continue
                try:
                    subprocess.run(["/usr/bin/open", *options, url], check=True, capture_output=True, timeout=3)
                except (OSError, subprocess.SubprocessError):
                    logger.warning("Could not open the morning %s tab", name, exc_info=True)
                    continue
                receipts.write(receipt + "\n")
                receipts.flush()
    except Exception:
        logger.warning("Could not finish opening morning tabs", exc_info=True)
