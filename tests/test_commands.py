import importlib.util
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import frankiebotkit
from frankiebotkit.handlers import handlers
from frankiebotkit.handlers import commandregistry


class CommandTests(unittest.IsolatedAsyncioTestCase):
    async def dispatch(self, text):
        bot = SimpleNamespace(username="MyBot")
        message = SimpleNamespace(chat_id=42, text=text, get_bot=Mock(return_value=bot))
        update = SimpleNamespace(message=message)
        handler = AsyncMock()
        with patch.object(handlers, "get_command_handler", return_value=lambda: handler) as lookup:
            await handlers.CommandHandler().handle(None, update)
        return lookup, handler.handle_command, update

    async def test_other_bots_command_is_ignored(self):
        lookup, handle, _ = await self.dispatch("/start@OtherBot arg")
        lookup.assert_not_called()
        handle.assert_not_awaited()

    async def test_recipient_is_case_insensitive_and_arguments_split_on_whitespace(self):
        lookup, handle, update = await self.dispatch("/start@mYbOt\nfirst\tsecond  third ")
        lookup.assert_called_once_with("start")
        handle.assert_awaited_once_with(None, update, ["first", "second", "third"])

    async def test_unaddressed_command_needs_no_bot_lookup(self):
        lookup, handle, update = await self.dispatch("/start arg@host")
        update.message.get_bot.assert_not_called()
        lookup.assert_called_once_with("start")
        handle.assert_awaited_once_with(None, update, ["arg@host"])

    async def test_command_names_are_case_insensitive(self):
        handler = AsyncMock()

        class Start:
            pass

        with patch.dict(commandregistry._command_registry, {}, clear=True):
            commandregistry.command_handler("StArT")(Start)
            self.assertIs(commandregistry.get_command_handler("start"), Start)
            with patch.object(handlers, "construct_registered", return_value=handler) as construct:
                for text in ("/START@MyBot first", "/START first"):
                    message = SimpleNamespace(chat_id=42, text=text, get_bot=lambda: SimpleNamespace(username="MyBot"))
                    update = SimpleNamespace(message=message)
                    await handlers.CommandHandler().handle(None, update)
                    construct.assert_called_with(Start, (), (None,))
                    handler.handle_command.assert_awaited_with(None, update, ["first"])

    async def test_registration_rejects_case_insensitive_collisions(self):
        class First:
            pass

        class Second:
            pass

        with patch.dict(commandregistry._command_registry, {}, clear=True):
            commandregistry.command_handler("start")(First)
            commandregistry.command_handler("START")(First)
            with self.assertRaises(RuntimeError):
                commandregistry.command_handler("START")(Second)


class VendoredImportTests(unittest.TestCase):
    def test_default_factory_uses_vendored_flow_registry(self):
        spec = importlib.util.spec_from_file_location("vendored_bot", frankiebotkit.__file__)
        package = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"vendored_bot": package}):
            spec.loader.exec_module(package)
            manager = importlib.import_module("vendored_bot.flows.manager")
            flows = package.default_flow_ops_factory(uow=object(), tg=object())
            self.assertIsInstance(flows, manager.FlowManager)
