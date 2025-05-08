import asyncio
import datetime
import logging
import os
import subprocess
import sys
from typing import Any, Self

import telegram.error

import frankiebotkit.controller as controller
import frankiebotkit.job_queue as job_queue
import frankiebotkit.messages as messages
import frankiebotkit.rolemanager as rolemanager
from frankiebotkit import events
from frankiebotkit.asyncdbio import DatabaseManager, DBStorable, Field, SimpleSetRelation, DateTimeField, DataField, \
    Attributes
from frankiebotkit.settings import settings

logger_queue = logging.getLogger("bot.job_queue")
logger_text_reminders = logging.getLogger("bot.text_reminders")
logger_roles = logging.getLogger("bot.roles")
logger_callbacks = logging.getLogger("bot.callbacks")
logger_chat_access = logging.getLogger("bot.chat_access")

text_reminder_expiration_time_mins = 5


def now():
    return datetime.datetime.now()


class BotUser(DBStorable):
    __table_name__ = 'users'
    id: int
    first_name = Field()
    last_name = Field()
    username = Field()
    roles = SimpleSetRelation()
    attributes = Attributes()

    def text_name(self):
        first = self.first_name or ""
        last = self.last_name and f" {self.last_name}" or ""
        username = self.username and f" @{self.username}" or ""
        return first + last + username

    def __repr__(self):
        return self.text_name()


class MessageLog(DBStorable):
    __table_name__ = 'message_logs'
    chat_id = Field()
    message_id = Field()
    from_user_id = Field()
    date = DateTimeField()
    text = Field()
    full_data = DataField()

    @classmethod
    def from_message(cls, message: telegram.Message) -> Self:
        full_data = message.to_dict()
        new_log = cls.from_object(message)
        new_log.full_data = full_data
        new_log.from_user_id = message.from_user.id
        new_log.id = None
        return new_log



job_loading_task: asyncio.Task[Any]
job_update_interval: int
dbname: str
db: DatabaseManager
running_asyncio_tasks = set()
text_reminders = {}


def load_config(config_name):
    global db
    settings.load(config_name)
    logging.getLogger('root').info(f'trying to setup database at {settings.dbname}')
    db = DatabaseManager(settings.dbname)


async def init(init_func):
    await init_func()
    await db.update_tables()


async def start(start_func):
    await start_func()
    await main()


async def main():
    jobs = await DatabaseManager.load_all_from_table('bot_jobs')
    for job in jobs:
        job_queue.insert(job)
    while True:
        logger_queue.info(f"{len(job_queue.queue)} jobs in queue")
        job = await job_queue.get_next()
        logger_queue.info(f"Executing job: {job}")
        asyncio_task = asyncio.create_task(execute_job(job))
        running_asyncio_tasks.add(asyncio_task)
        asyncio_task.add_done_callback(running_asyncio_tasks.discard)


async def execute_job(job: job_queue.BotJob):
    try:
        await job.execute()
    except Exception as e:
        logger_queue.exception(f'Exception occurred when executing {job}', exc_info=e)
    await job.on_execution_finish()


async def get_user_from_tg(tg_user: telegram.User) -> BotUser:
    bot_user = await BotUser.load(tg_user.id)
    if not bot_user:
        bot_user = BotUser.from_object(tg_user)
    return bot_user


async def remember_user(tg_user):
    if not tg_user:
        return
    bot_user = await BotUser.load(tg_user.id)
    if not bot_user:
        await events.NewUserEvent.emit(user=tg_user.id)
    user = BotUser.from_object(tg_user)
    await user.save_to_db()


async def get_admins() -> list[BotUser]:
    return await BotUser.roles.load_matching_any(rolemanager.BotUserRole.BOT_ADMIN)


async def process_message_callback(message_id, user, data):
    message = await messages.BotMessage.load_first_by_field('message_id', message_id)
    return await message.on_click(user,*data )


async def pull_and_restart():
    process = subprocess.Popen('git pull --recurse-submodules'.split(), stdout=subprocess.PIPE)
    output, err = process.communicate()
    logger_callbacks.info(output)
    await controller.send_plain_text_message(settings.admin_id, str(output))
    await controller.send_plain_text_message(settings.admin_id, 'Restarting...')
    os.execv(sys.executable, ['python'] + sys.argv)