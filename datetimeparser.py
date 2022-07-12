import calendar
import datetime
import re

days_of_week_lookup = {
    'понедельник': 0,
    'пн': 0,
    'вторник': 1,
    'вт': 1,
    'среда': 2,
    'ср': 3,
    'четверг': 3,
    'чт': 3,
    'пятница': 4,
    'пт': 4,
    'суббота': 5,
    'сб': 5,
    'воскресенье': 6,
    'вс': 6
}

months_list = [
    'янв',
    'фев',
    'мар',
    'апр',
    'май',
    'июн',
    'июл',
    'авг',
    'сен',
    'окт',
    'ноя',
    'дек'
]
months_day_count = {
    'янв': 31,
    'фев': 28,
    'мар': 31,
    'апр': 30,
    'май': 31,
    'июн': 30,
    'июл': 31,
    'авг': 31,
    'сен': 30,
    'окт': 31,
    'ноя': 30,
    'дек': 31
}
months_lookup = {value: (key + 1) for key, value in enumerate(months_list)}


class MonthExceededError(Exception):
    def __init__(self, message, input_days, actual_days, start_pos=None, end_pos=None):
        self.message = message
        self.input_days = input_days
        self.actual_days = actual_days
        self.start_pos = start_pos
        self.end_pos = end_pos


def add_months(source_datetime, months):
    month = source_datetime.month - 1 + months
    year = source_datetime.year + month // 12
    month = month % 12 + 1
    day = min(source_datetime.day, calendar.monthrange(year, month)[1])
    return datetime.datetime(year, month, day, source_datetime.hour, source_datetime.minute, source_datetime.second)


def find_timedelta_substring(source: str, start_pos=0, end_pos=None):
    end_pos = end_pos or len(source)
    string_to_search = source[start_pos:end_pos]
    new_match = re.search(r'через\W*((час)|(день)|(неделю)|(месяц)'
                          r'|(((\d+)\W*месяц\w*)?\W*((\d+)\W*недел\w*)?\W*'
                          r'((\d+)\W*(день|дн\w*))?\W*'
                          r'((\d+)\W*час\w*)?\W*((\d+)\W*минут\w*)?))', string_to_search,
                          re.IGNORECASE)
    print(new_match)
    if not new_match or not new_match[1]:
        return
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
    return {
        'result': new_datetime,
        'start_pos': new_match.start(),
        'end_pos': new_match.end()
    }


def find_date_substring(source: str, start_pos=0, end_pos=None):
    end_pos = end_pos or len(source)
    string_to_search = source[start_pos:end_pos]
    new_match = re.search(r'(\bзавтра\b)|(\bпослезавтра\b)'
                          r'|(понедельник|пн|вторник|вт|среда|ср'
                          r'|четверг|чт|пятница|пт|суббота|сб|воскресенье|вс)'
                          r'|(([0-3]?[0-9])\W*(янв|фев|мар|апр|май|июн|июл|авг|сен|окт|ноя|дек)\w*)', string_to_search,
                          re.IGNORECASE)
    print(new_match)
    if not new_match:
        return
    today = datetime.date.today()
    year, month, day = today.year, today.month, today.day
    delta = datetime.timedelta(0)
    if new_match[1]:
        delta = datetime.timedelta(1)
    elif new_match[2]:
        delta = datetime.timedelta(2)
    elif new_match[3]:
        day_of_week = days_of_week_lookup[new_match[3]]
        week_delta = \
            day_of_week - today.weekday() \
            if day_of_week > today.weekday() \
            else day_of_week - today.weekday() + 7
        delta = datetime.timedelta(week_delta)
    elif new_match[4]:
        day = int(new_match[5])
        new_month = months_lookup[new_match[6]]
        if new_month < month:
            year = year + 1
        month = new_month
        days_in_month = months_day_count[new_match[6]]
        if days_in_month == 28 and (((year % 100) and not (year % 4)) or not (year % 400)):
            days_in_month = 29
        if day > days_in_month:
            raise MonthExceededError(f"В месяце {new_match[6]} только {days_in_month} дней, а не {day}!", day,
                                     days_in_month, new_match.start(), new_match.end())

    parsed_date = datetime.date(year, month, day)
    parsed_date = parsed_date + delta
    print(parsed_date)
    return {
        'result': parsed_date,
        'start_pos': new_match.start(),
        'end_pos': new_match.end()
    }


def find_time_substring(source: str, start_pos=0, end_pos=None):
    end_pos = end_pos or len(source)
    string_to_search = source[start_pos:end_pos]
    new_match = re.search(r'(\b([0-2]?[0-9]):([0-5][0-9]):([0-5][0-9])\b)'
                          r'|(\b([0-2]?[0-9]):([0-5][0-9])\b)'
                          r'|(\b(\W*([0-2]?[0-9])\W*час\w*)'
                          r'(\W*([0-5]?[0-9])\W*минут\w*)?(\W*([0-5]?[0-9])\W*секунд\w*)?)'
                          r'|(\b[0-2]?[0-9]\b)', string_to_search,
                          re.IGNORECASE)
    print(new_match)
    if not new_match:
        return
    hours, minutes, seconds = 0, 0, 0
    if new_match[1]:
        hours = int(new_match[2])
        minutes = int(new_match[3])
        seconds = int(new_match[4])
    elif new_match[5]:
        hours = int(new_match[6])
        minutes = int(new_match[7])
    elif new_match[8]:
        hours = int(new_match[10])
        minutes = int(new_match[12]) if new_match[12] else 0
        seconds = int(new_match[14]) if new_match[14] else 0
    elif new_match[15]:
        hours = int(new_match[15])
    if hours > 24:
        return
    parsed_time = datetime.time(hours, minutes, seconds)
    print(parsed_time)
    return {
        'result': parsed_time,
        'start_pos': new_match.start(),
        'end_pos': new_match.end()
    }
