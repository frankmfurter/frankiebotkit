from telegram import Update
from telegram.ext import ContextTypes, CommandHandler, ApplicationBuilder, MessageHandler, filters

from botmodel import BotModel


class TelegramIOHandler:
    def __init__(self, application_token: str, model: BotModel, controller):
        self.controller = controller
        controller.view = self
        self.application = ApplicationBuilder().token(application_token).build()
        self.model = model
        self.start_application()

    def start_application(self):
        start_handler = CommandHandler('start', self.start)
        text_handler = MessageHandler(filters.TEXT & (~filters.COMMAND), self.text)

        self.application.add_handler(start_handler)
        self.application.add_handler(text_handler)
        self.application.run_polling()

    async def text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.controller.parse_message(update, context)

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.controller.start_command(update, context)

    async def send_message(self, chat_id, message):
        await self.application.bot.send_message(chat_id=chat_id,
                                                text=message)
