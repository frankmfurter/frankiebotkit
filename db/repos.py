from __future__ import annotations

import datetime as dt
import sqlite3

from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm.exc import StaleDataError

from .models import BotUser, BotUserAlias, CardFlowState, ChatFlowState, ScheduledJob, new_flow_revision
from .registry import repo


@repo("flows")
class FlowRepository:
    def __init__(self, session) -> None:
        self._session = session

    async def save_existing(self, model, flow_id: int, revision: str, values: dict) -> str:
        record = await self._session.get(model, flow_id)
        if record is None or record.revision != revision:
            raise StaleDataError(f"{model.__name__} {flow_id} was changed or removed")
        for name, value in values.items():
            setattr(record, name, value)
        # Always issue a version-checked UPDATE, even when the values are unchanged.
        # The mapper also checks the previous revision in the UPDATE's WHERE clause.
        record.revision = new_flow_revision()
        await self._session.flush()
        return record.revision

    async def get_active_chat_flow(self, chat_id: int) -> ChatFlowState | None:
        stmt = (
            select(ChatFlowState)
            .where(ChatFlowState.chat_id == chat_id)
            .order_by(ChatFlowState.id.desc())
        )
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def get_chat_flow_by_id(self, flow_id: int) -> ChatFlowState | None:
        return await self._session.get(ChatFlowState, flow_id)

    def add_chat_flow(self, flow: ChatFlowState) -> None:
        self._session.add(flow)

    async def delete_chat_flows(self, chat_id: int) -> None:
        stmt = delete(ChatFlowState).where(ChatFlowState.chat_id == chat_id)
        await self._session.execute(stmt)

    async def delete_chat_flow_by_id(self, flow_id: int) -> None:
        stmt = delete(ChatFlowState).where(ChatFlowState.id == flow_id)
        await self._session.execute(stmt)

    async def get_card_by_id(self, card_id: int) -> CardFlowState | None:
        return await self._session.get(CardFlowState, card_id)

    async def get_card_by_message(self, chat_id: int, message_id: int) -> CardFlowState | None:
        stmt = (
            select(CardFlowState)
            .where(CardFlowState.chat_id == chat_id, CardFlowState.message_id == message_id)
            .order_by(CardFlowState.id.desc())
        )
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def list_cards(
        self,
        *,
        chat_id: int,
        flow_type: str,
        for_update: bool = False,
    ) -> list[CardFlowState]:
        stmt = (
            select(CardFlowState)
            .where(
                CardFlowState.chat_id == chat_id,
                CardFlowState.flow_type == flow_type,
            )
            .order_by(CardFlowState.id.desc())
        )
        if for_update:
            stmt = stmt.with_for_update()
        result = await self._session.execute(stmt)
        return list(result.scalars().all())

    def add_card_flow(self, flow: CardFlowState) -> None:
        self._session.add(flow)

    async def delete_card_by_id(self, card_id: int) -> None:
        stmt = delete(CardFlowState).where(CardFlowState.id == card_id)
        await self._session.execute(stmt)


@repo("users")
class BotUserRepository:
    def __init__(self, session) -> None:
        self._session = session

    async def get(self, user_id: int) -> BotUser | None:
        return await self._session.get(BotUser, user_id)

    async def upsert_from_telegram(self, user) -> BotUser | None:
        if user is None:
            return None

        dialect = self._session.get_bind().dialect.name
        insert = {"sqlite": sqlite_insert, "postgresql": postgres_insert}.get(dialect)
        if insert is not None:
            stmt = insert(BotUser).values(
                id=user.id,
                first_name=user.first_name or "",
                last_name=getattr(user, "last_name", None),
                username=getattr(user, "username", None),
                language_code=getattr(user, "language_code", None),
                is_bot=bool(getattr(user, "is_bot", False)),
            )
            incoming = stmt.excluded
            first_name = func.coalesce(func.nullif(incoming.first_name, ""), BotUser.first_name)
            changed = or_(
                BotUser.first_name.is_distinct_from(first_name),
                BotUser.last_name.is_distinct_from(incoming.last_name),
                BotUser.username.is_distinct_from(incoming.username),
                BotUser.language_code.is_distinct_from(incoming.language_code),
                BotUser.is_bot.is_distinct_from(incoming.is_bot),
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=[BotUser.id],
                set_={
                    "first_name": first_name,
                    "last_name": incoming.last_name,
                    "username": incoming.username,
                    "language_code": incoming.language_code,
                    "is_bot": incoming.is_bot,
                    "updated_at": case(
                        (changed, dt.datetime.now(dt.timezone.utc)), else_=BotUser.updated_at,
                    ),
                },
            ).returning(BotUser)
            result = await self._session.execute(
                stmt, execution_options={"populate_existing": True},
            )
            return result.scalar_one()

        # Retain the existing behavior for dialects without a supported upsert.
        record = await self.get(user.id)
        if record is None:
            record = BotUser(id=user.id, first_name=user.first_name or "")

        record.first_name = user.first_name or record.first_name or ""
        record.last_name = getattr(user, "last_name", None)
        record.username = getattr(user, "username", None)
        record.language_code = getattr(user, "language_code", None)
        record.is_bot = bool(getattr(user, "is_bot", False))

        self._session.add(record)
        return record


