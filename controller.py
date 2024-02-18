import asyncio
import datetime
import logging
import re
import functools

import telegram
from telegram import Update, Bot

import exceptions
import botmodel
import datetimeparser
import schedule
from botmodel import BotModel, BotUserRole, Message

logger = logging.getLogger("bot.controller")
logger_callbacks = logging.getLogger("bot.callbacks")

max_timeout = 30


class AuthRequestMessageMarkup(telegram.InlineKeyboardMarkup):
    def __init__(self, user_to_auth, **_kwargs):
        markup_list = []
        for role in BotUserRole:
            if role.value:
                if user_to_auth.role & role:
                    checkmark = "✅"
                    button = telegram.InlineKeyboardButton(
                        f"{checkmark} Назначить роль {role.name}",
                        callback_data=f"callback_revoke_role {user_to_auth.id} {role.value}"
                    )
                else:
                    checkmark = "❎"
                    button = telegram.InlineKeyboardButton(
                        f"{checkmark} Назначить роль {role.name}",
                        callback_data=f"callback_grant_role {user_to_auth.id} {role.value}"
                    )
            else:
                button = telegram.InlineKeyboardButton(
                    f"Отозвать все роли",
                    callback_data=f"callback_revoke_all_roles {user_to_auth.id}"
                )
            markup_list.append([button])
        super().__init__(markup_list, **_kwargs)


