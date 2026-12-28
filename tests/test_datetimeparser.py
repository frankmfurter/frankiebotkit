import datetime as dt
import unittest
from zoneinfo import ZoneInfo

from frankiebotkit import (
    MonthExceededError,
    find_date_substring,
    find_time_substring,
    find_timedelta_substring,
    parse_date_time,
)


class DateTimeParserTests(unittest.TestCase):
    clock = dt.datetime(2024, 1, 31, 9, 20)

    def test_relative_durations(self):
        for phrase, expected in [
            ("через минуту", self.clock + dt.timedelta(minutes=1)),
            ("через час 30 минут", self.clock + dt.timedelta(minutes=90)),
            ("через 2 часа 15 минут", self.clock + dt.timedelta(minutes=135)),
            ("Через 2ч15м", self.clock + dt.timedelta(minutes=135)),
            ("через неделю и 2 дня", self.clock + dt.timedelta(days=9)),
            ("через месяц", dt.datetime(2024, 2, 29, 9, 20)),
        ]:
            with self.subTest(phrase=phrase):
                source = f"Напомни {phrase} проверить отчёт"
                self.assertEqual(parse_date_time(source, now=self.clock), (expected, "Напомни проверить отчёт"))

    def test_invalid_or_incomplete_durations(self):
        for phrase in ("через", "через дорогу", "через минутку", "через 2", "через 0 часов",
                       "через час 30", "через -2 часа", "через 9999999999999999 дней"):
            with self.subTest(phrase=phrase):
                self.assertIsNone(find_timedelta_substring(phrase, now=self.clock))
                self.assertEqual(parse_date_time(phrase, now=self.clock), (None, phrase))

    def test_elapsed_hour_across_spring_transition(self):
        clock = dt.datetime(2025, 3, 30, 1, 30, tzinfo=ZoneInfo("Europe/Berlin"))
        result = find_timedelta_substring("через час", now=clock)
        self.assertEqual(result.result, clock.replace(hour=3))

    def test_qualified_and_short_times(self):
        for phrase, hour, minute in [
            ("3 часа утра", 3, 0), ("в 3 утра", 3, 0), ("в 3 дня", 15, 0),
            ("в 3 вечера", 15, 0), ("в 12 ночи", 0, 0), ("в 12 дня", 12, 0),
            ("в 10:30 вечера", 22, 30), ("10ч", 10, 0), ("в 10", 10, 0),
            ("10ч30м", 10, 30), ("10:30 PM", 22, 30), ("12 AM", 0, 0),
        ]:
            with self.subTest(phrase=phrase):
                expected = dt.datetime(2024, 2, 1, hour, minute)
                self.assertEqual(parse_date_time(f"Завтра {phrase} Текст", now=self.clock), (expected, "Текст"))

    def test_clock_rollover_and_unmatched_text(self):
        self.assertEqual(parse_date_time("в 3 утра", now=self.clock), (dt.datetime(2024, 2, 1, 3), ""))
        self.assertEqual(parse_date_time("на завтра на 10:30", now=self.clock), (dt.datetime(2024, 2, 1, 10, 30), ""))
        for source in ("код 123", "через", "в 10 минут", "в 25:30", "в 10:61", "3 части", "отправить все средства"):
            with self.subTest(source=source):
                self.assertEqual(parse_date_time(source, now=self.clock), (None, source))

    def test_absolute_offsets_for_bounded_search(self):
        for finder, phrase, kwargs in [
            (find_date_substring, "Во Вторник", {"now": self.clock}),
            (find_time_substring, "в 10:45:12", {}),
            (find_timedelta_substring, "через минуту", {"now": self.clock}),
        ]:
            with self.subTest(phrase=phrase):
                source = f"{phrase} ... {phrase} ... {phrase}"
                start = len(phrase) + 5
                match = finder(source, start, start + len(phrase), **kwargs)
                self.assertEqual((match.start_pos, match.end_pos), (start, start + len(phrase)))
                self.assertIsNone(finder(source, 0, 0, **kwargs))

    def test_invalid_date_uses_absolute_error_positions(self):
        with self.assertRaises(MonthExceededError) as error:
            find_date_substring("текст 31 февраля", 6, now=self.clock)
        self.assertEqual((error.exception.start_pos, error.exception.end_pos), (6, 16))
