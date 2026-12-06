"""
DB 초기화 - schema.sql 실행 + 기본 사용자 생성

실행: python init_db.py
"""

from pathlib import Path

import aria_core.db


def init_db():
    from aria_core.db.connection import is_postgres, get_conn, get_sqlite_db_path, Q

    schema_path = Path(aria_core.db.__file__).with_name("schema.sql")

    with open(schema_path, encoding="utf-8") as f: # DB 구조를 파이썬 코드에 직접 안 적고 sql 파일로 분리했다. 스키마는 스키마대로 관리가능 sql만 따로 보기 쉬움 DB 구조 문서 역할도 함
        schema_sql = f.read()

    if is_postgres(): # DB dialect 차이를 인정하고 들어간다. SQL은 다 똑같은거아냐? XXX 다 다르다
        # PostgreSQL: 세미콜론으로 분리해서 개별 실행
        import psycopg2
        conn = get_conn()
        cur = conn.cursor()
        statements = [s.strip() for s in schema_sql.split(";") if s.strip()] # 세미클론 기준 분리는 완전한 SQL 파서가 아니다. 복잡한 sql은 안된다 이것만 알고있어도 될듯
        for stmt in statements: # 하나 실패했다고 전체를 무조건 죽이지 않으려는 의도 try / except 좋은 이유는 초기화 스크립트는 재실행 가능성이 있어서 조금 관대하게 처리하는게 맞을때가 있다.
            # 운영환경 migration에서 이러면 위험할 수 있다. 중간 하나 실패했는데 뒤에 것들은 진행됨 db 상태가 애매해질 수 있음 즉 이런 방식은 개발용 init , 로컬 셋업 , 테스트 환경
            # 위험한 상황 운영 DB migration / 중요한 데이터 구조 변경 / 정확한 실패 감지가 필요한 작업 결국 초반 개발용이다라고만 알고 있으면 될듯
            try:
                cur.execute(stmt)
            except Exception as e:
                if "already exists" not in str(e).lower(): # 간단하고 빠르지만 매우 약하다. 대충 돌아가게 하는 실용 코드라고 인지하고 있으면 되고 문자열 비교는 불안정해서 보통 덜 선호한다
                    print(f"  [skip] {e}") # 너무 당연한게 이게 db 종류나 드라이버마다 에러 문구가 다르잖아 그럼 또 깨지고 진짜 중요한 오류도 그냥 지나갈 수 있기 때문이다.
                conn.rollback()
                # 새 트랜잭션 시작
                conn = get_conn()
                cur = conn.cursor()
        for stmt in [
            "ALTER TABLE chat_history ADD COLUMN IF NOT EXISTS message_order BIGSERIAL",
            "CREATE INDEX IF NOT EXISTS idx_chat_history_order ON chat_history(user_id, created_at, message_order)",
            "ALTER TABLE water_logs ADD COLUMN IF NOT EXISTS amount_ml INTEGER",
            "ALTER TABLE journal_entries ADD COLUMN IF NOT EXISTS revision INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE journal_entries ADD COLUMN IF NOT EXISTS updated_at TEXT",
            "ALTER TABLE journal_entries ADD COLUMN IF NOT EXISTS english_content TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE tracked_goals ADD COLUMN IF NOT EXISTS reminder_delivery_mode TEXT NOT NULL DEFAULT 'notification'",
            "ALTER TABLE tracked_goals ADD COLUMN IF NOT EXISTS pending_checkin_at TEXT",
            "ALTER TABLE tracked_goals ADD COLUMN IF NOT EXISTS reminder_weekdays TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE tracked_goals ADD COLUMN IF NOT EXISTS supplement_names TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE tracked_goals ADD COLUMN IF NOT EXISTS starts_on TEXT",
            "ALTER TABLE tracked_goals ADD COLUMN IF NOT EXISTS ends_on TEXT",
            "ALTER TABLE tracked_goals ADD COLUMN IF NOT EXISTS reminder_kind TEXT NOT NULL DEFAULT 'gentle'",
            "ALTER TABLE goal_checkins ADD COLUMN IF NOT EXISTS recorded_on TEXT",
            "ALTER TABLE goal_checkins ADD COLUMN IF NOT EXISTS checked_at TEXT",
            "ALTER TABLE goal_checkins ADD COLUMN IF NOT EXISTS performed_at TEXT",
            "ALTER TABLE daily_plan_items ADD COLUMN IF NOT EXISTS position INTEGER NOT NULL DEFAULT 0",
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_goal_daily_record ON goal_checkins(goal_id, user_id, recorded_on) WHERE event_type IN ('practice', 'rest') AND recorded_on IS NOT NULL",
            "ALTER TABLE alarms ADD COLUMN IF NOT EXISTS delivery_mode TEXT DEFAULT 'notification'",
            "ALTER TABLE alarms ADD COLUMN IF NOT EXISTS reason TEXT",
            "ALTER TABLE alarms ADD COLUMN IF NOT EXISTS source_text TEXT",
            "ALTER TABLE alarms ADD COLUMN IF NOT EXISTS priority INTEGER DEFAULT 1",
            "ALTER TABLE alarms ADD COLUMN IF NOT EXISTS dedupe_key TEXT",
            "ALTER TABLE alarms ADD COLUMN IF NOT EXISTS payload_json TEXT",
            "ALTER TABLE alarms ADD COLUMN IF NOT EXISTS updated_at TEXT DEFAULT (CURRENT_TIMESTAMP)",
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_alarms_user_dedupe ON alarms(user_id, dedupe_key) WHERE dedupe_key IS NOT NULL",
        ]:
            try:
                cur.execute(stmt)
            except Exception as exc:
                print(f"  [skip alarm migration] {exc}")
                conn.rollback()
                conn = get_conn()
                cur = conn.cursor()
        # 기본 사용자
        try:
            cur.execute(
                Q("INSERT INTO users (id, name) VALUES (?, ?) ON CONFLICT DO NOTHING"),
                ("default", "사용자"),
            )
        except Exception:
            pass
        conn.commit()
        conn.close()
        print("DB init OK: PostgreSQL")
    else:
        # SQLite
        import sqlite3
        db_path = get_sqlite_db_path()
        db_dir = Path(db_path).parent
        db_dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path)
        conn.executescript(schema_sql)
        journal_columns = {r[1] for r in conn.execute("PRAGMA table_info(journal_entries)")}
        for column, definition in (
            ("revision", "INTEGER NOT NULL DEFAULT 1"),
            ("updated_at", "TEXT"),
            ("english_content", "TEXT NOT NULL DEFAULT ''"),
        ):
            if column not in journal_columns:
                conn.execute(f"ALTER TABLE journal_entries ADD COLUMN {column} {definition}")
        chat_columns = {r[1] for r in conn.execute("PRAGMA table_info(chat_history)")}
        if "message_order" not in chat_columns:
            conn.execute("ALTER TABLE chat_history ADD COLUMN message_order INTEGER")
        conn.execute("UPDATE chat_history SET message_order = rowid WHERE message_order IS NULL")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_history_order ON chat_history(user_id, created_at, message_order)")
        conn.execute(
            "INSERT OR IGNORE INTO users (id, name) VALUES (?, ?)",
            ("default", "사용자"),
        )
        # 알람 escalation 컬럼 마이그레이션
        water_columns = {r[1] for r in conn.execute("PRAGMA table_info(water_logs)")}
        if "amount_ml" not in water_columns:
            conn.execute("ALTER TABLE water_logs ADD COLUMN amount_ml INTEGER")
        goal_columns={r[1] for r in conn.execute("PRAGMA table_info(tracked_goals)")}
        for column, definition in (("reminder_delivery_mode","TEXT NOT NULL DEFAULT 'notification'"),("pending_checkin_at","TEXT")):
            if column not in goal_columns:
                conn.execute(f"ALTER TABLE tracked_goals ADD COLUMN {column} {definition}")
        if "reminder_weekdays" not in goal_columns:
            conn.execute("ALTER TABLE tracked_goals ADD COLUMN reminder_weekdays TEXT NOT NULL DEFAULT '[]'")
        if "supplement_names" not in goal_columns:
            conn.execute("ALTER TABLE tracked_goals ADD COLUMN supplement_names TEXT NOT NULL DEFAULT '[]'")
        for column, definition in (("starts_on", "TEXT"), ("ends_on", "TEXT"), ("reminder_kind", "TEXT NOT NULL DEFAULT 'gentle'")):
            if column not in goal_columns:
                conn.execute(f"ALTER TABLE tracked_goals ADD COLUMN {column} {definition}")
        checkin_columns = {row[1] for row in conn.execute("PRAGMA table_info(goal_checkins)")}
        if "recorded_on" not in checkin_columns:
            conn.execute("ALTER TABLE goal_checkins ADD COLUMN recorded_on TEXT")
        if "checked_at" not in checkin_columns:
            conn.execute("ALTER TABLE goal_checkins ADD COLUMN checked_at TEXT")
        if "performed_at" not in checkin_columns:
            conn.execute("ALTER TABLE goal_checkins ADD COLUMN performed_at TEXT")
        plan_columns = {row[1] for row in conn.execute("PRAGMA table_info(daily_plan_items)")}
        if "position" not in plan_columns:
            conn.execute("ALTER TABLE daily_plan_items ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_goal_daily_record ON goal_checkins(goal_id, user_id, recorded_on) WHERE event_type IN ('practice', 'rest') AND recorded_on IS NOT NULL")
        cur = conn.cursor()
        cur.execute("PRAGMA table_info(alarms)")
        cols = [r[1] for r in cur.fetchall()]
        for col, sql in [
            ("escalation_count", "ALTER TABLE alarms ADD COLUMN escalation_count INTEGER DEFAULT 0"),
            ("last_escalation_at", "ALTER TABLE alarms ADD COLUMN last_escalation_at TEXT"),
            ("delivery_mode", "ALTER TABLE alarms ADD COLUMN delivery_mode TEXT DEFAULT 'notification'"),
            ("reason", "ALTER TABLE alarms ADD COLUMN reason TEXT"),
            ("source_text", "ALTER TABLE alarms ADD COLUMN source_text TEXT"),
            ("priority", "ALTER TABLE alarms ADD COLUMN priority INTEGER DEFAULT 1"),
            ("dedupe_key", "ALTER TABLE alarms ADD COLUMN dedupe_key TEXT"),
            ("payload_json", "ALTER TABLE alarms ADD COLUMN payload_json TEXT"),
            ("updated_at", "ALTER TABLE alarms ADD COLUMN updated_at TEXT"),
        ]:
            if col not in cols:
                try:
                    conn.execute(sql)
                except Exception:
                    pass
        try:
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_alarms_user_dedupe "
                "ON alarms(user_id, dedupe_key) WHERE dedupe_key IS NOT NULL"
            )
        except Exception as exc:
            print(f"  [skip alarm dedupe index] {exc}")
        conn.commit()
        conn.close()
        print(f"DB init OK: {db_path}")

    from aria_core.db.daily_quotes import seed_quotes
    seed_quotes()

    # 공유 파일이던 집 위치·장소 기억을 사용자별 테이블로 한 번 옮긴다 (이미 있으면 그대로 둠).
    try:
        from aria_core.db.user_places import import_legacy_files
        from aria_core.location import HOME_FILE, LEGACY_PLACE_MEMORY_FILE, normalize_place_alias
        imported = import_legacy_files(HOME_FILE, LEGACY_PLACE_MEMORY_FILE, normalize_place_alias)
        if any(imported.values()):
            print(f"  [user places] 파일에서 옮김: {imported}")
    except Exception as exc:
        print(f"  [skip user places import] {exc}")


