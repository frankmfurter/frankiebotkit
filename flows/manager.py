from __future__ import annotations

from types import SimpleNamespace
from controller.protocols import FlowManagerProtocol
from db.models import CardFlowState, ChatFlowState
from flows.flows import CardFlow, ChatFlow
from flows.registry import FlowRegistry

class FlowManager(FlowManagerProtocol):
    def __init__(self, uow, tg) -> None:
        self._uow = uow
        self._tg = tg
        self._scope = None

    def bind_scope(self, scope) -> None:
        self._scope = scope

    def _scope_ctx(self):
        if self._scope is not None:
            return self._scope
        return SimpleNamespace(flows=self, tg=self._tg, uow=self._uow, services=None)

    async def has_active_chat_flow(self, chat_id: int) -> bool:
        record = await self._uow.flows.get_active_chat_flow(chat_id=chat_id)
        return record is not None

    def _build_chat_flow(self, record: ChatFlowState) -> ChatFlow:
        flow_cls = FlowRegistry.get_chat_flow(record.flow_type)
        if flow_cls is None:
            raise RuntimeError(f"Unknown chat flow type '{record.flow_type}'")
        return flow_cls(
            scope=self._scope_ctx(),
            flow_id=record.id,
            chat_id=record.chat_id,
            state=record.state or "start",
            context=record.context or {},
            menu_message_id=record.active_menu_message_id,
        )

    def _build_card_flow(self, record: CardFlowState) -> CardFlow:
        flow_cls = FlowRegistry.get_card_flow(record.flow_type)
        if flow_cls is None:
            raise RuntimeError(f"Unknown card flow type '{record.flow_type}'")
        return flow_cls(
            scope=self._scope_ctx(),
            flow_id=record.id,
            chat_id=record.chat_id,
            state=record.state or "start",
            context=record.context or {},
            menu_message_id=record.message_id,
        )

    async def load_chat_flow(self, chat_id: int) -> ChatFlow | None:
        record = await self._uow.flows.get_active_chat_flow(chat_id)
        if record is None:
            return None
        return self._build_chat_flow(record)

    async def load_chat_flow_by_id(self, flow_id: int) -> ChatFlow | None:
        record = await self._uow.flows.get_chat_flow_by_id(flow_id)
        if record is None:
            return None
        return self._build_chat_flow(record)

    async def start_chat_flow(
        self,
        chat_id: int,
        flow_type: type[ChatFlow],
        *,
        initial_state: str = "start",
        context: dict | None = None,
    ) -> ChatFlow:
        await self._uow.flows.delete_chat_flows(chat_id)
        record = ChatFlowState(
            chat_id=chat_id,
            flow_type=flow_type.full_flow_type(),
            state=initial_state,
            context=context or {},
            active_menu_message_id=None,
        )
        self._uow.flows.add_chat_flow(record)
        await self._uow.flush()
        return self._build_chat_flow(record)

    async def replace_chat_flow(
        self,
        chat_id: int,
        flow_type: type[ChatFlow],
        *,
        initial_state: str = "start",
        context: dict | None = None,
    ) -> ChatFlow:
        existing = await self._uow.flows.get_active_chat_flow(chat_id)
        active_menu_message_id = existing.active_menu_message_id if existing else None
        if existing:
            await self._uow.flows.delete_chat_flows(chat_id)
        record = ChatFlowState(
            chat_id=chat_id,
            flow_type=flow_type.full_flow_type(),
            state=initial_state,
            context=context or {},
            active_menu_message_id=active_menu_message_id,
        )
        self._uow.flows.add_chat_flow(record)
        await self._uow.flush()
        return self._build_chat_flow(record)

    async def update_chat_flow(
        self,
        flow_id: int,
        *,
        initial_state: str | None = None,
        context: dict | None = None,
    ) -> ChatFlow:
        record = await self._uow.flows.get_chat_flow_by_id(flow_id)
        if record is None:
            raise RuntimeError(f"Chat flow id {flow_id} not found")
        if initial_state is not None:
            record.state = initial_state
        if context is not None:
            record.context = context
        return self._build_chat_flow(record)

    async def clear_chat_flow(self, flow_id: int) -> None:
        record = await self._uow.flows.get_chat_flow_by_id(flow_id)
        if record and record.active_menu_message_id is not None:
            await self._tg.delete_message(record.chat_id, record.active_menu_message_id)
        await self._uow.flows.delete_chat_flow_by_id(flow_id)

    async def save_chat_flow(self, flow: ChatFlow) -> None:
        record = await self._uow.flows.get_chat_flow_by_id(flow.id)
        if record is None:
            record = ChatFlowState(
                chat_id=flow.chat_id,
                flow_type=flow.__class__.full_flow_type(),
                state=flow.state,
                context=flow.export_context(),
                active_menu_message_id=flow.menu_message_id,
            )
            self._uow.flows.add_chat_flow(record)
            await self._uow.flush()
            flow.id = record.id
            return
        record.state = flow.state
        record.context = flow.export_context()
        record.active_menu_message_id = flow.menu_message_id

    async def load_card_by_message(self, chat_id: int, message_id: int) -> CardFlow | None:
        record = await self._uow.flows.get_card_by_message(chat_id, message_id)
        if record is None:
            return None
        return self._build_card_flow(record)

    async def load_card_by_id(self, card_id: int) -> CardFlow | None:
        record = await self._uow.flows.get_card_by_id(card_id)
        if record is None:
            return None
        return self._build_card_flow(record)

    async def send_card(
        self,
        chat_id: int,
        flow_type: type[CardFlow],
        *,
        initial_state: str = "start",
        context: dict | None = None,
    ) -> CardFlow:
        record = CardFlowState(
            chat_id=chat_id,
            message_id=None,
            flow_type=flow_type.full_flow_type(),
            state=initial_state,
            context=context or {},
        )
        self._uow.flows.add_card_flow(record)
        await self._uow.flush()

        flow = self._build_card_flow(record)
        view = await flow.get_menu()
        if view is not None:
            payload = view.to_payload(flow.flow_kind, flow.id)
            message_id = await self._tg.send_message(chat_id=chat_id, content=payload)
            record.message_id = message_id
            flow.menu_message_id = message_id
        return flow

    async def replace_card(
        self,
        card_id: int,
        flow_type: type[CardFlow],
        *,
        initial_state: str = "start",
        context: dict | None = None,
    ) -> CardFlow:
        existing = await self._uow.flows.get_card_by_id(card_id)
        if existing is None:
            raise RuntimeError(f"Card flow id {card_id} not found")
        message_id = existing.message_id
        chat_id = existing.chat_id
        await self._uow.flows.delete_card_by_id(card_id)

        record = CardFlowState(
            chat_id=chat_id,
            message_id=message_id,
            flow_type=flow_type.full_flow_type(),
            state=initial_state,
            context=context or {},
        )
        self._uow.flows.add_card_flow(record)
        await self._uow.flush()
        return self._build_card_flow(record)

    async def update_card(
        self,
        card_id: int,
        *,
        initial_state: str | None = None,
        context: dict | None = None,
    ) -> None:
        record = await self._uow.flows.get_card_by_id(card_id)
        if record is None:
            raise RuntimeError(f"Card flow id {card_id} not found")
        if initial_state is not None:
            record.state = initial_state
        if context is not None:
            record.context = context

    async def destroy_card(self, card_id: int) -> None:
        record = await self._uow.flows.get_card_by_id(card_id)
        if record and record.message_id is not None:
            await self._tg.delete_message(record.chat_id, record.message_id)
        await self._uow.flows.delete_card_by_id(card_id)

    async def save_card_flow(self, flow: CardFlow) -> None:
        record = await self._uow.flows.get_card_by_id(flow.id)
        if record is None:
            record = CardFlowState(
                chat_id=flow.chat_id,
                message_id=flow.menu_message_id,
                flow_type=flow.__class__.full_flow_type(),
                state=flow.state,
                context=flow.export_context(),
            )
            self._uow.flows.add_card_flow(record)
            await self._uow.flush()
            flow.id = record.id
            return
        record.state = flow.state
        record.context = flow.export_context()
        record.message_id = flow.menu_message_id
