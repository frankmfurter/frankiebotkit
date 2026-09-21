from __future__ import annotations

from . import repos as _repos
from .registry import repo_registry


class UnitOfWork:
    def __init__(self, session) -> None:
        self.session = session
        for repo_name, repo_cls in repo_registry.items():
            try:
                instance = repo_cls(session)
            except TypeError:
                instance = repo_cls()
            setattr(self, repo_name, instance)

    async def commit(self) -> None:
        await self.session.commit()

    async def rollback(self) -> None:
        await self.session.rollback()

    async def flush(self) -> None:
        await self.session.flush()
