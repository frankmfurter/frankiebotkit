import importlib.util
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from frankiebotkit import AppHooks, ScopeFactory
from frankiebotkit import logging_config


class EmbeddedScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_services_factory_calling_conventions(self):
        uow = SimpleNamespace(commit=AsyncMock(), rollback=AsyncMock())
        services = object()

        def positional(unit_of_work, /):
            self.assertIs(unit_of_work, uow)
            return services

        def keyword_only(*, uow):
            self.assertIs(uow, expected_uow)
            return services

        def keywords(**kwargs):
            self.assertEqual(kwargs, {"uow": expected_uow})
            return services

        expected_uow = uow
        for factory in (positional, lambda unit_of_work: services, keyword_only, keywords):
            with self.subTest(factory=factory):
                db = AsyncMock()
                hooks = AppHooks(bot=object(), uow_factory=lambda db: uow,
                                 services_factory=factory, flow_ops_factory=lambda **kw: object())
                scope_factory = ScopeFactory(AsyncMock(return_value=db), hooks)
                scope = await scope_factory.open()
                self.assertIs(scope.services, services)
                await scope_factory.close_ok(scope)
                db.close.assert_awaited_once()
        self.assertEqual(uow.commit.await_count, 4)

    async def test_internal_typeerror_is_not_retried_and_closes_session(self):
        calls = []

        def broken(unit_of_work):
            calls.append(unit_of_work)
            raise TypeError("factory failed internally")

        db = AsyncMock()
        uow = object()
        hooks = AppHooks(bot=object(), uow_factory=lambda db: uow, services_factory=broken)
        factory = ScopeFactory(AsyncMock(return_value=db), hooks)
        with self.assertRaisesRegex(TypeError, "factory failed internally"):
            await factory.open()
        self.assertEqual(calls, [uow])
        db.close.assert_awaited_once()


class EmbeddedLoggingTests(unittest.TestCase):
    def test_default_and_explicit_logger_names(self):
        spec = importlib.util.spec_from_file_location(
            "host.frankiebotkit.logging_config", logging_config.__file__
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        target = logging.getLogger("host.frankiebotkit")
        explicit = logging.getLogger("host.custom")
        sibling = logging.getLogger("host.other")
        saved = [(logger, logger.level, logger.propagate, logger.handlers[:])
                 for logger in (target, explicit, sibling)]
        records = []

        class Capture(logging.Handler):
            def emit(self, record):
                records.append(record.name)

        handler = Capture()
        try:
            sibling.addHandler(logging.NullHandler())
            sibling.propagate = False
            self.assertIs(module.configure_logging(handler=handler), target)
            self.assertIs(module.configure_logging(logger_name="host.custom", handler=handler), explicit)
            logging.getLogger("host.frankiebotkit.child").warning("included")
            sibling.warning("excluded")
            self.assertEqual(records, ["host.frankiebotkit.child"])
        finally:
            for logger, level, propagate, handlers in saved:
                logger.handlers[:] = handlers
                logger.setLevel(level)
                logger.propagate = propagate
            handler.close()
