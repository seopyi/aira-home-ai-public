"""
캘린더 CRUD 테스트

실행: python test_calendar.py
"""

from datetime import datetime, timedelta

from db.calendar import add_event, add_task, format_events_for_gpt, format_tasks_for_gpt, list_events, list_tasks


def main():
    today = datetime.now()
    t1 = (today + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S")
    t2 = (today + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%S")

    add_event("default", "테스트 회의", t1, t2, location="회의실")
    add_task("default", "코드 리뷰", due_at=t1)

    events = list_events(start_date=today.strftime("%Y-%m-%d") + "T00:00:00")
    tasks = list_tasks()

    print("[일정]")
    print(format_events_for_gpt(events))
    print("\n[할일]")
    print(format_tasks_for_gpt(tasks))


if __name__ == "__main__":
    main()