class BotController:
    bot: Bot | None

    def __init__(self, application_token: str, model: BotModel):
        self.model = model
        self.model.set_controller(self)
        self.application_token = application_token
        self.running_tasks = set()
        self.update_id = None
        self.bot = None
        self.get_updates_loop = asyncio.create_task(self.get_updates())
        self.commands = {
            "start": self.start_command
        }

    async def get_updates(self):
        logger.info("Starting updates polling loop")
        while True:
            try:
                logger.info("Bot connection initialized")
                self.bot = Bot(self.application_token)
                logging.info("bot created")
                init_success = False
                init_timeout = 1
                while not init_success:
                    try:
                        await asyncio.wait_for(self.bot.initialize(), 10)
                        init_success = True
                    except (asyncio.TimeoutError, telegram.error.TimedOut):
                        logger.error("Bot initialization timed out. Retrying...")
                    except telegram.error.NetworkError as exc:
                        logger.error(f"Couldn't initialize because of a network error: {exc.message}. "
                                     f"Retrying after {init_timeout} seconds...")
                        await asyncio.sleep(init_timeout)
                        init_timeout *= 2
                        init_timeout = min(init_timeout, max_timeout)
                logging.info("bot initialized")
                while self.bot:
                    try:
                        await asyncio.wait_for(self.get_update(), 12)
                    except (asyncio.TimeoutError, telegram.error.TimedOut):
                        logger.error("Bot update retrieval timed out. Shutting down...")
                        await asyncio.wait_for(self.bot.shutdown(), 5)
                        self.bot = None
                    except telegram.error.NetworkError as exc:
                        logger.error(f"Couldn't initialize because of a network error: {exc.message}. Shutting down...")
            except Exception as exc:
                logger.exception(exc)
            finally:
                if self.bot:
                    await asyncio.wait_for(self.bot.shutdown(), 5)
            logger.error("Bot connection stopped working. Restarting...")

    async def get_update(self):
        updates = await self.bot.get_updates(offset=self.update_id, timeout=10)
        updates_count = len(updates)
        if updates_count > 0:
            logger.info(f"{updates_count} updates received")
        else:
            logger.debug(f"{updates_count} updates received")
        for update in updates:
            next_update_id = update.update_id + 1
            await self.start_process_update(update)
            self.update_id = next_update_id

    async def start_process_update(self, update: Update):
        processor = asyncio.create_task(self.process_update(update))
        self.running_tasks.add(processor)
        processor.add_done_callback(self.running_tasks.discard)

    async def process_update(self, update: Update):
        try:
            if update.message and update.message.text:
                await self.parse_message(update)
            elif update.callback_query:
                await self.handle_callback(update.callback_query)
            await self.model.remember_user(update.effective_user)
        except Exception as exc:
            logger.error(exc)
            # await self.bot.send_message(chat_id=update.message.from_user.id, text=text, reply_markup=markup)

    async def handle_callback(self, query):
        callback = query.data.split(" ")
        callback_name = callback[0]
        if callback_name not in self.callbacks:
            logger.error(f"Unknown callback: {callback_name}{callback[1:]}")
            return

        try:
            await self.callbacks[callback_name](
                self,
                query,
                *callback[1:]
            )
        except exceptions.NotAuthorized:
            await self.bot.answerCallbackQuery(
                query.id,
                "У вас нет разрешения на это действие",
                True
            )
        except exceptions.CallbackException as exc:
            await self.bot.answerCallbackQuery(
                query.id,
                exc.args[0],
                True
            )
            if isinstance(exc, exceptions.CallbackExpired):
                await self.edit_message_markup(
                    query.message.chat.id,
                    query.message.id,
                    None
                )
        await self.bot.answerCallbackQuery(
            query.id
        )

    async def send_message(self, chat_id, message: botmodel.Message):
        await self.bot.send_message(
            chat_id=chat_id,
            text=message.text,
            parse_mode="HTML",
            **message.options
        )

    async def answer_callback_query(self, callback_query_id, text, show_alert):
        await self.bot.answerCallbackQuery(
            callback_query_id,
            text,
            show_alert
        )

    async def edit_message_markup(self, chat_id, message_id, reply_markup):
        try:
            await self.bot.editMessageReplyMarkup(
                chat_id=chat_id,
                message_id=message_id,
                reply_markup=reply_markup
            )
        except telegram.error.BadRequest:
            pass

    async def edit_message(self, chat_id, message_id, message):
        try:
            await self.bot.editMessageText(
                chat_id=chat_id,
                message_id=message_id,
                text=message.text,
                parse_mode="HTML",
                **message.options)
        except telegram.error.BadRequest:
            pass

    async def parse_message(self, update: Update):
        for parser in self.parsers:
            if await parser(self, update):
                return True

    async def parse_command(self, update: Update):
        logger.info("Looking for a valid command...")
        text = update.message.text
        command_match = re.match("/(\w+)", text)
        command_text = command_match.group(1)
        if command_text in self.commands:
            logger.info(f"Command detected: {command_text}")
            await self.commands[command_text](update)

    async def test_reply(self, update):
        await self.bot.send_message(chat_id=update.message.from_user.id, text="👋")
        await self.model.test_reply(update)

    async def notify_admins(self, message):
        await asyncio.gather(*[self.send_message(admin.id, message) for admin in await self.model.get_admins()])

    class Decorators:
        callbacks = {}
        commands = {}
        parsers = []

        @classmethod
        def callback(cls, func=None, *, required_role: BotUserRole = BotUserRole.UNAUTHORIZED):
            if func is None:
                return functools.partial(cls.callback, required_role=required_role)

            @functools.wraps(func)
            async def wrapper(self, query, *args):
                if required_role:
                    try:
                        await self.model.check_auth_by_id(query.from_user.id, required_role)
                    except exceptions.NotAuthorized:
                        logger_callbacks.error(
                            f"query {query.data} DENIED: user {query.from_user.first_name} is not authorized for this "
                            f"action")
                        raise
                return await func(self, query, *args)

            cls.callbacks[func.__name__] = wrapper
            return wrapper

        @classmethod
        def parser(cls, func):
            @functools.wraps(func)
            async def wrapper(*args, **kwargs):
                return await func(*args, **kwargs)

            cls.parsers.append(wrapper)
            return wrapper

        @classmethod
        def command(cls, command_string):
            def decorator(func):
                @functools.wraps(func)
                async def wrapper(*args, **kwargs):
                    return await func(*args, **kwargs)

                cls.commands[command_string] = wrapper
                return wrapper

            return decorator

    callbacks = Decorators.callbacks
    parsers = Decorators.parsers
    commands = Decorators.commands

    callback = Decorators.callback
    parser = Decorators.parser
    command = Decorators.command

    ###########
    # parsers
    ###########

    @parser
    async def test_parser(self, update):
        if update.message.text == "тест" or update.message.text == "Тест":
            await self.test_reply(update)
            return True

        return False

    @parser
    async def slash_command_parser(self, update):
        if not update.message.text.startswith("/"):
            return False

        command_match = re.match("/(\w+)", update.message.text)
        command_text = command_match.group(1)
        if command_text in self.commands:
            logger.info(f"Command detected: {command_text}")
            await self.commands[command_text](update)

    # @parser
    async def schedule_test_parser(self, update):
        new_schedule = schedule.parse_schedule(update.message.text)
        if not new_schedule:
            return False

        text = new_schedule.to_string()
        dt = datetime.datetime.now()
        for i in range(5):
            dt = new_schedule.get_next_datetime(dt + datetime.timedelta(milliseconds=1))
            if not dt:
                break
            text += '\n' + dt.isoformat()
        await self.bot.send_message(
                chat_id=update.message.from_user.id,
                text=text,
                parse_mode="HTML",
            )
        return True

    @parser
    async def regular_text_reminder_parser(self, update):
        reminders = parse_regular_reminders(update.message.text)
        if not reminders:
            return False

        for request, new_schedule in reminders:
            logger.info("reminder request detected, creating a reminder")
            await self.model.create_regular_text_reminder(
                update.message.from_user,
                request,
                new_schedule,
                update.message.message_id
            )
        return True

    # @parser
    async def text_reminder_parser(self, update):
        reminders = parse_reminders(update.message.text)
        if not reminders:
            return False

        for request, remind_at in reminders:
            logger.info("reminder request detected, creating a reminder")
            await self.model.create_text_reminder(
                update.message.from_user,
                request,
                remind_at,
                update.message.message_id
            )
        return True

    ###########
    # callbacks
    ###########

    @callback
    async def callback_toggle_reminder(self, query, reminder_id=None, status=None):
        if not reminder_id:
            logger_callbacks.error(f"callback_toggle_reminder user_id:{query.from_user.id} reminder id missing")
            raise exceptions.CallbackException(
                "ERROR: bad callback request. Contact the bot admin — this is their fault!")

        try:
            message = await self.model.toggle_reminder(reminder_id, status)
        except exceptions.DBItemNotFound as exc:
            raise exceptions.CallbackExpired("Такой задачи нет. Скорее всего, это напоминание уже в прошлом!") from exc

        await self.edit_message(
            query.message.chat.id,
            query.message.id,
            message
        )

    @callback
    async def callback_request_auth(self, query):
        bot_user = await self.model.get_user_from_tg(query.from_user)
        if await self.model.request_auth(bot_user):
            await self.bot.send_message(
                chat_id=bot_user.id,
                text=f"🔑  <b>Бот распознал вас как Админа Бота</b>",
                parse_mode="HTML",
            )

        text = f"🔑  Пользователь <b>{bot_user.text_name()}</b> запросил авторизацию"
        await self.notify_admins(Message(
            text=text,
            reply_markup=AuthRequestMessageMarkup(bot_user)
        ))
        return True

    @callback(required_role=BotUserRole.BOT_ADMIN)
    async def callback_grant_role(self, query: telegram.CallbackQuery, user_id, role_id):
        role = BotUserRole(int(role_id))
        user_to_auth = await self.model.load_user(user_id)
        if not user_to_auth:
            logger_callbacks.error(f"user {query.from_user.first_name} requested "
                                   f"granting role {repr(role)} to an unfamiliar userid {user_id}")
            raise exceptions.CallbackException(f"Бот не помнит такого юзера с id {user_id}, для которого "
                                               f"запрашивается роль")

        logger_callbacks.info(f"user {query.from_user.first_name} requested granting "
                              f"role {repr(role)} to user {user_to_auth.first_name}")
        await self.model.grant_role(user_to_auth, role)
        await self.edit_message_markup(
            query.message.chat.id,
            query.message.id,
            AuthRequestMessageMarkup(user_to_auth)
        )

    @callback(required_role=BotUserRole.BOT_ADMIN)
    async def callback_revoke_role(self, query: telegram.CallbackQuery, user_id, role_id):
        role = BotUserRole(int(role_id))
        user_to_auth = await self.model.load_user(user_id)
        if not user_to_auth:
            logger_callbacks.error(f"user {query.from_user.first_name} requested "
                                   f"revoking role {repr(role)} from an unfamiliar userid {user_id}")
            raise exceptions.CallbackException(f"Бот не помнит такого юзера с id {user_id}, для которого "
                                               f"отзывается роль")
        logger_callbacks.info(f"user {query.from_user.first_name} requested "
                              f"revoking role {repr(role)} from user {user_to_auth.first_name}")
        await self.model.revoke_role(user_to_auth, role)
        await self.edit_message_markup(
            query.message.chat.id,
            query.message.id,
            AuthRequestMessageMarkup(user_to_auth)
        )

    @callback(required_role=BotUserRole.BOT_ADMIN)
    async def callback_revoke_all_roles(self, query: telegram.CallbackQuery, user_id):
        user_to_auth = await self.model.load_user(user_id)
        if not user_to_auth:
            logger_callbacks.error(f"user {query.from_user.first_name} requested "
                                   f"revoking all roles from an unfamiliar userid {user_id}")
            raise exceptions.CallbackException(f"Бот не помнит такого юзера с id {user_id}, для которого "
                                               f"отзываются роли")

        logger_callbacks.info(f"user {query.from_user.first_name} requested "
                              f"revoking all roles from user {user_to_auth.first_name}")
        await self.model.revoke_all_roles(user_to_auth)
        await self.model.controller.edit_message_markup(
            query.message.chat.id,
            query.message.id,
            AuthRequestMessageMarkup(user_to_auth)
        )

    ###########
    # commands
    ###########

    @command("start")
    async def start_command(self, update: Update):
        request_authorization_button = telegram.InlineKeyboardButton("🔑 Запросить авторизацию",
                                                                     None,
                                                                     "callback_request_auth")
        markup = telegram.InlineKeyboardMarkup([[request_authorization_button]])
        text = "Чтобы использовать все функции, запросите авторизацию у владельца бота"
        await self.bot.send_message(chat_id=update.message.from_user.id, text=text, reply_markup=markup)


