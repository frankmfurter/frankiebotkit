import asyncio
import functools
import logging
import re
import time

import telegram
from telegram import Update, Bot

import frankiebotkit.botmodel as botmodel
import frankiebotkit.exceptions as exceptions
import frankiebotkit.responseprocessors as responseprocessors
from .asyncdbio import state
from .decorators import parser_func, command_func, commands, parsers, update_processor_func, update_processors
from .settings import settings

logger = logging.getLogger("bot.controller")
logger_chat_access = logging.getLogger("bot.chat_access")

max_timeout = 30
send_message_timeout = 15

service_commands_enabled = True

bot: Bot | None = None
application_token: str | None = None
running_tasks = set()
update_id = None
get_updates_loop = None

allowed_updates = ['message', 'edited_message', 'channel_post', 'edited_channel_post', 'message_reaction',
                   'message_reaction_count', 'inline_query', 'chosen_inline_result', 'callback_query', 'poll',
                   'poll_answer', 'my_chat_member', 'chat_member', 'chat_join_request']


def init(new_application_token: str):
    global application_token
    global get_updates_loop

    application_token = new_application_token
    get_updates_loop = asyncio.create_task(get_updates())


is_online = True
last_offline_log = None
async def log_unavailable_time():
    global is_online
    global last_offline_log
    if is_online:
        is_online = False
        last_online = await state.last_online.get_value()
        last_offline_log = botmodel.now()
        downtime = botmodel.now() - last_online
        await state.downtime.save_value(downtime.total_seconds())
    else:
        downtime = botmodel.now() - last_offline_log
        last_offline_log = botmodel.now()
        await state.downtime.save_value(downtime.total_seconds())


async def get_updates():
    await log_unavailable_time()
    global is_online
    is_online = True
    last_online = await state.last_online.get_value()
    logger.info(f"Bot has been offline for {botmodel.now() - last_online}")
    logger.info("Starting updates polling loop")
    global bot
    while True:
        try:
            logger.info("Bot connection initialized")
            bot = Bot(application_token)
            logging.info("bot created")
            init_success = False
            init_timeout = 1
            while not init_success:
                try:
                    await asyncio.wait_for(bot.initialize(), 10)
                    init_success = True
                except (asyncio.TimeoutError, telegram.error.TimedOut):
                    logger.error("Bot initialization timed out. Retrying...")
                    await log_unavailable_time()
                except telegram.error.RetryAfter as exc:
                    logger.error(f"Flood control exceeded. Retrying after {exc.retry_after}")
                    await log_unavailable_time()
                    await asyncio.sleep(exc.retry_after)
                except telegram.error.NetworkError as exc:
                    logger.error(f"Couldn't initialize because of a network error: {exc.message}. "
                                 f"Retrying after {init_timeout} seconds...")
                    await log_unavailable_time()
                    await asyncio.sleep(init_timeout)
                    init_timeout *= 2
                    init_timeout = min(init_timeout, max_timeout)
            logging.info("bot initialized")
            while bot:
                try:
                    await asyncio.wait_for(get_update(), 12)
                    is_online = True
                    await state.last_online.save_value(botmodel.now())
                except (asyncio.TimeoutError, telegram.error.TimedOut):
                    logger.error("Bot update retrieval timed out. Shutting down...")
                    await asyncio.wait_for(bot.shutdown(), 5)
                    await log_unavailable_time()
                    bot = None
                except telegram.error.NetworkError as exc:
                    logger.error(f"Couldn't initialize because of a network error: {exc.message}. Shutting down...")
                    await log_unavailable_time()
        except Exception as exc:
            logger.exception(exc)
            await log_unavailable_time()
        finally:
            if bot:
                await asyncio.wait_for(bot.shutdown(), 5)
        logger.error("Bot connection stopped working. Restarting...")
        await log_unavailable_time()


async def get_update():
    global update_id
    updates = await bot.get_updates(offset=update_id, timeout=10, allowed_updates=allowed_updates)
    updates_count = len(updates)
    if updates_count > 0:
        logger.info(f"{updates_count} updates received")
    # else:
        # logger.debug(f"{updates_count} updates received")
    for update in updates:
        next_update_id = update.update_id + 1
        await start_process_update(update)
        update_id = next_update_id


async def start_process_update(update: Update):
    processor = asyncio.create_task(process_update(update))
    running_tasks.add(processor)
    processor.add_done_callback(running_tasks.discard)


async def process_update(update: Update):
    try:
        await botmodel.remember_user(update.effective_user)
        for processor in update_processors:
            if await processor(update):
                return
    except Exception as exc:
        logger.exception(exc)


async def send_message(chat_id, **options):
    finished = False
    start_time = time.time()
    message = None
    sender = bot.send_message
    match options:
        case {'photo': _}:
            sender = bot.send_photo
        case {'document': _}:
            sender = bot.send_document
    while not finished:
        try:
            message = await sender(
                chat_id=chat_id,
                parse_mode="HTML",
                **options
            )
            log = botmodel.MessageLog.from_message(message)
            await log.save_to_db()
            return log
        except telegram.error.TimedOut:
            if time.time() - start_time > send_message_timeout:
                logger.warning(f'Message timed out after {time.time() - start_time}')
                return None
        except Exception as exc:
            raise exc


