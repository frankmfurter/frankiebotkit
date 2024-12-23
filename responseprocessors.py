import json
import logging
from typing import Self

import controller
from asyncdbio import Field, DBStorable, DataField

logger = logging.getLogger("bot.response_processor")


class ChatResponseProcessor(DBStorable):
    __table_name__ = 'chat_response_processors'
    id: int
    data = DataField()

    def __init__(self, **kwargs):
        self.data = kwargs

    async def process_response(self, message) -> Self | None:
        logger.warning('base response processor called, needs override')
        return None

    def __repr__(self):
        return f'{self.__class__.__name__}{self.data}'


async def get_processor(chat_id) -> ChatResponseProcessor:
    return await ChatResponseProcessor.load(chat_id)


async def clear_processor(chat_id):
    await ChatResponseProcessor.remove_from_db_by_id(chat_id)


async def set_processor(chat_id, processor: ChatResponseProcessor | None):
    if not processor:
        await clear_processor(chat_id)
        return

    logger.debug(f'{processor} set for chat {chat_id}')

    processor.id = chat_id
    await processor.save_to_db()


async def process_response(update):
    chat_id = update.message.chat.id

    active_response_processor = await get_processor(chat_id)
    if not active_response_processor:
        return False

    logger.debug(f'{active_response_processor} processing response from chat {chat_id}')

    next_response_processor = await active_response_processor.process_response(update.message)
    await set_processor(chat_id, next_response_processor)

    return True
