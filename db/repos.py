from __future__ import annotations

import datetime as dt

from sqlalchemy import delete, select, or_

from .models import BotUser, BotUserAlias, CardFlowState, ChatFlowState, ScheduledJob
from .registry import repo


@repo("flows")
class FlowRepository:
    def __init__(self, session) -> None:
        self._session = session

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

    def add_job(self, job: ScheduledJob) -> None:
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
        stmt = select(ScheduledJob).where(ScheduledJob.id == job_id).with_for_update(
            skip_locked=skip_locked,
        )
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
