import asyncio
import json
import logging.config
import os

import dotenv

import frankiebotkit.botmodel as botmodel
import frankiebotkit.controller as controller

log_config_filename = 'logConfig.json'

with (open(log_config_filename) as config_file):
    log_config = json.load(config_file)
    logging.config.dictConfig(log_config)
    logger = logging.getLogger('root')
    logger.info(f'Loaded config {log_config_filename}')


async def main(init_func, start_func):
    dotenv.load_dotenv()
    is_cloud_hosted = "CLOUD_HOSTED" in os.environ and os.environ["CLOUD_HOSTED"]
    is_prod = "PROD" in os.environ and os.environ["PROD"]
    if is_cloud_hosted:
        auth_token = os.environ["BOT_TOKEN"]
        logger.info(f'Running in cloud. Token retrieved from environment.')
    else:
        with open('token.cfg', 'r') as config:
            auth_token = config.readline()
            logger.info(f'Running on local machine. Token retrieved from cfg.')
    if is_prod:
        config_name = 'settings_prod.json'
        logger.info(f'Running with PROD SETTINGS!')
    else:
        config_name = 'settings.json'
        logger.info(f'Running with dev settings.')
    botmodel.load_config(config_name)
    await botmodel.init(init_func)
    controller.init(auth_token)
    await botmodel.start(start_func)


if __name__ == '__main__':
    asyncio.run(main(), debug=True)
