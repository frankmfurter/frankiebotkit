"""Russian reminder text to schedules. Only explicit repetition cues repeat."""
from __future__ import annotations

import calendar
import datetime as dt
import re
from dataclasses import dataclass

from . import datetimeparser
from .schedule import (
    Day, EveryDay, EveryHour, EveryMinute, EveryMonth, EverySecond, EveryWeek,
    EveryYear, Hour, Minute, Month, Schedule, Second, Weekdays,
    days_of_week_lookup, localize_wall_time, months_day_count, months_lookup,
)
from .timezone import get_timezone, resolve_timezone


@dataclass(frozen=True)
class ScheduleParseResult:
    schedule: Schedule | None
    matched_text: str
    remaining_text: str
    ambiguities: tuple[str, ...] = ()


class _Text:
    """Mask consumed spans so later matches keep the original string offsets."""

    def __init__(self, source: str):
        self.source = source
        self.rest = source.lower()
        self.spans = []

    def consume(self, start: int, end: int):
        self.spans.append((start, end))
        self.rest = self.rest[:start] + ' ' * (end - start) + self.rest[end:]

    def take(self, pattern: str):
        match = re.search(pattern, self.rest)
        if match:
            self.consume(*match.span())
        return match

    def result(self, schedule=None, error=None):
        pieces = []
        remainder = []
        pos = 0
        for start, end in sorted(self.spans):
            pieces.append(self.source[start:end].strip())
            remainder.append(self.source[pos:start].strip())
            pos = end
        remainder.append(self.source[pos:].strip())
        return ScheduleParseResult(
            schedule, ' '.join(filter(None, pieces)), ' '.join(filter(None, remainder)),
            (error,) if error else (),
        )


_EVERY = r'\b(?:раз\s+в|кажд(?:ый|ую|ые|ое|ого|ой|ая|ых|ому|ым)|по)\s+'
_WEEKDAY = (
    r'(?:понедельник(?:а|ам|и)?|вторник(?:а|ам|и)?|сред[ауые]|средам|четверг(?:а|ам|и)?|'
    r'пятниц(?:а|у|ам|ы)|суббот(?:а|у|ам|ы)|воскресень(?:е|я|ям)|пн|вт|ср|чт|пт|сб|вс)\b'
)
_WEEKDAYS = (
    rf'\b(?P<repeat>{_EVERY})?(?:во?\s+)?(?P<days>будн(?:и|ям)|выходны[ем]|'
    rf'{_WEEKDAY}(?:\s*(?:,\s*(?:и\s+)?|и\s+)(?:во?\s+|{_EVERY})?{_WEEKDAY})*)\b'
)
_MONTH = (
    r'(?P<month>янв(?:ар[ьяею])?|фев(?:рал[ьяею])?|мар(?:т[аеу]?)?|апр(?:ел[ьяею])?|'
    r'ма[йяею]|июн[ьяею]?|июл[ьяею]?|авг(?:уст[аеу]?)?|сен(?:тябр[ьяею])?|'
    r'окт(?:ябр[ьяею])?|ноя(?:бр[ьяею])?|дек(?:абр[ьяею])?)\b'
)
_DAY = r'(?P<day>\d{1,2})\s*(?:числ[ао]\s*)?'
_YEAR = r'(?P<year>\d{4})\b(?:\s*(?:год[ау]?|г)\b\.?)?'
_DATE = rf'\b(?:{_EVERY})?(?:в\s+)?(?:{_DAY})?{_MONTH}(?:\s+{_YEAR})?'
_EXPLICIT_YEAR = r'\b(?:в\s+\d{4}\b(?:\s+год[ау]?)?|\d{4}\s*(?:год[ау]?|г)\b)'
_DAY_OF_MONTH = rf'\b(?:{_EVERY})?{_DAY}числ[ао]\b'
_RELATIVE_DAY = r'\b(?:на\s+)?(?P<relative>сегодня|завтра|послезавтра)\b'
_START = r'\bначиная\s+(?:со?\s+)?'
_UNITS = {
    EveryYear: r'год(?:а|ов)?|лет|г',
    EveryMonth: r'месяц(?:а|ев)?|мес',
    EveryWeek: r'недел(?:ю|и|ь|я)|нед',
    EveryDay: r'день|дн(?:я|ей|и)',
    EveryHour: r'час(?:а|ов)?|ч',
    EveryMinute: r'мин(?:ут[аыу]?)?|м',
    EverySecond: r'сек(?:унд[аыу]?)?|с',
}
_REPEATS = {
    EveryYear: 'ежегодно', EveryMonth: 'ежемесячно', EveryWeek: 'еженедельно',
    EveryDay: 'ежедневно', EveryHour: 'ежечасно', EveryMinute: 'ежеминутно',
    EverySecond: 'ежесекундно',
}
_DURATIONS = {EveryWeek: 'weeks', EveryDay: 'days', EveryHour: 'hours',
              EveryMinute: 'minutes', EverySecond: 'seconds'}


