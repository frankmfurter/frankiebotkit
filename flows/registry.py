from __future__ import annotations
import logging
from typing import Any

logger = logging.getLogger(__name__)

class FlowRegistry:
    _by_chat_type: dict[str, type["ChatFlow[Any]"]] = {}
    _by_card_type: dict[str, type["CardFlow[Any]"]] = {}

    @classmethod
    def register_card_flow(cls, flow_type: str, flow_cls: type["CardFlow[Any]"]) -> None:
        existing = cls._by_card_type.get(flow_type)
        if existing and existing is not flow_cls:
            raise RuntimeError(
                f"Duplicate flow_type '{flow_type}': {existing.__module__}.{existing.__name__} "
                f"vs {flow_cls.__module__}.{flow_cls.__name__}"
            )
        cls._by_card_type[flow_type] = flow_cls
        logger.debug("Registered card flow '%s' -> %s", flow_type, flow_cls)

    @classmethod
    def register_chat_flow(cls, flow_type: str, flow_cls: type["ChatFlow[Any]"]) -> None:
        existing = cls._by_chat_type.get(flow_type)
        if existing and existing is not flow_cls:
            raise RuntimeError(
                f"Duplicate flow_type '{flow_type}': {existing.__module__}.{existing.__name__} "
                f"vs {flow_cls.__module__}.{flow_cls.__name__}"
            )
        cls._by_chat_type[flow_type] = flow_cls
        logger.debug("Registered chat flow '%s' -> %s", flow_type, flow_cls)

    @classmethod
    def get_chat_flow(cls, flow_type: str) -> type["ChatFlow[Any]"] | None:
        return cls._by_chat_type.get(flow_type)

    @classmethod
    def get_card_flow(cls, flow_type: str) -> type["CardFlow[Any]"] | None:
        return cls._by_card_type.get(flow_type)
