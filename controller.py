import asyncio
import logging
import re
import time

import telegram
from telegram import Update, Bot

import botmodel
import exceptions
import responseprocessors
from decorators import parser_func, command_func, commands, parsers, update_processor_func, update_processors
from settings import settings

logger = logging.getLogger("bot.controller")
logger_chat_access = logging.getLogger("bot.chat_access")

max_timeout = 30
send_message_timeout = 10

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


async def get_updates():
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
                except telegram.error.RetryAfter as exc:
                    logger.error(f"Flood control exceeded. Retyring after {exc.retry_after}")
                    await asyncio.sleep(exc.retry_after)
                except telegram.error.NetworkError as exc:
                    logger.error(f"Couldn't initialize because of a network error: {exc.message}. "
                                 f"Retrying after {init_timeout} seconds...")
                    await asyncio.sleep(init_timeout)
                    init_timeout *= 2
                    init_timeout = min(init_timeout, max_timeout)
            logging.info("bot initialized")
            while bot:
                try:
                    await asyncio.wait_for(get_update(), 12)
                except (asyncio.TimeoutError, telegram.error.TimedOut):
                    logger.error("Bot update retrieval timed out. Shutting down...")
                    await asyncio.wait_for(bot.shutdown(), 5)
                    bot = None
                except telegram.error.NetworkError as exc:
                    logger.error(f"Couldn't initialize because of a network error: {exc.message}. Shutting down...")
        except Exception as exc:
            logger.exception(exc)
        finally:
            if bot:
                await asyncio.wait_for(bot.shutdown(), 5)
        logger.error("Bot connection stopped working. Restarting...")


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
    while not finished:
        try:
            message = await bot.send_message(
                chat_id=chat_id,
                parse_mode="HTML",
                **options
            )
            finished = True
        except telegram.error.TimedOut:
            if time.time() - start_time > send_message_timeout:
                finished = True
        except Exception as exc:
            raise exc

    log = botmodel.MessageLog.from_message(message)
    await log.save_to_db()
    return log


async def edit_message_reply_markup(chat_id, message_id, reply_markup):
    finished = False
    start_time = time.time()
    while not finished:
        try:
            await bot.editMessageReplyMarkup(
                chat_id=chat_id,
                message_id=message_id,
                reply_markup=reply_markup
            )
        except telegram.error.TimedOut:
            if time.time() - start_time > send_message_timeout:
                finished = True
        except telegram.error.BadRequest:
            finished = True


async def edit_message(chat_id, message_id, **options):
    finished = False
    start_time = time.time()
    while not finished:
        try:
            message = await bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                parse_mode="HTML",
                **options
            )
        except telegram.error.TimedOut:
            if time.time() - start_time > send_message_timeout:
                finished = True
        except telegram.error.BadRequest:
            finished = True


async def delete_message(chat_id, message_id):
    finished = False
    start_time = time.time()
    while not finished:
        try:
            message = await bot.delete_message(
                chat_id=chat_id,
                message_id=message_id
            )
        except telegram.error.TimedOut:
            if time.time() - start_time > send_message_timeout:
                finished = True
        except telegram.error.BadRequest:
            finished = True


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
                logger.info(f'user id{user_id} succesfully banned from chat id{chat_id}')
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
async def verify_new_chat_members(update: Update):
    if (not update.chat_member
            or update.chat_member.new_chat_member.status == telegram.ChatMember.LEFT
            or update.chat_member.new_chat_member.status == telegram.ChatMember.BANNED
            or update.chat_member.old_chat_member.status != telegram.ChatMember.LEFT):
        return

    is_channel = update.effective_chat.id == settings.club_channel_id
    is_chat = update.effective_chat.id == settings.club_chat_id

    if not is_channel and not is_chat:
        return

    logger_chat_access.info(f'A new user {update.chat_member.from_user.first_name} id{update.chat_member.from_user.id} just joined '
                f'our private {is_channel and 'channel' or 'chat'}')
    await botmodel.verify_new_chat_member(update)


@update_processor_func
async def handle_callback(update: Update):
    if not update.callback_query:
        return

    query = update.callback_query
    answer = None
    try:
        block_id, data = query.data.split(" ")
        answer = await botmodel.process_button_block_callback(block_id, data, update.effective_user)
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

@command_func("start")
async def command_start(update: Update):
    if update.message.chat.type != telegram.Chat.PRIVATE:
        logger.info(f"Start command disabled for non-private chats")
        return

    await botmodel.send_welcome(update.message.chat_id)


@command_func("test_feature")
async def command_test_feature(update: Update):
    await botmodel.test_feature_msg(update.message.chat_id)


@command_func("showallforms")
async def command_showallforms(update: Update):
    await botmodel.show_all_forms(update.message.chat_id)


@command_func("showallpendingforms")
async def command_showallpendingforms(update: Update):
    await botmodel.show_all_pending_forms(update.message.chat_id)


# @command_func("test_club_form")
# async def command_test_club_form(update: Update):
#     await botmodel.test_club_form(update.message.chat_id)