def _weekdays(match):
    days = match['days']
    if days.startswith('будн'):
        return [1, 2, 3, 4, 5]
    if days.startswith('выходн'):
        return [6, 7]
    return sorted({
        next(number for stem, number in days_of_week_lookup.items() if token.startswith(stem))
        for token in re.findall(_WEEKDAY, days)
    })


def _clock(now, timezone):
    if isinstance(timezone, str):
        timezone = resolve_timezone(timezone)
    if now is None:
        return dt.datetime.now(timezone or get_timezone())
    if timezone is None:
        return now
    return now.astimezone(timezone) if now.tzinfo else now.replace(tzinfo=timezone)


def _localize(when, clock):
    if clock.tzinfo is None:
        return when
    return localize_wall_time(when, clock.tzinfo, after=clock)


def _future(candidate, clock):
    if clock.tzinfo is None:
        return candidate > clock
    return candidate.astimezone(dt.timezone.utc) > clock.astimezone(dt.timezone.utc)


def _next_date(clock, month, day, at):
    # Search up to the next leap day, including the gap over a non-leap century.
    for year in range(clock.year, min(clock.year + 9, 10000)):
        for number in ([month] if month else range(1, 13)):
            if day <= calendar.monthrange(year, number)[1]:
                naive = dt.datetime.combine(dt.date(year, number, day), at)
                candidate = _localize(naive, clock)
                if _future(candidate, clock):
                    return candidate
    return None


def _interval(every, start, clock, starting):
    first = _localize(start, clock)
    if not starting:
        if first.tzinfo:
            first = (first.astimezone(dt.timezone.utc) + every).astimezone(first.tzinfo)
        else:
            first += every
    return Schedule.interval(every, start=first)


def _duration_tail(text, match, unit):
    """Include smaller units in «каждые 2 часа 15 минут»."""
    duration = dt.timedelta()
    pos = match.end()
    units = list(_DURATIONS)
    for smaller in units[units.index(unit) + 1:]:
        extra = re.match(rf'\s*(?:и\s+)?(\d+)\s*(?:{_UNITS[smaller]})\b', text.rest[pos:])
        if extra:
            duration += dt.timedelta(**{_DURATIONS[smaller]: int(extra[1])})
            text.consume(pos, pos + extra.end())
            pos += extra.end()
    return duration


def _parse_start(tail, local):
    """Read an explicit start date and its immediately following clock."""
    weekday = re.match(_WEEKDAYS, tail)
    date = re.match(_DATE, tail)
    year = re.match(r'\b(?:в\s+)?(?P<year>\d{4})\b(?:\s*(?:год[ау]?|г)\b\.?)?', tail)
    relative = re.match(_RELATIVE_DAY, tail)
    if weekday:
        days = _weekdays(weekday)
        if len(days) != 1:
            raise ValueError('Уточните один день начала')
        day = local.date() + dt.timedelta(days=(days[0] - local.isoweekday()) % 7)
        end = weekday.end()
    elif date:
        key = 'май' if date['month'].startswith('ма') else date['month'][:3]
        month = months_lookup[key]
        day_number = int(date['day'] or 1)
        explicit_year = int(date['year']) if date['year'] else None
        if explicit_year:
            day = dt.date(explicit_year, month, day_number)
        else:
            day = None
            for candidate_year in range(local.year, min(local.year + 9, 10000)):
                if 1 <= day_number <= calendar.monthrange(candidate_year, month)[1]:
                    candidate = dt.date(candidate_year, month, day_number)
                    if candidate >= local.date() or (not date['day'] and
                            (candidate.year, candidate.month) == (local.year, local.month)):
                        day = candidate
                        break
            if day is None:
                raise ValueError('Некорректная дата начала')
        end = date.end()
    elif year:
        day = dt.date(int(year['year']), 1, 1)
        end = year.end()
    elif relative:
        day = local.date() + dt.timedelta(days={'сегодня': 0, 'завтра': 1, 'послезавтра': 2}[relative['relative']])
        end = relative.end()
    else:
        time = datetimeparser.find_time_substring(tail)
        if not time or time.start_pos != 0:
            raise ValueError('Некорректная дата начала')
        start = dt.datetime.combine(local.date(), time.result)
        if start <= local:
            start += dt.timedelta(days=1)
        return start, time.end_pos
    time = datetimeparser.find_time_substring(tail, start_pos=end)
    at = dt.time.min
    if time and not tail[end:time.start_pos].strip():
        at = time.result
        end = time.end_pos
    return dt.datetime.combine(day, at), end


