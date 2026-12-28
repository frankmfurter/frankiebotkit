from __future__ import annotations

from .controller.controller import Controller
from .controller.protocols import (
    FlowManagerProtocol,
    HandlerFactoryProtocol,
    HandlerProtocol,
    TelegramGatewayProtocol,
)
from .controller.scope import Scope, ScopeFactory
from .datetimeparser import (
    MonthExceededError,
    ParseResult,
    at_datetime_string,
    find_date_substring,
    find_time_substring,
    find_timedelta_substring,
    parse_date_time,
)
from .flows.flows import CallbackAnswer, CardFlow, ChatFlow, FlowResult
from .handlers.commandregistry import CommandHandlerProtocol, command_handler
from .hooks import (
    AppHooks,
    default_flow_ops_factory,
    default_services_factory,
    default_uow_factory,
)
from .jobs.handlers import JobHandler, JobHandlerFactory
from .jobs.registry import JobRegistry
from .logging_config import configure_logging
from .main import build_ptb_app
from .schedule import (
    AnyYear,
    Day,
    EveryDay,
    EveryHour,
    EveryMinute,
    EveryMonth,
    EverySecond,
    EveryWeek,
    EveryYear,
    Hour,
    Minute,
    Month,
    Schedule,
    ScheduleKind,
    ScheduleParseResult,
    Second,
    Week,
    Weekdays,
    Year,
    parse_schedule,
    parse_schedule_result,
    schedule_from_datetime,
)
from .db.registry import repo, repo_registry
from .services.registry import service, service_registry
from .tg.view import Button, Buttons, MessageView
import logging as _logging

_logging.getLogger(__name__).addHandler(_logging.NullHandler())

__all__ = [
    "AnyYear",
    "AppHooks",
    "Button",
    "Buttons",
    "CallbackAnswer",
    "CardFlow",
    "ChatFlow",
    "CommandHandlerProtocol",
    "Controller",
    "Day",
    "EveryDay",
    "EveryHour",
    "EveryMinute",
    "EveryMonth",
    "EverySecond",
    "EveryWeek",
    "EveryYear",
    "FlowManagerProtocol",
    "FlowResult",
    "HandlerFactoryProtocol",
    "HandlerProtocol",
    "Hour",
    "JobHandler",
    "JobHandlerFactory",
    "JobRegistry",
    "configure_logging",
    "MessageView",
    "Minute",
    "Month",
    "MonthExceededError",
    "ParseResult",
    "Schedule",
    "ScheduleKind",
    "ScheduleParseResult",
    "Scope",
    "ScopeFactory",
    "Second",
    "TelegramGatewayProtocol",
    "Week",
    "Weekdays",
    "Year",
    "at_datetime_string",
    "build_ptb_app",
    "command_handler",
    "default_flow_ops_factory",
    "default_services_factory",
    "default_uow_factory",
    "find_date_substring",
    "find_time_substring",
    "find_timedelta_substring",
    "parse_date_time",
    "parse_schedule",
    "parse_schedule_result",
    "schedule_from_datetime",
    "repo",
    "repo_registry",
    "service",
    "service_registry",
]
