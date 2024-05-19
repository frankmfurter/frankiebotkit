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
from asyncdbio import DatabaseManager, DBStorable, Field, SimpleSetRelation
from schedule import Schedule, schedule_from_datetime

logger_queue = logging.getLogger("bot.job_queue")
logger_text_reminders = logging.getLogger("bot.text_reminders")
logger_roles = logging.getLogger("bot.roles")
logger_callbacks = logging.getLogger("bot.callbacks")

text_reminder_expiration_time_mins = 5


class BotUserRole(enum.StrEnum):
    # UNAUTHORIZED = 0
    AUTHORIZED = enum.auto()
    BOT_ADMIN = enum.auto()


class BotUser(DBStorable):
    __table_name__ = 'users'
    id: int
    first_name = Field()
    last_name = Field()
    username = Field()
    roles = SimpleSetRelation()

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


class BotJob(DBStorable):
    schedule = Field(save=Schedule.string_from_schedule, load=Schedule.schedule_from_string)
    date_time: datetime.datetime = None

    async def execute(self, model):
        pass

    async def on_execution_finish(self, model):
        now = BotModel.now()
        next_dt = self.schedule.get_next_datetime(now + datetime.timedelta.resolution)
        if not next_dt:
            await self.remove_from_db()
            return
        logger_text_reminders.debug(f"Reinserting regular job {self} at {next_dt} after execution on {self.date_time}")
        self.date_time = next_dt
        JobQueue.insert(self)

    def __repr__(self):
        return f'{self.__class__.__name__} next datetime:{self.date_time}'


class TextReminderJob(BotJob):
    __table_name__ = 'text_reminders'
    user_id = Field()
    text = Field()
    # date_time = Field(save=datetime.datetime.isoformat, load=datetime.datetime.fromisoformat)
    status = Field()

    def __init__(self, user_id=None, text=None, new_schedule: Schedule = None, date_time=None):
        super().__init__()
        self.status = 1
        self.date_time = date_time
        self.schedule = new_schedule
        self.text = text
        self.user_id = user_id
        self.timeout = 0

    async def execute(self, model):
        if self.status != 0:
            if self.date_time < BotModel.now() - datetime.timedelta(minutes=text_reminder_expiration_time_mins):
                message_text = f"{datetimeparser.at_datetime_string(self.date_time, True)} я должен был напомнить " \
                               f"{self.text}, но что-то пошло не так. \nЛучше поздно, чем никогда? 👉👈"
            else:
                message_text = f"Напоминаю {self.text}"
                next_date_time = self.schedule.get_next_datetime(BotModel.now() + datetime.timedelta.resolution)
                if next_date_time:
                    message_text += f"\n\nСледующее напоминание {datetimeparser.at_datetime_string(next_date_time)}"
            try:
                if self.timeout:
                    await asyncio.sleep(self.timeout)
                await model.controller.send_message(self.user_id, Message(message_text))
            except (telegram.error.NetworkError, telegram.error.RetryAfter, telegram.error.TimedOut) as exc:
                self.timeout = 60
                logger_text_reminders.error(
                    f"Unable to send message! Error: {exc} \n Reinserting with {self.timeout} secs timeout")
                JobQueue.insert(self)
            except telegram.error.TelegramError as exc:
                logger_text_reminders.error(f"Unable to send message! Error: {exc}")
                pass

    # async def on_execution_finish(self, model):
    # await model.db.text_reminders.remove_object(self.rowid)

    # def __repr__(self):
    #     return f"Напоминание {self.text} в {self.date_time.strftime('%c')}"

    def get_confirm_message_markup(self):
        if self.status == 0:
            text = "➕ Вернуть"
        else:
            text = "❌ Отменить"
        return telegram.InlineKeyboardMarkup([[
            telegram.InlineKeyboardButton(
                text,
                callback_data=f"callback_toggle_reminder {self.id}"
            )
        ]])

    def get_confirm_message(self, **kwargs):
        date_time = self.date_time or self.schedule.get_next_datetime(BotModel.now())
        text = f"Напомню {self.text} {datetimeparser.at_datetime_string(date_time)}"
        if self.status == 0:
            text = f"<s>{text}</s>"
        reply_markup = self.get_confirm_message_markup()
        return Message(text, reply_markup=reply_markup, **kwargs)