def _parse(text: _Text, clock: dt.datetime):
    local = clock.replace(tzinfo=None)
    start = local
    starting = re.search(_START, text.rest)
    if starting:
        tail = text.rest[starting.end():]
        start, end = _parse_start(tail, local)
        text.consume(starting.start(), starting.end() + end)

    delay = datetimeparser.find_timedelta_substring(text.rest, now=clock)
    if delay:
        text.consume(delay.start_pos, delay.end_pos)
        if starting or re.search(_WEEKDAYS, text.rest) or re.search(_DATE, text.rest):
            raise ValueError('Указаны и задержка, и дата')
        return Schedule.once(delay.result)

    weekday = text.take(_WEEKDAYS)
    relative_day = text.take(_RELATIVE_DAY)
    date = text.take(_DATE)
    month_day = text.take(_DAY_OF_MONTH)
    year = text.take(_EXPLICIT_YEAR)
    if sum(bool(item) for item in (weekday, relative_day, date, month_day)) > 1:
        raise ValueError('Указано несколько дат')

    if date and not date['day'] and re.search(r'\b\d+\s*$', text.rest[:date.start()]):
        raise ValueError('Некорректное число месяца')
    if year and (weekday or relative_day):
        raise ValueError('Некорректное сочетание года и дня')
    components = []
    duration = dt.timedelta()
    has_duration_tail = False
    for unit, names in _UNITS.items():
        match = text.take(rf'(?:{_EVERY}(?:(\d+)\s*)?(?:{names})|\b{_REPEATS[unit]})\b')
        if match:
            number = int(match[1] or 1)
            if number <= 0:
                raise ValueError('Интервал должен быть положительным')
            components.append(unit(number))
            if unit in _DURATIONS:
                duration += dt.timedelta(**{_DURATIONS[unit]: number})
                tail = _duration_tail(text, match, unit)
                has_duration_tail |= bool(tail)
                duration += tail

    if len(components) > 1 and has_duration_tail:
        raise ValueError('Уточните сочетание интервалов повторения')

    time = datetimeparser.find_time_substring(text.rest)
    if time:
        text.consume(time.start_pos, time.end_pos)
    at = time.result if time else dt.time.min
    has_clock = time is not None
    if duration and len(components) == 1 and all(type(unit) in _DURATIONS for unit in components) and not any(
        (time, weekday, relative_day, date, month_day, year)
    ):
        # An explicit start supplies a local clock for daily or weekly rules.
        if starting and isinstance(components[0], (EveryWeek, EveryDay)):
            at = start.time()
            has_clock = True
        else:
            return _interval(duration, start, clock, starting)
    if weekday and components and not isinstance(components[-1], EveryWeek):
        raise ValueError('Несовместимые период и день недели')
    if components:
        # A calendar date can be a child of a matching year or month rule.
        valid_date = date and len(components) == 1 and isinstance(components[0], EveryYear) and not re.match(_EVERY, date[0])
        valid_day = month_day and len(components) == 1 and isinstance(components[0], EveryMonth) and not re.match(_EVERY, month_day[0])
        if year or relative_day or (date and not valid_date) or (month_day and not valid_day):
            raise ValueError('Уточните сочетание периода и календарной даты')
    if not weekday and has_clock and components and isinstance(components[-1], EveryWeek):
        components.append(Weekdays(start.isoweekday()))
    if weekday:
        days = _weekdays(weekday)
        if weekday['repeat'] or weekday['days'].startswith(('будн', 'выходн')) or components:
            if not components:
                components.append(EveryWeek(1))
            components.append(Weekdays(*days))
        elif len(days) > 1:
            raise ValueError('Несколько дней без явного повторения')
        else:
            when = dt.datetime.combine(start.date(), at) + dt.timedelta(days=(days[0] - start.isoweekday()) % 7)
            if not _future(_localize(when, clock), clock):
                when += dt.timedelta(days=7)
            return Schedule.once(_localize(when, clock))

    if relative_day:
        offset = {'сегодня': 0, 'завтра': 1, 'послезавтра': 2}[relative_day['relative']]
        start = dt.datetime.combine(local.date() + dt.timedelta(days=offset), at)
        if not components:
            return Schedule.once(_localize(start, clock))

    if year and not date and not month_day:
        first_day = dt.date(int(re.search(r'\d{4}', year[0])[0]), 1, 1)
        return Schedule.once(_localize(dt.datetime.combine(first_day, at), clock))

    if date or month_day:
        match = date or month_day
        day = int(match['day'] or 1)
        if not 1 <= day <= 31:
            raise ValueError('Некорректное число месяца')
        explicit = date and date['year']
        if year:
            if explicit:
                raise ValueError('Указано несколько лет')
            explicit = re.search(r'\d{4}', year[0])[0]
        month = None
        if date:
            key = 'май' if date['month'].startswith('ма') else date['month'][:3]
            month = months_lookup[key]
            if day > months_day_count[key]:
                raise ValueError('Некорректное число месяца')
            if re.match(_EVERY, date[0]):
                components.append(EveryYear(1))
        elif re.match(_EVERY, month_day[0]):
            components.append(EveryMonth(1))
        if explicit and components:
            raise ValueError('Указаны и конкретный год, и повторение')
        if explicit:
            when = dt.datetime.combine(dt.date(int(explicit), month or 1, day), at)
            return Schedule.once(_localize(when, clock))
        if not components:
            when = _next_date(clock, month, day, at)
            return Schedule.once(when) if when else None
        if month:
            components.append(Month(month))
        components.append(Day(day))

    if not components:
        if starting:
            raise ValueError('Не указан интервал повторения')
        if not time:
            return None
        when = dt.datetime.combine(start.date(), at)
        candidate = _localize(when, clock)
        if not _future(candidate, clock):
            candidate = _localize(when + dt.timedelta(days=1), clock)
        return Schedule.once(candidate)

    if starting and not any((date, month_day, year, relative_day)):
        if not has_clock:
            at = start.time().replace(microsecond=0)
            has_clock = True
        if len(components) == 1 and isinstance(components[0], EveryMonth):
            components.append(Day(start.day))
        elif len(components) == 1 and isinstance(components[0], EveryYear):
            components.extend([Month(start.month), Day(start.day)])
    if has_clock:
        if isinstance(components[-1], (EveryHour, EveryMinute, EverySecond)):
            raise ValueError('Уточните начало интервала словами «начиная с»')
        components.extend([Hour(at.hour), Minute(at.minute), Second(at.second)])
    return Schedule.calendar(components, start=_localize(start, clock))


