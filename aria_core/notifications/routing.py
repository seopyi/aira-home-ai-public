"""Delivery policy shared by the worker and the phone's local scheduler."""
from __future__ import annotations

import os


def alarm_channels(alarm: dict, home_mode: str) -> tuple[bool, bool]:
    """Return (home voice, mobile). Explicit mobile-only alarms stay mobile-only."""
    owner = str(alarm.get("user_id") or "default")
    primary = os.getenv("ARIA_PRIMARY_USER_ID", "default").strip() or "default"
    mode = str(alarm.get("delivery_mode") or "notification")
    voice = (mode in {"auto", "alarm"} or (
        not alarm.get("delivery_mode") and alarm.get("alarm_type") in {"wake_up", "wake_up_follow"}
    )) and home_mode == "home" and owner == primary
    return voice, not voice


def goal_channels(goal: dict, home_mode: str) -> tuple[bool, bool]:
    mode = goal.get("reminder_delivery_mode") or "notification"
    if mode == "auto":
        return alarm_channels({"user_id": goal["user_id"], "delivery_mode": "auto"}, home_mode)
    primary = os.getenv("ARIA_PRIMARY_USER_ID", "default").strip() or "default"
    voice = mode in {"home_voice", "both"} and str(goal["user_id"]) == primary
    return voice, mode in {"notification", "both"}