def parse_reminders(text):
    reminders = []
    for request in detect_reminder_requests(text):
        logger.debug(f"parsing reminder: {request}")
        parse_data = datetimeparser.find_timedelta_substring(request)
        logger.debug(f"parsed data: {parse_data}")
        if parse_data:
            logger.debug("detected timedelta string")
            remind_at = parse_data.result
            request = request[:parse_data.start_pos] + request[parse_data.end_pos:]
        else:
            parse_date = datetimeparser.find_date_substring(request)
            if parse_date:
                logger.debug("detected date string")
                request = request[:parse_date.start_pos] + request[parse_date.end_pos:]
                date = parse_date.result
            else:
                date = datetime.date.today()
            parse_time = datetimeparser.find_time_substring(request)
            if parse_time:
                logger.debug("detected time string")
                request = request[:parse_time.start_pos] + request[parse_time.end_pos:]
                time = parse_time.result
            else:
                time = datetime.datetime.now().time()
            if not parse_date and not parse_time:
                logger.debug("detected no datetime string")
                continue
            if time < datetime.datetime.now().time() and date == datetime.date.today():
                date = date + datetime.timedelta(days=1)
            remind_at = datetime.datetime.combine(date, time)
        logger.debug(f"parsed datetime: {remind_at}")
        reminders.append((request, remind_at))
    return reminders


def parse_regular_reminders(text):
    reminders = []
    for request in detect_reminder_requests(text):
        logger.debug(f"parsing reminder: {request}")
        parse_data = datetimeparser.find_timedelta_substring(request)
        logger.debug(f"parsed data: {parse_data}")
        if parse_data:
            logger.debug("detected timedelta string")
            new_schedule = schedule.schedule_from_datetime(parse_data.result)
            request = request[:parse_data.start_pos] + request[parse_data.end_pos:]
        else:
            new_schedule, request = schedule.parse_schedule(request)
        if new_schedule:
            logger.debug(f"parsed schedule: {schedule.Schedule.string_from_schedule(new_schedule)}")
            reminders.append((request, new_schedule))
    return reminders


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
    logger.info(f"detected {len(requests)} reminder requests")
    return requests
