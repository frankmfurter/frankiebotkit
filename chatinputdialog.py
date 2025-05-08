from typing import Self

import telegram

import frankiebotkit.controller as controller
import frankiebotkit.messages as messages
import frankiebotkit.responseprocessors as responseprocessors


class ChatInputDialogRP(responseprocessors.ChatResponseProcessor):

    async def process_response(self, message: telegram.Message) -> Self | None:
        if (not message.reply_to_message
                or message.reply_to_message.id != self.data.query_message_id
                or message.from_user.id != self.data.author_id):
            return self

        root_message = await messages.BotMessage.load(self.data.message_id)
        await root_message.on_chat_input(message)
        await controller.delete_message(message.chat_id, self.data.query_message_id)
        await controller.delete_message(message.chat_id, message.id)


class ChatInputQueryMessage(messages.BotMessage):

    def __init__(self, chat_id, text):
        self.chat_id = chat_id
        self.text = text
        self.buttons_block = messages.RootButtonBlock(
            messages.SingleActionBlock('Отменить', 'cancel')
        )

    async def get_message_options(self):
        opts = await super().get_message_options()
        opts['reply_markup'] = telegram.ForceReply(selective=True)
        return opts

    async def on_click(self, user, callback, *args):
        await responseprocessors.clear_processor(self.chat_id)
        await controller.delete_message(self.chat_id, self.message_id)


async def start_chat_input(
        chat_id,
        message_id,
        author_id,
        query_text
):
    query_message = ChatInputQueryMessage(chat_id, query_text)
    await query_message.send()
    await responseprocessors.set_processor(
        chat_id,
        ChatInputDialogRP(
            message_id=message_id,
            query_message_id=query_message.message_id,
            author_id=author_id
        )
    )


class ChatInputTestMessage(messages.BotMessage):

    def __init__(self, chat_id):
        self.chat_id = chat_id
        self.text = 'test'
        self.buttons_block = messages.RootButtonBlock(
            messages.SingleActionBlock('test input', 'test')
        )

    async def on_click(self, user, callback, *args):
        await start_chat_input(
            chat_id=self.chat_id,
            message_id=self.id,
            author_id=user.id,
            query_text='Введите текст:'
        )

    async def on_chat_input(self, message):
        await controller.edit_message(
            chat_id=self.chat_id,
            message_id=self.message_id,
            text=f'text by @{message.from_user.username}:\n\n{message.text}'
        )