import datetime
import re

from telegram import Update
from telegram.ext import ContextTypes

import datetimeparser
from botmodel import BotModel
from view import TelegramIOLoop


class BotController:
    def __init__(self, model: BotModel, view: TelegramIOLoop = None):
        self.model = model
        self.view = view

    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.view.send_message(update.effective_chat.id, "Hi.")

    async def parse_message(self, update: Update):
        user = update.message.from_user
        text = update.message.text
        for request in detect_reminder_requests(text):
            parse_data = datetimeparser.find_timedelta_substring(request)
            if parse_data:
                remind_at = parse_data.result
                request = request[:parse_data.start_pos] + request[parse_data.end_pos:]
            else:
                parse_date = datetimeparser.find_date_substring(request)
                if parse_date:
                    request = request[:parse_date.start_pos] + request[parse_date.end_pos:]
                    date = parse_date.result
                else:
                    date = datetime.date.today()
                parse_time = datetimeparser.find_time_substring(request)
                if parse_time:
                    request = request[:parse_time.start_pos] + request[parse_time.end_pos:]
                    time = parse_time.result
                else:
                    time = datetime.datetime.now().time()
                if not parse_date and not parse_time:
                    continue
                remind_at = datetime.datetime.combine(date, time)
            await self.model.create_text_reminder(user, request, remind_at)
        await self.model.update_user(user)

        print("Parsed message:", update.message.text)


def detect_reminder_requests(message: str) -> list[str] | None:
    keyword = re.search(r'Напомни\W*|напомни\W*', message)
    if not keyword:
        return []
    message = message[keyword.end()::]
    next_start_pos = 0
    requests = []
    for keyword in re.finditer(r'(\W*Напомни\W*)|(\W*напомни\W*)|\Z', message):
        request = message[next_start_pos:keyword.start():]
        requests.append(request)
        next_start_pos = keyword.end()
    print(requests)
    return requests
