import unittest
from datetime import datetime

from frankiebotkit import (
    Day, EveryDay, EveryMonth, EveryYear, Hour, Minute, Month, Schedule, Year,
)


class ScheduleTests(unittest.TestCase):
    def test_monthly_31st_skips_short_months_after_run(self):
        schedule = Schedule(datetime(2026, 1, 1), [EveryMonth(1), Day(31), Hour(9)])
        schedule = Schedule.schedule_from_string(schedule.to_string())
        self.assertEqual(
            schedule.get_next_datetime(datetime(2026, 1, 31, 9, 0, 0, 1)),
            datetime(2026, 3, 31, 9),
        )

    def test_leap_day_skips_century_and_preserves_interval(self):
        schedule = Schedule(datetime(2096, 1, 1), [EveryYear(2), Month(2), Day(29)])
        self.assertEqual(
            schedule.get_next_datetime(datetime(2096, 3, 1)),
            datetime(2104, 2, 29),
        )

    def test_impossible_recurrence_terminates(self):
        schedule = Schedule(datetime(2026, 1, 1), [EveryYear(1), Month(2), Day(31)])
        self.assertIsNone(schedule.get_next_datetime(datetime(2026, 1, 1)))

    def test_nested_recurrence_respects_fixed_year_boundary(self):
        schedule = Schedule(datetime(2026, 1, 1), [Year(2026), EveryMonth(1), Day(31)])
        self.assertIsNone(schedule.get_next_datetime(datetime(2026, 12, 31, 1)))

    def test_expired_fixed_schedule(self):
        schedule = Schedule(datetime(2025, 1, 1), [Year(2026), Month(1), Day(1)])
        self.assertIsNone(schedule.get_next_datetime(datetime(2026, 1, 2)))

    def test_daily_run_is_inclusive_and_advances_after_execution(self):
        schedule = Schedule(datetime(2026, 1, 1), [EveryDay(1), Hour(9), Minute(30)])
        when = datetime(2026, 1, 1, 9, 30)
        self.assertEqual(schedule.get_next_datetime(when), when)
        self.assertEqual(
            schedule.get_next_datetime(when.replace(microsecond=1)),
            datetime(2026, 1, 2, 9, 30),
        )

    def test_no_representable_future_leap_day(self):
        schedule = Schedule(datetime(9997, 1, 1), [EveryYear(1), Month(2), Day(29)])
        self.assertIsNone(schedule.get_next_datetime(datetime(9997, 1, 1)))
