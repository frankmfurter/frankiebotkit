import enum

import frankiebotkit.exceptions as exceptions
import frankiebotkit.botmodel as botmodel
import frankiebotkit.job_queue as job_queue
from frankiebotkit.settings import settings


class BotUserRole(enum.StrEnum):
    # UNAUTHORIZED = 0
    AUTHORIZED = enum.auto()
    BOT_ADMIN = enum.auto()


async def grant_role_by_id(bot_user_id: int, role: BotUserRole):
    bot_user = await botmodel.BotUser.load(bot_user_id)
    if not bot_user:
        raise exceptions.DBItemNotFound
    await grant_role(bot_user, role)
    return bot_user


async def request_auth(bot_user):
    if bot_user.id == settings.admin_id:
        botmodel.logger_roles.info(f"user {repr(bot_user)} is recognized as an admin"
                                   f" as his id {bot_user.id} is set as Admin ID")
        await grant_role(bot_user, BotUserRole.BOT_ADMIN)
        return True

    return False


async def check_auth_by_id(bot_user_id: int, required_role: BotUserRole):
    bot_user = await botmodel.BotUser.load(bot_user_id)
    if not await bot_user.roles.check(required_role):
        raise exceptions.NotAuthorized(
            f'user {bot_user.first_name} id:{bot_user_id} is NOT authorized as {repr(required_role)}')

    return True


async def revoke_all_roles(bot_user):
    prev_roles = await bot_user.roles.get_all()
    await bot_user.roles.clear()
    botmodel.logger_roles.info(
        f"all roles have been revoked from user {repr(bot_user)}, previously {repr(prev_roles)}. "
        f"User is now unauthorized")
    job_queue.insert(botmodel.RoleChangeNotificationJob(bot_user, prev_roles))


async def revoke_role(bot_user, role: BotUserRole):
    prev_roles = await bot_user.roles.get_all()
    await bot_user.roles.remove(role)
    botmodel.logger_roles.info(
        f"role {repr(role)} has been revoked from user {repr(bot_user)}, previously {repr(prev_roles)}")
    job_queue.insert(botmodel.RoleChangeNotificationJob(bot_user, prev_roles))


async def grant_role(bot_user, role: BotUserRole):
    prev_roles = await bot_user.roles.get_all()
    await bot_user.roles.add(role)
    botmodel.logger_roles.info(f"role {repr(role)} has been granted to user "
                               f"{repr(bot_user)}, previously {repr(prev_roles)}")
    job_queue.insert(botmodel.RoleChangeNotificationJob(bot_user, prev_roles))


def get_role_text_name(roles):
    if roles:
        return ", ".join(roles)
    else:
        return 'unauthorized'
