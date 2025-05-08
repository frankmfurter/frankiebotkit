import logging

from frankiebotkit import botmodel
from frankiebotkit.asyncdbio import DBStorable, Field, DateTimeField, DataField

logger_events = logging.getLogger("bot.events")

class Event(DBStorable):
    __table_name__ = 'events'
    id: int
    date_time = DateTimeField()
    user = Field()
    subject = Field()
    old_state = Field()
    new_state = Field()
    success = Field()
    data = DataField()

    def __init__(self, user = None, success = True, subject = None, old_state = None, new_state = None, **kwargs):
        self.new_state = new_state
        self.old_state = old_state
        self.subject = subject
        self.success = success
        self.user = user

    def __repr__(self):
        return f'Generic event at {self.date_time}'

    @classmethod
    async def emit(cls, user = None, success = True, subject = None, old_state = None, new_state = None, **kwargs):
        new_event = cls(
            user=user,
            success=success,
            subject=subject,
            old_state=old_state,
            new_state=new_state,
            **kwargs
        )
        new_event.date_time = botmodel.now()
        logger_events.info(new_event)
        await new_event.save_to_db()


class NewUserEvent(Event):
    def __repr__(self):
        return f'New user {self.user} encountered at {self.date_time}'