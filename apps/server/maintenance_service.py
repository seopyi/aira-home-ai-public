from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .runtime import runtime_snapshot
from .sqlite_backup import backup_runtime_config, get_backup_dir, get_sqlite_db_path, list_backups


from aria_core.location import describe_current_home_location, get_current_home_location
from aria_core.time_utils import now_iso


def _disk_usage_for(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    target = path if path.is_dir() else path.parent
    try:
        usage = shutil.disk_usage(str(target))
    except Exception:
        return None
    return {
        "path": str(target),
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
    }


def build_server_diagnostics() -> dict[str, Any]:
    runtime = runtime_snapshot()
    backup_config = backup_runtime_config()
    backups = list_backups(limit=5)
    db_path = get_sqlite_db_path()
    backup_dir = get_backup_dir()

    db_exists = bool(db_path and db_path.exists())
    db_size_bytes = db_path.stat().st_size if db_exists and db_path else None
    latest_backup = backups[0] if backups else None

    issues: list[str] = []
    recommendations: list[str] = []

    if backup_config.get("engine") == "sqlite" and not db_exists:
        issues.append("SQLite 데이터베이스 파일을 찾지 못했어요.")
    if bool(runtime.get("alarm_worker_enabled")) and not bool(runtime.get("alarm_worker_alive")):
        issues.append("알람 워커가 켜져 있지만 살아 있지 않아요.")
    if bool(runtime.get("proactive_scheduler_enabled")) and not bool(runtime.get("proactive_scheduler_alive")):
        issues.append("프로액티브 스케줄러가 켜져 있지만 살아 있지 않아요.")
    if bool(runtime.get("watchdog_enabled")) and not bool(runtime.get("watchdog_alive")):
        issues.append("watchdog가 켜져 있지만 살아 있지 않아요.")
    if backup_config.get("engine") == "sqlite" and not backups:
        issues.append("최근 백업 파일이 아직 없어요.")
    if backup_config.get("engine") == "sqlite" and latest_backup:
        maximum_age = max(60, int(backup_config["interval_sec"])) * 2
        if latest_backup.get("age_seconds", 0) > maximum_age:
            issues.append("자동 백업 주기가 지났는데 새 백업이 없어요.")
    if runtime.get("backup_enabled") and not runtime.get("backup_alive"):
        issues.append("자동 백업이 켜져 있지만 실행 중이 아니에요.")
    if runtime.get("backup_enabled") and runtime.get("backup_last_error"):
        issues.append("최근 자동 백업에 실패했어요.")

    location = get_current_home_location()
    if not location:
        recommendations.append("집 위치가 아직 저장되지 않았어요.")
    if not bool(runtime.get("tts_bridge_configured")):
        recommendations.append("맥 미니 TTS 브리지가 아직 설정되지 않았어요.")

    ready = not issues
    summary = "서버 핵심 런타임은 정상 상태예요." if ready else "지금 손봐야 할 운영 항목이 있어요."

    return {
        "ok": True,
        "checked_at": now_iso(),
        "ready": ready,
        "summary": summary,
        "issues": issues,
        "recommendations": recommendations,
        "runtime": runtime,
        "storage": {
            "engine": backup_config.get("engine"),
            "db_path": str(db_path) if db_path else None,
            "db_exists": db_exists,
            "db_size_bytes": db_size_bytes,
            "db_disk": _disk_usage_for(db_path),
            "backup_dir": str(backup_dir),
            "backup_dir_disk": _disk_usage_for(backup_dir),
            "backup_count": len(backups),
            "latest_backup": latest_backup,
            "backup_config": backup_config,
        },
        "home_location": {
            "configured": bool(location),
            "description": describe_current_home_location(),
            "location": location.to_dict() if location else None,
        },
        "tts_bridge": {
            "configured": bool(runtime.get("tts_bridge_configured")),
            "url": runtime.get("tts_bridge_url"),
        },
    }


def build_server_diagnostics_summary(diagnostics: dict[str, Any] | None = None) -> str:
    diagnostics = diagnostics or build_server_diagnostics()
    runtime = diagnostics.get("runtime") or {}
    storage = diagnostics.get("storage") or {}
    latest_backup = storage.get("latest_backup") or {}

    lead = "지금 서버 상태는 전반적으로 안정적이에요." if diagnostics.get("ready") else "지금 서버 상태를 보니 운영 점검이 몇 가지 필요해요."
    parts = [lead]

    alarm_enabled = bool(runtime.get("alarm_worker_enabled"))
    alarm_alive = bool(runtime.get("alarm_worker_alive"))
    proactive_alive = bool(runtime.get("proactive_scheduler_alive"))
    watchdog_alive = bool(runtime.get("watchdog_alive"))
    parts.append(
        "알람 워커는 {}이고, 프로액티브 스케줄러는 {}, watchdog는 {}예요.".format(
            "정상" if (not alarm_enabled or alarm_alive) else "비정상",
            "정상" if proactive_alive else "비정상",
            "정상" if watchdog_alive else "비정상",
        )
    )

    if latest_backup:
        parts.append(
            f"가장 최근 백업은 {latest_backup.get('modified_at')}에 만들어졌고 파일 크기는 {int(latest_backup.get('size_bytes') or 0):,}바이트예요."
        )
    else:
        parts.append("아직 최근 백업 파일이 없어서 백업 경로를 한 번 점검해 두는 편이 좋아요.")

    issues = diagnostics.get("issues") or []
    if issues:
        parts.append("주의할 점은 " + " / ".join(str(item) for item in issues[:3]) + " 입니다.")

    recommendations = diagnostics.get("recommendations") or []
    if recommendations:
        parts.append("추가로 " + " / ".join(str(item) for item in recommendations[:2]))

    return " ".join(part.strip() for part in parts if part)
