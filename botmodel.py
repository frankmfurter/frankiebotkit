import asyncio
import datetime
import enum
import json
import logging
from typing import Any

import telegram.error

import datetimeparser
import exceptions
import textreminderparser
from asyncdbio import DatabaseManager, Table
from asyncdbio.dbstorable import db_storable
from asyncdbio.objectclone import ObjectClone
from schedule import Schedule

logger_queue = logging.getLogger("bot.job_queue")
logger_text_reminders = logging.getLogger("bot.text_reminders")
logger_roles = logging.getLogger("bot.roles")
logger_callbacks = logging.getLogger("bot.callbacks")

text_reminder_expiration_time_mins = 5


class BotUserRole(enum.IntFlag):
    UNAUTHORIZED = 0
    AUTHORIZED = enum.auto()
    BOT_ADMIN = enum.auto()


@db_storable
class BotUser(ObjectClone):
    id: int
    first_name: str
    last_name: str
    username: str
    role: BotUserRole
    _clone_attributes = ['id', 'first_name', 'last_name', 'username']
    _storable_attributes = {
        'id': 'INTEGER PRIMARY KEY',
        'first_name': 'TEXT',
        'last_name': 'TEXT',
        'username': 'TEXT',
        'role': 'INTEGER'
    }
    _attribute_loaders = {
        'role': BotUserRole
    }

    def __init__(self):
        self.role = BotUserRole.UNAUTHORIZED

    def text_name(self):
        last = self.last_name and f" {self.last_name}" or ""
        username = self.username and f" @{self.username}" or ""
        return self.first_name + last + username

    def __repr__(self):
        return self.text_name()


class Message:
    def __init__(self, text: str, **kwargs):
        self.text = text
        self.options = kwargs


class AuthRequestMessageMarkup(telegram.InlineKeyboardMarkup):
    def __init__(self, user_to_auth, **_kwargs: Any):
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


class JobMeta(type):
    def __init__(cls, *args):
        super().__init__(*args)
        cls.last_assigned_id = 0


class BotJob(metaclass=JobMeta):
    id: int
    date_time: datetime

    @classmethod
    def next_assigned_id(cls):
        cls.last_assigned_id += 1
        return cls.last_assigned_id

    def __init__(self):
        self.id = self.next_assigned_id()

    async def execute(self, model):
        raise NotImplementedError

    async def on_execution_finish(self, model):
        pass


@db_storable
class RegularBotJob(BotJob):
    schedule: Schedule
    _storable_attributes = {
        'schedule': 'TEXT'
    }
    _attribute_savers = {
        'schedule': Schedule.string_from_schedule
    }
    _attribute_loaders = {
        'schedule': Schedule.schedule_from_string
    }

    async def execute(self, model):
        pass

    async def on_execution_finish(self, model):
        now = BotModel.now()
        next_dt = self.schedule.get_next_datetime(now)
        if not next_dt:
            return
        self.date_time = next_dt
        logger_text_reminders.debug(f"Reinserting regular job {self} at {next_dt} after execution on {self.date_time}")
        model.job_queue.insert(self)


@db_storable
class TextReminderJob(BotJob):
    user_id: int
    text: str
    date_time: datetime.datetime
    status: int

    _storable_attributes = {
        'id': 'INTEGER PRIMARY KEY AUTOINCREMENT',
        'user_id': 'INTEGER',
        'text': 'TEXT',
        'date_time': 'TEXT',
        'status': 'INTEGER'
    }
    _attribute_savers = {
        'date_time': datetime.datetime.isoformat
    }
    _attribute_loaders = {
        'date_time': datetime.datetime.fromisoformat
    }

    def __init__(self, user_id=None, text=None, date_time=None, obj=None, **kwargs):
        super().__init__()
        self.status = 1
        self.date_time = date_time
        self.text = text
        self.user_id = user_id
        self.timeout = 0
        if obj is not None and isinstance(obj, tuple):
            self.load_from_tuple(obj)
        else:
            for attribute in self._storable_attributes:
                if attribute in kwargs:
                    setattr(self, attribute, kwargs[attribute])

    async def execute(self, model):
        if self.status != 0:
            if self.date_time < BotModel.now() - datetime.timedelta(minutes=text_reminder_expiration_time_mins):
                message_text = f"{datetimeparser.at_datetime_string(self.date_time, True)} я должен был напомнить " \
                               f"{self.text}, но что-то пошло не так. \nЛучше поздно, чем никогда? 👉👈"
            else:
                message_text = f"Напоминаю {self.text}"
            try:
                if self.timeout:
                    await asyncio.sleep(self.timeout)
                await model.controller.send_message(self.user_id, Message(message_text))
            except (telegram.error.NetworkError, telegram.error.RetryAfter, telegram.error.TimedOut) as exc:
                self.timeout = 60
                logger_text_reminders.error(
                    f"Unable to send message! Error: {exc} \n Reinserting with {self.timeout} secs timeout")
                model.job_queue.insert(self)
            except telegram.error.TelegramError as exc:
                logger_text_reminders.error(f"Unable to send message! Error: {exc}")
                pass

    async def on_execution_finish(self, model):
        await model.db.text_reminders.remove_object(self.rowid)

    def __repr__(self):
        return f"Напоминание {self.text} в {self.date_time.strftime('%c')}"

    def get_confirm_message_markup(self):
        if self.status == 0:
            text = "➕ Вернуть"
        else:
            text = "❌ Отменить"
        return telegram.InlineKeyboardMarkup([[
            telegram.InlineKeyboardButton(
                text,
                callback_data=f"callback_toggle_reminder {self.rowid}"
            )
        ]])

    def get_confirm_message(self, **kwargs):
        text = f"Напомню {self.text} {datetimeparser.at_datetime_string(self.date_time)}"
        if self.status == 0:
            text = f"<s>{text}</s>"
        reply_markup = self.get_confirm_message_markup()
        return Message(text, reply_markup=reply_markup, **kwargs)