def parse_schedule_result(source: str, *, now=None, timezone=None) -> ScheduleParseResult:
    """Return parsed timing, unconsumed reminder text, and any conflicts."""
    text = _Text(source)
    try:
        schedule = _parse(text, _clock(now, timezone))
        if re.search(r'\b(?:вчера|позавчера|\d+:\d+|\d{1,2}[./]\d{1,2}[./]\d{2,4}|в\s+\d{1,2})\b', text.rest):
            raise ValueError('Некорректная дата или время')
        if re.search(r'\bчерез\s+(?:[+-]?\d|час\b|минуту\b|день\b)', text.rest):
            raise ValueError('Некорректная длительность')
        if schedule and (
            datetimeparser.find_time_substring(text.rest)
            or re.search(r'\bили\s+(?:в\s+)?\d+\b', text.rest)
            or re.search(r'\b(?:через|кажд\w*|раз\s+в|сегодня|завтра|послезавтра)\b', text.rest)
            or any(re.search(rf'\b{cue}\b', text.rest) for cue in _REPEATS.values())
            or re.search(_WEEKDAYS, text.rest)
            or re.search(_DATE, text.rest)
        ):
            raise ValueError('Указано несколько или некорректное время')
    except (ValueError, OverflowError, datetimeparser.MonthExceededError) as exc:
        return text.result(error=str(exc))
    return text.result(schedule)


def parse_schedule(source: str, *, now=None, timezone=None) -> Schedule | None:
    return parse_schedule_result(source, now=now, timezone=timezone).schedule
