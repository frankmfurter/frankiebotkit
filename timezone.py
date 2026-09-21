from __future__ import annotations

import datetime as dt
import logging
import os
import re
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

_ENV_VAR = "BOT_TIMEZONE"
_DEFAULT_TZ_NAME = "UTC"
_OFFSET_RE = re.compile(r"^([+-])(\d{1,2})(?::?(\d{2}))?$")

_cached_env: str | None = None
_cached_tz: dt.tzinfo | None = None
_cached_name: str = _DEFAULT_TZ_NAME


def _parse_fixed_offset(value: str) -> dt.tzinfo | None:
    raw = value.strip()
    if not raw:
        return None
    upper = raw.upper()
    if upper in ("UTC", "Z"):
        return dt.timezone.utc
    if upper.startswith("UTC"):
        raw = raw[3:].strip()
        if not raw:
            return dt.timezone.utc
    match = _OFFSET_RE.match(raw)
    if not match:
        return None
    sign = 1 if match.group(1) == "+" else -1
    hours = int(match.group(2))
    minutes = int(match.group(3) or 0)
    if hours > 23 or minutes > 59:
        return None
    offset = dt.timedelta(hours=hours, minutes=minutes)
    if sign < 0:
        offset = -offset
    return dt.timezone(offset)


def _resolve_env_timezone() -> tuple[dt.tzinfo, str]:
    raw = os.getenv(_ENV_VAR)
    if not raw:
        logger.info("No env timezone set, defaulting to UTC")
        return dt.timezone.utc, _DEFAULT_TZ_NAME

    logger.info("Env timezone set to '%s'", raw)
    offset_tz = _parse_fixed_offset(raw)
    if offset_tz is not None:
        return offset_tz, offset_tz.tzname(None) or _DEFAULT_TZ_NAME

    try:
        return ZoneInfo(raw), raw
    except Exception:
        logger.warning("Unknown timezone '%s', defaulting to UTC", raw)
        return dt.timezone.utc, _DEFAULT_TZ_NAME


def _get_cached() -> tuple[dt.tzinfo, str]:
    global _cached_env, _cached_tz, _cached_name
    raw = os.getenv(_ENV_VAR)
    if raw == _cached_env and _cached_tz is not None:
        return _cached_tz, _cached_name
    tz, name = _resolve_env_timezone()
    _cached_env = raw
    _cached_tz = tz
    _cached_name = name
    return tz, name


def get_timezone() -> dt.tzinfo:
    tz, _ = _get_cached()
    return tz


def get_timezone_name() -> str:
    _, name = _get_cached()
    return name


def resolve_timezone(name: str | None) -> dt.tzinfo:
    if not name:
        return get_timezone()
    offset_tz = _parse_fixed_offset(name)
    if offset_tz is not None:
        return offset_tz
    try:
        return ZoneInfo(name)
    except Exception:
        logger.warning("Unknown timezone '%s', defaulting to %s", name, get_timezone_name())
        return get_timezone()


def now_local() -> dt.datetime:
    return dt.datetime.now(get_timezone()).replace(tzinfo=None)


def today_local() -> dt.date:
    return dt.datetime.now(get_timezone()).date()


def local_time() -> dt.time:
    return dt.datetime.now(get_timezone()).time().replace(tzinfo=None)


def to_local_naive(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt.timezone.utc)
    return value.astimezone(get_timezone()).replace(tzinfo=None)
