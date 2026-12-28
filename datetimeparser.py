import calendar
import datetime
import re

from .timezone import now_local

days_of_week_lookup = {
    'понедельник': 0,
    'пн': 0,
    'вторник': 1,
    'вт': 1,
    'сред': 2,
    'ср': 2,
    'четверг': 3,
    'чт': 3,
    'пятниц': 4,
    'пт': 4,
    'суббот': 5,
    'сб': 5,
    'воскресень': 6,
    'вс': 6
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
    'фев': 28,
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
# months_lookup = {value: (key + 1) for key, value in enumerate(months_list)}

days_of_week_phrase_list = [
    ' понедельник ',
    'о вторник ',
    ' среду ',
    ' четверг ',
    ' пятницу ',
    ' субботу ',
    ' воскресенье '
]

months_phrase_list = [
    '',
    ' января ',
    ' февраля ',
    ' марта ',
    ' апреля ',
    ' мая ',
    ' июня ',
    ' июля ',
    ' августа ',
    ' сентября ',
    ' октября ',
    ' ноября ',
    ' декабря '
]


class MonthExceededError(Exception):
    def __init__(self, message, input_days, actual_days, start_pos=None, end_pos=None):
        super().__init__(message)
        self.message = message
        self.input_days = input_days
        self.actual_days = actual_days
        self.start_pos = start_pos
        self.end_pos = end_pos


class ParseResult:
    def __init__(self, result, start_pos, end_pos):
        self.result = result
        self.start_pos = start_pos
        self.end_pos = end_pos


def add_months(source_datetime, months):
    month = source_datetime.month - 1 + months
    year = source_datetime.year + month // 12
    month = month % 12 + 1
    day = min(source_datetime.day, calendar.monthrange(year, month)[1])
    return source_datetime.replace(year=year, month=month, day=day)


_DURATION_PREFIX = re.compile(r'\bчерез\s+', re.IGNORECASE)
_DURATION_PART = re.compile(
    r'(?:(?P<count>[0-9]+)\s*|(?=месяц\b|неделю\b|день\b|час\b|минуту\b|секунду\b))'
    r'(?:(?P<months>месяц(?:а|ев)?|мес)|(?P<weeks>недел[юияь]|нед)'
    r'|(?P<days>день|дня|дней|дн|д)|(?P<hours>час(?:а|ов)?|ч)'
    r'|(?P<minutes>минут[ауые]?|мин|м)|(?P<seconds>секунд[ауые]?|сек|с))'
    r'(?=\d|\W|$)',
    re.IGNORECASE,
)
_DURATION_SEPARATOR = re.compile(r'(?:\s*,\s*|\s+)(?:и\s+)?|(?=\d)', re.IGNORECASE)


def find_timedelta_substring(source: str, start_pos=0, end_pos=None, *, now=None):
    """Match a Russian duration introduced by «через», returning absolute offsets."""
    end = len(source) if end_pos is None else end_pos
    for prefix in _DURATION_PREFIX.finditer(source, start_pos, end):
        pos = prefix.end()
        units = {}
        part = _DURATION_PART.match(source, pos, end)
        while part:
            unit = part.lastgroup
            if unit in units:
                return None
            try:
                units[unit] = int(part['count'] or 1)
            except ValueError:
                return None
            pos = part.end()
            separator = _DURATION_SEPARATOR.match(source, pos, end)
            if not separator:
                break
            part = _DURATION_PART.match(source, separator.end(), end)
            if not part and separator.end() < end and source[separator.end()].isdigit():
                return None
        if not units:
            continue
        if not any(units.values()):
            return None
        clock = now if now is not None else now_local()
        try:
            start = add_months(clock, units.pop("months", 0))
            delta = datetime.timedelta(**units)
            if start.tzinfo is None:
                result = start + delta
            else:
                result = (start.astimezone(datetime.timezone.utc) + delta).astimezone(start.tzinfo)
        except (OverflowError, ValueError):
            return None
        return ParseResult(result, prefix.start(), pos)
    return None


def find_date_substring(source: str, start_pos=0, end_pos=None, *, now=None):
    end_pos = len(source) if end_pos is None else end_pos
    string_to_search = source[start_pos:end_pos]
    new_match = re.search(
        r'\b(?:на\s+)?(?:'
        r'(?P<relative>сегодня|завтра|послезавтра)\b'
        r'|(?:во?\s+)?(?:(?P<weekday>понедельник|вторник|сред|четверг|пятниц|суббот|воскресень)'
        r'[ауеия]?|(?P<short>пн|вт|ср|чт|пт|сб|вс))\b'
        r'|(?P<date>(?P<day>[0-3]?[0-9])\s*'
        r'(?P<month>янв|фев|мар|апр|май|мая|июн|июл|авг|сен|окт|ноя|дек)\w*'
        r'(?:\s+(?P<year>\d{4})\b(?:\s*г(?:од[ау]?)?\b\.?)?)?))',
        string_to_search,
        re.IGNORECASE,
    )
    if not new_match:
        return
    today = (now if now is not None else now_local()).date()
    if new_match['relative']:
        days = {'сегодня': 0, 'завтра': 1, 'послезавтра': 2}[new_match['relative'].lower()]
        parsed_date = today + datetime.timedelta(days=days)
    elif new_match['weekday'] or new_match['short']:
        weekday = days_of_week_lookup[(new_match['weekday'] or new_match['short']).lower()]
        parsed_date = today + datetime.timedelta(days=(weekday - today.weekday()) % 7 or 7)
    else:
        day = int(new_match['day'])
        month = months_lookup[new_match['month'].lower()]
        year = int(new_match['year']) if new_match['year'] else today.year
        if not new_match['year']:
            if (month, day) < (today.month, today.day):
                year += 1
            if (month, day) == (2, 29):
                while year < datetime.MAXYEAR and not calendar.isleap(year):
                    year += 1
        days_in_month = calendar.monthrange(year, month)[1]
        if not 1 <= day <= days_in_month:
            raise MonthExceededError(
                f"В месяце {new_match['month']} только {days_in_month} дней, указано {day}.",
                day, days_in_month, start_pos + new_match.start(), start_pos + new_match.end(),
            )
        parsed_date = datetime.date(year, month, day)
    return ParseResult(parsed_date, start_pos + new_match.start(), start_pos + new_match.end())


_TIME_RE = re.compile(
    r'(?<![\w:])(?<!\d\.)(?P<prefix>(?:в|на)\s+)?(?P<hour>2[0-3]|[01]?[0-9])'
    r'(?:'
    r'(?(prefix)[:.]|:)(?P<minute>[0-5][0-9])(?::(?P<second>[0-5][0-9]))?'
    r'|\s*(?P<unit>час(?:а|ов)?|ч)(?=\d|\W|$)'
    r'(?:\s*(?P<minutes>[0-5]?[0-9])\s*(?:минут[ауые]?|мин|м)(?=\d|\W|$))?'
    r'(?:\s*(?P<seconds>[0-5]?[0-9])\s*(?:секунд[ауые]?|сек|с)\b)?'
    r')?'
    r'(?:\s*(?P<period>утра|дня|вечера|ночи|am|pm))?(?![\w:]|\.\d)',
    re.IGNORECASE,
)


def qualify_hour(hour: int, period: str | None) -> int:
    if not period or hour > 12:
        return hour
    period = period.lower()
    if period in ('дня', 'вечера', 'pm') or (period == 'ночи' and 9 <= hour < 12):
        return hour % 12 + 12
    return hour % 12


def find_time_substring(source: str, start_pos=0, end_pos=None):
    end = len(source) if end_pos is None else end_pos
    for match in _TIME_RE.finditer(source, start_pos, end):
        if not (match['prefix'] or match['minute'] or match['unit'] or match['period']):
            continue
        if match['prefix'] and not (match['minute'] or match['unit'] or match['period']):
            if re.match(r'\s*(?:мин\w*|сек\w*|дн\w*|м|с|д)\b', source[match.end():end], re.I):
                continue
        hour = qualify_hour(int(match['hour']), match['period'])
        # Preserve the legacy afternoon default for spelled-out hours.
        if match['unit'] and len(match['unit']) > 1 and not match['period'] and 0 < hour < 12:
            hour += 12
        minute = int(match['minute'] or match['minutes'] or 0)
        second = int(match['second'] or match['seconds'] or 0)
        return ParseResult(datetime.time(hour, minute, second), match.start(), match.end())
    return None


def at_datetime_string(date_time: datetime.datetime, capitalize=False):
    start = capitalize and "В" or "в"
    weekday_phrase = days_of_week_phrase_list[date_time.weekday()]
    month_phrase = months_phrase_list[date_time.month]
    return start + weekday_phrase + str(date_time.day) + month_phrase + date_time.strftime("%H:%M")


def _without_match(source: str, match: ParseResult) -> str:
    before = source[:match.start_pos]
    after = source[match.end_pos:]
    return before.rstrip() + after if before else after.lstrip()


def parse_date_time(source, *, now=None):
    clock = now if now is not None else now_local()
    parse_data = find_timedelta_substring(source, now=clock)
    if parse_data:
        return parse_data.result, _without_match(source, parse_data)
    if re.search(r'\bчерез\s+[+-]?\d', source, re.I):
        return None, source

    parse_date = find_date_substring(source, now=clock)
    if parse_date:
        source = _without_match(source, parse_date)
        date = parse_date.result
    else:
        date = clock.date()
    parse_time = find_time_substring(source)
    if parse_time:
        source = _without_match(source, parse_time)
        time = parse_time.result
    else:
        time = datetime.time.min
    if not parse_date and not parse_time:
        return None, source

    if time <= clock.time() and not parse_date:
        date = date + datetime.timedelta(days=1)
    return datetime.datetime.combine(date, time, tzinfo=clock.tzinfo), source
