from __future__ import annotations

import logging

from .ptb_gateway import PTBTelegramGateway

logger = logging.getLogger(__name__)

_DEFAULT_PTB_FACTORY = object()


def is_default_ptb_gateway_factory(factory) -> bool:
    return getattr(factory, "_ptb_factory_marker", None) is _DEFAULT_PTB_FACTORY


def ptb_gateway_factory(bot):
    def factory(**_):
        return PTBTelegramGateway(bot)

    factory._ptb_factory_marker = _DEFAULT_PTB_FACTORY
    return factory