@repo("user_aliases")
class BotUserAliasRepository:
    def __init__(self, session) -> None:
        self._session = session

    async def get(self, user_id: int) -> BotUserAlias | None:
        return await self._session.get(BotUserAlias, user_id)

    async def upsert(self, user_id: int, name: str) -> BotUserAlias:
        alias = await self.get(user_id)
        if alias is None:
            alias = BotUserAlias(user_id=user_id, name=name)
            self._session.add(alias)
        else:
            alias.name = name
        return alias


@repo("jobs")
class JobRepository:
    def __init__(self, session) -> None:
        self._session = session

    def add_job(self, job: ScheduledJob, *, now: dt.datetime | None = None) -> None:
        from ..jobs.runner import compute_next_run
        from ..jobs.schedule_validation import validate_schedule

        validate_schedule(job.schedule)
        # SQLite drops offsets when binding DateTime values. Store the UTC
        # wall time so comparisons with the runner's UTC clock retain the instant.
        if job.run_at is not None and job.run_at.tzinfo is not None:
            job.run_at = job.run_at.astimezone(dt.timezone.utc)
        # Capture the first occurrence at enqueue time so a late first poll
        # can distinguish missed work from an uninitialized legacy row.
        if job.run_at is None and job.failed_at is None:
            job.run_at = compute_next_run(job, now or dt.datetime.now(dt.timezone.utc))
        self._session.add(job)

    async def get_job_by_id(
        self,
        job_id: int,
        *,
        for_update: bool = False,
        skip_locked: bool = False,
    ) -> ScheduledJob | None:
        if not for_update:
            return await self._session.get(ScheduledJob, job_id)
        stmt = select(ScheduledJob).where(ScheduledJob.id == job_id)
        if self._session.get_bind().dialect.name == "sqlite":
            # SQLite ignores FOR UPDATE. Acquire the writer lock before reading
            # the due time, and hold it through the handler and reschedule.
            # Set updated_at explicitly to suppress the column's onupdate hook.
            lock = (
                update(ScheduledJob)
                .where(ScheduledJob.id == job_id)
                .values(updated_at=ScheduledJob.updated_at)
                .execution_options(synchronize_session=False)
            )
            try:
                await self._session.execute(lock)
            except OperationalError as exc:
                code = getattr(exc.orig, "sqlite_errorcode", None)
                if skip_locked and code is not None and (code & 0xFF) == sqlite3.SQLITE_BUSY:
                    return None
                raise
            stmt = stmt.execution_options(populate_existing=True)
        else:
            stmt = stmt.with_for_update(skip_locked=skip_locked)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def delete_job_by_id(self, job_id: int) -> None:
        stmt = delete(ScheduledJob).where(ScheduledJob.id == job_id)
        await self._session.execute(stmt)

    async def get_due_job_ids(self, now: dt.datetime, limit: int | None = None) -> list[int]:
        stmt = (
            select(ScheduledJob.id)
            .where(
                ScheduledJob.failed_at == None,
                or_(ScheduledJob.run_at == None, ScheduledJob.run_at <= now),
            )
            .order_by(ScheduledJob.run_at)
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await self._session.execute(stmt)
        return [row[0] for row in result.fetchall()]
