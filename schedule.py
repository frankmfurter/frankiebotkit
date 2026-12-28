import datetime
import logging
from copy import copy, deepcopy
from enum import Enum
from typing import Self

from .timezone import now_local

components_by_string_name = {}


def save_component(name_string):
    def save_component_decorator(cls):
        components_by_string_name[name_string] = cls
        cls.get_string = lambda self: f"{name_string}={self.number}"
        return cls

    return save_component_decorator


class ScheduleComponent:
    child: Self | None
    __match_args__ = ('number',)
    # For equal-length units only the first candidate can be partially elapsed.
    candidate_limit = 2

    def __init__(self, number: int = 0):
        self.number = number
        self.child = None

    def add_child(self, child):
        self.child = child

    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime) -> datetime.datetime | None:
        pass

    def get_string(self):
        pass

    @staticmethod
    def _calculate_next_unitless(origin, current, interval):
        if current <= origin:
            next_count = origin
        else:
            delta = (current - origin) % interval
            next_count = current - delta
            if delta > 0:
                next_count += interval
        return next_count

    def _start_of_cur_unit(self, dt: datetime.datetime) -> datetime.datetime:
        pass

    def _start_of_next_unit(self, dt: datetime.datetime) -> datetime.datetime:
        pass

    def _next_start_or_end(self, dt, end_dt):
        next_start = self._start_of_next_unit(dt)
        if end_dt:
            return min(next_start, end_dt)
        else:
            return next_start

    def get_next_datetime(
            self,
            working_dt: datetime.datetime,
            start_dt: datetime.datetime,
            end_dt: datetime.datetime | None = None
    ) -> datetime.datetime | None:
        start_dt = max(working_dt, start_dt)
        for _ in range(self.candidate_limit):
            if start_dt == datetime.datetime.max or (end_dt is not None and start_dt >= end_dt):
                return None
            result = self._calculate_next(working_dt, start_dt)
            if result is None or result < self._start_of_cur_unit(start_dt):
                return None
            if end_dt is not None and result >= end_dt:
                return None
            if self.child is None and result >= start_dt:
                return result
            period_end = self._next_start_or_end(result, end_dt)
            if self.child is not None:
                child_result = self.child.get_next_datetime(result, start_dt, period_end)
                if child_result is not None:
                    return child_result
            start_dt = period_end
        return None


class YearBase(ScheduleComponent):
    # Gregorian dates repeat every 400 years. Include the partial first year.
    candidate_limit = 401

    def _start_of_cur_unit(self, dt: datetime.datetime) -> datetime.datetime:
        return datetime.datetime(
            year=dt.year,
            month=1,
            day=1
        )

    def _start_of_next_unit(self, dt: datetime.datetime) -> datetime.datetime:
        if dt.year == datetime.MAXYEAR:
            return datetime.datetime.max
        return datetime.datetime(
            year=dt.year + 1,
            month=1,
            day=1
        )