@db_storable
class RegularTextReminderJob(TextReminderJob, RegularBotJob):

    def __init__(self, user_id=None, text=None, new_schedule: Schedule = None, obj=None, **kwargs):
        super().__init__()
        self.status = 1
        self.schedule = new_schedule
        self.date_time = new_schedule.get_next_datetime(BotModel.now())
        self.text = text
        self.user_id = user_id
        self.timeout = 0
        if obj is not None and isinstance(obj, tuple):
            self.load_from_tuple(obj)
        else:
            for attribute in self._storable_attributes:
                if attribute in kwargs:
                    setattr(self, attribute, kwargs[attribute])

    async def execute(self, model):
        message_text = f"Напоминаю {self.text}"
        try:
            if self.timeout:
                await asyncio.sleep(self.timeout)
            await model.controller.send_message(self.user_id, Message(message_text))
        except (telegram.error.NetworkError, telegram.error.RetryAfter, telegram.error.TimedOut) as exc:
            self.timeout = 60
            logger_text_reminders.error(
                f"Unable to send message! Error: {exc} \n Reinserting with {self.timeout} secs timeout")
            model.job_queue.insert(self)
        except telegram.error.TelegramError as exc:
            logger_text_reminders.error(f"Unable to send message! Error: {exc}")
            pass

    async def on_execution_finish(self, model):
        await RegularBotJob.on_execution_finish(self, model)
        await model.db.regular_text_reminders.store_object(self)


class RoleChangeNotificationJob(BotJob):
    def __init__(self, bot_user: BotUser, prev_role: BotUserRole):
        super().__init__()
        self.bot_user = bot_user
        self.prev_role = prev_role
        self.date_time = BotModel.now()

    async def execute(self, model):
        if self.bot_user.role != self.prev_role:
            message_text = f"Ваши роли обновлены: {model.get_role_text_name(self.bot_user.role)}"
            await model.controller.send_message(self.bot_user.id, Message(message_text))


class TestReplyJob(BotJob):
    def __init__(self, bot_user: BotUser):
        super().__init__()
        self.bot_user = bot_user
        self.date_time = BotModel.now()

    async def execute(self, model):
        message_text = f"приём как слышно пшшш пшшш"
        await model.controller.send_message(self.bot_user.id, Message(message_text))
        try:
            user_record = await model.load_user(self.bot_user.id)
        except Exception as exc:
            message_text = f"с базами чёт поломалось: {exc}"
        else:
            if user_record:
                logging.debug(f"test_reply {user_record}")
                message_text = f"я тебя помню как {user_record.first_name} " \
                               f"{user_record.last_name} {user_record.username} "
            else:
                message_text = f"я не могу тебя вспомнить по id {self.bot_user.id}"
        await model.controller.send_message(self.bot_user.id, Message(message_text))


class JobQueue:
    def __init__(self):
        self.queue = []
        self.not_empty = asyncio.locks.Event()

    def insert(self, new_job: BotJob):
        for idx, job in enumerate(self.queue):
            if job.date_time > new_job.date_time:
                self.queue.insert(idx, new_job)
                logger_queue.debug(f"added job {new_job} to queue at position {idx}")
                return
            elif job.date_time == new_job.date_time and type(job) == type(new_job) and job.rowid == new_job.rowid:
                logger_queue.debug(f"trying to add job {new_job} same as {job} with id {job.rowid}")
                return
        self.queue.append(new_job)
        self.not_empty.set()
        logger_queue.debug(f"added job {new_job} to queue at the end")

    def insert_from_list(self, job_list: list):
        for job in job_list:
            self.insert(job)

    def pop(self):
        job = self.queue.pop(0)
        if not self.queue:
            self.not_empty.clear()
        return job

    async def next(self) -> BotJob:
        await self.not_empty.wait()
        while True:
            if self.queue[0].date_time < BotModel.now():
                return self.pop()
            await asyncio.sleep(1)