class RoleChangeNotificationJob(BotJob):
    def __init__(self, bot_user: BotUser, prev_roles: BotUserRole):
        super().__init__()
        self.bot_user = bot_user
        self.prev_role = prev_roles
        self.schedule = schedule_from_datetime(BotModel.now())

    async def execute(self, model):
        # if self.bot_user.role != self.prev_role:
        message_text = f"Ваши роли обновлены: {model.get_role_text_name(await self.bot_user.roles.get_all())}"
        await model.controller.send_message(self.bot_user.id, Message(message_text))


class TestReplyJob(BotJob):
    def __init__(self, bot_user: BotUser):
        super().__init__()
        self.bot_user = bot_user
        self.schedule = schedule_from_datetime(BotModel.now())

    async def execute(self, model):
        message_text = f"приём как слышно пшшш пшшш"
        await model.controller.send_message(self.bot_user.id, Message(message_text))
        try:
            user_record = await BotUser.load(self.bot_user.id)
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
    queue = []
    not_empty = asyncio.locks.Event()

    @classmethod
    def insert(cls, new_job: BotJob):
        if not new_job.date_time:
            new_job.date_time = new_job.schedule.get_next_datetime(BotModel.now()) or BotModel.now()
        for idx, job in enumerate(cls.queue):
            if job.date_time > new_job.date_time:
                cls.queue.insert(idx, new_job)
                logger_queue.debug(f"added job {new_job} to queue at position {idx}")
                return
            elif job.date_time == new_job.date_time and type(job) is type(new_job) and job.id == new_job.id:
                logger_queue.debug(f"replacing {job} with id {job.id} with {new_job}")
                cls.queue[idx] = new_job
                return

        cls.queue.append(new_job)
        cls.not_empty.set()
        logger_queue.debug(f"added job {new_job} to queue at the end")

    @classmethod
    def insert_from_list(cls, job_list: list):
        for job in job_list:
            cls.insert(job)

    @classmethod
    def pop(cls):
        job = cls.queue.pop(0)
        if not cls.queue:
            cls.not_empty.clear()
        return job

    @classmethod
    async def next(cls) -> BotJob:
        await cls.not_empty.wait()
        while True:
            if cls.queue[0].date_time < BotModel.now():
                return cls.pop()
            await asyncio.sleep(1)


