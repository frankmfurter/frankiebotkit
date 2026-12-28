import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from frankiebotkit.schedule import ScheduleKind, parse_schedule, parse_schedule_result


class ScheduleParserTests(unittest.TestCase):
    now = datetime(2026, 1, 1, 9)  # Thursday

    def test_consumed_spans_leave_original_reminder_body(self):
        result = parse_schedule_result('Позвонить Маме завтра в 09:30', now=self.now)
        self.assertEqual(result.matched_text, 'завтра в 09:30')
        self.assertEqual(result.remaining_text, 'Позвонить Маме')
        self.assertEqual(result.ambiguities, ())
        self.assertEqual(result.schedule.next_at_or_after(self.now), datetime(2026, 1, 2, 9, 30))

    def test_ordinary_words_do_not_create_schedules(self):
        for text in ['купить чай', 'Купить чай и печенье', 'Каждый человек', 'Часы работы', 'проверить среднюю цену']:
            with self.subTest(text=text):
                self.assertIsNone(parse_schedule(text, now=self.now))

    def test_bare_time_is_once_and_strictly_future(self):
        for text, day, hour in [('в 09:00', 2, 9), ('08:30', 2, 8), ('10ч', 1, 10)]:
            with self.subTest(text=text):
                schedule = parse_schedule(text, now=self.now)
                self.assertEqual(schedule.kind, ScheduleKind.ONCE)
                when = datetime(2026, 1, day, hour, 30 if text == '08:30' else 0)
                self.assertEqual(schedule.next_at_or_after(self.now), when)
                self.assertIsNone(schedule.next_at_or_after(when + timedelta(seconds=1)))

    def test_qualified_hours(self):
        for phrase, hour in [('3 часа утра', 3), ('3 часа дня', 15), ('12 ночи', 0),
                             ('12 дня', 12), ('3 PM', 15), ('10ч', 10)]:
            with self.subTest(phrase=phrase):
                schedule = parse_schedule('каждый день в ' + phrase, now=self.now)
                self.assertEqual(schedule.next_at_or_after(self.now),
                                 datetime(2026, 1, 2 if hour < 9 else 1, hour))

    def test_single_weekday_and_explicit_repetition(self):
        for text in ['в пн', 'в понедельник']:
            with self.subTest(text=text):
                schedule = parse_schedule(text, now=self.now)
                self.assertEqual(schedule.kind, ScheduleKind.ONCE)
                self.assertEqual(schedule.next_at_or_after(self.now), datetime(2026, 1, 5))
        schedule = parse_schedule('каждый пн в 08:00', now=self.now)
        self.assertEqual(schedule.next_at_or_after(datetime(2026, 1, 6)), datetime(2026, 1, 12, 8))

    def test_weekday_lists_and_business_days(self):
        for text, first, second in [('по пн, ср и пт в 10:00', 2, 5),
                                    ('по будням в 10:00', 1, 2),
                                    ('по выходным в 10:00', 3, 4)]:
            with self.subTest(text=text):
                schedule = parse_schedule(text, now=self.now)
                when = datetime(2026, 1, first, 10)
                self.assertEqual(schedule.next_at_or_after(self.now), when)
                self.assertEqual(schedule.next_at_or_after(when + timedelta(seconds=1)),
                                 datetime(2026, 1, second, 10))

    def test_ambiguous_time(self):
        result = parse_schedule_result('Звонок в 10:00 или в 12:00', now=self.now)
        self.assertTrue(result.ambiguities)
        self.assertIsNone(result.schedule)
        for text in ['в 25:00', 'в 24:61', 'вчера в 09:00', 'в пн в чт']:
            with self.subTest(text=text):
                result = parse_schedule_result(text, now=self.now)
                self.assertIsNone(result.schedule)
                self.assertTrue(result.ambiguities)

    def test_month_dates(self):
        for text, expected in [('31 декабря 2026 в 10:00', datetime(2026, 12, 31, 10)),
                               ('каждое 31 число в 12:00', datetime(2026, 1, 31, 12)),
                               ('каждое 29 февраля', datetime(2028, 2, 29))]:
            with self.subTest(text=text):
                schedule = parse_schedule(text, now=self.now)
                self.assertEqual(schedule.next_at_or_after(self.now), expected)
        self.assertIsNone(parse_schedule('31 февраля в 05:00', now=self.now))
        self.assertIsNone(parse_schedule('29 февраля 2025', now=self.now))

    def test_relative_reminder_and_fixed_interval(self):
        delay = parse_schedule('через час 30 минут', now=self.now)
        self.assertEqual(delay.next_at_or_after(self.now), datetime(2026, 1, 1, 10, 30))
        interval = parse_schedule('каждые 15 мин', now=self.now)
        self.assertEqual(interval.kind, ScheduleKind.INTERVAL)
        self.assertEqual(interval.next_at_or_after(self.now), datetime(2026, 1, 1, 9, 15))

    def test_composite_interval_and_singular_delays(self):
        interval = parse_schedule_result('каждые 2 часа 15 минут проверить почту', now=self.now)
        self.assertEqual(interval.schedule.every, timedelta(minutes=135))
        self.assertEqual(interval.remaining_text, 'проверить почту')
        delay = parse_schedule('через минуту', now=self.now)
        self.assertEqual(delay.next_at_or_after(self.now), self.now + timedelta(minutes=1))
        result = parse_schedule_result('на завтра в 10ч', now=self.now)
        self.assertEqual(result.remaining_text, '')

    def test_job_timezone_and_dst_fold(self):
        clock = datetime(2026, 11, 1, 5, 45, tzinfo=timezone.utc)
        schedule = parse_schedule('в 01:30', now=clock, timezone='America/New_York')
        self.assertEqual(schedule.next_at_or_after(clock), datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc))
        berlin = ZoneInfo('Europe/Berlin')
        clock = datetime(2026, 3, 29, 1, 30, tzinfo=berlin)
        delay = parse_schedule('через час', now=clock)
        self.assertEqual(delay.next_at_or_after(clock), datetime(2026, 3, 29, 3, 30, tzinfo=berlin))

    def test_explicit_weekly_cue_preserves_weekday(self):
        for phrase in ("раз в неделю в 10:00", "в 10:00 еженедельно"):
            with self.subTest(phrase=phrase):
                result = parse_schedule_result(phrase, now=self.now)
                self.assertEqual(result.remaining_text, "")
                self.assertEqual(result.schedule.kind, ScheduleKind.CALENDAR)
                when = datetime(2026, 1, 1, 10)
                self.assertEqual(result.schedule.next_at_or_after(self.now), when)
                self.assertEqual(result.schedule.next_after(when), when + timedelta(days=7))

    def test_conflicting_duration_or_repeat_is_not_silently_discarded(self):
        for phrase in ("через час или 30 минут", "через минуту каждый день",
                       "через час в пятницу", "в 10:00 раз в два дня", "в 10:00 и в 11:00"):
            with self.subTest(phrase=phrase):
                result = parse_schedule_result(phrase, now=self.now)
                self.assertTrue(result.ambiguities)
                self.assertIsNone(result.schedule)

    def test_calendar_start_does_not_change_wall_rule_to_elapsed_interval(self):
        for phrase in ('каждый день начиная с завтра в 10:00','каждый день в 10:00 начиная с завтра'):
            with self.subTest(phrase=phrase):
                schedule = parse_schedule(phrase, now=self.now)
                self.assertEqual(schedule.kind, ScheduleKind.CALENDAR)
                self.assertEqual(schedule.next_after(self.now), datetime(2026, 1, 2, 10))
        result = parse_schedule_result('каждый день в 09:00 начиная с 15 мая 2028 г. проверить почту', now=self.now)
        self.assertEqual(result.schedule.next_after(self.now), datetime(2028, 5, 15, 9))
        self.assertEqual(result.remaining_text, 'проверить почту')

    def test_singular_interval_with_minutes_keeps_entire_duration(self):
        result = parse_schedule_result('каждый час 30 минут позвонить', now=self.now)
        self.assertEqual(result.schedule.every, timedelta(minutes=90))
        self.assertEqual(result.remaining_text, 'позвонить')

    def test_dotted_time_needs_a_prefix_and_does_not_match_prices_or_dates(self):
        self.assertIsNone(parse_schedule('оплатить 10.50 евро', now=self.now))
        self.assertIsNone(parse_schedule('собрание 24.12.2026 в 10:00', now=self.now))
        self.assertEqual(parse_schedule('в 10.30', now=self.now).next_after(self.now),
                         datetime(2026, 1, 1, 10, 30))

    def test_month_inflections_and_invalid_days(self):
        for phrase in ('в мае', 'в мае в 09:00', 'каждый май в 09:00'):
            with self.subTest(phrase=phrase):
                rule = parse_schedule(phrase, now=self.now)
                self.assertEqual(rule.next_after(self.now).date(), datetime(2026, 5, 1).date())
        for phrase in ('32 января в 10:00', 'в 11:00 или 15'):
            with self.subTest(phrase=phrase):
                result = parse_schedule_result(phrase, now=self.now)
                self.assertIsNone(result.schedule)
                self.assertTrue(result.ambiguities)
