import calendar
import datetime
import re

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
    return datetime.datetime(year, month, day, source_datetime.hour, source_datetime.minute, source_datetime.second)


def find_timedelta_substring(source: str, start_pos=0, end_pos=None):
    source = source.lower()
    end_pos = end_pos or len(source)
    string_to_search = source[start_pos:end_pos]
    new_match = re.search(r'\W*через\W*((час)|(день)|(неделю)|(месяц)'
                          r'|(((\d+)\W*месяц\w*)?\W*((\d+)\W*недел\w*)?\W*'
                          r'((\d+)\W*(день|дн\w*))?\W*'
                          r'((\d+)\W*час\w*)?\W*((\d+)\W*минут\w*)?))', string_to_search,
                          re.IGNORECASE)
    if not new_match or not new_match[1]:
        return None
    months, weeks, days, hours, minutes = 0, 0, 0, 0, 0
    if new_match[2]:
        hours = 1
    elif new_match[3]:
        days = 1
    elif new_match[4]:
        weeks = 1
    elif new_match[5]:
        months = 1
    else:
        if new_match[8]:
            months = int(new_match[8])
        if new_match[10]:
            weeks = int(new_match[10])
        if new_match[12]:
            days = int(new_match[12])
        if new_match[15]:
            hours = int(new_match[15])
        if new_match[17]:
            minutes = int(new_match[17])
    parsed_delta = datetime.timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes)
    new_datetime = add_months(datetime.datetime.now(), months) + parsed_delta
    return ParseResult(new_datetime, new_match.start(), new_match.end())


def find_date_substring(source: str, start_pos=0, end_pos=None):
    source = source.lower()
    end_pos = end_pos or len(source)
    string_to_search = source[start_pos:end_pos]
    new_match = re.search(r'\W*(?P<tmrw>\bзавтра\b)|(?P<atmrw>\bпослезавтра\b)'
                          r'|(в?о?\W*\b(?P<weekd>понедельник|вторник|сред'
                          r'|четверг|пятниц|суббот|воскресень)\w*)|(в?о?\W*\b(?P<weekds>пн|вт|ср'
                          r'|чт|пт|сб|вс)\b)'
                          r'|(?P<date>(?P<day>[0-3]?[0-9])\W*'
                          r'(?P<month>янв|фев|мар|апр|май|мая|июн|июл|авг|сен|окт|ноя|дек)\w*)', string_to_search,
                          re.IGNORECASE)
    if not new_match:
        return
    today = datetime.date.today()
    year, month, day = today.year, today.month, today.day
    delta = datetime.timedelta(0)
    if new_match['tmrw']:
        delta = datetime.timedelta(1)
    elif new_match['atmrw']:
        delta = datetime.timedelta(2)
    elif new_match['weekd']:
        day_of_week = days_of_week_lookup[new_match['weekd']]
        week_delta = day_of_week - today.weekday() \
            if day_of_week > today.weekday() \
            else day_of_week - today.weekday() + 7
        delta = datetime.timedelta(week_delta)
    elif new_match['weekds']:
        day_of_week = days_of_week_lookup[new_match['weekds']]
        week_delta = day_of_week - today.weekday() \
            if day_of_week > today.weekday() \
            else day_of_week + 7 - today.weekday()
        delta = datetime.timedelta(week_delta)
    elif new_match['date']:
        day = int(new_match['day'])
        new_month = months_lookup[new_match['month']]
        if new_month < month:
            year = year + 1
        month = new_month
        days_in_month = months_day_count[new_match['month']]
        if days_in_month == 28 and (((year % 100) and not (year % 4)) or not (year % 400)):
            days_in_month = 29
        if day > days_in_month:
            raise MonthExceededError(f"В месяце {new_match['month']} только {days_in_month} дней, а не {day}!", day,
                                     days_in_month, new_match.start(), new_match.end())
    parsed_date = datetime.date(year, month, day)
    parsed_date = parsed_date + delta
    if parsed_date < datetime.date.today():
        parsed_date.replace(year=datetime.date.today().year+1)
    return ParseResult(parsed_date, new_match.start(), new_match.end())


def find_time_substring(source: str, start_pos=0, end_pos=None):
    source = source.lower()
    end_pos = end_pos or len(source)
    string_to_search = source[start_pos:end_pos]
    new_match = re.search(
        r'\W*в?\W*((?P<digHMS>\b(?P<digHMS_H>[0-2]?[0-9]):(?P<digHMS_M>[0-5][0-9]):(?P<digHMS_S>[0-5][0-9])\b)'
        r'|(?P<digHM>\b(?P<digHM_H>[0-2]?[0-9]):(?P<digHM_M>[0-5][0-9])\b)'
        r'|(?P<wrdHMS>(\W*(?P<wrdH>[0-2]?[0-9])\W*час\w*\W*(?P<wrdampm>утра)?)'
        r'(\W*(?P<wrdM>[0-5]?[0-9])\W*минут\w*)?(\W*(?P<wrdS>[0-5]?[0-9])\W*секунд\w*)?))', string_to_search,
        re.IGNORECASE)
    if not new_match:
        return
    hours, minutes, seconds = 0, 0, 0
    if new_match['digHMS']:
        hours = int(new_match['digHMS_H'])
        minutes = int(new_match['digHMS_M'])
        seconds = int(new_match['digHMS_S'])
    elif new_match['digHM']:
        hours = int(new_match['digHM_H'])
        minutes = int(new_match['digHM_M'])
    elif new_match['wrdHMS']:
        hours = int(new_match['wrdH'])
        minutes = int(new_match['wrdM']) if new_match['wrdM'] else 0
        seconds = int(new_match['wrdS']) if new_match['wrdS'] else 0
        if hours < 12 and not new_match['wrdampm']:
            hours += 12
    if hours >= 24:
        return None
    parsed_time = datetime.time(hours, minutes, seconds)
    return ParseResult(parsed_time, new_match.start(), new_match.end())


def at_datetime_string(date_time: datetime.datetime, capitalize=False):
    start = capitalize and "В" or "в"
    weekday_phrase = days_of_week_phrase_list[date_time.weekday()]
    month_phrase = months_phrase_list[date_time.month]
    return start + weekday_phrase + str(date_time.day) + month_phrase + date_time.strftime("%H:%M")


def parse_date_time(source):
    parse_data = find_timedelta_substring(source)
    if parse_data:
        return parse_data.result, source[:parse_data.start_pos] + source[parse_data.end_pos:]

    parse_date = find_date_substring(source)
    if parse_date:
        source = source[:parse_date.start_pos] + source[parse_date.end_pos:]
        date = parse_date.result
    else:
        date = datetime.date.today()
    parse_time = find_time_substring(source)
    if parse_time:
        source = source[:parse_time.start_pos] + source[parse_time.end_pos:]
        time = parse_time.result
    else:
        time = datetime.time.min
    if not parse_date and not parse_time:
        return None, source

    if time < datetime.datetime.now().time() and not parse_date:
        date = date + datetime.timedelta(days=1)
    return datetime.datetime.combine(date, time), source