class BotModel:
    job_loading_task: asyncio.Task[Any]
    job_update_interval: int
    dbname: str
    controller: object

    def __init__(self, config_name):
        self.config_name = config_name
        self.settings = self.load_config(config_name)
        self.db = DatabaseManager(self.dbname)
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
            logger_queue.info(f"{len(JobQueue.queue)} jobs in queue")
            job = await JobQueue.next()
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
        regular_text_reminders = await TextReminderJob.load_all()
        logger_text_reminders.info(f"loading {len(regular_text_reminders)} regular text reminder jobs")
        for text_reminder in regular_text_reminders:
            if text_reminder.schedule.get_next_datetime(self.now()):
                JobQueue.insert(text_reminder)
            else:
                await text_reminder.remove_from_db()
        # while True:
        #     text_reminders = await self.db.text_reminders. \
        #         retrieve_objects_by_datetime(None,
        #                                      BotModel.now()
        #                                      + datetime.timedelta(minutes=self.job_update_interval * 2))
        #     logger_text_reminders.info(f"loading {len(text_reminders)} text reminder jobs")
        #     for text_reminder in text_reminders:
        #         JobQueue.insert(text_reminder)
        #
        #     await asyncio.sleep(self.job_update_interval * 60)

    @staticmethod
    async def get_user_from_tg(tg_user: telegram.User) -> BotUser:
        bot_user = await BotUser.load(tg_user.id)
        if not bot_user:
            bot_user = BotUser.from_object(tg_user)
        return bot_user

    @staticmethod
    async def remember_user(tg_user):
        user = BotUser.from_object(tg_user)
        await user.save_to_db()

    async def get_admins(self):
        # raise NotImplementedError
        return await BotUser.roles.load_matching_any(BotUserRole.BOT_ADMIN)

    async def create_text_reminder(self, user, text: str, schedule, message_id):
        text = textreminderparser.replace_pronouns(text.rstrip())
        logger_text_reminders.info(f"creating text reminder: {text}")
        reminder = TextReminderJob(user_id=user.id, text=text, new_schedule=schedule)
        await reminder.save_to_db()
        self.text_reminders[reminder.id] = reminder
        JobQueue.insert(reminder)
        await self.controller.send_message(
            user.id,
            reminder.get_confirm_message(reply_to_message_id=message_id)
        )

    def get_role_text_name(self, roles):
        if roles:
            return ", ".join(roles)
        else:
            return 'unauthorized'

    async def grant_role(self, bot_user: BotUser, role: BotUserRole):
        prev_roles = await bot_user.roles.get_all()
        await bot_user.roles.add(role)
        logger_roles.info(f"role {repr(role)} has been granted to user "
                          f"{repr(bot_user)}, previously {repr(prev_roles)}")
        JobQueue.insert(RoleChangeNotificationJob(bot_user, prev_roles))

    async def grant_role_by_id(self, bot_user_id: int, role: BotUserRole):
        bot_user = await BotUser.load(bot_user_id)
        if not bot_user:
            raise exceptions.DBItemNotFound
        await self.grant_role(bot_user, role)
        return bot_user

    async def revoke_role(self, bot_user: BotUser, role: BotUserRole):
        prev_roles = await bot_user.roles.get_all()
        await bot_user.roles.remove(role)
        logger_roles.info(
            f"role {repr(role)} has been revoked from user {repr(bot_user)}, previously {repr(prev_roles)}")
        JobQueue.insert(RoleChangeNotificationJob(bot_user, prev_roles))

    async def revoke_all_roles(self, bot_user: BotUser):
        prev_roles = await bot_user.roles.get_all()
        await bot_user.roles.clear()
        logger_roles.info(
            f"all roles have been revoked from user {repr(bot_user)}, previously {repr(prev_roles)}. "
            f"User is now unauthorized")
        JobQueue.insert(RoleChangeNotificationJob(bot_user, prev_roles))

    async def request_auth(self, bot_user: BotUser):
        if bot_user.id == self.settings["admin_id"]:
            logger_roles.info(f"user {repr(bot_user)} is recognized as an admin"
                              f" as his id {bot_user.id} is set as Admin ID")
            await self.grant_role(bot_user, BotUserRole.BOT_ADMIN)
            return True

        return False

    @staticmethod
    async def check_auth_by_id(bot_user_id: int, required_role: BotUserRole):
        bot_user = await BotUser.load(bot_user_id)
        if not await bot_user.roles.check(required_role):
            raise exceptions.NotAuthorized(
                f'user {bot_user.first_name} id:{bot_user_id} is NOT authorized as {repr(required_role)}')

        return True

    async def toggle_reminder(self, reminder_id, status=None):
        reminder = await TextReminderJob.load(reminder_id)
        if not reminder:
            raise exceptions.DBItemNotFound

        if status is None:
            reminder.status = 1 if reminder.status == 0 else 0
        else:
            reminder.status = status
        await reminder.save_to_db()
        JobQueue.insert(reminder)

        logger_callbacks.info(f"toggle_reminder user_id:{reminder.user_id} "
                              f"reminder_id {reminder_id} new status: {reminder.status}")
        return reminder.get_confirm_message()

    async def test_reply(self, update):
        JobQueue.insert(TestReplyJob(update.effective_user))
