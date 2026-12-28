import asyncio
import contextvars
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from frankiebotkit.db.models import Base, BotUser
from frankiebotkit.db.repos import BotUserRepository


def telegram_user(**fields):
    values = dict(id=42, first_name="Example", last_name=None, username=None,
                  language_code=None, is_bot=False)
    values.update(fields)
    return SimpleNamespace(**values)


class UserRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        path = Path(self.directory.name) / "users.sqlite"
        self.engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
        self.addAsyncCleanup(self.engine.dispose)
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    async def test_updates_identity_and_rolls_back(self):
        async with self.sessions() as db:
            repo = BotUserRepository(db)
            self.assertIsNone(await repo.upsert_from_telegram(None))
            user = await repo.upsert_from_telegram(telegram_user(
                last_name="Person", username="example", language_code="en",
            ))
            await db.commit()
            timestamp = user.updated_at
            same = await repo.upsert_from_telegram(telegram_user(
                last_name="Person", username="example", language_code="en",
            ))
            self.assertIs(same, user)
            self.assertEqual(same.updated_at, timestamp)
            changed = await repo.upsert_from_telegram(telegram_user(
                first_name="", is_bot=True,
            ))
            self.assertIs(changed, user)
            self.assertEqual(changed.first_name, "Example")
            self.assertIsNone(changed.last_name)
            self.assertIsNone(changed.username)
            self.assertIsNone(changed.language_code)
            self.assertTrue(changed.is_bot)
            await db.rollback()
            restored = await db.get(BotUser, 42)
            self.assertEqual(restored.language_code, "en")
            self.assertFalse(restored.is_bot)

    async def test_concurrent_first_contact(self):
        inserted = asyncio.Event()
        second_statement = asyncio.Event()
        is_second = contextvars.ContextVar("is_second", default=False)

        # Also signal after a legacy SELECT, so this test exposes the old race.
        class ObservedRepository(BotUserRepository):
            async def get(self, user_id):
                result = await super().get(user_id)
                if is_second.get():
                    second_statement.set()
                return result

        def before_execute(conn, cursor, statement, parameters, context, many):
            if is_second.get() and statement.lstrip().upper().startswith("INSERT"):
                second_statement.set()

        event.listen(self.engine.sync_engine, "before_cursor_execute", before_execute)
        self.addCleanup(event.remove, self.engine.sync_engine, "before_cursor_execute", before_execute)

        async def first():
            async with self.sessions() as db:
                record = await BotUserRepository(db).upsert_from_telegram(telegram_user())
                inserted.set()
                await second_statement.wait()
                await db.commit()
                return record.id

        async def second():
            await inserted.wait()
            is_second.set(True)
            async with self.sessions() as db:
                record = await ObservedRepository(db).upsert_from_telegram(telegram_user())
                await db.commit()
                return record.id

        self.assertEqual(await asyncio.wait_for(asyncio.gather(first(), second()), 10), [42, 42])
        async with self.sessions() as db:
            self.assertEqual((await db.get(BotUser, 42)).first_name, "Example")
