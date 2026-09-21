import logging

from telegram.ext import Application, TypeHandler
from telegram import Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)

def build_ptb_app(token: str, controller) -> Application:
    async def post_init(app: Application) -> None:
        logger.info("PTB app initialized, starting jobs")
        await controller.start_jobs()

    async def post_shutdown(app: Application) -> None:
        logger.info("PTB app shutting down, stopping jobs")
        await controller.stop_jobs()

    logger.info("Building PTB application")
    ptb_app = (
        Application.builder()
        .token(token)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    async def forward(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        logger.debug("Forwarding update to controller")
        await controller.handle_update(update, context)

    # TypeHandler catches all updates of a given type (Update)
    ptb_app.add_handler(TypeHandler(Update, forward))

    return ptb_app
