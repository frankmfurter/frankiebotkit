import unittest
from types import SimpleNamespace
from unittest.mock import patch

from frankiebotkit.constructors import construct_registered
from frankiebotkit.db import uow
from frankiebotkit.handlers import handlers
from frankiebotkit.services import factory


class ConstructorTests(unittest.TestCase):
    def test_selects_first_compatible_signature(self):
        class Optional:
            def __init__(self, value=None):
                self.value = value

        value = object()
        self.assertIs(construct_registered(Optional, (value,), ()).value, value)
        self.assertIsNone(construct_registered(Optional, (), (value,)).value)

    def test_service_and_repo_support_both_signatures(self):
        class WithContext:
            def __init__(self, context):
                self.context = context

        class WithoutContext:
            pass

        registrations = {"with_context": WithContext, "without_context": WithoutContext}
        context = object()
        for registry, wrapper in (
            (factory.service_registry, factory.Services),
            (uow.repo_registry, uow.UnitOfWork),
        ):
            with self.subTest(wrapper=wrapper), patch.object(registry, "_registry", registrations):
                result = wrapper(context)
                self.assertIs(result.with_context.context, context)
                self.assertIsInstance(result.without_context, WithoutContext)

    def test_service_and_repo_propagate_internal_typeerror_once(self):
        calls = []

        class Broken:
            def __init__(self, context=None):
                calls.append(context)
                raise TypeError("inside constructor")

        context = object()
        for registry, wrapper in (
            (factory.service_registry, factory.Services),
            (uow.repo_registry, uow.UnitOfWork),
        ):
            calls.clear()
            with self.subTest(wrapper=wrapper), patch.object(registry, "_registry", {"broken": Broken}):
                with self.assertRaisesRegex(TypeError, "inside constructor"):
                    wrapper(context)
                self.assertEqual(calls, [context])

    def test_unsupported_signature_never_called(self):
        calls = []

        class NeedsTwo:
            def __init__(self, first, second):
                calls.append(first)

        with self.assertRaisesRegex(TypeError, "No supported constructor signature"):
            construct_registered(NeedsTwo, (object(),), ())
        self.assertEqual(calls, [])


class CommandConstructorTests(unittest.IsolatedAsyncioTestCase):
    async def dispatch(self, command, scope):
        update = SimpleNamespace(message=SimpleNamespace(text="/test arg", chat_id=1))
        with patch.object(handlers, "get_command_handler", return_value=command):
            await handlers.CommandHandler().handle(scope, update)
        return update

    async def test_command_supports_scope_and_no_arguments(self):
        calls = []

        class WithScope:
            def __init__(self, scope):
                self.scope = scope

            async def handle_command(self, scope, update, args):
                calls.append((self.scope, scope, args))

        class WithoutScope:
            async def handle_command(self, scope, update, args):
                calls.append((None, scope, args))

        scope = object()
        await self.dispatch(WithScope, scope)
        await self.dispatch(WithoutScope, scope)
        self.assertEqual(calls, [(scope, scope, ["arg"]), (None, scope, ["arg"])])

    async def test_command_internal_typeerror_propagates_without_retry(self):
        calls = []

        class Broken:
            def __init__(self, scope=None):
                calls.append(scope)
                raise TypeError("inside command")

        with self.assertRaisesRegex(TypeError, "inside command"):
            await self.dispatch(Broken, object())
        self.assertEqual(calls, [None])
