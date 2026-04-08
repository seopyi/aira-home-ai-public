from __future__ import annotations

from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None


APP_TIMEZONE_NAME = "Asia/Seoul"
if ZoneInfo is not None:
    APP_TIMEZONE = ZoneInfo(APP_TIMEZONE_NAME)
else:  # pragma: no cover
    APP_TIMEZONE = timezone(timedelta(hours=9), name="KST")


def now_kst() -> datetime:
    """Timezone-aware current datetime in Asia/Seoul."""
    return datetime.now(APP_TIMEZONE)


def now_local() -> datetime:
    """Naive local datetime anchored to Asia/Seoul for app compatibility."""
    return now_kst().replace(tzinfo=None)


def now_iso() -> str:
    """ISO string in app-local Asia/Seoul time."""
    return now_local().isoformat(timespec="seconds")
