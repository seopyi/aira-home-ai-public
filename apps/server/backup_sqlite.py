from __future__ import annotations

import argparse
import json
import sys

from .sqlite_backup import backup_runtime_config, create_backup, list_backups, run_backup_loop


def main() -> None:
    parser = argparse.ArgumentParser(description="ARIA SQLite backup helper")
    parser.add_argument("mode", nargs="?", default="once", choices=["once", "loop", "list", "config"])
    parser.add_argument("--tag", default="")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--interval", type=int, default=0)
    args = parser.parse_args()

    if args.mode == "loop":
        run_backup_loop(interval_sec=args.interval or None)
        return

    if args.mode == "list":
        print(json.dumps({"ok": True, "backups": list_backups(limit=args.limit)}, ensure_ascii=False, indent=2))
        return

    if args.mode == "config":
        print(json.dumps(backup_runtime_config(), ensure_ascii=False, indent=2))
        return

    result = create_backup(tag=args.tag or None)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result.get("ok"):
        sys.exit(1)


if __name__ == "__main__":
    main()
