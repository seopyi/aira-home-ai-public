from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path
from typing import Iterable
from urllib.parse import urlsplit, urlunsplit


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SQLITE_PATH = REPO_ROOT / "apps" / "pc-assistant" / "data" / "calendar.db"
SCHEMA_PATH = REPO_ROOT / "apps" / "pc-assistant" / "db" / "schema.sql"
DEFAULT_USER_ID = "default"
DEFAULT_USER_NAME = "ARIA User"
TABLE_ORDER = [
    "users",
    "events",
    "tasks",
    "alarms",
    "sleep_logs",
    "weight_logs",
    "water_logs",
    "exercise_logs",
    "meal_logs",
    "journal_entries",
    "lifelog_highlights",
    "routine_patterns",
    "chat_history",
    "device_tokens",
    "api_usage_logs",
    "sync_sources",
]


def load_database_url(cli_value: str | None) -> str:
    url = (cli_value or os.getenv("DATABASE_URL", "")).strip()
    if not url:
        raise SystemExit("DATABASE_URL is required. Pass --database-url or export DATABASE_URL first.")
    if not url.startswith(("postgresql://", "postgres://")):
        raise SystemExit("DATABASE_URL must start with postgresql:// or postgres://")
    return url


def mask_database_url(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    if parts.username:
        auth = f"{parts.username}:***@{host}"
    else:
        auth = host
    return urlunsplit((parts.scheme, auth, parts.path, parts.query, parts.fragment))


def split_sql_statements(sql_text: str) -> list[str]:
    statements: list[str] = []
    current: list[str] = []
    in_single_quote = False
    prev = ""

    for char in sql_text:
        if char == "'" and prev != "\\":
            in_single_quote = not in_single_quote
        if char == ";" and not in_single_quote:
            statement = "".join(current).strip()
            if statement:
                statements.append(statement)
            current = []
        else:
            current.append(char)
        prev = char

    tail = "".join(current).strip()
    if tail:
        statements.append(tail)
    return statements


def connect_postgres(database_url: str):
    try:
        import psycopg2
    except ImportError as exc:
        raise SystemExit("psycopg2 is required to use this tool.") from exc

    return psycopg2.connect(database_url)


def ensure_schema(conn) -> int:
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    statements = split_sql_statements(schema_sql)
    cur = conn.cursor()
    for statement in statements:
        cur.execute(statement)
    cur.execute(
        """
        INSERT INTO users (id, name)
        VALUES (%s, %s)
        ON CONFLICT DO NOTHING
        """,
        (DEFAULT_USER_ID, DEFAULT_USER_NAME),
    )
    conn.commit()
    cur.close()
    return len(statements)


def table_exists(conn, table_name: str) -> bool:
    cur = conn.cursor()
    cur.execute("SELECT to_regclass(%s)", (table_name,))
    row = cur.fetchone()
    cur.close()
    return bool(row and row[0])


def get_postgres_columns(conn, table_name: str) -> list[str]:
    cur = conn.cursor()
    cur.execute(
        """
        SELECT column_name
        FROM information_schema.columns
        WHERE table_schema = 'public' AND table_name = %s
        ORDER BY ordinal_position
        """,
        (table_name,),
    )
    rows = cur.fetchall()
    cur.close()
    return [row[0] for row in rows]


def truncate_tables(conn, tables: Iterable[str]) -> None:
    present = [table for table in tables if table_exists(conn, table)]
    if not present:
        return
    cur = conn.cursor()
    joined = ", ".join(present)
    cur.execute(f"TRUNCATE TABLE {joined} CASCADE")
    conn.commit()
    cur.close()


def migrate_from_sqlite(conn, sqlite_path: Path) -> dict[str, int]:
    try:
        from psycopg2.extras import execute_batch
    except ImportError as exc:
        raise SystemExit("psycopg2 is required to use this tool.") from exc

    if not sqlite_path.exists():
        raise SystemExit(f"SQLite source was not found: {sqlite_path}")

    sqlite_conn = sqlite3.connect(str(sqlite_path))
    sqlite_conn.row_factory = sqlite3.Row

    copied: dict[str, int] = {}
    try:
        for table_name in TABLE_ORDER:
            sqlite_cur = sqlite_conn.cursor()
            sqlite_cur.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table_name,),
            )
            if sqlite_cur.fetchone() is None:
                copied[table_name] = 0
                sqlite_cur.close()
                continue

            sqlite_cur.execute(f"SELECT * FROM {table_name}")
            rows = sqlite_cur.fetchall()
            sqlite_columns = [item[0] for item in sqlite_cur.description] if sqlite_cur.description else []
            sqlite_cur.close()

            if not rows or not sqlite_columns:
                copied[table_name] = 0
                continue

            postgres_columns = set(get_postgres_columns(conn, table_name))
            insert_columns = [column for column in sqlite_columns if column in postgres_columns]
            if not insert_columns:
                copied[table_name] = 0
                continue

            placeholders = ", ".join(["%s"] * len(insert_columns))
            column_sql = ", ".join(insert_columns)
            insert_sql = (
                f"INSERT INTO {table_name} ({column_sql}) VALUES ({placeholders}) "
                "ON CONFLICT DO NOTHING"
            )
            payload = [tuple(row[column] for column in insert_columns) for row in rows]

            pg_cur = conn.cursor()
            execute_batch(pg_cur, insert_sql, payload, page_size=200)
            conn.commit()
            pg_cur.close()
            copied[table_name] = len(payload)
    finally:
        sqlite_conn.close()

    return copied


