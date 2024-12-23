import json
import logging


class _Settings:
    config_name: str
    config: dict

    def load(self, config_name):
        self.config_name = config_name
        with open(config_name) as config:
            self.config = json.load(config)
        logging.info(f'Loaded config {config_name}')
        logging.debug(self.settings)

    def __getattr__(self, name):
        if name not in self.config:
            return None

        return self.config[name]


settings = _Settings()
