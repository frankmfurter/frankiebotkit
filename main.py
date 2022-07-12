import logging
import re
import sqlite3
from typing import List

from telegram import InlineQueryResultArticle, InputTextMessageContent
from telegram import Update
from telegram.ext import InlineQueryHandler
from telegram.ext import filters, MessageHandler, ApplicationBuilder, CommandHandler, ContextTypes

from datetimeparser import find_time_substring, find_date_substring, find_timedelta_substring

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text="I'm a bot, please talk to me!")


async def echo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text=update.message.text)


async def caps(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text_caps = ' '.join(context.args).upper()
    await context.bot.send_message(chat_id=update.effective_chat.id, text=text_caps)


async def inline_caps(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.inline_query.query
    if not query:
        return
    results = []
    results.append(
        InlineQueryResultArticle(
            id=query.upper(),
            title='Caps',
            input_message_content=InputTextMessageContent(query.upper())
        )
    )
    await context.bot.answer_inline_query(update.inline_query.id, results)


async def unknown(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await context.bot.send_message(chat_id=update.effective_chat.id, text="Sorry, I didn't understand that command.")


async def parse(update: Update, context: ContextTypes.DEFAULT_TYPE):
    print(update.message.text)
    print(find_time_substring(update.message.text))
    print(find_date_substring(update.message.text))
    print(find_timedelta_substring(update.message.text))

    # reminder_requests = detect_reminder_requests(update.message.text)
    # print(reminder_requests)


def detect_datetime_message(message: str) -> List:
    pass


def detect_reminder_requests(message: str) -> list[str] | None:
    keyword = re.search(r'Напомни\W*|напомни\W*', message)
    if not keyword:
        return

    message = message[keyword.end()::]
    next_start_pos = 0
    requests = []
    for keyword in re.finditer(r'(\W*Напомни\W*)|(\W*напомни\W*)|\Z', message):
        request = message[next_start_pos:keyword.start():]
        requests.append(request)
        next_start_pos = keyword.end()

    return requests


if __name__ == '__main__':
    application = ApplicationBuilder().token('REDACTED_TELEGRAM_TOKEN').build()

    start_handler = CommandHandler('start', start)
    echo_handler = MessageHandler(filters.TEXT & (~filters.COMMAND), parse)
    caps_handler = CommandHandler('caps', caps)
    inline_caps_handler = InlineQueryHandler(inline_caps)
    unknown_handler = MessageHandler(filters.COMMAND, unknown)

    application.add_handler(start_handler)
    application.add_handler(echo_handler)
    application.add_handler(caps_handler)
    application.add_handler(inline_caps_handler)
    application.add_handler(unknown_handler)

    application.run_polling()
