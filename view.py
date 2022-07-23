import asyncio
from asyncio import Task

from telegram import Update, Bot
from telegram.ext import ContextTypes, CommandHandler, ApplicationBuilder, MessageHandler, filters

from botmodel import BotModel


class TelegramIOLoop:
    main_task: Task

    def __init__(self, application_token: str, model: BotModel, controller):
        self.controller = controller
        controller.view = self
        self.application = ApplicationBuilder().token(application_token).build()
        self.application_token = application_token
        self.model = model

    def start_application(self):
        start_handler = CommandHandler('start', self.start)
        text_handler = MessageHandler(filters.TEXT & (~filters.COMMAND), self.text)

        self.application.add_handler(start_handler)
        self.application.add_handler(text_handler)
        # self.application.run_polling()

        self.main_task = asyncio.create_task(self.main())

    async def main(self):
        async with Bot(self.application_token) as bot:
            try:
                update_id = (await bot.get_updates())[0].update_id
            except IndexError:
                update_id = None
            while True:
                updates = await bot.get_updates(offset=update_id, timeout=10)
                for update in updates:
                    next_update_id = update.update_id + 1
                    if update.message and update.message.text:
                        await self.text(update)
                    update_id = next_update_id

    async def text(self, update: Update):
        await self.controller.parse_message(update)

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.controller.start_command(update, context)

    async def send_message(self, chat_id, message):
        await self.application.bot.send_message(chat_id=chat_id,
                                                text=message)
