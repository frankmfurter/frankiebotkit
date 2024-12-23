import asyncio
import logging
import time
from typing import Self

import aiosqlite
import telegram

import controller
from asyncdbio import DBStorable, Field, DataField, DateTimeField, DatabaseManager

logger = logging.getLogger("bot.database")


class ButtonBlock(DBStorable):
    __table_name__ = 'button_blocks'
    owner_id = Field()
    data = DataField()

    async def get_buttons(self) -> list[list[telegram.InlineKeyboardButton]]:
        buttons = []
        for block in self.expand():
            buttons.extend(await block.get_buttons())
        return buttons

    async def on_click(self, data, user):
        raise NotImplemented

    async def get_owner(self):
        return await ButtonBlock.load(self.owner_id)

    async def get_owner_message(self):
        owner = await self.get_owner()
        return await owner.get_owner_message()

    def expand(self) -> list[Self]:
        pass

    async def save_block(self, owner_id, task_group: asyncio.TaskGroup, cursor: aiosqlite.Cursor = None):
        self.owner_id = owner_id
        saved_id = await self.save_to_db(cursor)
        for block in self.expand():
            await block.save_block(self.id, task_group, cursor)
        return saved_id

    async def load_block(self, task_group: asyncio.TaskGroup, cursor: aiosqlite.Cursor = None):
        self.blocks = await ButtonBlock.load_all_by_field('owner_id', self.id, cursor)
        for block in self.blocks:
            task_group.create_task(block.load_block(task_group, cursor))

    async def prune_block(self, task_group: asyncio.TaskGroup, cursor: aiosqlite.Cursor = None):
        blocks = await ButtonBlock.load_all_by_field('owner_id', self.id, cursor)
        for block in blocks:
            task_group.create_task(block.prune_block(task_group, cursor))
        task_group.create_task(self.remove_from_db(cursor))


class RootButtonBlock(ButtonBlock):

    def __init__(self, *blocks):
        self.blocks = blocks

    def expand(self) -> list[Self]:
        return list(self.blocks)

    async def get_owner(self):
        return self.get_owner_message()

    async def get_owner_message(self):
        return await BotMessage.load(self.owner_id)

    async def on_click(self, data, user):
        msg = await self.get_owner_message()
        return await msg.on_click(data, user)


class MonoButtonBlock(ButtonBlock):

    def expand(self) -> list[Self]:
        return [self]

    async def get_buttons(self) -> list[list[telegram.InlineKeyboardButton]]:
        raise NotImplemented

    async def save_block(self, owner_id, task_group: asyncio.TaskGroup, cursor: aiosqlite.Cursor = None):
        self.owner_id = owner_id
        await self.save_to_db(cursor)

    async def prune_block(self, task_group: asyncio.TaskGroup, cursor: aiosqlite.Cursor = None):
        task_group.create_task(self.remove_from_db(cursor))


class SingleActionBlock(MonoButtonBlock):

    def __init__(self, text, action):
        self.data.text = text
        self.data.action = action

    async def get_buttons(self) -> list[list[telegram.InlineKeyboardButton]]:
        return [[telegram.InlineKeyboardButton(
            text=self.data.text,
            callback_data=f'{self.id} {self.data.action}'
        )]]

    async def on_click(self, data, user):
        owner = await self.get_owner()
        return await owner.on_click(data, user)



class UrlButtonBlock(MonoButtonBlock):

    def __init__(self, text, url):
        self.data.text = text
        self.data.url = url

    async def get_buttons(self) -> list[list[telegram.InlineKeyboardButton]]:
        return [[telegram.InlineKeyboardButton(
            text=self.data.text,
            url=self.data.url
        )]]


class BotMessage(DBStorable):
    __table_name__ = 'bot_messages'
    chat_id = Field()
    message_id = Field()
    date = DateTimeField()
    text = Field()
    data = DataField()
    buttons_block_id = Field()
    buttons_block: ButtonBlock = None

    async def send(self):
        msg_options = await self.get_message_options()
        text = await self.get_text()
        log = await controller.send_message(
            chat_id=self.chat_id,
            text=text,
            **msg_options
        )
        self.date = log.date
        self.message_id = log.message_id
        await self.save_to_db()
        if self.buttons_block:
            self.buttons_block.owner_id = self.id
            await self.buttons_block.save_to_db()

    async def get_text(self):
        return self.text

    async def get_new_buttons_block(self) -> RootButtonBlock | ButtonBlock | None:
        return self.buttons_block

    async def get_message_options(self):
        opts = {}
        self.buttons_block = await self.get_new_buttons_block()
        if self.buttons_block:
            async with asyncio.TaskGroup() as task_group:
                await self.buttons_block.save_block(None, task_group)
                self.buttons_block_id = self.buttons_block.id
            opts['reply_markup'] = telegram.InlineKeyboardMarkup(await self.buttons_block.get_buttons())
        return opts

    async def on_click(self, click_data, user):
        pass

    async def on_chat_input(self, message: telegram.Message):
        pass

    async def replace_buttons(self, new_root: RootButtonBlock, update_text=False):
        async with DatabaseManager.connect() as cursor:
            self.buttons_block = await ButtonBlock.load(self.buttons_block_id, cursor)
            async with asyncio.TaskGroup() as tg:
                await self.buttons_block.prune_block(tg, cursor)
                self.buttons_block = new_root
                self.buttons_block_id = await self.buttons_block.save_block(self.id, tg, cursor)
            await self.save_to_db(cursor)
            if update_text:
                text = await self.get_text()
                await controller.edit_message(
                    chat_id=self.chat_id,
                    message_id=self.message_id,
                    text=text,
                    reply_markup=telegram.InlineKeyboardMarkup(await self.buttons_block.get_buttons())
                )
            else:
                await controller.edit_message_reply_markup(
                    chat_id=self.chat_id,
                    message_id=self.message_id,
                    reply_markup=telegram.InlineKeyboardMarkup(await self.buttons_block.get_buttons())
                )

    async def update_in_chat(self, update_text=False):
        async with DatabaseManager.connect() as cursor:
            self.buttons_block = await ButtonBlock.load(self.buttons_block_id, cursor)
            async with asyncio.TaskGroup() as tg:
                await self.buttons_block.load_block(tg, cursor)
            if update_text:
                text = await self.get_text()
                await controller.edit_message(
                    chat_id=self.chat_id,
                    message_id=self.message_id,
                    text=text,
                    reply_markup=telegram.InlineKeyboardMarkup(await self.buttons_block.get_buttons())
                )
            else:
                await controller.edit_message_reply_markup(
                    chat_id=self.chat_id,
                    message_id=self.message_id,
                    reply_markup=telegram.InlineKeyboardMarkup(await self.buttons_block.get_buttons())
                )

    async def remove_buttons(self, update_text=False):
        await self.replace_buttons(RootButtonBlock(), update_text=update_text)
