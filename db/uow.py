from __future__ import annotations

from db.repos import BotUserRepository, FlowRepository, JobRepository


class UnitOfWork:
    def __init__(self, session) -> None:
        self.session = session
        self.flows = FlowRepository(session)
        self.users = BotUserRepository(session)
        self.jobs = JobRepository(session)

    async def commit(self) -> None:
        await self.session.commit()

    async def rollback(self) -> None:
        await self.session.rollback()

    async def flush(self) -> None:
        await self.session.flush()
