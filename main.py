import asyncio
import json
import logging.config

from botmodel import BotModel
from controller import BotController

with open("logConfig.json") as config_file:
    log_config = json.load(config_file)
    logging.config.dictConfig(log_config)


async def main():
    with open('token.cfg', 'r') as config:
        auth_token = config.readline()
    config_name = 'settings.json'
    model = BotModel(config_name)
    controller = BotController(auth_token, model)
    await model.start()


if __name__ == '__main__':
    asyncio.run(main(), debug=True)
