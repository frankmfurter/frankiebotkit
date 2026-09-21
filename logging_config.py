from __future__ import annotations

import logging

DEFAULT_LOG_FORMAT = "%(asctime)s - %(name)-35s|%(levelname)8s - %(message)s"


def _handler_matches(existing: logging.Handler, candidate: logging.Handler) -> bool:
    if existing is candidate:
        return True
    if type(existing) is not type(candidate):
        return False
    existing_stream = getattr(existing, "stream", None)
    candidate_stream = getattr(candidate, "stream", None)
    return existing_stream is not None and existing_stream is candidate_stream


def configure_logging(
    level: int = logging.INFO,
    *,
    logger_name: str | None = None,
    handler: logging.Handler | None = None,
    fmt: str | None = None,
    datefmt: str | None = "%Y-%m-%d %H:%M:%S",
    propagate: bool = False,
) -> logging.Logger:
    if logger_name is None:
        logger_name = __name__.split(".", 1)[0]

    logger = logging.getLogger(logger_name)
    logger.setLevel(level)

    if handler is None:
        root_logger = logging.getLogger()
        if not (propagate and root_logger.handlers):
            handler = logging.StreamHandler()

    if handler is not None:
        handler.setLevel(level)
        if fmt is None:
            fmt = DEFAULT_LOG_FORMAT
        handler.setFormatter(logging.Formatter(fmt=fmt, datefmt=datefmt))
        if not any(_handler_matches(existing, handler) for existing in logger.handlers):
            logger.addHandler(handler)

    logger.propagate = propagate
    return logger