def retry_until_timeout(func):
    @functools.wraps(func)
    async def wrapped(*args, **kwargs):
        finished = False
        start_time = time.time()
        while not finished:
            try:
                return await func(*args, **kwargs)
            except telegram.error.TimedOut:
                if time.time() - start_time > send_message_timeout:
                    finished = True
                    logger.debug(f'call {func.__name__} timed out after {time.time() - start_time}, stopping')
                else:
                    logger.debug(f'call {func.__name__} timed out after {time.time() - start_time}, retrying')
            except telegram.error.BadRequest:
                finished = True
                logger.debug(f'call {func.__name__} failed due to bad request')
    return wrapped


@retry_until_timeout
async def edit_message_reply_markup(chat_id, message_id, reply_markup):
    await bot.editMessageReplyMarkup(
        chat_id=chat_id,
        message_id=message_id,
        reply_markup=reply_markup
    )


async def edit_message(chat_id, message_id, **options):
    await bot.edit_message_text(
        chat_id=chat_id,
        message_id=message_id,
        parse_mode="HTML",
        **options
    )

@retry_until_timeout
async def delete_message(chat_id, message_id):
    await bot.delete_message(
        chat_id=chat_id,
        message_id=message_id
    )

@retry_until_timeout
async def get_chat_administrators(chat_id):
    return await bot.get_chat_administrators(
        chat_id=chat_id
    )


async def send_plain_text_message(chat_id, text):
    return await send_message(chat_id, text=text)


async def ban_chat_member(chat_id, user_id, until_date=None, revoke_messages=True):
    finished = False
    start_time = time.time()
    while not finished:
        try:
            success = await bot.ban_chat_member(
                chat_id=chat_id,
                user_id=user_id,
                until_date=until_date,
                revoke_messages=revoke_messages
            )
            if success:
                logger.info(f'user id{user_id} successfully banned from chat id{chat_id}')
            else:
                logger.error(f'user id{user_id} couldn\'t be banned from chat id{chat_id}. All we know is:{success}')
            finished = True
        except telegram.error.TimedOut as exc:
            if time.time() - start_time > send_message_timeout:
                finished = True
                raise exc
        except telegram.error.BadRequest as exc:
            finished = True
            raise exc


async def answer_callback_query(callback_query_id, text, show_alert):
    await bot.answerCallbackQuery(
        callback_query_id,
        text,
        show_alert
    )

@update_processor_func
async def handle_callback(update: Update):
    if not update.callback_query:
        return

    query = update.callback_query
    answer = None
    try:
        data = query.data.split(" ")
        answer = await botmodel.process_message_callback(query.message.id, update.effective_user, data)
    except exceptions.NotAuthorized:
        await bot.answerCallbackQuery(
            query.id,
            "У вас нет разрешения на это действие",
            True
        )
    except exceptions.CallbackException as exc:
        await bot.answerCallbackQuery(
            query.id,
            exc.args[0],
            True
        )
        if isinstance(exc, exceptions.CallbackExpired):
            await edit_message_reply_markup(query.message.chat.id, query.message.message_id, None)
    await bot.answerCallbackQuery(
        query.id,
        answer
    )
    return True


@update_processor_func
async def parse_message(update: Update):
    if not update.message:
        return

    for parser in parsers:
        if await parser(update):
            return True


# async def notify_admins(message):
#     await asyncio.gather(*[send_message(admin.id, message) for admin in await botmodel.get_admins()])


###########
# parsers
###########


@parser_func
async def message_logger_parser(update):
    if not update.message:
        return

    await botmodel.MessageLog.from_message(update.message).save_to_db()


@parser_func
async def thanks_parser(update):
    if not update.message.text:
        return

    text_match = re.match(r"[Сс]пасибо", update.message.text)
    if text_match:
        await bot.set_message_reaction(update.message.chat.id, update.message.message_id, "❤")


@parser_func
async def slash_command_parser(update):
    if not update.message.text:
        return

    if not update.message.text.startswith("/"):
        return

    command_match = re.match(r"/(\w+)", update.message.text)
    command_text = command_match.group(1)
    if command_text in commands:
        logger.info(f"Command detected: {command_text}")
        await commands[command_text](update)


@parser_func
async def active_response_processor_parser(update):
    return await responseprocessors.process_response(update)


###########
# callbacks
###########


###########
# commands
###########

@command_func('pull_and_restart')
async def pull_and_restart_command(update: Update):
    if not service_commands_enabled:
        return

    if update.effective_user.id == settings.admin_id:
        await send_plain_text_message(update.effective_user.id, 'Pulling changes...')
        await botmodel.pull_and_restart()

@command_func('shutdown')
async def pull_and_restart_command(update: Update):
    if not service_commands_enabled:
        return

    if update.effective_user.id == settings.admin_id:
        import os
        import signal
        os.kill(os.getpid(), signal.SIGINT)