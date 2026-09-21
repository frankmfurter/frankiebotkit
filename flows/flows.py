from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, ClassVar, Generic, TypeVar

from typing import TYPE_CHECKING

from pydantic import BaseModel
from telegram.error import BadRequest

from .registry import FlowRegistry
from .. import Scope
from ..tg.view import MessageView

if TYPE_CHECKING:
    from telegram import Message

logger = logging.getLogger(__name__)


@dataclass
class CallbackAnswer:
    text: str | None = None
    show_alert: bool = False


@dataclass
class FlowResult:
    cleared: bool = False
    replaced_by_flow_id: int | None = None
    callback_answer: CallbackAnswer | None = None
    skip_render: bool = False


C = TypeVar("C", bound=BaseModel)


def _parse_context(model_cls: type[C], data: dict[str, Any] | C | None) -> C:
    payload = data or {}
    if isinstance(payload, model_cls):
        return payload
    return model_cls.model_validate(payload)

class BaseFlow(Generic[C]):
    flow_kind: ClassVar[str]
    flow_type_prefix: str = ""
    flow_type: ClassVar[str]
    context_model: ClassVar[type[C]]

    scope: Scope
    context: type[C]
    state: str
    flow_id: int
    chat_id: int
    menu_message_id: int
    result: FlowResult

    def __init__(
        self,
        *,
        scope,
        flow_id: int,
        chat_id: int,
        state: str,
        context: dict[str, Any] | C | None,
        menu_message_id: int | None,
    ) -> None:
        self.scope = scope
        self.id = flow_id
        self.chat_id = chat_id
        self.state = state
        self.context: C = _parse_context(self.context_model, context)
        self.menu_message_id = menu_message_id
        self.result = FlowResult()
        logger.debug(
            "Initialized %s flow (flow_id=%s, chat_id=%s, state=%s)",
            getattr(self, "flow_kind", "flow"),
            flow_id,
            chat_id,
            state,
        )

    @classmethod
    def full_flow_type(cls) -> str:
        prefix = getattr(cls, "flow_type_prefix", "")
        if prefix:
            return f"{prefix}.{cls.flow_type}"
        return cls.flow_type

    def export_context(self) -> dict[str, Any]:
        # Use JSON mode so datetimes and other types are serialized safely for JSON columns.
        return self.context.model_dump(mode="json")


class ChatFlow(BaseFlow[C]):
    flow_kind: ClassVar[str] = "chat"

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)

        flow_type_prefix = getattr(cls, "flow_type_prefix", "")
        flow_type = getattr(cls, "flow_type", None)
        if not flow_type:
            return

        if not isinstance(flow_type, str):
            raise TypeError(f"{cls.__name__}.flow_type must be a str")

        full_type = f"{flow_type_prefix}.{flow_type}" if flow_type_prefix else flow_type
        FlowRegistry.register_chat_flow(full_type, cls)

    async def clear(self) -> None:
        self.result.cleared = True
        logger.info("Clearing chat flow (flow_id=%s, chat_id=%s)", self.id, self.chat_id)
        await self.scope.flows.clear_chat_flow(self.id)

    async def teardown(self) -> None:
        if self.menu_message_id is None:
            return
        logger.debug(
            "Tearing down chat flow menu (flow_id=%s, chat_id=%s, message_id=%s)",
            self.id,
            self.chat_id,
            self.menu_message_id,
        )
        try:
            await self.scope.tg.delete_message(self.chat_id, self.menu_message_id)
        except BadRequest:
            try:
                await self.scope.tg.edit_message(self.chat_id, self.menu_message_id, MessageView(buttons=[]))
            except BadRequest:
                pass
        self.menu_message_id = None

    async def replace_menu(self) -> None:
        await self.teardown()
        self.menu_message_id = None

    async def replace(
        self,
        new_flow_type: type["ChatFlow"],
        *,
        initial_state: str = "start",
        context: dict | None = None,
    ) -> int:
        logger.info(
            "Replacing chat flow (flow_id=%s, chat_id=%s, new_type=%s)",
            self.id,
            self.chat_id,
            new_flow_type.full_flow_type(),
        )
        new_session = await self.scope.flows.replace_chat_flow(
            chat_id=self.chat_id,
            flow_type=new_flow_type,
            initial_state=initial_state,
            context=context or {},
        )
        self.result.replaced_by_flow_id = new_session.id
        return new_session.id

    def set_callback_answer(self, text: str | None, *, show_alert: bool = False) -> None:
        self.result.callback_answer = CallbackAnswer(text=text, show_alert=show_alert)

    async def handle_callback(self, data: str, *args: str) -> None:
        raise NotImplementedError

    async def handle_message(self, message: "Message") -> None:
        raise NotImplementedError

    async def get_menu(self) -> MessageView | None:
        raise NotImplementedError


class CardFlow(BaseFlow[C]):
    flow_kind: ClassVar[str] = "card"

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)

        flow_type_prefix = getattr(cls, "flow_type_prefix", "")
        flow_type = getattr(cls, "flow_type", None)
        if not flow_type:
            return

        if not isinstance(flow_type, str):
            raise TypeError(f"{cls.__name__}.flow_type must be a str")

        full_type = f"{flow_type_prefix}.{flow_type}" if flow_type_prefix else flow_type
        FlowRegistry.register_card_flow(full_type, cls)

    async def destroy(self) -> None:
        self.result.cleared = True
        logger.info("Destroying card flow (flow_id=%s, chat_id=%s)", self.id, self.chat_id)
        await self.scope.flows.destroy_card(self.id)

    async def replace(
        self,
        new_flow_type: type["ChatFlow"],
        *,
        initial_state: str = "start",
        context: dict | None = None,
    ) -> int:
        logger.info(
            "Replacing card flow (flow_id=%s, chat_id=%s, new_type=%s)",
            self.id,
            self.chat_id,
            new_flow_type.full_flow_type(),
        )
        new_session = await self.scope.flows.replace_card(
            card_id=self.id,
            flow_type=new_flow_type,
            initial_state=initial_state,
            context=context or {},
        )
        self.result.replaced_by_flow_id = new_session.id
        return new_session.id

    async def handle_callback(self, data: str, *args: str) -> None:
        raise NotImplementedError

    async def get_menu(self) -> MessageView | None:
        raise NotImplementedError
