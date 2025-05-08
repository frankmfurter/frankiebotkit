import functools
import logging

import frankiebotkit.exceptions as exceptions
from frankiebotkit.rolemanager import BotUserRole
import frankiebotkit.rolemanager as rolemanager

logger_callbacks = logging.getLogger("bot.callbacks")

callbacks = {}
commands = {}
update_processors = []
parsers = []


def callback_func(func=None, *, required_role: BotUserRole = None):
    if func is None:
        return functools.partial(callback_func, required_role=required_role)

    @functools.wraps(func)
    async def wrapper(query, *args):
        if required_role:
            try:
                await rolemanager.check_auth_by_id(query.from_user.id, required_role)
            except exceptions.NotAuthorized:
                logger_callbacks.error(
                    f"query {query.data} DENIED: user {query.from_user.first_name} is not authorized for this "
                    f"action")
                raise
        return await func(query, *args)

    callbacks[func.__name__] = wrapper
    return wrapper


def update_processor_func(func):
    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        return await func(*args, **kwargs)

    update_processors.append(wrapper)
    return wrapper


def parser_func(func):
    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        return await func(*args, **kwargs)

    parsers.append(wrapper)
    return wrapper


def command_func(command_string):
    def decorator(func):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            return await func(*args, **kwargs)

        commands[command_string] = wrapper
        return wrapper

    return decorator
