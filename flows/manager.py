from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

from pydantic import TypeAdapter
from sqlalchemy.orm.exc import StaleDataError
from telegram.error import BadRequest

from ..controller.protocols import FlowManagerProtocol
from ..db.models import CardFlowState, ChatFlowState
from .flows import CardFlow, ChatFlow, FlowResult, RENDER_ID_KEY
from .registry import FlowRegistry

logger = logging.getLogger(__name__)

class FlowManager(FlowManagerProtocol):
    def __init__(self, uow, tg) -> None:
        self._uow = uow
        self._tg = tg
        self._scope = None
        # A handler can transition its own flow through the manager. Retire
        # earlier snapshots even when the database reuses the deleted ID.
        self._snapshots: dict[tuple[str, int], list[FlowResult]] = {}

    def _supersede(self, kind: str, flow_id: int) -> None:
        for result in self._snapshots.pop((kind, flow_id), []):
            result.superseded = True

    def _supersede_replaced(self, kind: str, old_id: int, replacement) -> None:
        # SQLite can reuse the deleted ID. Keep the new snapshot in that case.
        key = (kind, old_id)
        previous = self._snapshots.pop(key, [])
        for result in previous:
            if result is not replacement.result:
                result.superseded = True
        if old_id == replacement.id:
            self._snapshots[key] = [replacement.result]

    def _forget_snapshot(self, kind: str, flow) -> None:
        key = (kind, flow.id)
        remaining = [result for result in self._snapshots.get(key, []) if result is not flow.result]
        if remaining:
            self._snapshots[key] = remaining
        else:
            self._snapshots.pop(key, None)

    @asynccontextmanager
    async def _replacement_transaction(self):
        session = self._uow.session
        connection = await session.connection()
        if connection.dialect.name == "sqlite":
            # SQLite's legacy transaction mode does not BEGIN on SELECT.
            # A standalone SAVEPOINT would commit when released, escaping a
            # later rollback of the surrounding SQLAlchemy transaction.
            driver = connection.sync_connection.connection.driver_connection
            if not driver.in_transaction:
                await connection.exec_driver_sql("BEGIN")
        async with session.begin_nested():
            yield

    def bind_scope(self, scope) -> None:
        self._scope = scope

    def _scope_ctx(self):
        if self._scope is not None:
            return self._scope
        return SimpleNamespace(flows=self, tg=self._tg, uow=self._uow, services=None)

    @staticmethod
    def _normalize_context(context: dict | None) -> dict:
        if context is None:
            return {}
        # Ensure JSON-serializable values for JSON columns (datetimes, etc).
        return TypeAdapter(dict[str, Any]).dump_python(context, mode="json")

    async def has_active_chat_flow(self, chat_id: int) -> bool:
        logger.debug("Checking active chat flow (chat_id=%s)", chat_id)
        record = await self._uow.flows.get_active_chat_flow(chat_id=chat_id)
        return record is not None

    def _build_chat_flow(self, record: ChatFlowState) -> ChatFlow:
        flow_cls = FlowRegistry.get_chat_flow(record.flow_type)
        if flow_cls is None:
            logger.error("Unknown chat flow type '%s'", record.flow_type)
            raise RuntimeError(f"Unknown chat flow type '{record.flow_type}'")
        context = dict(record.context or {})
        render_id = context.pop(RENDER_ID_KEY, None)
        flow = flow_cls(
            scope=self._scope_ctx(),
            flow_id=record.id,
            chat_id=record.chat_id,
            state=record.state or "start",
            context=context,
            menu_message_id=record.active_menu_message_id,
        )
        flow.render_id = render_id
        flow.revision = record.revision
        self._snapshots.setdefault(("chat", record.id), []).append(flow.result)
        return flow

    def _build_card_flow(self, record: CardFlowState) -> CardFlow:
        flow_cls = FlowRegistry.get_card_flow(record.flow_type)
        if flow_cls is None:
            logger.error("Unknown card flow type '%s'", record.flow_type)
            raise RuntimeError(f"Unknown card flow type '{record.flow_type}'")
        context = dict(record.context or {})
        render_id = context.pop(RENDER_ID_KEY, None)
        flow = flow_cls(
            scope=self._scope_ctx(),
            flow_id=record.id,
            chat_id=record.chat_id,
            state=record.state or "start",
            context=context,
            menu_message_id=record.message_id,
        )
        flow.render_id = render_id
        flow.revision = record.revision
        self._snapshots.setdefault(("card", record.id), []).append(flow.result)
        return flow

    async def _sync_revision(self, flow, record) -> None:
        await self._uow.flush()
        flow.revision = record.revision

    async def _render_flow_menu(
        self, flow: ChatFlow | CardFlow, record: ChatFlowState | CardFlowState, *, replacing: bool = False
    ) -> int | None:
        view = await flow.get_menu()
        if flow.result.finished:
            return flow.menu_message_id
        record.state = flow.state
        record.context = flow.persisted_context()
        if view is None:
            logger.debug("No menu view to render (flow_id=%s, flow_kind=%s)", flow.id, flow.flow_kind)
            if replacing or flow.menu_message_id is not None:
                await flow._remove_menu()
            return flow.menu_message_id
        payload = flow.render_payload(view)
        record.context = flow.persisted_context()
        if flow.menu_message_id is None:
            logger.debug("Sending flow menu (flow_id=%s, chat_id=%s)", flow.id, flow.chat_id)
            return await self._tg.send_message(chat_id=flow.chat_id, content=payload)
        logger.debug(
            "Editing flow menu (flow_id=%s, chat_id=%s, message_id=%s)",
            flow.id,
            flow.chat_id,
            flow.menu_message_id,
        )
        return await self._tg.edit_message(
            chat_id=flow.chat_id,
            message_id=flow.menu_message_id,
            content=payload,
        )

    async def load_chat_flow(self, chat_id: int) -> ChatFlow | None:
        record = await self._uow.flows.get_active_chat_flow(chat_id)
        if record is None:
            logger.debug("No active chat flow found (chat_id=%s)", chat_id)
            return None
        logger.debug("Loaded active chat flow (chat_id=%s, flow_id=%s)", chat_id, record.id)
        return self._build_chat_flow(record)

    async def load_chat_flow_by_id(self, flow_id: int) -> ChatFlow | None:
        record = await self._uow.flows.get_chat_flow_by_id(flow_id)
        if record is None:
            logger.debug("Chat flow not found (flow_id=%s)", flow_id)
            return None
        logger.debug("Loaded chat flow (flow_id=%s)", flow_id)
        return self._build_chat_flow(record)

    async def start_chat_flow(
        self,
        chat_id: int,
        flow_type: type[ChatFlow],
        *,
        initial_state: str = "start",
        context: dict | None = None,
    ) -> ChatFlow:
        logger.info("Starting chat flow (chat_id=%s, flow_type=%s)", chat_id, flow_type.full_flow_type())
        existing = await self._uow.flows.get_active_chat_flow(chat_id)
        if existing:
            logger.debug("Tearing down existing chat flow (chat_id=%s, flow_id=%s)", chat_id, existing.id)
            await self._build_chat_flow(existing).teardown()
        await self._uow.flows.delete_chat_flows(chat_id)
        if existing:
            self._supersede("chat", existing.id)
        record = ChatFlowState(
            chat_id=chat_id,
            flow_type=flow_type.full_flow_type(),
            state=initial_state,
            context=self._normalize_context(context),
            active_menu_message_id=None,
        )
        self._uow.flows.add_chat_flow(record)
        await self._uow.flush()
        flow = self._build_chat_flow(record)
        flow.menu_message_id = await self._render_flow_menu(flow, record)
        record.active_menu_message_id = flow.menu_message_id
        await self._sync_revision(flow, record)
        return flow

    async def replace_chat_flow(
        self,
        chat_id: int,
        flow_type: type[ChatFlow],
        *,
        initial_state: str = "start",
        context: dict | None = None,
    ) -> ChatFlow:
        logger.info("Replacing chat flow (chat_id=%s, flow_type=%s)", chat_id, flow_type.full_flow_type())
        existing = await self._uow.flows.get_active_chat_flow(chat_id)
        active_menu_message_id = existing.active_menu_message_id if existing else None
        old_id = existing.id if existing else None
        flow = None
        try:
            async with self._replacement_transaction():
                if existing:
                    await self._uow.flows.delete_chat_flows(chat_id)
                record = ChatFlowState(
                    chat_id=chat_id,
                    flow_type=flow_type.full_flow_type(),
                    state=initial_state,
                    context=self._normalize_context(context),
                    active_menu_message_id=active_menu_message_id,
                )
                self._uow.flows.add_chat_flow(record)
                await self._uow.flush()
                flow = self._build_chat_flow(record)
                flow.menu_message_id = await self._render_flow_menu(flow, record, replacing=True)
                record.active_menu_message_id = flow.menu_message_id
                await self._sync_revision(flow, record)
        except BaseException:
            if flow is not None:
                self._forget_snapshot("chat", flow)
            raise
        if old_id is not None:
            self._supersede_replaced("chat", old_id, flow)
        return flow

    async def update_chat_flow(
        self,
        flow_id: int,
        *,
        initial_state: str | None = None,
        context: dict | None = None,
    ) -> ChatFlow:
        logger.info("Updating chat flow (flow_id=%s)", flow_id)
        record = await self._uow.flows.get_chat_flow_by_id(flow_id)
        if record is None:
            raise RuntimeError(f"Chat flow id {flow_id} not found")
        if initial_state is not None:
            record.state = initial_state
        if context is not None:
            record.context = self._normalize_context(context)
        self._supersede("chat", flow_id)
        flow = self._build_chat_flow(record)
        flow.menu_message_id = await self._render_flow_menu(flow, record)
        record.active_menu_message_id = flow.menu_message_id
        await self._sync_revision(flow, record)
        return flow

    async def clear_chat_flow(self, flow_id: int) -> None:
        logger.info("Clearing chat flow (flow_id=%s)", flow_id)
        record = await self._uow.flows.get_chat_flow_by_id(flow_id)
        if record is None:
            return
        await self._build_chat_flow(record).teardown()
        await self._uow.flows.delete_chat_flow_by_id(flow_id)
        self._supersede("chat", flow_id)

    async def save_chat_flow(self, flow: ChatFlow) -> None:
        if flow.revision is None:
            if await self._uow.flows.get_chat_flow_by_id(flow.id) is not None:
                raise StaleDataError(f"Chat flow {flow.id} has no revision")
            logger.debug("Persisting new chat flow (chat_id=%s, flow_type=%s)", flow.chat_id, flow.full_flow_type())
            record = ChatFlowState(
                chat_id=flow.chat_id,
                flow_type=flow.__class__.full_flow_type(),
                state=flow.state,
                context=flow.persisted_context(),
                active_menu_message_id=flow.menu_message_id,
            )
            self._uow.flows.add_chat_flow(record)
            await self._uow.flush()
            flow.id = record.id
            flow.revision = record.revision
            return
        logger.debug("Saving chat flow (flow_id=%s)", flow.id)
        flow.revision = await self._uow.flows.save_existing(ChatFlowState, flow.id, flow.revision, {
            "state": flow.state, "context": flow.persisted_context(),
            "active_menu_message_id": flow.menu_message_id,
        })

    async def load_card_by_message(self, chat_id: int, message_id: int) -> CardFlow | None:
        record = await self._uow.flows.get_card_by_message(chat_id, message_id)
        if record is None:
            logger.debug("Card flow not found (chat_id=%s, message_id=%s)", chat_id, message_id)
            return None
        logger.debug("Loaded card flow by message (chat_id=%s, message_id=%s)", chat_id, message_id)
        return self._build_card_flow(record)

    async def load_card_by_id(self, card_id: int) -> CardFlow | None:
        record = await self._uow.flows.get_card_by_id(card_id)
        if record is None:
            logger.debug("Card flow not found (flow_id=%s)", card_id)
            return None
        logger.debug("Loaded card flow (flow_id=%s)", card_id)
        return self._build_card_flow(record)

    async def send_card(
        self,
        chat_id: int,
        flow_type: type[CardFlow],
        *,
        initial_state: str = "start",
        context: dict | None = None,
    ) -> CardFlow:
        logger.info("Sending card flow (chat_id=%s, flow_type=%s)", chat_id, flow_type.full_flow_type())
        record = CardFlowState(
            chat_id=chat_id,
            message_id=None,
            flow_type=flow_type.full_flow_type(),
            state=initial_state,
            context=self._normalize_context(context),
        )
        self._uow.flows.add_card_flow(record)
        await self._uow.flush()

        try:
            flow = self._build_card_flow(record)
            flow.menu_message_id = await self._render_flow_menu(flow, record)
        except Exception:
            # Callers may catch construction, rendering or delivery errors and commit.
            await self._uow.flows.delete_card_by_id(record.id)
            self._supersede("card", record.id)
            await self._uow.flush()
            raise
        record.message_id = flow.menu_message_id
        await self._sync_revision(flow, record)
        return flow

    async def replace_card(
        self,
        card_id: int,
        flow_type: type[CardFlow],
        *,
        initial_state: str = "start",
        context: dict | None = None,
    ) -> CardFlow:
        logger.info("Replacing card flow (flow_id=%s, flow_type=%s)", card_id, flow_type.full_flow_type())
        existing = await self._uow.flows.get_card_by_id(card_id)
        if existing is None:
            raise RuntimeError(f"Card flow id {card_id} not found")
        message_id = existing.message_id
        chat_id = existing.chat_id
        flow = None
        try:
            async with self._replacement_transaction():
                await self._uow.flows.delete_card_by_id(card_id)
                record = CardFlowState(
                    chat_id=chat_id,
                    message_id=message_id,
                    flow_type=flow_type.full_flow_type(),
                    state=initial_state,
                    context=self._normalize_context(context),
                )
                self._uow.flows.add_card_flow(record)
                await self._uow.flush()
                flow = self._build_card_flow(record)
                flow.menu_message_id = await self._render_flow_menu(flow, record, replacing=True)
                record.message_id = flow.menu_message_id
                await self._sync_revision(flow, record)
        except BaseException:
            if flow is not None:
                self._forget_snapshot("card", flow)
            raise
        self._supersede_replaced("card", card_id, flow)
        return flow

    async def update_card(
        self,
        card_id: int,
        *,
        initial_state: str | None = None,
        context: dict | None = None,
    ) -> None:
        logger.debug("Updating card flow (flow_id=%s)", card_id)
        record = await self._uow.flows.get_card_by_id(card_id)
        if record is None:
            raise RuntimeError(f"Card flow id {card_id} not found")
        if initial_state is not None:
            record.state = initial_state
        if context is not None:
            record.context = self._normalize_context(context)
        self._supersede("card", card_id)
        flow = self._build_card_flow(record)
        flow.menu_message_id = await self._render_flow_menu(flow, record)
        record.message_id = flow.menu_message_id
        await self._sync_revision(flow, record)

    async def destroy_card(self, card_id: int) -> None:
        logger.info("Destroying card flow (flow_id=%s)", card_id)
        record = await self._uow.flows.get_card_by_id(card_id)
        if record and record.message_id is not None:
            try:
                await self._tg.delete_message(record.chat_id, record.message_id)
            except BadRequest as exc:
                if str(exc).casefold() != "message to delete not found":
                    raise
                logger.debug("Card message already deleted (flow_id=%s)", card_id)
        await self._uow.flows.delete_card_by_id(card_id)
        self._supersede("card", card_id)

    async def save_card_flow(self, flow: CardFlow) -> None:
        if flow.revision is None:
            if await self._uow.flows.get_card_by_id(flow.id) is not None:
                raise StaleDataError(f"Card flow {flow.id} has no revision")
            logger.debug("Persisting new card flow (chat_id=%s, flow_type=%s)", flow.chat_id, flow.full_flow_type())
            record = CardFlowState(
                chat_id=flow.chat_id,
                message_id=flow.menu_message_id,
                flow_type=flow.__class__.full_flow_type(),
                state=flow.state,
                context=flow.persisted_context(),
            )
            self._uow.flows.add_card_flow(record)
            await self._uow.flush()
            flow.id = record.id
            flow.revision = record.revision
            return
        logger.debug("Saving card flow (flow_id=%s)", flow.id)
        flow.revision = await self._uow.flows.save_existing(CardFlowState, flow.id, flow.revision, {
            "state": flow.state, "context": flow.persisted_context(),
            "message_id": flow.menu_message_id,
        })
