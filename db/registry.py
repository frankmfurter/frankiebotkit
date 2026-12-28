from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

_RESERVED_REPO_NAMES = frozenset({"session", "commit", "rollback", "flush"})


class RepoRegistry:
    def __init__(self) -> None:
        self._registry: dict[str, type] = {}

    def register(self, name: str, repo_cls: type) -> None:
        if (not name or name in _RESERVED_REPO_NAMES or hasattr(object, name)
                or (name.startswith("__") and name.endswith("__"))):
            raise ValueError(f"Repository name {name!r} conflicts with UnitOfWork attributes")
        existing = self._registry.get(name)
        if existing and existing is not repo_cls:
            raise RuntimeError(f"Duplicate repo '{name}': {existing} vs {repo_cls}")
        self._registry[name] = repo_cls
        logger.debug("Registered repo '%s' -> %s", name, repo_cls)

    def get(self, name: str) -> type | None:
        return self._registry.get(name)

    def items(self):
        return self._registry.items()


repo_registry = RepoRegistry()


def repo(name: str):
    def decorator(repo_cls: type):
        repo_registry.register(name, repo_cls)
        return repo_cls

    return decorator
