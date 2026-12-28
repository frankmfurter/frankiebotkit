"""A small PTB bot that sends a reminder one minute after /remind."""

import datetime as dt
import os

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from telegram import Bot

from frankiebotkit import (
    AppHooks, ChatFlow, Controller, JobHandler, MessageView, Schedule,
    build_ptb_app, command_handler,
)
from frankiebotkit.db.models import Base, ScheduledJob


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class ReminderPayload(BaseModel):
    chat_id: int
    text: str


class ReminderJob(JobHandler[ReminderPayload]):
    job_type = "example.reminder"
    payload_model = ReminderPayload

    async def handle(self):
        await self.scope.tg.send_message(self.payload.chat_id, {"text": self.payload.text})


class ReminderContext(BaseModel):
    pass


class ReminderFlow(ChatFlow[ReminderContext]):
    flow_type = "example.reminder"
    context_model = ReminderContext

    async def get_menu(self):
        return MessageView(text="What should I remind you about in one minute?")

    async def handle_message(self, message):
        if not message.text or not message.text.strip():
            self.result.skip_render = True
            await self.scope.tg.send_message(self.chat_id, {"text": "Please send a text message."})
            return

        due = utc_now() + dt.timedelta(minutes=1)
        self.scope.uow.jobs.add_job(ScheduledJob(
            handler=ReminderJob.full_job_type(),
            schedule=Schedule.once(due).to_string(),
            timezone="UTC",
            run_at=due,
            payload=ReminderPayload(chat_id=self.chat_id, text=message.text.strip()).model_dump(),
        ))
        await self.clear()
        await self.scope.tg.send_message(self.chat_id, {"text": "Reminder saved for one minute from now."})


@command_handler("remind")
class RemindCommand:
    async def handle_command(self, scope, update, args):
        await scope.flows.start_chat_flow(update.message.chat_id, ReminderFlow)


def make_database(url):
    engine = create_async_engine(url)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def create_tables(engine):
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN before starting the bot.")

    engine, sessions = make_database(os.environ.get(
        "DATABASE_URL", "sqlite+aiosqlite:///reminders.sqlite3",
    ))

    async def open_session():
        return sessions()

    controller = Controller(AppHooks(bot=Bot(token)), open_session)
    app = build_ptb_app(token, controller)
    start_jobs, stop_jobs = app.post_init, app.post_shutdown

    async def initialize(app):
        await create_tables(engine)
        await start_jobs(app)

    async def shutdown(app):
        try:
            await stop_jobs(app)
        finally:
            await engine.dispose()

    app.post_init = initialize
    app.post_shutdown = shutdown
    app.run_polling()


if __name__ == "__main__":
    main()
