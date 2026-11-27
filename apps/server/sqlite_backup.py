from __future__ import annotations

import gzip
import logging
import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any

from aria_core.db.connection import get_sqlite_db_path as get_configured_sqlite_db_path, is_postgres
from aria_core.time_utils import now_iso, now_local


logger = logging.getLogger("sqlite_backup")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(handler)


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _safe_tag(tag: str | None) -> str:
    if not tag:
        return ""
    clean = "".join(ch if ch.isalnum() or ch in ("-", "_") else "-" for ch in tag.strip())
    return clean.strip("-_")


def get_sqlite_db_path() -> Path | None:
    if is_postgres():
        return None
    return get_configured_sqlite_db_path()


def get_backup_dir() -> Path:
    default_dir = Path(__file__).resolve().parents[2] / "backups" / "sqlite"
    path = Path(os.getenv("SQLITE_BACKUP_DIR", str(default_dir)))
    path.mkdir(parents=True, exist_ok=True)
    return path


def backup_runtime_config() -> dict[str, Any]:
    db_path = get_sqlite_db_path()
    backup_dir = get_backup_dir()
    return {
        "engine": "postgresql" if is_postgres() else "sqlite",
        "db_path": str(db_path) if db_path else None,
        "db_exists": bool(db_path and db_path.exists()),
        "backup_dir": str(backup_dir),
        "interval_sec": int(os.getenv("SQLITE_BACKUP_INTERVAL_SEC", "1800")),
        "keep_days": int(os.getenv("SQLITE_BACKUP_KEEP_DAYS", "14")),
        "compress": _env_flag("SQLITE_BACKUP_COMPRESS", default=False),
        "checked_at": now_iso(),
    }


def list_backups(limit: int = 20) -> list[dict[str, Any]]:
    backup_dir = get_backup_dir()
    candidates = sorted(
        backup_dir.glob("aria-calendar-*.sqlite3*"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    results: list[dict[str, Any]] = []
    for path in candidates[: max(1, limit)]:
        stat = path.stat()
        results.append(
            {
                "name": path.name,
                "path": str(path),
                "size_bytes": stat.st_size,
                "modified_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(stat.st_mtime)),
                "age_seconds": max(0, time.time() - stat.st_mtime),
            }
        )
    return results


def _cleanup_old_backups(backup_dir: Path, keep_days: int) -> list[str]:
    if keep_days <= 0:
        return []
    cutoff = time.time() - (keep_days * 86400)
    removed: list[str] = []
    for path in backup_dir.glob("aria-calendar-*.sqlite3*"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed.append(path.name)
        except Exception as exc:
            logger.warning("Failed to remove old backup %s: %s", path, exc)
    return removed


def create_backup(tag: str | None = None) -> dict[str, Any]:
    if is_postgres():
        return {
            "ok": False,
            "reason": "postgresql-active",
            "message": "SQLite backup helper is disabled when DATABASE_URL points to PostgreSQL.",
            "checked_at": now_iso(),
        }

    db_path = get_sqlite_db_path()
    if db_path is None or not db_path.exists():
        return {
            "ok": False,
            "reason": "db-missing",
            "message": "SQLite database file was not found.",
            "db_path": str(db_path) if db_path else None,
            "checked_at": now_iso(),
        }

    backup_dir = get_backup_dir()
    compress = _env_flag("SQLITE_BACKUP_COMPRESS", default=False)
    keep_days = int(os.getenv("SQLITE_BACKUP_KEEP_DAYS", "14"))
    stamp = now_local().strftime("%Y%m%d-%H%M%S")
    safe_tag = _safe_tag(tag)
    prefix = f"aria-calendar-{safe_tag}-" if safe_tag else "aria-calendar-"
    raw_backup_path = backup_dir / f"{prefix}{stamp}.sqlite3"
    temp_backup_path = backup_dir / f".{prefix}{stamp}.tmp.sqlite3"

    src = sqlite3.connect(str(db_path))
    try:
        dst = sqlite3.connect(str(temp_backup_path))
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
    finally:
        src.close()

    final_path = raw_backup_path
    if compress:
        final_path = raw_backup_path.with_suffix(raw_backup_path.suffix + ".gz")
        with temp_backup_path.open("rb") as src_fp, gzip.open(final_path, "wb") as dst_fp:
            shutil.copyfileobj(src_fp, dst_fp)
        temp_backup_path.unlink(missing_ok=True)
    else:
        temp_backup_path.replace(final_path)

    removed = _cleanup_old_backups(backup_dir, keep_days=keep_days)
    size_bytes = final_path.stat().st_size
    result = {
        "ok": True,
        "checked_at": now_iso(),
        "created_at": now_iso(),
        "db_path": str(db_path),
        "backup_path": str(final_path),
        "backup_name": final_path.name,
        "size_bytes": size_bytes,
        "compressed": compress,
        "removed_old_backups": removed,
    }
    logger.info("SQLite backup created: %s (%d bytes)", final_path, size_bytes)
    return result


def run_backup_loop(interval_sec: int | None = None) -> None:
    effective_interval = max(60, interval_sec or int(os.getenv("SQLITE_BACKUP_INTERVAL_SEC", "1800")))
    logger.info(
        "SQLite backup loop started. interval=%s sec dir=%s",
        effective_interval,
        get_backup_dir(),
    )
    while True:
        try:
            result = create_backup()
            if not result.get("ok"):
                logger.warning("SQLite backup skipped: %s", result)
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            logger.exception("SQLite backup loop error: %s", exc)
        time.sleep(effective_interval)
