"""Offline check of the reminder command, persisted flow and due job."""

import asyncio
import datetime as dt
import tempfile
from pathlib import Path
from unittest.mock import patch

from telegram import Chat, Message, Update, User
from sqlalchemy import select

from frankiebotkit import AppHooks, Controller
from frankiebotkit.controller.scope import ScopeFactory
from frankiebotkit.db.models import ChatFlowState, ScheduledJob
from frankiebotkit.jobs.runner import JobRunner
from reminders import create_tables, make_database


class RecordingGateway:
    def __init__(self):
        self.sent = []
        self.deleted = []

    async def send_message(self, chat_id, content):
        text = content.text if hasattr(content, "text") else content["text"]
        self.sent.append((chat_id, text))
        return len(self.sent)

    async def delete_message(self, chat_id, message_id):
        self.deleted.append((chat_id, message_id))


async def smoke():
    now = dt.datetime(2030, 1, 1, 12, tzinfo=dt.timezone.utc)
    chat = Chat(id=123, type="private")
    user = User(id=456, first_name="Alex", is_bot=False)

    def update(number, text):
        return Update(number, message=Message(
            message_id=number, date=now, chat=chat, from_user=user, text=text,
        ))

    with tempfile.TemporaryDirectory() as directory:
        engine, sessions = make_database(f"sqlite+aiosqlite:///{Path(directory) / 'smoke.sqlite3'}")
        try:
            await create_tables(engine)

            async def open_session():
                return sessions()

            gateway = RecordingGateway()
            hooks = AppHooks(telegram_gateway_factory=lambda **_: gateway)
            factory = ScopeFactory(open_session, hooks)
            controller = Controller(hooks, open_session, scope_factory=factory)
            runner = JobRunner(factory, now_func=lambda: now)

            with patch("reminders.utc_now", return_value=now):
                await controller.handle_update(update(1, "/remind"))
                async with sessions() as db:
                    assert len((await db.scalars(select(ChatFlowState))).all()) == 1
                await controller.handle_update(update(2, "Bring the notes"))

            async with sessions() as db:
                assert not (await db.scalars(select(ChatFlowState))).all()
                jobs = (await db.scalars(select(ScheduledJob))).all()
                assert len(jobs) == 1
                assert jobs[0].payload == {"chat_id": 123, "text": "Bring the notes"}

            assert await runner.run_pending() == 0
            now += dt.timedelta(minutes=1)
            assert await runner.run_pending() == 1
            assert await runner.run_pending() == 0
            async with sessions() as db:
                assert not (await db.scalars(select(ScheduledJob))).all()
            assert gateway.sent == [
                (123, "What should I remind you about in one minute?"),
                (123, "Reminder saved for one minute from now."),
                (123, "Bring the notes"),
            ]
            assert gateway.deleted == [(123, 1)]
        finally:
            await engine.dispose()

    print("Offline reminder smoke passed.")


if __name__ == "__main__":
    asyncio.run(smoke())