if __name__ == "__main__":
    init_db()
"""
DB abstraction

DB별 차이를 숨기고 공통 인터페이스로 쓰게 만드는 것

migration

기존 데이터를 유지한 채 DB 구조를 업데이트하는 것

DB dialect 차이 처리

SQLite, PostgreSQL처럼 DB마다 다른 SQL 문법 차이를 맞추는 것

schema bootstrap

프로젝트 처음 시작할 때 DB 기본 구조를 자동으로 세팅하는 것

idempotent init

초기화 스크립트를 여러 번 실행해도 결과가 망가지지 않게 만드는 것


처음 설치할 때 바로 DB를 만들 수 있어야 하고
나중에 구조가 바뀌어도 업그레이드할 수 있어야 하고
SQLite든 PostgreSQL이든 어느 정도 공통으로 돌아야 하고
여러 번 돌려도 안전해야 한다

. “한 번만 실행될 코드”인지, “여러 번 실행될 코드”인지 구분했는가

init_db.py는 보통 이름만 보면 “초기화”라 1번만 돌릴 것 같지만,
실제로는 여러 번 돌릴 수 있다.

그래서 여기서 중요한 사고는 이거다.

“이 코드는 실수로 두 번 실행돼도 안전해야 하나?”

네 코드에서는 그걸 어느 정도 생각했다.

하지만 나중에 틀릴 수도 있는 이유
migration이 수동이라 누적되면 지저분해짐
schema.sql 쪼개기 단순 split(";")는 복잡한 SQL에서 위험
DB dialect 차이가 더 늘어나면 if is_postgres() 분기가 많아짐
실무 규모 커지면 전용 migration tool 필요

1. 이 코드는 무엇이 바뀔 가능성이 있는지 고려해서 분리했다.”
2 “이 코드는 한 번만 실행되는지, 여러 번 실행될 수 있는지 기준으로 안전성을 다르게 잡았다.”
3 “범용성을 얻는 대신 복잡도가 올라간다는 걸 알고 선택했다.”
4 “초기 생성과 기존 구조 변경은 다르기 때문에 구분해서 봤다.”
5 “성공 흐름만이 아니라 실패 흐름과 복구 방식까지 고려했다.”

"""
