from __future__ import annotations

from telegram.ptb_gateway import PTBTelegramGateway


def ptb_gateway_factory(bot):
    def factory(**_):
        return PTBTelegramGateway(bot)

    return factory
