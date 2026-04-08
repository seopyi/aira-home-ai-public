"""
주간/일일 리포트 FCM 스케줄러

기능:
- 매일 아침 08:00 - 일일 컨디션 요약 FCM 푸시
- 매주 일요일 20:00 - 주간 리포트 FCM 푸시
- 매월 1일 08:00 - 월간 리포트 FCM 푸시

실행 방법:
  단독: python weekly_report_scheduler.py
  통합: from weekly_report_scheduler import start_scheduler_thread; start_scheduler_thread()
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

logger = logging.getLogger("report_scheduler")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    fh = logging.FileHandler(log_dir / "report_scheduler.log", encoding="utf-8")
    fh.setFormatter(fmt)
    fh.setLevel(logging.INFO)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    sh.setLevel(logging.INFO)
    logger.addHandler(fh)
    logger.addHandler(sh)

# FCM 초기화 (선택적)
try:
    from fcm_sender import FCMSender as _FCMSender
    _fcm = _FCMSender()
    _HAS_FCM = True
except Exception:
    _fcm = None
    _HAS_FCM = False

# 스케줄 설정
DAILY_REPORT_HOUR = 8       # 매일 아침 08:00
WEEKLY_REPORT_WEEKDAY = 6   # 0=월, 6=일 (일요일)
WEEKLY_REPORT_HOUR = 20     # 일요일 저녁 20:00
MONTHLY_REPORT_DAY = 1      # 매월 1일
MONTHLY_REPORT_HOUR = 8     # 오전 08:00

# 마지막 실행 날짜 추적 (재발송 방지)
_last_daily: str = ""
_last_weekly: str = ""
_last_monthly: str = ""


def _send_daily_report() -> None:
    """오늘 컨디션 요약 FCM 발송"""
    try:
        from condition_score import get_score_summary
        summary = get_score_summary()
        # 첫 줄만 추출 (score 정보)
        first_line = summary.split("\n")[0] if summary else "컨디션 데이터 없음"
        logger.info("일일 리포트 발송: %s", first_line)
        if _HAS_FCM:
            _fcm.condition_alert(
                score=_extract_score(summary),
                advice=first_line,
            )
    except Exception as e:
        logger.error("일일 리포트 발송 실패: %s", e)


def _send_weekly_report() -> None:
    """주간 리포트 FCM 발송"""
    try:
        from weekly_report import get_weekly_report_text
        report = get_weekly_report_text(weeks_ago=0)
        logger.info("주간 리포트 발송")
        if _HAS_FCM:
            _fcm.weekly_report_ready()
        logger.info("주간 리포트 내용 (앞 200자): %s", report[:200])
    except Exception as e:
        logger.error("주간 리포트 발송 실패: %s", e)


def _send_monthly_report() -> None:
    """월간 리포트 FCM 발송"""
    try:
        from weekly_report import get_monthly_report_text
        report = get_monthly_report_text(months_ago=0)
        logger.info("월간 리포트 발송")
        if _HAS_FCM:
            from fcm_sender import send_push_to_user
            send_push_to_user(
                title="📊 이번 달 리포트",
                body="이번 달 건강/수면/활동 리포트가 준비됐어요!",
                data={"type": "monthly_report"},
            )
        logger.info("월간 리포트 내용 (앞 200자): %s", report[:200])
    except Exception as e:
        logger.error("월간 리포트 발송 실패: %s", e)


def _extract_score(summary: str) -> int:
    """컨디션 요약 텍스트에서 점수 추출 (실패 시 5 반환)"""
    import re
    m = re.search(r"(\d+)\s*점", summary)
    return int(m.group(1)) if m else 5


def run_loop(poll_interval: int = 60) -> None:
    """리포트 스케줄 폴링 루프"""
    global _last_daily, _last_weekly, _last_monthly
    logger.info("Report scheduler started")

    while True:
        try:
            now = datetime.now()
            date_str = now.strftime("%Y-%m-%d")
            week_str = now.strftime("%Y-W%W")
            month_str = now.strftime("%Y-%m")

            # 일일 리포트 (매일 08:00)
            if now.hour == DAILY_REPORT_HOUR and now.minute < 2 and _last_daily != date_str:
                _last_daily = date_str
                _send_daily_report()

            # 주간 리포트 (매주 일요일 20:00)
            if (now.weekday() == WEEKLY_REPORT_WEEKDAY
                    and now.hour == WEEKLY_REPORT_HOUR
                    and now.minute < 2
                    and _last_weekly != week_str):
                _last_weekly = week_str
                _send_weekly_report()

            # 월간 리포트 (매월 1일 08:00)
            if (now.day == MONTHLY_REPORT_DAY
                    and now.hour == MONTHLY_REPORT_HOUR
                    and now.minute < 2
                    and _last_monthly != month_str):
                _last_monthly = month_str
                _send_monthly_report()

        except KeyboardInterrupt:
            logger.info("Report scheduler stopped by KeyboardInterrupt")
            break
        except Exception as e:
            logger.exception("Report scheduler loop error: %s", e)

        time.sleep(poll_interval)


def start_scheduler_thread(poll_interval: int = 60) -> threading.Thread:
    """
    백그라운드 스레드로 리포트 스케줄러 실행.
    voice_assistant.py 또는 web_app.py 시작 시 호출.
    """
    t = threading.Thread(
        target=run_loop, args=(poll_interval,),
        daemon=True, name="ReportSchedulerThread"
    )
    t.start()
    logger.info("Report scheduler thread started (daemon)")
    return t


if __name__ == "__main__":
    run_loop()
