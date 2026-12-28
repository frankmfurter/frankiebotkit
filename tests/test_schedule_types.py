import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from frankiebotkit import (
    EveryDay, EveryHour, EveryWeek, Hour, Minute, Schedule, ScheduleKind,
    Weekdays, parse_schedule, parse_schedule_result, schedule_from_datetime,
)


class ScheduleTypeTests(unittest.TestCase):
    def test_explicit_bounds_and_legacy_inclusive_query(self):
        instant = datetime(2026, 1, 2, 10, 0, 0, 123456, tzinfo=timezone(timedelta(hours=3)))
        schedule = schedule_from_datetime(instant)
        encoded = Schedule.string_from_schedule(schedule)
        restored = Schedule.schedule_from_string(encoded)
        self.assertEqual(restored.kind, ScheduleKind.ONCE)
        self.assertEqual(restored.next_at_or_after(instant), instant)
        self.assertEqual(restored.get_next_datetime(instant), instant)
        self.assertIsNone(restored.next_after(instant))
        self.assertEqual(restored.get_initial_datetime(instant + timedelta(days=1)), instant)
        self.assertEqual(restored.copy().to_string(), encoded)

    def test_interval_anchor_is_exact_including_microseconds(self):
        start = datetime(2026, 1, 1, 12, 35, 40, 123456)
        period = timedelta(minutes=90, microseconds=7)
        interval = Schedule.interval(period, start=start).copy()
        self.assertEqual(interval.kind, ScheduleKind.INTERVAL)
        self.assertEqual(interval.next_after(start - timedelta(days=5)), start)
        self.assertEqual(interval.next_at_or_after(start + period), start + period)
        self.assertEqual(interval.next_after(start + period), start + 2 * period)
        self.assertEqual(interval.next_at_or_after(start + period * 1001 - timedelta(seconds=1)),
                         start + period * 1001)
        for seconds in (0, -1):
            with self.assertRaises(ValueError):
                Schedule.interval(timedelta(seconds=seconds), start=start)

    def test_legacy_hours_still_align_to_wall_clock(self):
        raw = "2026-01-02T09:55:00#every_hour=2;minute=30"
        legacy = Schedule.schedule_from_string(raw)
        self.assertEqual(legacy.kind, ScheduleKind.CALENDAR)
        self.assertEqual(legacy.to_string(), raw)
        self.assertEqual(legacy.next_after(datetime(2026, 1, 2, 9, 55)), datetime(2026, 1, 2, 11, 30))
        self.assertEqual(Schedule(datetime(2026, 1, 2, 9, 55), [EveryHour(2), Minute(30)]).to_string(), raw)

    def test_multiple_weekdays_skip_elapsed_days_and_preserve_week_anchor(self):
        schedule = Schedule.calendar(
            [EveryWeek(2), Weekdays(5, 1, 5), Hour(9)], start=datetime(2026, 1, 5, 8)
        )
        restored = Schedule.schedule_from_string(schedule.to_string())
        self.assertEqual(restored.next_at_or_after(datetime(2026, 1, 5, 9)), datetime(2026, 1, 5, 9))
        self.assertEqual(restored.next_after(datetime(2026, 1, 5, 9)), datetime(2026, 1, 9, 9))
        self.assertEqual(restored.next_after(datetime(2026, 1, 9, 9)), datetime(2026, 1, 19, 9))
        self.assertIn("пятницу", restored.transcribe())
        for days in ((), (0,), (8,)):
            with self.assertRaises(ValueError):
                Weekdays(*days)

    def test_wall_days_and_elapsed_days_diverge_at_dst(self):
        zone = ZoneInfo("Europe/Berlin")
        start = datetime(2026, 3, 28, 9, tzinfo=zone)
        calendar = Schedule.calendar([EveryDay(1), Hour(9)], start=start)
        interval = Schedule.interval(timedelta(days=1), start=start)
        self.assertEqual(calendar.next_after(start), datetime(2026, 3, 29, 9, tzinfo=zone))
        self.assertEqual(interval.next_after(start), datetime(2026, 3, 29, 10, tzinfo=zone))

    def test_aware_calendar_preview_accepts_minimum_datetime(self):
        schedule = Schedule.calendar([EveryDay(1), Hour(9)], start=datetime(2026, 1, 1))
        self.assertEqual(
            schedule.next_at_or_after(datetime.min.replace(tzinfo=timezone.utc)),
            datetime(2026, 1, 1, 9, tzinfo=timezone.utc),
        )

    def test_daily_gap_and_fold_are_single_calendar_occurrences(self):
        zone = ZoneInfo("Europe/Berlin")
        schedule = Schedule.calendar(
            [EveryDay(1), Hour(2), Minute(30)], start=datetime(2026, 1, 1)
        )
        schedule = Schedule.schedule_from_string(schedule.to_string())
        rolled = datetime(2026, 3, 29, 1, 30, tzinfo=timezone.utc)
        for query in (
            datetime(2026, 3, 29, 1, 59, tzinfo=zone),
            datetime(2026, 3, 29, 3, 15, tzinfo=zone),
            rolled.astimezone(zone),
        ):
            with self.subTest(query=query):
                self.assertEqual(schedule.next_at_or_after(query).astimezone(timezone.utc), rolled)
        self.assertEqual(
            schedule.next_after(rolled.astimezone(zone)).astimezone(timezone.utc),
            datetime(2026, 3, 30, 0, 30, tzinfo=timezone.utc),
        )
        first = datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc)
        self.assertEqual(schedule.next_at_or_after(first.astimezone(zone)).astimezone(timezone.utc), first)
        self.assertEqual(
            schedule.next_after(datetime(2026, 10, 25, 1, 15, tzinfo=timezone.utc).astimezone(zone))
            .astimezone(timezone.utc),
            datetime(2026, 10, 26, 1, 30, tzinfo=timezone.utc),
        )

    def test_review_examples_through_persistence(self):
        now = datetime(2026, 1, 1, 9)
        for phrase, target in [
            ("через минуту", datetime(2026, 1, 1, 9, 1)),
            ("через час 30 минут", datetime(2026, 1, 1, 10, 30)),
            ("в пн в 09:00", datetime(2026, 1, 5, 9)),
            ("в понедельник в 09:00", datetime(2026, 1, 5, 9)),
            ("в 10ч", datetime(2026, 1, 1, 10)),
            ("в 10:00", datetime(2026, 1, 1, 10)),
        ]:
            with self.subTest(phrase=phrase):
                schedule = Schedule.schedule_from_string(parse_schedule(phrase, now=now).to_string())
                self.assertEqual(schedule.kind, ScheduleKind.ONCE)
                self.assertEqual(schedule.get_initial_datetime(now), target)
                self.assertIsNone(schedule.next_after(target))
        self.assertIsNone(parse_schedule("купить чай", now=now))
        weekly = parse_schedule("каждый понедельник и пятницу в 09:00", now=now)
        weekly = Schedule.schedule_from_string(weekly.to_string())
        self.assertEqual(weekly.next_at_or_after(now), datetime(2026, 1, 2, 9))
        self.assertEqual(weekly.next_after(datetime(2026, 1, 2, 9)), datetime(2026, 1, 5, 9))
        early = parse_schedule("каждый день в 3 часа утра", now=now)
        self.assertEqual(early.next_at_or_after(now), datetime(2026, 1, 2, 3))

    def test_existing_bare_time_row_keeps_daily_semantics(self):
        raw = "2026-01-01T09:00:00#every_day=1;hour=10;minute=0"
        legacy = Schedule.schedule_from_string(raw)
        new = parse_schedule("в 10:00", now=datetime(2026, 1, 1, 9))
        due = datetime(2026, 1, 1, 10)
        self.assertEqual(legacy.to_string(), raw)
        self.assertEqual(legacy.next_at_or_after(due), new.next_at_or_after(due))
        self.assertEqual(legacy.next_after(due), due + timedelta(days=1))
        self.assertIsNone(new.next_after(due))

    def test_explicit_start_preserves_clock_and_week_anchor(self):
        now = datetime(2026, 1, 1, 9)
        for phrase, first, second in (
            ("каждый понедельник начиная с 15 мая 2028 г. в 09:00",
             datetime(2028, 5, 15, 9), datetime(2028, 5, 22, 9)),
            ("каждые 2 недели начиная с 17 мая 2028 г. в 14:30",
             datetime(2028, 5, 17, 14, 30), datetime(2028, 5, 31, 14, 30)),
            ("каждый день начиная с понедельника в 09:00",
             datetime(2026, 1, 5, 9), datetime(2026, 1, 6, 9)),
        ):
            with self.subTest(phrase=phrase):
                result = parse_schedule_result(phrase, now=now)
                self.assertFalse(result.ambiguities)
                self.assertIsNotNone(result.schedule)
                schedule = Schedule.schedule_from_string(result.schedule.to_string())
                self.assertEqual(schedule.kind, ScheduleKind.CALENDAR)
                self.assertEqual(schedule.next_after(now), first)
                self.assertEqual(schedule.next_after(first), second)

    def test_daily_in_month_rejects_unsupported_combination(self):
        result = parse_schedule_result("каждый день в мае в 09:00", now=datetime(2026, 1, 1, 9))
        self.assertIsNone(result.schedule)
        self.assertTrue(result.ambiguities)

    def test_nested_repeats_reset_at_calendar_boundaries(self):
        now = datetime(2026, 1, 1)
        for phrase, first, second, before_boundary, boundary in (
            ("каждый день каждые 2 часа", now, now + timedelta(hours=2),
             now + timedelta(hours=22), now + timedelta(days=1)),
            ("каждый час каждые 15 минут", now, now + timedelta(minutes=15),
             now + timedelta(minutes=45), now + timedelta(hours=1)),
        ):
            with self.subTest(phrase=phrase):
                result = parse_schedule_result(phrase, now=now)
                self.assertFalse(result.ambiguities)
                self.assertIsNotNone(result.schedule)
                schedule = Schedule.schedule_from_string(result.schedule.to_string())
                self.assertEqual(schedule.kind, ScheduleKind.CALENDAR)
                self.assertEqual(schedule.next_at_or_after(now), first)
                self.assertEqual(schedule.next_after(first), second)
                self.assertEqual(schedule.next_after(before_boundary), boundary)

    def test_uncued_duration_parts_remain_elapsed_intervals(self):
        now = datetime(2026, 1, 1, 9, 7)
        for phrase, minutes in (("каждые 2 часа 15 минут", 135), ("каждый час 30 минут", 90)):
            with self.subTest(phrase=phrase):
                schedule = parse_schedule(phrase, now=now)
                self.assertEqual(schedule.kind, ScheduleKind.INTERVAL)
                self.assertEqual(schedule.every, timedelta(minutes=minutes))
                self.assertEqual(schedule.next_after(now), now + timedelta(minutes=minutes))

    def test_calendar_date_children_and_mixed_duration_rejection(self):
        now = datetime(2026, 1, 1, 9)
        for phrase, first, second in (
            ("каждый месяц 15 числа в 09:00", datetime(2026, 1, 15, 9), datetime(2026, 2, 15, 9)),
            ("каждый год 15 мая в 09:00", datetime(2026, 5, 15, 9), datetime(2027, 5, 15, 9)),
        ):
            with self.subTest(phrase=phrase):
                result = parse_schedule_result(phrase, now=now)
                self.assertFalse(result.ambiguities)
                schedule = Schedule.schedule_from_string(result.schedule.to_string())
                self.assertEqual(schedule.kind, ScheduleKind.CALENDAR)
                self.assertEqual(schedule.next_after(now), first)
                self.assertEqual(schedule.next_after(first), second)
        for phrase in ("каждые 2 часа 15 минут каждые 5 секунд", "каждый день каждые 2 часа 15 минут"):
            with self.subTest(phrase=phrase):
                result = parse_schedule_result(phrase, now=now)
                self.assertIsNone(result.schedule)
                self.assertTrue(result.ambiguities)
