"""
Unified alarm orchestration.

All user-facing wake alarms, reminders, schedule reminders, and proactive
signals should become rows in `alarms`. The worker decides delivery from
`delivery_mode`; callers decide purpose through `alarm_type`.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, Iterable

from aria_core.db.calendar import (
    add_alarm,
    delete_alarms,
    get_alarm_by_dedupe_key,
    get_event,
    list_alarms,
    list_events,
    update_alarm,
)
from aria_core.time_utils import now_local
from aria_core.db.connection import transactional

DEFAULT_SCHEDULE_REMINDER_MINUTES = (30, 10)


def _safe_parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except Exception:
        return None


def _payload_json(payload: dict[str, Any] | None) -> str | None:
    if not payload:
        return None
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _event_title(event: dict[str, Any]) -> str:
    return str(event.get("title") or "일정").strip() or "일정"


@transactional
def create_or_update_alarm(
    *,
    user_id: str,
    trigger_at: str,
    title: str,
    alarm_type: str,
    delivery_mode: str = "notification",
    priority: int = 1,
    reason: str | None = None,
    source_text: str | None = None,
    event_id: str | None = None,
    task_id: str | None = None,
    dedupe_key: str | None = None,
    payload: dict[str, Any] | None = None,
) -> str:
    """
    Create an alarm, replacing the active row with the same dedupe key.

    The dedupe key is intentionally scoped by user_id in the database.
    """
    payload_str = _payload_json(payload)
    if dedupe_key:
        existing = get_alarm_by_dedupe_key(user_id=user_id, dedupe_key=dedupe_key, include_triggered=True)
        if existing:
            desired={"trigger_at":trigger_at,"title":title,"alarm_type":alarm_type,"delivery_mode":delivery_mode,
                     "priority":priority,"reason":reason,"source_text":source_text,"event_id":event_id,
                     "task_id":task_id,"dedupe_key":dedupe_key,"payload_json":payload_str,"is_triggered":0,
                     "escalation_count":0,"last_escalation_at":None}
            if all(existing.get(key)==value for key,value in desired.items()):
                return str(existing["id"])
            update_alarm(
                existing["id"],
                trigger_at=trigger_at,
                title=title,
                alarm_type=alarm_type,
                delivery_mode=delivery_mode,
                priority=priority,
                reason=reason,
                source_text=source_text,
                event_id=event_id,
                task_id=task_id,
                dedupe_key=dedupe_key,
                payload_json=payload_str,
                is_triggered=0,
                escalation_count=0,
                last_escalation_at=None,
            )
            return str(existing["id"])

    return add_alarm(
        user_id=user_id,
        trigger_at=trigger_at,
        title=title,
        alarm_type=alarm_type,
        delivery_mode=delivery_mode,
        priority=priority,
        reason=reason,
        source_text=source_text,
        event_id=event_id,
        task_id=task_id,
        dedupe_key=dedupe_key,
        payload_json=payload_str,
    )


def schedule_reminder_dedupe_key(event_id: str, minutes_before: int) -> str:
    return f"schedule_reminder:{event_id}:{minutes_before}m"


def _alarm_payload(alarm: dict | None) -> dict:
    try:
        payload=json.loads((alarm or {}).get("payload_json") or "{}")
        return payload if isinstance(payload,dict) else {}
    except (ValueError,TypeError):return {}


def sync_schedule_reminders_for_event(
    event_id: str,
    *,
    user_id: str | None = None,
    minutes_before: Iterable[int] = DEFAULT_SCHEDULE_REMINDER_MINUTES,
) -> list[str]:
    """Ensure schedule reminder alarms exist for an event."""
    event = get_event(event_id)
    if not event:
        delete_schedule_reminders_for_event(event_id, user_id=user_id)
        return []

    owner = user_id or str(event.get("user_id") or "default")
    start_dt = _safe_parse_iso(event.get("start_at"))
    if not start_dt:
        delete_schedule_reminders_for_event(event_id, user_id=owner)
        return []

    now = now_local()
    title = _event_title(event)
    created_or_updated: list[str] = []
    desired_keys: set[str] = set()
    explicit_minutes = {_alarm_payload(a).get("minutes_before") for a in list_schedule_reminders_for_event(event_id,user_id=owner,include_triggered=True) if _alarm_payload(a).get("explicit_delivery")}
    offsets = {int(m) for m in minutes_before if int(m)>0}
    offsets.update(m for m in explicit_minutes if isinstance(m,int) and 0<m<=10080)

    for minutes in sorted(offsets, reverse=True):
        trigger_dt = start_dt - timedelta(minutes=minutes)
        dedupe_key = schedule_reminder_dedupe_key(event_id, minutes)
        desired_keys.add(dedupe_key)
        if trigger_dt <= now:
            delete_alarms(user_id=owner, dedupe_key=dedupe_key)
            continue

        existing = get_alarm_by_dedupe_key(user_id=owner, dedupe_key=dedupe_key, include_triggered=True)
        if existing and existing.get("source_text")=="cancelled_by_user":
            continue
        if existing and existing.get("is_triggered") and existing.get("trigger_at")==trigger_dt.isoformat(timespec="seconds"):
            continue
        existing_payload = _alarm_payload(existing)
        explicit_delivery = existing_payload.get("explicit_delivery", False)
        alarm_id = create_or_update_alarm(
            user_id=owner,
            trigger_at=trigger_dt.isoformat(timespec="seconds"),
            title=f"{title} {minutes}분 전",
            alarm_type="schedule_reminder",
            delivery_mode=existing["delivery_mode"] if explicit_delivery else "notification",
            priority=max(1, int(event.get("priority") or 1)),
            reason=f"{title} 일정 {minutes}분 전 알림",
            source_text=existing.get("source_text") if explicit_delivery else "schedule_reminder_sync",
            event_id=event_id,
            dedupe_key=dedupe_key,
            payload={
                "route": "schedule",
                "event_id": event_id,
                "minutes_before": minutes,
                "event_title": title,
                **({"explicit_delivery": True} if explicit_delivery else {}),
            },
        )
        created_or_updated.append(alarm_id)

    existing = list_schedule_reminders_for_event(event_id, user_id=owner, include_triggered=True)
    for alarm in existing:
        key = str(alarm.get("dedupe_key") or "")
        if key and key not in desired_keys:
            delete_alarms(user_id=owner, dedupe_key=key)

    # Explicit start alarms belong to the event but are separate from the
    # automatic 30/10-minute reminders. Keep them aligned when it is edited.
    for alarm in list_alarms(user_id=owner, event_id=event_id, alarm_type="reminder"):
        if alarm.get("dedupe_key") != f"event_start_alarm:{event_id}":
            continue
        if start_dt <= now:
            delete_alarms(user_id=owner, dedupe_key=str(alarm["dedupe_key"]))
        else:
            update_alarm(str(alarm["id"]), trigger_at=start_dt.isoformat(timespec="seconds"), title=title)

    return created_or_updated


def list_schedule_reminders_for_event(
    event_id: str,
    *,
    user_id: str | None = None,
    include_triggered: bool = False,
) -> list[dict[str, Any]]:
    from aria_core.db.calendar import list_alarms

    return list_alarms(
        user_id=user_id or "default",
        event_id=event_id,
        alarm_type="schedule_reminder",
        include_triggered=include_triggered,
    )


def delete_schedule_reminders_for_event(event_id: str, *, user_id: str | None = None) -> None:
    delete_alarms(user_id=user_id, event_id=event_id, alarm_type="schedule_reminder")


def delete_event_linked_alarms(event_id: str, *, user_id: str | None = None) -> None:
    """Delete every alarm derived from an event, including proactive briefings."""
    delete_alarms(user_id=user_id, event_id=event_id)


def sync_schedule_reminders_for_range(
    *,
    user_id: str = "default",
    days: int = 14,
) -> int:
    """Backfill reminders for upcoming events. Used by compatibility loops."""
    now = now_local()
    events = list_events(
        user_id=user_id,
        start_date=now.isoformat(timespec="seconds"),
        end_date=(now + timedelta(days=days)).isoformat(timespec="seconds"),
    )
    count = 0
    for event in events:
        event_id = str(event.get("id") or "")
        if not event_id:
            continue
        count += len(sync_schedule_reminders_for_event(event_id, user_id=user_id))
    return count
