"""주 단위 표현(띄어쓰기 포함)과 어미가 붙은 STT 오인식 교정."""
from datetime import date, datetime
import unittest

from apps.server.nlp.date_parser import parse_date_range, parse_datetime
from apps.server.nlp.stt_corrector import correct

# 2026-08-06 목요일. 이번 주 월요일은 8/3이다.
NOW = datetime(2026, 8, 6, 9)


class KoreanWeekOffsetTests(unittest.TestCase):
    def test_weekday_with_week_modifier_regardless_of_spacing(self):
        for text, expected in [
            ("이번 주 화요일", datetime(2026, 8, 4, 9)),
            ("다음 주 화요일", datetime(2026, 8, 11, 9)),
            ("다다음 주 화요일", datetime(2026, 8, 18, 9)),
            ("다다음주 화요일", datetime(2026, 8, 18, 9)),
            ("다음 다음 주 화요일", datetime(2026, 8, 18, 9)),
            ("지난 주 화요일", datetime(2026, 7, 28, 9)),
        ]:
            with self.subTest(text=text):
                self.assertEqual(parse_datetime(text, now=NOW), expected)

    def test_week_ranges(self):
        self.assertEqual(parse_date_range("다음 주", now=NOW), (date(2026, 8, 10), date(2026, 8, 16)))
        self.assertEqual(parse_date_range("다다음 주", now=NOW), (date(2026, 8, 17), date(2026, 8, 23)))

    def test_weekend_ranges_follow_week_modifier(self):
        for text, saturday in [
            ("주말", date(2026, 8, 8)),
            ("이번 주말", date(2026, 8, 8)),
            ("다음주말", date(2026, 8, 15)),
            ("다음 주말", date(2026, 8, 15)),
            ("다다음 주말", date(2026, 8, 22)),
            ("지난 주말", date(2026, 8, 1)),
        ]:
            with self.subTest(text=text):
                self.assertEqual(parse_date_range(text, now=NOW), (saturday, date.fromordinal(saturday.toordinal() + 1)))


class SttEndingCorrectionTests(unittest.TestCase):
    def test_misheard_noun_with_attached_ending_is_corrected(self):
        for text, expected in [
            ("취쇼해줘", "취소해줘"),
            ("일정 취쇼해줘", "일정 취소해줘"),
            ("추까했어", "추가했어"),
            ("완뇨됐어", "완료됐어"),
            ("취쇼", "취소"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(correct(text), expected)

    def test_ordinary_words_are_left_alone(self):
        # 부분 문자열로 바꾸면 깨지는 말들. "사게해줘"가 "삭제해줘"가 되면 지우기 명령이 된다.
        for text in ["이정도면 돼", "네일샵 예약해줘", "사게해줘", "하긴해"]:
            with self.subTest(text=text):
                self.assertEqual(correct(text), text)


if __name__ == "__main__":
    unittest.main()
