from __future__ import annotations

import logging

from .ptb_gateway import PTBTelegramGateway

logger = logging.getLogger(__name__)


def ptb_gateway_factory(bot):
    def factory(**_):
        return PTBTelegramGateway(bot)

    return factory
