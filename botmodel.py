import asyncio
import datetime
import json
import logging

from datastructures import BotUser, TextReminder
from asyncdbio import DatabaseManager, Table


class BotDatabaseManager(DatabaseManager):
    def __init__(self, dbname):
        super().__init__(dbname)
        self.users = Table(self, 'users', BotUser)
        self.text_reminders = Table(self, 'text_reminders', TextReminder)

    async def update_tables(self):
        await self.users.update_table()
        await self.text_reminders.update_table()

    async def store_user(self, user: BotUser):
        await self.users.store_object(user)


class BotModel:
    def __init__(self, config_name):
        self.config_name = config_name
        self.settings = self.load_config(config_name)
        self.dbname = self.settings['dbname']
        self.db = BotDatabaseManager(self.dbname)

    async def start(self):
        await self.db.update_tables()
        await self.main()

    async def main(self):
        # key = await self.db.text_reminders.store_object(TextReminder(user_id=1, text='hello', datetime=datetime.datetime.now()))
        # back = await self.db.text_reminders.retrieve_object(key)
        # print("retrieved:", back)
        # print(back.text)
        while True:
            await asyncio.sleep(1)

    async def update_user(self, user):
        await self.db.store_user(BotUser(user))

    def load_config(self, config_name):
        self.config_name = config_name
        with open(config_name) as config:
            settings = json.load(config)
        print('Loaded config', config_name)
        print(settings)
        return settings

    async def create_text_reminder(self, user, text, remind_at):
        print("creating text reminder:", text)
        reminder = TextReminder(user_id=user.id, text=text, datetime=remind_at)
        await self.db.text_reminders.store_object(reminder)