class BotDatabaseManager(DatabaseManager):
    def __init__(self, dbname):
        super().__init__(dbname)
        self.users = Table(self, 'users', BotUser)
        self.text_reminders = Table(self, 'text_reminders', TextReminderJob)
        self.regular_text_reminders = Table(self, 'regular_text_reminders', RegularTextReminderJob)

    async def update_tables(self):
        await self.users.update_table()
        await self.text_reminders.update_table()

    async def store_user(self, user: BotUser):
        await self.users.store_object(user)


@db_storable
class Task:
    _storable_attributes = {
        'id': 'INTEGER PRIMARY KEY AUTOINCREMENT',
        'date_time': 'TEXT',
        'status': 'TEXT'
    }
    _attribute_savers = {
        'date_time': datetime.datetime.isoformat
    }
    _attribute_loaders = {
        'date_time': datetime.datetime.fromisoformat
    }


class BotModel:
    job_loading_task: asyncio.Task[Any]
    job_update_interval: int
    dbname: str
    controller: object

    def __init__(self, config_name):
        self.config_name = config_name
        self.settings = self.load_config(config_name)
        self.db = BotDatabaseManager(self.dbname)
        self.job_queue = JobQueue()
        self.running_asyncio_tasks = set()
        self.text_reminders = {}

    def load_config(self, config_name):
        self.config_name = config_name
        with open(config_name) as config:
            settings = json.load(config)
        self.dbname = settings['dbname']
        self.job_update_interval = settings['job_update_interval']
        logging.info(f'Loaded config {config_name}')
        logging.debug(settings)
        return settings

    def set_controller(self, controller):
        self.controller = controller

    async def start(self):
        await self.db.update_tables()
        await self.main()

    @staticmethod
    def now():
        return datetime.datetime.now()

    async def main(self):
        self.job_loading_task = asyncio.create_task(self.load_jobs())
        while True:
            logger_queue.info(f"{len(self.job_queue.queue)} jobs in queue")
            job = await self.job_queue.next()
            logger_queue.info(f"Executing job: {job}")
            asyncio_task = asyncio.create_task(self.execute_job(job))
            self.running_asyncio_tasks.add(asyncio_task)
            asyncio_task.add_done_callback(self.running_asyncio_tasks.discard)

    async def execute_job(self, job: BotJob):
        await job.execute(self)
        await job.on_execution_finish(self)

    async def load_jobs(self):
        logger_queue.debug('loading jobs')
        # test_job = RegularTextReminderJob(user_id=132987814, date_time=self.now(), text='testing')
        # test_job.schedule = Schedule(datetime.datetime.now(), [
        #     schedule.EveryMinute(1)
        # ])
        # await self.db.regular_text_reminders.store_object(test_job)
        regular_text_reminders = await self.db.regular_text_reminders.retrieve_objects()
        logger_text_reminders.info(f"loading {len(regular_text_reminders)} regular text reminder jobs")
        for text_reminder in regular_text_reminders:
            self.job_queue.insert(text_reminder)
        while True:
            text_reminders = await self.db.text_reminders. \
                retrieve_objects_by_datetime(None,
                                             BotModel.now()
                                             + datetime.timedelta(minutes=self.job_update_interval * 2))
            logger_text_reminders.info(f"loading {len(text_reminders)} text reminder jobs")
            for text_reminder in text_reminders:
                self.job_queue.insert(text_reminder)

            await asyncio.sleep(self.job_update_interval * 60)

    async def get_user_from_tg(self, tg_user: telegram.User) -> BotUser:
        bot_user = await self.load_user(tg_user.id)
        if not bot_user:
            bot_user = BotUser()
        bot_user.clone(tg_user)
        return bot_user

    async def remember_user(self, tg_user):
        user = await self.get_user_from_tg(tg_user)
        await self.save_user(user)

    async def load_user(self, user_id) -> BotUser | None:
        return await self.db.users.retrieve_object(user_id)

    async def save_user(self, bot_user):
        await self.db.store_user(bot_user)

    async def get_admins(self):
        return await self.db.users.retrieve_objects(f"role >= {BotUserRole.BOT_ADMIN.value}")

    async def create_text_reminder(self, user, text, remind_at, message_id):
        text = textreminderparser.replace_pronouns(text)
        logger_text_reminders.info(f"creating text reminder: {text}")
        reminder = TextReminderJob(user_id=user.id, text=text, date_time=remind_at)
        rowid = await self.db.text_reminders.store_object(reminder)
        reminder.rowid = rowid
        self.text_reminders[rowid] = reminder
        self.job_queue.insert(reminder)
        await self.controller.send_message(
            user.id,
            reminder.get_confirm_message(reply_to_message_id=message_id)
        )

    async def create_regular_text_reminder(self, user, text: str, schedule, message_id):
        text = textreminderparser.replace_pronouns(text.rstrip())
        logger_text_reminders.info(f"creating text reminder: {text}")
        reminder = RegularTextReminderJob(user_id=user.id, text=text, new_schedule=schedule)
        rowid = await self.db.regular_text_reminders.store_object(reminder)
        reminder.rowid = rowid
        self.text_reminders[rowid] = reminder
        self.job_queue.insert(reminder)
        await self.controller.send_message(
            user.id,
            reminder.get_confirm_message(reply_to_message_id=message_id)
        )

    def get_role_text_name(self, role):
        single_roles = []
        for single_role in BotUserRole:
            if role & single_role:
                if single_role.name in self.settings["role_names"]:
                    single_roles.append(self.settings["role_names"][single_role.name])
                else:
                    single_roles.append(single_role.name)
        if single_roles:
            return ", ".join(single_roles)
        else:
            return self.settings["role_names"][BotUserRole(0).name]

    async def grant_role(self, bot_user: BotUser, role: BotUserRole):
        prev_role = bot_user.role
        bot_user.role |= role
        await self.save_user(bot_user)
        logger_roles.info(f"role {repr(role)} has been granted to user "
                          f"{repr(bot_user)}, previously {repr(prev_role)}")
        self.job_queue.insert(RoleChangeNotificationJob(bot_user, prev_role))

    async def grant_role_by_id(self, bot_user_id: int, role: BotUserRole | int):
        bot_user = await self.load_user(bot_user_id)
        if not bot_user:
            raise exceptions.DBItemNotFound
        prev_role = bot_user.role
        bot_user.role |= role
        await self.save_user(bot_user)
        logger_roles.info(f"role {repr(role)} has been granted to user "
                          f"{repr(bot_user)}, previously {repr(prev_role)}")
        self.job_queue.insert(RoleChangeNotificationJob(bot_user, prev_role))
        return bot_user

    async def revoke_role(self, bot_user: BotUser, role: BotUserRole):
        prev_role = bot_user.role
        bot_user.role &= ~role
        await self.save_user(bot_user)
        logger_roles.info(
            f"role {repr(role)} has been revoked from user {repr(bot_user)}, previously {repr(prev_role)}")
        self.job_queue.insert(RoleChangeNotificationJob(bot_user, prev_role))

    async def revoke_all_roles(self, bot_user: BotUser):
        prev_role = bot_user.role
        bot_user.role = BotUserRole.UNAUTHORIZED
        await self.save_user(bot_user)
        logger_roles.info(
            f"all roles have been revoked from user {repr(bot_user)}, previously {repr(prev_role)}. "
            f"User is now {BotUserRole.UNAUTHORIZED.name}")
        self.job_queue.insert(RoleChangeNotificationJob(bot_user, prev_role))

    async def request_auth(self, bot_user: BotUser):
        if bot_user.id == self.settings["admin_id"]:
            logger_roles.info(f"user {repr(bot_user)} is recognized as an admin"
                              f" as his id {bot_user.id} is set as Admin ID")
            await self.grant_role(bot_user, BotUserRole.BOT_ADMIN)
            return True

        return False

    async def check_auth_by_id(self, bot_user_id: int, required_role: BotUserRole):
        bot_user = await self.load_user(bot_user_id)
        if not (bot_user.role & required_role):
            raise exceptions.NotAuthorized(
                f'user {bot_user.first_name} id:{bot_user_id} is NOT authorized as {repr(required_role)}')

        return True

    async def toggle_reminder(self, reminder_id, status=None):
        reminder = await self.db.text_reminders.retrieve_object(reminder_id)
        if not reminder:
            raise exceptions.DBItemNotFound

        if status is None:
            reminder.status = 1 if reminder.status == 0 else 0
        else:
            reminder.status = status
        if reminder_id in self.text_reminders:
            job = self.text_reminders[reminder_id]
            job.status = reminder.status
        await self.db.text_reminders.store_object(reminder)
        logger_callbacks.info(f"toggle_reminder user_id:{reminder.user_id} "
                              f"reminder_id {reminder_id} new status: {reminder.status}")
        return reminder.get_confirm_message()

    async def test_reply(self, update):
        self.job_queue.insert(TestReplyJob(update.effective_user))
