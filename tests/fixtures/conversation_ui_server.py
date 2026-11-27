"""Disposable backend for ConversationHistoryUITests; never opens the user's DB.

Run from the repository root:
    .venv/bin/python tests/fixtures/conversation_ui_server.py
"""
from datetime import datetime, timedelta
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tests.test_support import temporary_sqlite_database


def main():
    with temporary_sqlite_database():
        import uvicorn
        from aria_core.db.chat_history import save_message
        from aria_core.db.connection import get_conn
        from apps.server.main import app

        user = "recent-conversation-ui"
        now = datetime.now(ZoneInfo("Asia/Seoul")).replace(hour=10, minute=0, second=0, microsecond=0)
        rows = [
            ("user", "어제 남긴 첫 이야기", now - timedelta(days=1)),
            ("assistant", "어제의 이야기도 원문 그대로 다시 읽을 수 있어요.", now - timedelta(days=1) + timedelta(seconds=1)),
            ("user", "오늘 할 일을 정리해 줘", now),
            ("assistant", "오늘 챙길 일은 세 가지예요.\n\n오전에는 책상 정리를 하고, 오후에는 도서관에서 책을 반납해요.\n저녁에는 산책을 하고 내일 필요한 준비물을 챙겨 보세요.\n\n" * 5, now + timedelta(seconds=1)),
            ("assistant", "좋은 아침이에요. 오늘 일정을 차근차근 살펴볼까요?", now + timedelta(minutes=10)),
            ("user", "이따가 다시 알려 줘", now + timedelta(minutes=11)),
            ("assistant", "ARIA가 잠시 후 알려드릴게요.", now + timedelta(minutes=11, seconds=1)),
        ]
        conn = get_conn()
        conn.execute("INSERT INTO users (id, name) VALUES (?, ?)", (user, "미리보기"))
        conn.commit()
        conn.close()
        for role, text, at in rows:
            mid = save_message(role, text, user_id=user, session_date=at.date().isoformat())
            conn = get_conn()
            conn.execute("UPDATE chat_history SET created_at = ? WHERE id = ?", (at.isoformat(), mid))
            conn.commit()
            conn.close()
        uvicorn.run(app, host="127.0.0.1", port=8774, lifespan="off", log_level="warning")


if __name__ == "__main__":
    main()
