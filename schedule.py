import datetime
import logging
import re
from typing import Self

from . import datetimeparser
from .datetimeparser import MonthExceededError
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

    def __init__(self, number: int = 0):
        self.number = number
        self.child = None

    def add_child(self, child):
        self.child = child

    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime) -> datetime.datetime:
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
        min_dt = self._start_of_cur_unit(start_dt)
        start_dt = max(working_dt, start_dt)
        result = self._calculate_next(working_dt, start_dt)
        if result < min_dt:
            return None
        if end_dt and result >= end_dt:
            return None
        if not self.child:
            if result < start_dt:
                return self.get_next_datetime(working_dt, self._start_of_next_unit(start_dt), end_dt)
            else:
                return result
        max_dt = self._next_start_or_end(result, end_dt)
        child_result = self.child.get_next_datetime(result, start_dt, max_dt)
        if not child_result:
            result = self._calculate_next(working_dt, max_dt)
            max_dt = self._next_start_or_end(result, end_dt)
            child_result = self.child.get_next_datetime(result, start_dt, max_dt)
        return child_result


class YearBase(ScheduleComponent):
    def _start_of_cur_unit(self, dt: datetime.datetime) -> datetime.datetime:
        return datetime.datetime(
            year=dt.year,
            month=1,
            day=1
        )

    def _start_of_next_unit(self, dt: datetime.datetime) -> datetime.datetime:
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
    def _calculate_next(self, origin: datetime.datetime, current: datetime.datetime):
        origin_months = origin.year * 12 + origin.month
        current_months = current.year * 12 + current.month
        next_month = self._calculate_next_unitless(origin_months, current_months, self.number)
        return datetime.datetime(
            year=(next_month - 1) // 12,
            month=(next_month - 1) % 12 + 1,
            day=1
        )

    def _start_of_next_unit(self, dt: datetime.datetime) -> datetime.datetime:
        next_month = dt.year * 12 + dt.month
        return datetime.datetime(
            year=next_month // 12,
            month=next_month % 12 + 1,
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


class Schedule:

    @staticmethod
    def string_from_schedule(schedule):
        origin_datetime = schedule.origin_datetime
        if origin_datetime is None:
            raise ValueError("Schedule is missing origin datetime.")
        component = getattr(schedule, "root", None)
        if component is None:
            raise ValueError("Schedule has no components.")
        iso_datetime = datetime.datetime.isoformat(origin_datetime)
        strings = []
        while component:
            strings.append(component.get_string())
            component = component.child
        return iso_datetime + '#' + ';'.join(strings)

    @staticmethod
    def schedule_from_string(source_string: str):
        source_string = source_string.strip()
        match = re.match(r'([^#]+)#', source_string)
        if not match:
            raise ValueError("Invalid schedule string: missing origin datetime.")
        origin_dt = datetime.datetime.fromisoformat(match.group(1))
        matches = re.findall(r'(\w+)=(\d+)', source_string)
        if not matches:
            raise ValueError("Invalid schedule string: missing components.")
        components = []
        for name, number in matches:
            component_cls = components_by_string_name.get(name)
            if component_cls is None:
                raise ValueError(f"Unknown schedule component '{name}'.")
            components.append(component_cls(int(number)))
        return Schedule(origin_dt, components)

    def copy(self):
        origin_dt = self.origin_datetime
        component = self.root
        components = []
        while component:
            components.append(component.__class__(component.number))
            component = component.child
        return Schedule(origin_dt, components)


    def to_string(self):
        return self.string_from_schedule(self)

    def __init__(self, origin_datetime:datetime.datetime|None=None, components=None):
        self.origin_datetime = origin_datetime or now_local()
        self.root = None
        if not components:
            return
        self.root = components[0]
        last_component = self.root
        for component in components[1:]:
            last_component.add_child(component)
            last_component = component

    def get_next_datetime(self, current_datetime: datetime.datetime) -> datetime.datetime | None:
        if not current_datetime or self.root is None:
            return None
        return self.root.get_next_datetime(self.origin_datetime, current_datetime)

    def transcribe(self):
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
                    segment = f'каждое {day} {format_month(month, 'а', 'я')}'

                case Year(year), Month(month), Day(day), *rest:
                    segment = f'{day} {format_month(month, 'а', 'я')} {year} года'

                case EveryYear(1), Month(month), *rest:
                    segment = f'каждый {format_month(month)}'

                case Year(year), Month(month), *rest:
                    segment = f'в {format_month(month, 'е')} {year} года'

                case EveryYear(year), *rest:
                    segment = f'каждый {empty_str_if_one(year)}год'

                case Year(year), *rest:
                    segment = f'в {year} году'

                case EveryMonth(1), Day(day), *rest:
                    segment = f'каждое {day} число'

                case EveryMonth(month), Day(day), *rest:
                    segment = f'каждые {month} месяца {day} числа'

                case Month(month), Day(day), *rest:
                    segment = f'{day} {format_month(month, 'а', 'я')}'

                case EveryMonth(month), *rest:
                    segment = f'каждый {empty_str_if_one(month)}месяц'

                case Month(month), *rest:
                    segment = format_month(month)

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

re_every = r'\bкажд\w{0,3}\W*'

re_tomorrow = r'\bзавтра\W*'
re_day_after_tomorrow = r'\bпослезавтра\W*'

re_every_year = re_every + r'(?P<year>\b[1-9][0-9]*\b)?\W*((г\b)|(год\w?\b)|(лет\b))'
re_year = r'(?P<in>\bв+\W*)?(?P<year>\b\d\d\d\d\b)\W*(?P<year_word>(г\b)|(год\w?\b))?'
re_month_day = r'\b(?P<day>([1-9])|([0-2][0-9])|(3[0-1]))\W*(числ\w)?\W*' \
               r'(?P<month>янв|фев|мар|апр|май|мая|июн|июл|авг|сен|окт|ноя|дек)\w*'
re_every_month = re_every + r'\b((?P<month_number>([1-9])|([1-9][0-9]))?\W*((месяц\w*)|(мес)\b))'
re_every_month_name = re_every + r'(\b(?P<month>янв|фев|мар|апр|май|мая|июн|июл|авг|сен|окт|ноя|дек)\w*)'
re_month = r'\b((?P<month_number>([1-9])|(1[0-2]))\W*((месяц\w?)|(мес)\b))' \
           r'|(\b(?P<month>янв|фев|мар|апр|май|мая|июн|июл|авг|сен|окт|ноя|дек)\w*)'

re_week = r'\b(?P<week>([1-9])|([1-9][0-9]))\W*((недел\w)|(нед)\b)'
re_every_week = re_every + r'\b(?P<week>([1-9])|([1-9][0-9]))?\W*((недел\w)|(нед)\b)'
re_weekday = r'(в?о?\W*\b(?P<weekd>понедельник|вторник|сред' \
             r'|четверг|пятниц|суббот|воскресень)\w*)|(в?о?\W*\b(?P<weekds>пн|вт|ср' \
             r'|чт|пт|сб|вс)\b)'
re_every_weekday = r'((\bкажд\w{0,3}\b)|(\bпо\b))(в?о?\W*\b(?P<weekd>понедельник|вторник|сред' \
                   r'|четверг|пятниц|суббот|воскресень)\w*)|(в?о?\W*\b(?P<weekds>пн|вт|ср' \
                   r'|чт|пт|сб|вс)\b)'
re_day_of_month = r'\b((?P<day_of_month>([1-9])|([0-2][0-9])|(3[0-1]))\W*(числ\w))'
re_every_day = re_every + r'((?P<day_number>[1-9][0-9]*)?\W*(день\b|дн\w?\w?))'
re_day = r'((?P<day_number>[1-9][0-9]*)\W*(день\b|дн\w?\w?))'

re_every_hour = re_every + r'\b(?P<hour>[1-9][0-9]*)?\W*((час(а|(ов))?)|ч)\b'
re_hour = r'\bв?\W*(?P<hour>([1-9])|(1[0-9])|(2[0-3]))?\W*(час(а|(ов))?)|ч\W*' \
          r'(?P<time_of_day>(утра)|(дня)|(вечера)|(ночи))?'

re_hour_minute = r'\b(?P<hour>[0-9]|(0?[1-9])|(1[0-9])|(2[0-3])):(?P<min>[0-5][0-9])'
re_hour_minute_second = re_hour_minute + r':(?P<sec>[0-5][0-9])'

re_every_minute = re_every + r'\b(?P<min>[1-9][0-9]*)?\W*(мин(ут\w?)?|м)\b'
re_minute = r'\bв?\W*(?P<min>([1-9])|([1-5][0-9]))\W*(м|мин(ут\w?)?)\b'

re_every_second = re_every + r'\b(?P<sec>[1-9][0-9]*)?\W*((с\b)|сек(унд\w?)?)\b'
re_second = r'\bв?\W*(?P<sec>([1-9])|([1-5][0-9]))\W*((с\b)|сек(унд\w?)?)\b'

re_starting_with = r'\bначиная\W*с?\W*'

parsers = []


def parser(*excludes):
    def decorator(func):
        parsers.append(func)
        func.excludes = set(excludes)
        return func

    return decorator


@parser(EveryYear, Year, EveryMonth, Month, EveryWeek, Week, EveryDay, Day)
def parse_days_after_tomorrow(source: str):
    match = re.search(re_day_after_tomorrow, source)
    if not match:
        return

    return match, Day(3)


@parser(EveryYear, Year, EveryMonth, Month, EveryWeek, Week, EveryDay, Day)
def parse_tomorrow(source: str):
    match = re.search(re_tomorrow, source)
    if not match:
        return

    return match, Day(2)


@parser(EveryYear, Year)
def parse_every_year(source: str):
    match = re.search(re_every_year, source)
    if not match:
        return

    if match['year']:
        return match, EveryYear(int(match['year']))
    else:
        return match, EveryYear(1)


@parser(EveryYear, Year)
def parse_year(source: str):
    match = re.search(re_year, source)
    if match and (match['in'] or match['year_word']):
        return match, Year(int(match['year']))


@parser(EveryYear, Year, EveryMonth, Month, EveryWeek, Week, EveryDay, Day)
def parse_every_month_day(source: str):
    match = re.search(re_every + re_month_day, source)
    if match:
        month = match['month']
        day = int(match['day'])
        days_in_month = months_day_count[month]
        if day > days_in_month:
            raise MonthExceededError(
                f"В месяце {month} только {days_in_month} дней, а не {day}!", day,
                days_in_month, match.start(), match.end())
        return match, EveryYear(1), Month(months_lookup[month]), Day(day)


@parser(EveryYear, Year, EveryMonth, Month, EveryWeek, Week, EveryDay, Day)
def parse_any_year_month_day(source: str):
    match = re.search(re_month_day, source)
    if match:
        month = match['month']
        day = int(match['day'])
        days_in_month = months_day_count[month]
        if day > days_in_month:
            raise MonthExceededError(
                f"В месяце {month} только {days_in_month} дней, а не {day}!", day,
                days_in_month, match.start(), match.end())
        return match, AnyYear(), Month(months_lookup[month]), Day(day)


@parser(EveryMonth, Month, EveryWeek, Week, EveryDay, Day)
def parse_month_day(source: str):
    match = re.search(re_month_day, source)
    if match:
        month = match['month']
        day = int(match['day'])
        days_in_month = months_day_count[month]
        if day > days_in_month:
            raise MonthExceededError(
                f"В месяце {month} только {days_in_month} дней, а не {day}!", day,
                days_in_month, match.start(), match.end())
        return match, Month(months_lookup[month]), Day(day)


@parser(EveryYear, Year, EveryMonth, Month)
def parse_every_month_name(source: str):
    match = re.search(re_every_month_name, source)
    if match:
        return match, EveryYear(1), Month(months_lookup[match['month']])


@parser(EveryMonth, Month)
def parse_every_month(source: str):
    match = re.search(re_every_month, source)
    if match:
        if match['month_number']:
            return match, EveryMonth(int(match['month_number']))
        else:
            return match, EveryMonth(1)


@parser(EveryYear, Year, EveryMonth, Month)
def parse_any_year_month(source: str):
    match = re.search(re_month, source)
    if not match:
        return
    if match['month_number']:
        return match, AnyYear(), Month(int(match['month_number']))
    if match['month']:
        return match, AnyYear(), Month(months_lookup[match['month']])


@parser(EveryMonth, Month)
def parse_month(source: str):
    match = re.search(re_month, source)
    if not match:
        return
    if match['month_number']:
        return match, Month(int(match['month_number']))
    if match['month']:
        return match, Month(months_lookup[match['month']])


@parser(EveryWeek, Week)
def parse_every_week(source: str):
    match = re.search(re_every_week, source)
    if match:
        if match['week']:
            return match, EveryWeek(int(match['week']))
        else:
            return match, EveryWeek(1)


@parser(EveryWeek, Week)
def parse_week(source: str):
    match = re.search(re_week, source)
    if match:
        return match, Week(int(match['week']))


@parser(EveryWeek, Week, EveryDay, Day)
def parse_every_weekday(source: str):
    match = re.search(re_every_weekday, source)
    if match:
        if match['weekd']:
            day = days_of_week_lookup[match['weekd']]
        else:
            day = days_of_week_lookup[match['weekds']]
        return match, EveryWeek(1), Day(day)


@parser(EveryWeek, Week, EveryDay, Day)
def parse_closest_weekday(source: str):
    match = re.search(re_weekday, source)
    if match:
        if match['weekd']:
            day = days_of_week_lookup[match['weekd']]
        else:
            day = days_of_week_lookup[match['weekds']]
        return match, Week(1), Day(day)


@parser(EveryDay, Day)
def parse_weekday(source: str):
    match = re.search(re_weekday, source)
    if match:
        if match['weekd']:
            day = days_of_week_lookup[match['weekd']]
        else:
            day = days_of_week_lookup[match['weekds']]
        return match, Day(day)


@parser(EveryMonth, Month, EveryWeek, Week, EveryDay, Day)
def parse_every_day_of_month(source: str):
    match = re.search(re_every + re_day_of_month, source)
    if match:
        return match, EveryMonth(1), Day(int(match['day_of_month']))


@parser(EveryWeek, Week, EveryDay, Day)
def parse_day_of_month(source: str):
    match = re.search(re_day_of_month, source)
    if match:
        return match, Day(int(match['day_of_month']))


@parser(EveryDay, Day)
def parse_every_day(source: str):
    match = re.search(re_every_day, source)
    if not match:
        return
    if match['day_number']:
        return match, EveryDay(int(match['day_number']))
    return match, EveryDay(1)


@parser(EveryDay, Day)
def parse_day(source: str):
    match = re.search(re_day, source)
    if match:
        return match, Day(int(match['day_number']))


@parser(EveryHour, Hour, EveryMinute, Minute, EverySecond, Second)
def parse_hour_minute_second(source: str):
    match = re.search(re_hour_minute_second, source)
    if match:
        return match, Hour(int(match['hour'])), Minute(int(match['min'])), Second(int(match['sec']))


@parser(EveryHour, Hour, EveryMinute, Minute)
def parse_hour_minute(source: str):
    match = re.search(re_hour_minute, source)
    if match:
        return match, Hour(int(match['hour'])), Minute(int(match['min']))


@parser(EveryHour, Hour)
def parse_every_hour(source: str):
    match = re.search(re_every_hour, source)
    if not match:
        return
    if match['hour']:
        return match, EveryHour(int(match['hour']))
    return match, EveryHour(1)


@parser(EveryHour, Hour)
def parse_hour(source: str):
    match = re.search(re_hour, source)
    if not match:
        return
    hour = 1
    if match['hour']:
        hour = int(match['hour'])
    if hour > 12:
        return match, Hour(hour)

    time_of_day = match['time_of_day']
    if time_of_day == 'ночи' and hour >= 9 or time_of_day == 'вечера' and hour >= 3:
        return match, Hour((hour + 12) % 24)

    if (time_of_day == 'дня' or not time_of_day) and hour <= 6:
        return match, Hour(hour + 12)

    return match, Hour(hour)


@parser(EveryMinute, Minute)
def parse_every_minute(source: str):
    match = re.search(re_every_minute, source)
    if not match:
        return
    if match['min']:
        return match, EveryMinute(int(match['min']))
    return match, EveryMinute(1)


@parser(EveryMinute, Minute)
def parse_minute(source: str):
    match = re.search(re_minute, source)
    if match:
        return match, Minute(int(match['min']))


@parser(EverySecond, Second)
def parse_every_second(source: str):
    match = re.search(re_every_second, source)
    if not match:
        return
    if match['sec']:
        return match, EverySecond(int(match['sec']))
    return match, EverySecond(1)


@parser(EverySecond, Second)
def parse_second(source: str):
    match = re.search(re_second, source)
    if match:
        return match, Second(int(match['sec']))


def parse_schedule(source: str):
    source = source.lower()

    parse_data = datetimeparser.find_timedelta_substring(source)
    if parse_data:
        dt = parse_data.result
        return Schedule(now_local(), (Year(dt.year), Month(dt.month), Day(dt.day), Hour(dt.hour), Minute(dt.minute), Second(dt.second)))

    starting_with_match = re.search(re_starting_with, source)
    if starting_with_match:
        starting_with_string = source[starting_with_match.end():]
        start_date_time, remaining_string = datetimeparser.parse_date_time(starting_with_string)
        if start_date_time is None:
            start_date_time = now_local()
        source = source[:starting_with_match.start()] + remaining_string
    else:
        start_date_time = now_local()

    components = []
    used_components = set()
    for parser_func in parsers:
        if used_components.isdisjoint(parser_func.excludes):
            results = parser_func(source)
            if results:
                match = results[0]
                results = results[1:]
                for result in results:
                    components.append(result)
                used_components |= parser_func.excludes
                if match:
                    source = source[:match.start()] + source[match.end():]
    if not components:
        return None

    has_time_of_day = any(isinstance(component, (Hour, Minute, Second)) for component in components)
    has_time_interval = any(isinstance(component, (EveryHour, EveryMinute, EverySecond)) for component in components)
    has_date_component = any(
        isinstance(
            component,
            (EveryDay, Day, EveryWeek, Week, EveryMonth, Month, EveryYear, Year, AnyYear),
        )
        for component in components
    )
    if has_time_of_day and not has_time_interval and not has_date_component:
        components.insert(0, EveryDay(1))

    new_schedule = Schedule(start_date_time, components)
    if isinstance(new_schedule.root, AnyYear):
        next_date_time = new_schedule.get_next_datetime(start_date_time)
        year_component = Year(next_date_time.year)
        year_component.add_child(new_schedule.root.child)
        new_schedule.root = year_component

    return new_schedule


def schedule_from_datetime(source: datetime.datetime):
    components = [
        Year(source.year),
        Month(source.month),
        Day(source.day),
        Hour(source.hour),
        Minute(source.minute),
        Second(source.second)
    ]
    return Schedule(now_local(), components)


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