def print_table_summary(conn) -> None:
    for table_name in TABLE_ORDER:
        if not table_exists(conn, table_name):
            continue
        cur = conn.cursor()
        cur.execute(f"SELECT COUNT(*) FROM {table_name}")
        count = int(cur.fetchone()[0])
        cur.close()
        print(f"{table_name:20} {count}")


def run_check(database_url: str) -> int:
    conn = connect_postgres(database_url)
    try:
        cur = conn.cursor()
        cur.execute("SELECT current_database(), current_user, version()")
        current_database, current_user, version = cur.fetchone()
        cur.close()
    finally:
        conn.close()

    print(f"database_url: {mask_database_url(database_url)}")
    print(f"database:     {current_database}")
    print(f"user:         {current_user}")
    print(f"version:      {version}")
    return 0


def run_init(database_url: str) -> int:
    conn = connect_postgres(database_url)
    try:
        statements = ensure_schema(conn)
    finally:
        conn.close()
    print(f"Initialized PostgreSQL schema with {statements} statement(s).")
    return 0


def run_migrate(database_url: str, sqlite_path: Path, truncate_first: bool) -> int:
    conn = connect_postgres(database_url)
    try:
        ensure_schema(conn)
        if truncate_first:
            truncate_tables(conn, reversed(TABLE_ORDER))
            ensure_schema(conn)
        copied = migrate_from_sqlite(conn, sqlite_path)
    finally:
        conn.close()

    print(f"SQLite source: {sqlite_path}")
    for table_name in TABLE_ORDER:
        print(f"{table_name:20} copied={copied.get(table_name, 0)}")
    return 0


def run_summary(database_url: str) -> int:
    conn = connect_postgres(database_url)
    try:
        print_table_summary(conn)
    finally:
        conn.close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bootstrap and migrate the ARIA PostgreSQL database.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    check_parser = subparsers.add_parser("check", help="Verify that PostgreSQL is reachable.")
    check_parser.add_argument("--database-url", default="", help="Override DATABASE_URL.")

    init_parser = subparsers.add_parser("init", help="Create schema objects in PostgreSQL.")
    init_parser.add_argument("--database-url", default="", help="Override DATABASE_URL.")

    migrate_parser = subparsers.add_parser(
        "migrate-sqlite",
        help="Copy data from the current SQLite database into PostgreSQL.",
    )
    migrate_parser.add_argument("--database-url", default="", help="Override DATABASE_URL.")
    migrate_parser.add_argument(
        "--sqlite-path",
        default=str(DEFAULT_SQLITE_PATH),
        help="Path to the source SQLite database.",
    )
    migrate_parser.add_argument(
        "--truncate-first",
        action="store_true",
        help="Clear known application tables in PostgreSQL before copying rows.",
    )

    summary_parser = subparsers.add_parser("summary", help="Print row counts for key tables.")
    summary_parser.add_argument("--database-url", default="", help="Override DATABASE_URL.")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "check":
        return run_check(load_database_url(args.database_url))
    if args.command == "init":
        return run_init(load_database_url(args.database_url))
    if args.command == "migrate-sqlite":
        return run_migrate(
            load_database_url(args.database_url),
            Path(args.sqlite_path).expanduser().resolve(),
            truncate_first=bool(args.truncate_first),
        )
    if args.command == "summary":
        return run_summary(load_database_url(args.database_url))

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
