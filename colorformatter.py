import logging


class ColorFormatter(logging.Formatter):
    grey = '\x1b[38;5;243m'
    blue = '\x1b[38;5;39m'
    yellow = '\x1b[38;5;226m'
    red = '\x1b[31m'
    red_bg = '\x1b[48;5;88m'
    orange_bg = '\x1b[48;5;94m'
    bold_red = '\x1b[31;1m'
    default = '\x1b[39m'
    default_bg = '\x1b[49m'
    reset = '\x1b[0m'

    def __init__(self, fmt):
        super().__init__()
        self.fmt = fmt
        self.FORMATS = {
            logging.DEBUG: self.grey + self.fmt + self.reset,
            logging.INFO: self.fmt,
            logging.WARNING: self.orange_bg + self.fmt + self.default_bg,
            logging.ERROR: self.red_bg + self.fmt + self.default_bg,
            logging.CRITICAL: self.bold_red + self.fmt + self.reset
        }

    def format(self, record):
        log_fmt = self.FORMATS.get(record.levelno)
        formatter = logging.Formatter(log_fmt)
        return formatter.format(record)
