import json
import unittest
from unittest.mock import patch

from pydantic import AliasChoices, AliasPath, BaseModel, ConfigDict, Field, ValidationError

from frankiebotkit.db.registry import RepoRegistry
from frankiebotkit.db import uow
from frankiebotkit.flows.flows import BaseFlow
from frankiebotkit.jobs.handlers import JobHandler
from frankiebotkit.services.registry import ServiceRegistry
from frankiebotkit.services import factory
from frankiebotkit.flows.flows import RENDER_ID_KEY


class Recipient(BaseModel):
    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)

    recipient: int = Field(alias="recipientId", default=42)
    required: str = Field(validation_alias=AliasChoices("externalName", "otherName"),
                          serialization_alias="displayName")
    nested: "Nested"


class Nested(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: int = Field(validation_alias=AliasPath("data", "value"), serialization_alias="outValue")


Recipient.model_rebuild()


class RecipientFlow(BaseFlow[Recipient]):
    context_model = Recipient


class RecipientJob(JobHandler[Recipient]):
    payload_model = Recipient


class ExtensionPersistenceTests(unittest.TestCase):
    def test_flow_and_job_round_trip_aliases_and_legacy_names(self):
        source = {"recipientId": 99, "externalName": "required", "nested": {"data": {"value": 7}}}
        legacy = {"recipient": 99, "required": "required", "nested": {"value": 7}}

        def flow(data):
            return RecipientFlow(scope=None, flow_id=1, chat_id=2, state="start",
                                 context=data, menu_message_id=None)

        def job(data):
            return RecipientJob(scope=None, job_id=1, schedule="daily", timezone="UTC", payload=data)

        for make, extract, dump in (
            (flow, lambda item: item.context, lambda item: item.export_context()),
            (job, lambda item: item.payload, lambda item: item.export_payload()),
        ):
            for initial in (source, legacy):
                with self.subTest(make=make, initial=initial):
                    item = make(initial)
                    stored = json.loads(json.dumps(dump(item)))
                    self.assertEqual(stored, legacy)
                    restored = extract(make(stored))
                    self.assertEqual((restored.recipient, restored.required, restored.nested.value),
                                     (99, "required", 7))
            with self.assertRaises(ValidationError):
                make({**source, "unexpected": True})
            with self.assertRaises(ValidationError):
                make({"recipientId": "invalid", "externalName": "required", "nested": {"value": 7}})

    def test_untyped_job_payload_is_independent(self):
        source = {"nested": {"value": 1}}
        job = JobHandler(scope=None, job_id=1, schedule="daily", timezone="UTC", payload=source)
        job.payload["nested"]["value"] = 2
        self.assertEqual(source["nested"]["value"], 1)
        self.assertEqual(job.export_payload(), {"nested": {"value": 2}})

    def test_older_pydantic_alias_conversion(self):
        stored = {"recipient": 99, "required": "required", "nested": {"value": 7}}
        with patch("frankiebotkit.model_persistence._HAS_BY_NAME", False):
            job = RecipientJob(scope=None, job_id=1, schedule="daily", timezone="UTC", payload=stored)
        self.assertEqual((job.payload.recipient, job.payload.required, job.payload.nested.value),
                         (99, "required", 7))
        self.assertEqual(stored["nested"], {"value": 7})

    def test_reserved_flow_key_is_rejected(self):
        class ExtraContext(BaseModel):
            model_config = ConfigDict(extra="allow")

        class ExtraFlow(BaseFlow[ExtraContext]):
            context_model = ExtraContext

        flow = ExtraFlow(scope=None, flow_id=1, chat_id=2, state="start",
                         context={RENDER_ID_KEY: "user data"}, menu_message_id=None)
        with self.assertRaisesRegex(ValueError, "reserved key"):
            flow.persisted_context()


class RegistryCollisionTests(unittest.TestCase):
    def test_rejects_reserved_names_without_changing_registry(self):
        for registry, reserved in (
            (RepoRegistry(), ("session", "commit", "rollback", "flush", "__dict__", "__str__")),
            (ServiceRegistry(), ("_uow", "__dict__", "__str__")),
        ):
            with self.subTest(registry=type(registry).__name__):
                registry.register("custom_name", object)
                for name in reserved:
                    with self.assertRaisesRegex(ValueError, name):
                        registry.register(name, str)
                self.assertEqual(dict(registry.items()), {"custom_name": object})

    def test_wrappers_reject_existing_framework_attributes_before_construction(self):
        calls = []

        class Custom:
            def __init__(self, context):
                calls.append(context)

        class ExtendedUow(uow.UnitOfWork):
            def extension_method(self):
                pass

        class ExtendedServices(factory.Services):
            def extension_method(self):
                pass

        for registry, wrapper in ((uow.repo_registry, ExtendedUow),
                                  (factory.service_registry, ExtendedServices)):
            with self.subTest(wrapper=wrapper), patch.object(
                registry, "_registry", {"custom_name": Custom, "extension_method": Custom}
            ):
                with self.assertRaisesRegex(ValueError, "extension_method"):
                    wrapper(object())
                self.assertEqual(calls, [])
