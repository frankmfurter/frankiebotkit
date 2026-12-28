import datetime as dt
import re
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import AsyncMock, Mock

from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from frankiebotkit import AppHooks, CardFlow, ChatFlow, ScopeFactory
from frankiebotkit.controller.scope import managed_scope
from frankiebotkit.db.models import Base, BotUser, CardFlowState, ChatFlowState, ScheduledJob
from frankiebotkit.jobs.runner import JobRunner


class LegacyContext(BaseModel):
    title: str


class LegacyChat(ChatFlow):
    flow_type = "upgrade.chat"
    context_model = LegacyContext


class LegacyCard(CardFlow):
    flow_type = "upgrade.card"
    context_model = LegacyContext


def flow_indexes(db):
    return {
        table: sorted(
            (row[1], tuple(col[2] for col in db.execute(f'PRAGMA index_info("{row[1]}")')))
            for row in db.execute(f"PRAGMA index_list({table})")
        )
        for table in ("chat_flows", "card_flows")
    }


class UpgradeTests(unittest.IsolatedAsyncioTestCase):
    async def test_sqlite_upgrade_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "legacy.db"
            copy = Path(directory) / "upgrade.db"
            # Recreate the pre-revision flow tables with their original indexes.
            engine = create_engine(f"sqlite:///{original}")
            try:
                Base.metadata.create_all(engine)
            finally:
                engine.dispose()
            now = dt.datetime(2026, 2, 1, 12, tzinfo=dt.timezone.utc)
            # Pre-preview one-time reminders used a fixed year-through-second rule.
            schedule = ("2026-02-01T10:00:00#year=2026;month=2;day=1;"
                        "hour=11;minute=0;second=0")
            with closing(sqlite3.connect(original)) as db:
                db.execute("ALTER TABLE chat_flows DROP COLUMN revision")
                db.execute("ALTER TABLE card_flows DROP COLUMN revision")
                stamp = "2026-02-01 10:00:00"
                db.execute(
                    "INSERT INTO bot_users (id, first_name, username, is_bot, created_at, updated_at) "
                    "VALUES (12345678901, 'Анна', 'anna', 0, ?, ?)", (stamp, stamp),
                )
                db.execute(
                    "INSERT INTO chat_flows "
                    "(id, chat_id, flow_type, state, context, active_menu_message_id, created_at, updated_at) "
                    "VALUES (17, -1001234567890, 'upgrade.chat', 'waiting', ?, 301, ?, ?)",
                    ('{"title":"Chat"}', stamp, stamp),
                )
                db.execute(
                    "INSERT INTO card_flows "
                    "(id, chat_id, message_id, flow_type, state, context, created_at, updated_at) "
                    "VALUES (29, -1001234567890, 302, 'upgrade.card', 'review', ?, ?, ?)",
                    ('{"title":"Card"}', stamp, stamp),
                )
                db.execute(
                    "INSERT INTO scheduled_jobs "
                    "(id, handler, schedule, run_at, timezone, payload, failure_count, created_at, updated_at) "
                    "VALUES (41, 'upgrade.reminder', ?, ?, 'UTC', ?, 0, ?, ?)",
                    (schedule, "2026-02-01 11:00:00", '{"user_id":12345678901}', stamp, stamp),
                )
                db.commit()
                indexes = flow_indexes(db)
            shutil.copyfile(original, copy)
            usage = (Path(__file__).resolve().parents[1] / "USAGE.md").read_text()
            section = usage.split("### Upgrading existing flow tables", 1)[1]
            migration = re.search(r"```sql\n(.*?)\n```", section, re.S).group(1)
            with closing(sqlite3.connect(copy)) as db:
                db.executescript(migration)
                self.assertEqual(flow_indexes(db), indexes)

            handler = Mock(schedule=schedule, timezone="UTC", handle=AsyncMock())
            handler.export_payload.return_value = {"user_id": 12345678901}
            handlers = Mock()
            handlers.build.return_value = handler
            engine = create_async_engine(f"sqlite+aiosqlite:///{copy}")
            try:
                sessions = async_sessionmaker(engine)

                async def open_session():
                    return sessions()

                factory = ScopeFactory(open_session, AppHooks(bot=object()))
                async with managed_scope(factory) as scope:
                    chat = await scope.flows.load_chat_flow_by_id(17)
                    card = await scope.flows.load_card_by_id(29)
                    self.assertEqual((chat.chat_id, chat.state, chat.context.title, chat.menu_message_id),
                                     (-1001234567890, "waiting", "Chat", 301))
                    self.assertEqual((card.chat_id, card.state, card.context.title, card.menu_message_id),
                                     (-1001234567890, "review", "Card", 302))
                    revisions = (chat.revision, card.revision)
                    self.assertTrue(all(re.fullmatch(r"[0-9a-f]{32}", value) for value in revisions))
                    self.assertNotEqual(*revisions)
                    chat.state = "confirmed"
                    await scope.flows.save_chat_flow(chat)
                    self.assertNotEqual(chat.revision, revisions[0])
                    saved_revision = chat.revision
                runner = JobRunner(factory, handlers, now_func=lambda: now)
                self.assertEqual(await runner.run_pending(), 1)
                handler.handle.assert_awaited_once()
                self.assertEqual(handlers.build.call_args.args[1].id, 41)
            finally:
                await engine.dispose()

            engine = create_async_engine(f"sqlite+aiosqlite:///{copy}")
            try:
                sessions = async_sessionmaker(engine)
                factory = ScopeFactory(open_session, AppHooks(bot=object()))
                runner = JobRunner(factory, handlers, now_func=lambda: now)
                self.assertEqual(await runner.run_pending(), 0)
                handler.handle.assert_awaited_once()
                async with sessions() as db:
                    chat = await db.get(ChatFlowState, 17)
                    card = await db.get(CardFlowState, 29)
                    self.assertEqual((chat.state, chat.revision, chat.active_menu_message_id),
                                     ("confirmed", saved_revision, 301))
                    self.assertEqual((card.state, card.revision, card.message_id),
                                     ("review", revisions[1], 302))
                    self.assertEqual((await db.get(BotUser, 12345678901)).first_name, "Анна")
                    self.assertIsNone(await db.get(ScheduledJob, 41))
                with closing(sqlite3.connect(copy)) as db:
                    self.assertEqual(flow_indexes(db), indexes)
                with closing(sqlite3.connect(original)) as db:
                    self.assertNotIn("revision", [row[1] for row in db.execute("PRAGMA table_info(chat_flows)")])
                    self.assertEqual(db.execute("SELECT id FROM scheduled_jobs").fetchall(), [(41,)])
            finally:
                await engine.dispose()
