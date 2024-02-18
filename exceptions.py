import logging

logger_roles = logging.getLogger("bot.roles")


class BotException(Exception):
    pass


class NotAuthorized(BotException):
    def __init__(self, message='unknown auth exception', *args):
        super().__init__(self, message, *args)
        logger_roles.error(message)


class DBItemNotFound(BotException):
    pass


class CallbackException(BotException):
    pass


class CallbackExpired(CallbackException):
    pass
