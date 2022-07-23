from telegram import Update
from telegram.ext import ContextTypes

from botmodel import BotModel
from view import TelegramIOLoop


class BotController:
    def __init__(self, model: BotModel, view: TelegramIOLoop = None):
        self.model = model
        self.view = view

    async def start_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        await self.view.send_message(update.effective_chat.id, "Hi.")

    async def parse_message(self, update: Update):
        await self.model.update_user(update.message.from_user)
        print("Parsed message:", update.message.text)
