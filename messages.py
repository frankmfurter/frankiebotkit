import asyncio
import logging
from typing import Self

import aiosqlite
import telegram

import frankiebotkit.controller as controller
from frankiebotkit.asyncdbio import DBStorable, Field, DataField, DateTimeField, DatabaseManager

logger = logging.getLogger("bot.database")

def convert_buttons(buttons):
    if buttons:
        keyboard = []
        for row in buttons:
            if isinstance(row[0], str):
                row = (row,)
            keyboard_row = []
            for button in row:
                text, *callback_data = button
                keyboard_row.append(telegram.InlineKeyboardButton(text=text, callback_data=' '.join(callback_data)))
            keyboard.append(keyboard_row)
        return telegram.InlineKeyboardMarkup(keyboard)

    return  None

class BotMessage(DBStorable):
    __table_name__ = 'bot_messages'
    chat_id = Field()
    message_id = Field()
    date = DateTimeField()
    data = DataField()
    text: str

    async def send(self):
        msg_options = await self.get_message_options()
        text = await self.get_text()
        log = await controller.send_message(
            chat_id=self.chat_id,
            text=text,
            **msg_options
        )
        if not log:
            return
        self.date = log.date
        self.message_id = log.message_id
        await self.save_to_db()
        await self.on_send()

    async def on_send(self):
        pass

    async def get_text(self):
        return self.text

    async def get_buttons(self) -> list|None:
        return None


    async def get_message_options(self):
        opts = {}
        buttons = await self.get_buttons()
        opts['reply_markup'] = convert_buttons(buttons)
        return opts

    async def on_click(self, user, callback, *args):
        pass

    async def on_chat_input(self, message: telegram.Message):
        pass

    async def update_message(self, update_text=True):
        async with DatabaseManager.connect() as cursor:
            buttons = await self.get_buttons()
            if update_text:
                text = await self.get_text()
                await controller.edit_message(
                    chat_id=self.chat_id,
                    message_id=self.message_id,
                    text=text,
                    reply_markup=convert_buttons(buttons)
                )
            else:
                await controller.edit_message_reply_markup(
                    chat_id=self.chat_id,
                    message_id=self.message_id,
                    reply_markup=convert_buttons(buttons)
                )


    async def delete_in_chat(self):
        await controller.delete_message(self.chat_id, self.message_id)
        await self.remove_from_db()


class BotPhotoMessage(BotMessage):
    file_id = Field()

    async def send(self):
        msg_options = await self.get_message_options()
        text = await self.get_text()
        log = await controller.send_message(
            chat_id=self.chat_id,
            caption=text,
            **msg_options
        )
        self.date = log.date
        self.message_id = log.message_id
        await self.save_to_db()

    async def get_message_options(self):
        opts = await super().get_message_options()
        opts['photo'] = self.file_id
        return opts