@save_component('year')
class Year(YearBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        return datetime.datetime(
            year=self.number,
            month=1,
            day=1
        )


@save_component('every_year')
class EveryYear(YearBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        next_year = self._calculate_next_unitless(origin.year, current.year, self.number)
        if next_year > datetime.MAXYEAR:
            return None
        return datetime.datetime(
            year=next_year,
            month=1,
            day=1
        )


@save_component('any_year')
class AnyYear(YearBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        return datetime.datetime(
            year=current.year,
            month=1,
            day=1
        )


class MonthBase(ScheduleComponent):
    def _start_of_cur_unit(self, dt: datetime.datetime) -> datetime.datetime:
        return datetime.datetime(
            year=dt.year,
            month=dt.month,
            day=1
        )

    def _start_of_next_unit(self, dt: datetime.datetime) -> datetime.datetime:
        if dt.month == 12:
            if dt.year == datetime.MAXYEAR:
                return datetime.datetime.max
            return datetime.datetime(
                year=dt.year + 1,
                month=1,
                day=1
            )
        return datetime.datetime(
            year=dt.year,
            month=dt.month + 1,
            day=1
        )


@save_component('month')
class Month(MonthBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        return datetime.datetime(
            year=origin.year,
            month=self.number,
            day=1
        )


@save_component('every_month')
class EveryMonth(MonthBase):
    # A full Gregorian cycle of candidate months plus the partial first month.
    candidate_limit = 400 * 12 + 1

    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        origin_months = origin.year * 12 + origin.month
        current_months = current.year * 12 + current.month
        next_month = self._calculate_next_unitless(origin_months, current_months, self.number)
        if next_month > datetime.MAXYEAR * 12 + 12:
            return None
        return datetime.datetime(
            year=(next_month - 1) // 12,
            month=(next_month - 1) % 12 + 1,
            day=1
        )


class WeekBase(ScheduleComponent):
    def _start_of_cur_unit(self, dt: datetime.datetime) -> datetime.datetime:
        start_day = dt.toordinal() - dt.weekday()
        return datetime.datetime.combine(
            datetime.date.fromordinal(start_day),
            datetime.time()
        )

    def _start_of_next_unit(self, dt: datetime.datetime) -> datetime.datetime:
        start_day = dt.toordinal() - dt.weekday() + 7
        return datetime.datetime.combine(
            datetime.date.fromordinal(start_day),
            datetime.time()
        )


@save_component('week')
class Week(WeekBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        next_day = origin.toordinal() - origin.weekday() + self.number * 7 - 7
        return datetime.datetime.combine(
            datetime.date.fromordinal(next_day),
            datetime.time()
        )


@save_component('every_week')
class EveryWeek(WeekBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        origin_day = origin.toordinal() - origin.weekday()
        current_day = current.toordinal() - current.weekday()
        next_day = self._calculate_next_unitless(origin_day, current_day, self.number * 7)
        return datetime.datetime.combine(
            datetime.date.fromordinal(next_day),
            datetime.time()
        )


class DayBase(ScheduleComponent):
    def _start_of_cur_unit(self, dt: datetime.datetime) -> datetime.datetime:
        return datetime.datetime.combine(
            dt.date(),
            datetime.time()
        )

    def _start_of_next_unit(self, dt: datetime.datetime) -> datetime.datetime:
        new_dt = datetime.datetime.combine(
            dt.date(),
            datetime.time()
        )
        return new_dt + datetime.timedelta(days=1)


@save_component('day')
class Day(DayBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        next_day = origin.toordinal() + self.number - 1
        return datetime.datetime.combine(
            datetime.date.fromordinal(next_day),
            datetime.time()
        )


@save_component('every_day')
class EveryDay(DayBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        origin_day = origin.toordinal()
        current_day = current.toordinal()
        next_day = self._calculate_next_unitless(origin_day, current_day, self.number)
        return datetime.datetime.combine(
            datetime.date.fromordinal(next_day),
            datetime.time()
        )


class HourBase(ScheduleComponent):
    def _start_of_cur_unit(self, dt: datetime.datetime) -> datetime.datetime:
        return dt.replace(minute=0, second=0, microsecond=0)

    def _start_of_next_unit(self, dt: datetime.datetime) -> datetime.datetime:
        return self._start_of_cur_unit(dt) + datetime.timedelta(hours=1)


@save_component('hour')
class Hour(HourBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        return self._start_of_cur_unit(origin) + datetime.timedelta(hours=self.number)


@save_component('every_hour')
class EveryHour(HourBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        origin_hour = origin.toordinal() * 24 + origin.hour
        current_hour = current.toordinal() * 24 + current.hour
        next_hour = self._calculate_next_unitless(origin_hour, current_hour, self.number)
        return datetime.datetime.combine(
            datetime.date.fromordinal(next_hour // 24),
            datetime.time(hour=next_hour % 24)
        )


class MinuteBase(ScheduleComponent):
    def _start_of_cur_unit(self, dt: datetime.datetime) -> datetime.datetime:
        return dt.replace(second=0, microsecond=0)

    def _start_of_next_unit(self, dt: datetime.datetime) -> datetime.datetime:
        return self._start_of_cur_unit(dt) + datetime.timedelta(minutes=1)


@save_component('minute')
class Minute(MinuteBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        return self._start_of_cur_unit(origin) + datetime.timedelta(minutes=self.number)


@save_component('every_minute')
class EveryMinute(MinuteBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        origin_minute = origin.toordinal() * 1440 + origin.hour * 60 + origin.minute
        current_minute = current.toordinal() * 1440 + current.hour * 60 + current.minute
        next_minute = self._calculate_next_unitless(origin_minute, current_minute, self.number)
        next_hour, next_minute = divmod(next_minute, 60)
        next_day, next_hour = divmod(next_hour, 24)
        return datetime.datetime.combine(
            datetime.date.fromordinal(next_day),
            datetime.time(hour=next_hour, minute=next_minute)
        )


class SecondBase(ScheduleComponent):
    def _start_of_cur_unit(self, dt: datetime.datetime) -> datetime.datetime:
        return dt.replace(microsecond=0)

    def _start_of_next_unit(self, dt: datetime.datetime) -> datetime.datetime:
        return self._start_of_cur_unit(dt) + datetime.timedelta(seconds=1)


@save_component('second')
class Second(SecondBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        return self._start_of_cur_unit(origin) + datetime.timedelta(seconds=self.number)


@save_component('every_second')
class EverySecond(SecondBase):
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        origin_second = origin.toordinal() * 86400 + origin.hour * 3600 + origin.minute * 60 + origin.second
        current_second = current.toordinal() * 86400 + current.hour * 3600 + current.minute * 60 + current.second
        next_second = self._calculate_next_unitless(origin_second, current_second, self.number)
        next_minute, next_second = divmod(next_second, 60)
        next_hour, next_minute = divmod(next_minute, 60)
        next_day, next_hour = divmod(next_hour, 24)
        return datetime.datetime.combine(
            datetime.date.fromordinal(next_day),
            datetime.time(hour=next_hour, minute=next_minute, second=next_second)
        )


@save_component("weekdays")
class Weekdays(DayBase):
    """One or more ISO weekdays within a Week or EveryWeek component."""

    def __init__(self, *days: int):
        if not days or any(type(day) is not int or day not in range(1, 8) for day in days):
            raise ValueError("Weekdays require ISO day numbers from 1 to 7")
        self.days = tuple(sorted(set(days)))
        super().__init__(sum(1 << (day - 1) for day in self.days))

    @classmethod
    def from_mask(cls, mask: int):
        if not 1 <= mask <= 127:
            raise ValueError("Invalid weekday mask")
        return cls(*(day for day in range(1, 8) if mask & (1 << (day - 1))))

    def _calculate_next(self, origin, current):
        monday = self._start_of_cur_unit(origin) - datetime.timedelta(days=origin.weekday())
        for day in self.days:
            candidate = monday + datetime.timedelta(days=day - 1)
            if candidate.date() >= current.date():
                return candidate
        return None

    # A time on each selected weekday can be invalid or already past.
    candidate_limit = 7


class ScheduleKind(str, Enum):
    ONCE = "once"
    INTERVAL = "interval"
    CALENDAR = "calendar"


def localize_wall_time(local, tz, *, after=None):
    """Resolve a repeated clock time to the first eligible instant, rolling gaps forward."""
    utc = datetime.timezone.utc
    candidate = local.replace(tzinfo=tz, fold=0).astimezone(utc)
    if after is not None and candidate < after.astimezone(utc):
        other = local.replace(tzinfo=tz, fold=1).astimezone(utc)
        if other >= after.astimezone(utc):
            candidate = other
    return candidate.astimezone(tz)


class Schedule:
    """A single instant, a fixed elapsed interval, or a local calendar rule."""

    def __init__(self, origin_datetime: datetime.datetime | None = None, components=None):
        self.origin_datetime = origin_datetime or now_local()
        self.every: datetime.timedelta | None = None
        self.root = None
        self.kind = ScheduleKind.CALENDAR
        if components is None:
            return
        # Component instances may be reused across multiple rules. Link only
        # our private copies so creating a schedule cannot change another.
        components = [copy(component) for component in components]
        if not components:
            return
        for component in components:
            if isinstance(component, (EveryYear, EveryMonth, EveryWeek, EveryDay,
                                      EveryHour, EveryMinute, EverySecond)) and component.number <= 0:
                raise ValueError("Repetition steps must be positive")
        self.root = components[0]
        for parent, child in zip(components, components[1:]):
            parent.add_child(child)
        components[-1].child = None
        # Old strings encode single dates as a chain of fixed components.
        if all(isinstance(c, (Year, Month, Week, Day, Hour, Minute, Second)) for c in components):
            self.kind = ScheduleKind.ONCE

    @classmethod
    def once(cls, when: datetime.datetime) -> Self:
        if not isinstance(when, datetime.datetime):
            raise TypeError("One-time schedules require a datetime")
        schedule = cls(when)
        schedule.kind = ScheduleKind.ONCE
        return schedule

    @classmethod
    def interval(cls, every: datetime.timedelta, *, start: datetime.datetime) -> Self:
        """Run at start and every elapsed duration thereafter."""
        if not isinstance(every, datetime.timedelta) or every <= datetime.timedelta(0):
            raise ValueError("Interval must be a positive timedelta")
        if not isinstance(start, datetime.datetime):
            raise TypeError("Interval start must be a datetime")
        schedule = cls(start)
        schedule.kind = ScheduleKind.INTERVAL
        schedule.every = every
        return schedule

    @classmethod
    def calendar(cls, components, *, start: datetime.datetime | None = None) -> Self:
        schedule = cls(start, components)
        if schedule.root is None or schedule.kind != ScheduleKind.CALENDAR:
            raise ValueError("Calendar schedules require a recurring component")
        return schedule

    @staticmethod
    def string_from_schedule(schedule):
        return schedule.to_string()

    def to_string(self) -> str:
        origin = self.origin_datetime.isoformat()
        if self.kind == ScheduleKind.INTERVAL:
            micros = self.every // datetime.timedelta(microseconds=1)
            return f"v2:interval:{micros}:{origin}"
        if self.root is None:
            if self.kind == ScheduleKind.ONCE:
                return f"v2:once:{origin}"
            raise ValueError("Schedule has no components.")
        # Keep the original format for component chains, including legacy fixed dates.
        parts = []
        component = self.root
        while component:
            parts.append(component.get_string())
            component = component.child
        return origin + "#" + ";".join(parts)

    @classmethod
    def schedule_from_string(cls, source_string: str) -> Self:
        source = source_string.strip()
        if source.startswith("v2:once:"):
            return cls.once(datetime.datetime.fromisoformat(source.removeprefix("v2:once:")))
        if source.startswith("v2:interval:"):
            micros, _, start = source.removeprefix("v2:interval:").partition(":")
            return cls.interval(datetime.timedelta(microseconds=int(micros)),
                                start=datetime.datetime.fromisoformat(start))

        origin, sep, body = source.partition("#")
        if not sep or not origin:
            raise ValueError("Invalid schedule string: missing origin datetime.")
        components = []
        for field in body.rstrip(";").split(";"):
            name, _, number = field.partition("=")
            component_cls = components_by_string_name.get(name)
            if component_cls is None or not number.isdecimal():
                raise ValueError(f"Invalid schedule component: {field!r}")
            if component_cls is Weekdays:
                components.append(Weekdays.from_mask(int(number)))
            else:
                components.append(component_cls(int(number)))
        return cls(datetime.datetime.fromisoformat(origin), components)

    def copy(self) -> Self:
        return deepcopy(self)

    def _fixed_datetime(self, origin):
        if self.root is None:
            return origin
        # A legacy fixed date can predate construction of the schedule.
        start = self.root._start_of_cur_unit(origin)
        if isinstance(self.root, Year):
            start = datetime.datetime(self.root.number, 1, 1)
        return self.root.get_next_datetime(start, start)

    def _occurrence(self, when: datetime.datetime, *, initial=False) -> datetime.datetime | None:
        result = self._next(when, initial=initial)
        if result is None or result.tzinfo is None:
            return result
        return result.astimezone(when.tzinfo or self.origin_datetime.tzinfo)

    def _next(self, current, *, initial=False):
        # Aware queries use their time zone as the job's wall clock. For naive
        # queries the origin supplies the zone, if known.
        origin = self.origin_datetime
        zone = current.tzinfo or origin.tzinfo
        utc = datetime.timezone.utc
        if zone is not None:
            if current.tzinfo is None:
                current = localize_wall_time(current, zone)
            if origin.tzinfo is None:
                origin = localize_wall_time(origin, zone)
            current = current.astimezone(utc)
            origin = origin.astimezone(utc)

        if self.kind == ScheduleKind.INTERVAL:
            if current <= origin:
                return origin
            count, remainder = divmod(current - origin, self.every)
            try:
                return origin + self.every * (count + bool(remainder))
            except OverflowError:
                return None

        if self.root is None:
            candidate = origin
        else:
            local_origin = origin.astimezone(zone).replace(tzinfo=None) if zone else origin
            local_now = current.astimezone(zone).replace(tzinfo=None) if zone else current
            if self.kind == ScheduleKind.ONCE:
                candidate = self._fixed_datetime(local_origin)
            else:
                candidate = self.root.get_next_datetime(local_origin, local_now)
            if zone and self.kind == ScheduleKind.CALENDAR:
                # Sub-day repetitions can occur twice in a repeated hour.
                component = self.root
                repeats_within_hour = False
                while component is not None:
                    if isinstance(component, (EveryHour, EveryMinute, EverySecond)):
                        repeats_within_hour = True
                    component = component.child

                # A nonexistent wall time rolls forward by the size of the
                # gap. Look back into that gap while its rolled occurrence
                # can still be in the future (e.g. 02:30 -> 03:30).
                current_offset = current.astimezone(zone).utcoffset()
                prior_offset = current_offset
                if local_now.date() > datetime.date.min:
                    prior_day = local_now - datetime.timedelta(days=1)
                    prior_offset = prior_day.replace(tzinfo=zone).utcoffset()
                gap_candidate = None
                if current_offset > prior_offset:
                    gap = current_offset - prior_offset
                    wall = self.root.get_next_datetime(local_origin, local_now - gap)
                    if wall is not None and wall < local_now:
                        rolled = localize_wall_time(wall, zone)
                        if rolled.replace(tzinfo=None) > wall:
                            instant = rolled.astimezone(utc)
                            if instant >= current:
                                gap_candidate = instant

                # Daily and coarser rules select the first instance of an
                # ambiguous time. If it has passed, advance the wall rule.
                while candidate is not None:
                    instant = localize_wall_time(
                        candidate, zone, after=current if repeats_within_hour else None
                    ).astimezone(utc)
                    if instant >= current:
                        break
                    candidate = self.root.get_next_datetime(
                        local_origin, candidate + datetime.timedelta(microseconds=1)
                    )
                else:
                    instant = None
                candidate = instant
                if gap_candidate is not None and (candidate is None or gap_candidate < candidate):
                    candidate = gap_candidate
            elif candidate is not None and zone:
                candidate = localize_wall_time(candidate, zone).astimezone(utc)
            if candidate is None:
                return None

        if candidate < current and not (initial and self.kind == ScheduleKind.ONCE):
            return None
        return candidate

    def next_at_or_after(self, when: datetime.datetime) -> datetime.datetime | None:
        """Return the first eligible occurrence, including an exact match."""
        return self._occurrence(when)

    def next_after(self, when: datetime.datetime) -> datetime.datetime | None:
        """Return the first occurrence strictly later than the given instant."""
        if when.tzinfo is None:
            return self.next_at_or_after(when + datetime.timedelta(microseconds=1))
        after = when.astimezone(datetime.timezone.utc) + datetime.timedelta(microseconds=1)
        return self.next_at_or_after(after.astimezone(when.tzinfo))

    def get_initial_datetime(self, current_datetime: datetime.datetime) -> datetime.datetime | None:
        """Include an overdue one-time occurrence on the first poll."""
        return self._occurrence(current_datetime, initial=True)

    def get_next_datetime(self, current_datetime: datetime.datetime) -> datetime.datetime | None:
        if current_datetime is None:
            return None
        return self.next_at_or_after(current_datetime)

    def transcribe(self):
        if self.kind == ScheduleKind.INTERVAL:
            return f"с интервалом {self.every} начиная с {self.origin_datetime.isoformat(' ')}"
        if self.kind == ScheduleKind.ONCE and self.root is None:
            return self.origin_datetime.isoformat(" ")
        components = []
        component = self.root

        transcription = ''

        while component:
            components.append(component)
            component = component.child

        segment = ''
        rest = []

        while components:
            match components:
                case EveryYear(1), Month(month), Day(day), *rest:
                    segment = f'каждое {day} {format_month(month, "а", "я")}'

                case Year(year), Month(month), Day(day), *rest:
                    segment = f'{day} {format_month(month, "а", "я")} {year} года'

                case EveryYear(1), Month(month), *rest:
                    segment = f'каждый {format_month(month)}'

                case Year(year), Month(month), *rest:
                    segment = f'в {format_month(month, "е")} {year} года'

                case EveryYear(year), *rest:
                    segment = f'каждый {empty_str_if_one(year)}год'

                case Year(year), *rest:
                    segment = f'в {year} году'

                case EveryMonth(1), Day(day), *rest:
                    segment = f'каждое {day} число'

                case EveryMonth(month), Day(day), *rest:
                    segment = f'каждые {month} месяца {day} числа'

                case Month(month), Day(day), *rest:
                    segment = f'{day} {format_month(month, "а", "я")}'

                case EveryMonth(month), *rest:
                    segment = f'каждый {empty_str_if_one(month)}месяц'

                case Month(month), *rest:
                    segment = format_month(month)

                case EveryWeek(week), Weekdays() as weekdays, *rest:
                    names = ", ".join(on_day_of_the_week_phrase_list[d] for d in weekdays.days)
                    segment = f'по дням недели: {names}' if week == 1 else f'каждые {week} недели: {names}'

                case EveryWeek(week), Day(day), *rest:
                    segment = (f'кажд{day_of_the_week_inflection_list[day]} '
                               f'{empty_str_if_one(week)}{on_day_of_the_week_phrase_list[day]}')

                case Week(week), Day(day), *rest:
                    segment = f'в {empty_str_if_one(week)}{on_day_of_the_week_phrase_list[day]}'

                case EveryWeek(week), *rest:
                    segment = f'каждую {empty_str_if_one(week)}неделю'

                case Week(week), *rest:
                    segment = f'на {week} неделе'

                case EveryDay(day), *rest:
                    segment = f'каждый {empty_str_if_one(day)}день'

                case Day(day), *rest:
                    segment = f'на {day} день'

                case Hour(hour), Minute(minute), Second(second), *rest:
                    segment = 'в %(h)02d:%(m)02d:%(s)02d' % {'h': hour, 'm': minute, 's': second}

                case Hour(hour), Minute(minute), *rest:
                    segment = 'в %(h)02d:%(m)02d' % {'h': hour, 'm': minute}

                case Hour(hour), *rest:
                    segment = f'в {hour}ч'

                case EveryHour(1), *rest:
                    segment = 'каждый час'

                case EveryHour(hour), *rest:
                    segment = f'каждые {hour}ч'

                case Minute(minute), *rest:
                    segment = f'в {minute}мин'

                case EveryMinute(1), *rest:
                    segment = 'каждую минуту'

                case EveryMinute(minute), *rest:
                    segment = f'каждые {minute}мин'

                case Second(second), *rest:
                    segment = f'в {second}сек'

                case EverySecond(1), *rest:
                    segment = 'каждую секунду'

                case EverySecond(second), *rest:
                    segment = f'каждые {second}сек'

                case unknown_component, *rest:
                    logging.warning(f"can't transcribe schedule component: {unknown_component}")
                    segment = ''

            transcription += f'{segment} '
            components = rest

        return transcription


days_of_week_lookup = {
    'понедельник': 1,
    'пн': 1,
    'вторник': 2,
    'вт': 2,
    'сред': 3,
    'ср': 3,
    'четверг': 4,
    'чт': 4,
    'пятниц': 5,
    'пт': 5,
    'суббот': 6,
    'сб': 6,
    'воскресень': 7,
    'вс': 7
}

months_lookup = {
    'янв': 1,
    'фев': 2,
    'мар': 3,
    'апр': 4,
    'май': 5,
    'мая': 5,
    'июн': 6,
    'июл': 7,
    'авг': 8,
    'сен': 9,
    'окт': 10,
    'ноя': 11,
    'дек': 12
}
months_day_count = {
    'янв': 31,
    'фев': 29,
    'мар': 31,
    'апр': 30,
    'май': 31,
    'мая': 31,
    'июн': 30,
    'июл': 31,
    'авг': 31,
    'сен': 30,
    'окт': 31,
    'ноя': 30,
    'дек': 31
}


month_names_list = [
    'январь',
    'февраль',
    'март',
    'апрель',
    'май',
    'июнь',
    'июль',
    'август',
    'сентябрь',
    'октябрь',
    'ноябрь',
    'декабрь'
]

day_of_the_week_inflection_list = [
    '',
    'ый',
    'ый',
    'ую',
    'ый',
    'ую',
    'ую',
    'ое'
]

on_day_of_the_week_phrase_list = [
    '',
    'понедельник',
    'вторник',
    'среду',
    'четверг',
    'пятницу',
    'субботу',
    'воскресенье'
]

day_of_the_week_preposition_list = [
    '',
    'в',
    'во',
    'в',
    'в',
    'в',
    'в',
    'в'
]


def format_month(month_idx, ending=None, replace_ending=None):
    month_string = month_names_list[month_idx - 1]
    if not ending:
        return month_string

    if replace_ending and month_string.endswith(('ь', 'й')):
        return month_string.rstrip('ьй') + replace_ending

    return month_string.rstrip('ьй') + ending


def empty_str_if_one(value):
    if value == 1:
        return ''

    return f'{value} '


def schedule_from_datetime(source: datetime.datetime) -> Schedule:
    return Schedule.once(source)


from .schedule_parser import ScheduleParseResult, parse_schedule, parse_schedule_result
