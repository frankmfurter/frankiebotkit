import logging

from telegram import Bot, Update
from telegram.ext import Application, ContextTypes, TypeHandler

logger = logging.getLogger(__name__)


def build_ptb_app(token: str, controller) -> Application:
    jobs_started = False

    async def post_init(app: Application) -> None:
        nonlocal jobs_started
        logger.info("PTB app initialized, starting jobs")
        await controller.start_jobs()
        jobs_started = True

    async def stop_jobs(app: Application) -> None:
        nonlocal jobs_started
        if jobs_started:
            logger.info("PTB app stopping jobs")
            await controller.stop_jobs()
            jobs_started = False

    logger.info("Building PTB application")
    builder = Application.builder()
    bot = getattr(controller, "bot", None)
    gateway_token = getattr(bot, "token", None)
    if (getattr(controller, "uses_default_telegram_gateway", False) is True
            and isinstance(gateway_token, str) and gateway_token != token):
        raise ValueError("Polling and default gateway must use the same bot token")
    if isinstance(bot, Bot) and bot.token == token:
        builder.bot(bot)
    else:
        builder.token(token)
    # PTB skips post_stop when startup fails after post_init.
    ptb_app = builder.post_init(post_init).post_stop(stop_jobs).post_shutdown(stop_jobs).build()

    async def forward(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        logger.debug("Forwarding update to controller")
        await controller.handle_update(update, context)

    # TypeHandler catches all updates of a given type (Update)
    ptb_app.add_handler(TypeHandler(Update, forward))

    return ptb_app
