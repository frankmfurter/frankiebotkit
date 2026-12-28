from __future__ import annotations

from ..constructors import construct_registered
from . import repos as _repos
from .registry import repo_registry


class UnitOfWork:
    def __init__(self, session) -> None:
        self.session = session
        for repo_name, _ in repo_registry.items():
            if hasattr(self, repo_name):
                raise ValueError(f"Repository name {repo_name!r} conflicts with UnitOfWork attributes")
        for repo_name, repo_cls in repo_registry.items():
            instance = construct_registered(repo_cls, (session,), ())
            setattr(self, repo_name, instance)

    async def commit(self) -> None:
        await self.session.commit()

    async def rollback(self) -> None:
        await self.session.rollback()

    async def flush(self) -> None:
        await self.session.flush()
