from __future__ import annotations

import datetime as dt
from uuid import uuid4
from typing import Any, Dict, Optional

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, JSON, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from ..timezone import get_timezone_name

class Base(DeclarativeBase):
    pass


class TimestampedMixin:
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=dt.datetime.utcnow
    )
    updated_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), default=dt.datetime.utcnow, onupdate=dt.datetime.utcnow
    )


def new_flow_revision() -> str:
    return uuid4().hex


class ChatFlowState(Base, TimestampedMixin):
    __tablename__ = "chat_flows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Telegram chat IDs can exceed int32 (e.g. large negative supergroup IDs).
    chat_id: Mapped[int] = mapped_column(BigInteger, index=True)
    flow_type: Mapped[str] = mapped_column(String(length=200), index=True)
    state: Mapped[str] = mapped_column(String(length=200))
    context: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    active_menu_message_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    revision: Mapped[str] = mapped_column(String(32), default=new_flow_revision, nullable=False)
    __mapper_args__ = {"version_id_col": revision, "version_id_generator": lambda _: new_flow_revision()}


class CardFlowState(Base, TimestampedMixin):
    __tablename__ = "card_flows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Telegram chat IDs can exceed int32 (e.g. large negative supergroup IDs).
    chat_id: Mapped[int] = mapped_column(BigInteger, index=True)
    message_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    flow_type: Mapped[str] = mapped_column(String(length=200), index=True)
    state: Mapped[str] = mapped_column(String(length=200))
    context: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    revision: Mapped[str] = mapped_column(String(32), default=new_flow_revision, nullable=False)
    __mapper_args__ = {"version_id_col": revision, "version_id_generator": lambda _: new_flow_revision()}


class ScheduledJob(Base, TimestampedMixin):
    __tablename__ = "scheduled_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    handler: Mapped[str] = mapped_column(String(length=120), index=True)
    schedule: Mapped[str] = mapped_column(String(length=200))
    run_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True))
    timezone: Mapped[str] = mapped_column(String(length=64), default=get_timezone_name)
    payload: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    failure_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    failed_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class BotUser(Base, TimestampedMixin):
    __tablename__ = "bot_users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    first_name: Mapped[str] = mapped_column(String(length=255))
    last_name: Mapped[Optional[str]] = mapped_column(String(length=255), nullable=True)
    username: Mapped[Optional[str]] = mapped_column(String(length=255), nullable=True, index=True)
    language_code: Mapped[Optional[str]] = mapped_column(String(length=16), nullable=True)
    is_bot: Mapped[bool] = mapped_column(Boolean, default=False)


class BotUserAlias(Base, TimestampedMixin):
    __tablename__ = "bot_user_aliases"

    user_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(length=255), nullable=False)
