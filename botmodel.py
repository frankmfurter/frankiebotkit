from datastructures import BotUser
from dbio import DatabaseManager



class BotModel:
    def __init__(self, config_name):
        self.config_name = config_name
        self.db = DatabaseManager(config_name)

    def update_user(self, user):
        self.db.update_user(BotUser(user))
