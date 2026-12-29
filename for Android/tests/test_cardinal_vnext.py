"""Cardinal vNext 2.4 regression tests: neutral mode, prompt latency, profiles, approvals, QVAC.

Standard-library unittest so it runs in both the lightweight checks job and the full Android job.
"""

from __future__ import annotations

import asyncio
import importlib.abc
import importlib.machinery
import importlib.util
import inspect
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ANDROID_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = ANDROID_DIR.parent
for path in (ANDROID_DIR, REPO_DIR / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))


class _Dummy:
    def __init__(self, *args, **kwargs):
        pass

    def __call__(self, *args, **kwargs):
        return self

    def __getattr__(self, name):
        return _Dummy()

    def __iter__(self):
        return iter(())

    def __mro_entries__(self, bases):
        return (object,)


class _StubLoader(importlib.abc.Loader):
    def create_module(self, spec):
        module = types.ModuleType(spec.name)
        module.__path__ = []
        module.__package__ = spec.name

        def get_attribute(name):
            if name.startswith("__") and name.endswith("__"):
                raise AttributeError(name)
            return type(name, (_Dummy,), {})

        module.__getattr__ = get_attribute
        return module

    def exec_module(self, module):
        pass


class _StubFinder(importlib.abc.MetaPathFinder):
    def __init__(self, roots: set[str]):
        self.roots = roots

    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in self.roots:
            return importlib.machinery.ModuleSpec(fullname, _StubLoader(), is_package=True)
        return None


optional = {"jsonschema", "websockets", "pypdf", "cryptography", "httpx", "tomli_w", "PIL"}
missing = {name for name in optional if importlib.util.find_spec(name) is None}
if missing and not any(isinstance(finder, _StubFinder) for finder in sys.meta_path):
    sys.meta_path.insert(0, _StubFinder(missing))

from agent_workspace.application import prompt_context  # noqa: E402
from agent_workspace.application.service import ApplicationService  # noqa: E402
from agent_workspace.config import ProviderConfig, ProviderProtocol, self_hosted_endpoint  # noqa: E402
from agent_workspace.core.models import (  # noqa: E402
    Autonomy,
    Mode,
    capabilities_for_mode,
)
from agent_workspace.core.prompt_assembly import (  # noqa: E402
    PromptAssembler,
    PromptContext,
    PromptSection,
)
from agent_workspace.core.session import Session  # noqa: E402
from agent_workspace.providers.factory import create_provider  # noqa: E402
from agent_workspace.providers.qvac import QVACProvider  # noqa: E402
from agent_workspace.settings import BUILTIN_PROVIDER_PROFILES  # noqa: E402
from agent_workspace.core.events import Event  # noqa: E402
import android_adapter.local_context as local_context  # noqa: E402
import mobile_gateway  # noqa: E402
import mobile_memory  # noqa: E402
import mobile_profile  # noqa: E402
import mobile_prompt_cache  # noqa: E402
from mobile_approval import MobileApprovalBroker, approval_risk  # noqa: E402
from mobile_management import MobileManagement  # noqa: E402


class GeneralModeTests(unittest.TestCase):
    def test_general_is_the_neutral_default(self):
        self.assertEqual(Mode("general"), Mode.GENERAL)
        self.assertEqual(Session(workspace="workspace").mode, Mode.GENERAL)
        self.assertEqual(capabilities_for_mode(Mode.GENERAL), capabilities_for_mode(Mode.CODING))
        default = inspect.signature(ApplicationService.create_session).parameters["mode"].default
        self.assertEqual(default, Mode.GENERAL)
        message = local_context._system_message(Mode.GENERAL, "", Autonomy.WORKSPACE)
        self.assertIn("Answer directly", message.content)

    def test_legacy_modes_remain_available(self):
        self.assertEqual(Session(workspace="workspace", mode=Mode.CODING).mode, Mode.CODING)
        self.assertEqual(Mode.CODING.value, "coding")
        self.assertEqual(Mode.TASK.value, "task")

    def test_mobile_gateway_creates_general_sessions(self):
        captured = {}
        runtime = types.SimpleNamespace(
            service=types.SimpleNamespace(
                _execution_workspace="/tmp/workspace",
                _execution_autonomy=Autonomy.WORKSPACE,
            )
        )

        def create_session(workspace, *, mode=None, autonomy=None, title=""):
            captured["mode"] = mode
            captured["title"] = title
            return types.SimpleNamespace(mode=mode or Mode.GENERAL, id="s1", title=title)

        runtime.service.create_session = create_session
        gateway = object.__new__(mobile_gateway.MobileGateway)
        gateway.runtime = runtime
        with mock.patch.object(
            mobile_gateway.MobileGateway, "scoped_runtime", return_value=runtime
        ), mock.patch.object(
            mobile_gateway.MobileGateway,
            "_session_document",
            side_effect=lambda session: {"id": "s1", "mode": session.mode.value},
        ):
            document = gateway.create_session("Hello")
        self.assertEqual(captured["mode"], Mode.GENERAL)
        self.assertEqual(captured["title"], "Hello")
        self.assertEqual(document["mode"], "general")


class PromptLatencyTests(unittest.TestCase):
    def test_prompt_assember_renders_each_section_and_context_once(self):
        calls = {"sections": 0, "contexts": 0}

        def section_text(_context):
            calls["sections"] += 1
            return f"section-{calls['sections']}"

        def context_text(_context):
            calls["contexts"] += 1
            return f"context-{calls['contexts']}"

        assembler = PromptAssembler(
            sections=[
                PromptSection("first", 1, section_text),
                PromptSection("blank", 2, "   "),
                PromptSection("second", 3, "plain"),
            ],
            contexts=[PromptContext("dynamic", 1, context_text)],
        )
        assembled = assembler.assemble({})
        self.assertEqual(calls, {"sections": 1, "contexts": 1})
        self.assertEqual(assembled.text, "section-1\n\nplain")
        self.assertEqual(assembled.context_text, "context-1")

    def test_workspace_prompt_context_is_cached_then_invalidated(self):
        prompt_context.clear_workspace_prompt_context_cache()
        fake = mock.Mock(return_value="instructions")
        with mock.patch.object(
            prompt_context, "_resolve_workspace_prompt_context_uncached", fake
        ):
            first = prompt_context.resolve_workspace_prompt_context("/tmp/workspace")
            second = prompt_context.resolve_workspace_prompt_context("/tmp/workspace")
            other = prompt_context.resolve_workspace_prompt_context(
                "/tmp/workspace", custom_system_suffix="extra"
            )
            self.assertEqual(first, "instructions")
            self.assertEqual(second, "instructions")
            self.assertEqual(other, "instructions")
            self.assertEqual(fake.call_count, 2)
        prompt_context.clear_workspace_prompt_context_cache()
        with mock.patch.object(
            prompt_context, "_resolve_workspace_prompt_context_uncached", fake
        ):
            prompt_context.resolve_workspace_prompt_context("/tmp/workspace")
            self.assertEqual(fake.call_count, 3)
        prompt_context.clear_workspace_prompt_context_cache()

    def test_prompt_cache_announces_profile_updates_and_removal(self):
        with tempfile.TemporaryDirectory() as temporary:
            prompts = mobile_prompt_cache.FrozenPrompts(Path(temporary))
            base = "base guidance"
            sections = {
                "date": "Today",
                "environment": "Linux",
                "session": "",
                "profile": "# User profile\nPreferred name: Alex.",
                "memory": "",
                "knowledge": "",
                "skills": "",
                "elder": "",
            }
            prompt, notes = prompts.prepare("session-1", base, sections, new_turn=True)
            self.assertIn("# User profile", prompt)
            self.assertEqual(notes, ())
            sections["profile"] = "# User profile\nPreferred name: Sam."
            prompt, notes = prompts.prepare("session-1", base, sections, new_turn=True)
            self.assertTrue(any("profile preferences" in note for note in notes))
            sections["profile"] = ""
            _, notes = prompts.prepare("session-1", base, sections, new_turn=True)
            self.assertTrue(any("disregard the user profile" in note for note in notes))


class ProfileStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.store = mobile_profile.ProfileStore(self.root)

    def tearDown(self):
        self.temporary.cleanup()

    def test_default_profile_is_local_and_private(self):
        snapshot = self.store.snapshot()
        self.assertEqual(snapshot["storage"], "local")
        self.assertEqual(snapshot["path"], "profile/profile-v1.json")
        self.assertEqual(snapshot["active_id"], "default")
        self.assertFalse(snapshot["active"]["privacy"]["include_in_prompts"])
        self.assertEqual(self.store.prompt_suffix(), "")
        self.assertTrue((self.root / "profile").exists() is False)  # reading does not write

    def test_profiles_crud_consent_and_validation(self):
        created = self.store.create(
            {
                "name": "Work",
                "display_name": "Alex",
                "role": "Designer",
                "bio": "Builds calm tools.",
                "avatar": {"kind": "preset", "preset": "ocean"},
                "preferences": {"response_style": "concise", "tone": "friendly"},
                "privacy": {"include_in_prompts": True},
            }
        )
        work = next(item for item in created["profiles"] if item["name"] == "Work")
        self.assertEqual(work["avatar"]["preset"], "ocean")
        # Snapshot reads must not bump updated_at.
        first_seen = self.store.snapshot()
        first_stamp = next(item for item in first_seen["profiles"] if item["id"] == work["id"])["updated_at"]
        second_seen = self.store.snapshot()
        second_stamp = next(item for item in second_seen["profiles"] if item["id"] == work["id"])["updated_at"]
        self.assertEqual(first_stamp, second_stamp)

        self.store.set_active({"id": work["id"]})
        suffix = self.store.prompt_suffix()
        self.assertIn("Preferred name: Alex.", suffix)
        self.assertIn("Role or context: Designer.", suffix)
        self.assertIn("style=concise, tone=friendly", suffix)
        self.store.update(
            {
                "id": work["id"],
                "privacy": {"include_in_prompts": True, "local_only": True},
                "preferences": {"response_style": "detailed", "tone": "neutral", "language": "zh"},
            }
        )
        self.assertEqual(self.store.prompt_suffix(), "")
        self.store.update({"id": work["id"], "privacy": {"include_in_prompts": True, "local_only": False}})
        self.assertIn("style=detailed", self.store.prompt_suffix())

        with self.assertRaises(ValueError):
            self.store.create({"name": "Work"})
        with self.assertRaises(ValueError):
            self.store.update({"id": work["id"], "avatar": {"kind": "image", "image": "https://x"}})
        with self.assertRaises(ValueError):
            self.store.update({"id": work["id"], "privacy": {"local_only": "yes"}})
        with self.assertRaises(KeyError):
            self.store.set_active({"id": "missing"})
        remaining = self.store.delete({"id": work["id"]})
        self.assertEqual(remaining["active_id"], "default")
        with self.assertRaises(ValueError):
            self.store.delete({"id": "default"})

    def test_memory_scope_follows_active_profile_privacy(self):
        self.assertEqual(self.store.memory_scope(), "default")
        created = self.store.create(
            {"name": "Work", "privacy": {"profile_scoped_memory": True}}
        )
        work = next(item for item in created["profiles"] if item["name"] == "Work")
        self.store.set_active({"id": work["id"]})
        self.assertEqual(self.store.memory_scope(), work["id"])
        self.store.update(
            {"id": work["id"], "privacy": {"profile_scoped_memory": False}}
        )
        self.assertIsNone(self.store.memory_scope())


class MemoryScopeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.profiles = mobile_profile.ProfileStore(self.root)
        self.memory = mobile_memory.MobileMemoryStore(self.root / "mobile-memory.json")

    def tearDown(self):
        self.temporary.cleanup()

    def test_memories_are_separated_per_profile_when_enabled(self):
        first = self.memory.add("Likes green tea")
        self.assertEqual(first["profile_id"], "default")
        created = self.profiles.create({"name": "Work"})
        work = next(item for item in created["profiles"] if item["name"] == "Work")
        self.profiles.set_active({"id": work["id"]})
        self.assertEqual(self.memory.snapshot()["items"], [])
        second = self.memory.add("Works with a design team")
        self.assertEqual(second["profile_id"], work["id"])
        ids = [item["id"] for item in self.memory.snapshot()["items"]]
        self.assertEqual(ids, [second["id"]])
        with self.assertRaises(KeyError):
            self.memory.delete(first["id"])
        # Another profile may keep the same fact without colliding with the first profile.
        same = self.memory.add("Likes green tea")
        self.assertEqual(same["profile_id"], work["id"])
        self.assertNotEqual(same["id"], first["id"])

        self.profiles.set_active({"id": "default"})
        ids = [item["id"] for item in self.memory.snapshot()["items"]]
        self.assertEqual(ids, [first["id"]])

        # Turning scoping off shares all notes; a note saved while shared stays shared.
        self.profiles.update({"id": "default", "privacy": {"profile_scoped_memory": False}})
        self.assertEqual(len(self.memory.snapshot()["items"]), 3)
        shared = self.memory.add("Prefers morning meetings")
        self.assertEqual(shared["profile_id"], "")
        self.profiles.set_active({"id": work["id"]})
        self.profiles.update({"id": work["id"], "privacy": {"profile_scoped_memory": True}})
        visible = {item["id"] for item in self.memory.snapshot()["items"]}
        self.assertIn(second["id"], visible)
        self.assertIn(same["id"], visible)
        self.assertIn(shared["id"], visible)
        self.assertNotIn(first["id"], visible)


class ApprovalRiskTests(unittest.TestCase):
    def test_risk_metadata_matches_tool_danger(self):
        high = approval_risk("delete_path", {"path": "notes.txt"})["risk"]
        self.assertEqual(high["level"], "high")
        self.assertFalse(high["undo"])
        self.assertEqual(high["preview"], "notes.txt")
        self.assertEqual(high["scopes"], ["once", "task"])

        memory = approval_risk("memory_write", {"content": "x"})["risk"]
        self.assertEqual(memory["level"], "high")
        self.assertTrue(memory["undo"])

        read = approval_risk("read_file", {"path": "README.md"})["risk"]
        self.assertEqual(read["level"], "low")
        self.assertIn("session", read["scopes"])

        fetch = approval_risk("web_fetch", {"url": "https://example.test"})["risk"]
        self.assertEqual(fetch["level"], "medium")
        self.assertEqual(fetch["preview"], "https://example.test")

    def test_broker_records_requested_and_resolved_events(self):
        class Store:
            def __init__(self):
                self.events = []

            def append(self, event):
                self.events.append(event)

        store = Store()

        async def scenario():
            broker = MobileApprovalBroker(store)
            broker.set_active_task("task-1", "session-1")
            pending = asyncio.create_task(
                broker.request_tool("delete_path", {"path": "old.txt"})
            )
            await asyncio.sleep(0)
            requests = broker.pending("task-1")
            self.assertEqual(len(requests), 1)
            details = requests[0]["details"]
            self.assertEqual(details["risk"]["level"], "high")
            self.assertEqual(details["tool"], "delete_path")
            broker.resolve(requests[0]["request_id"], True, "once")
            decision = await pending
            self.assertTrue(decision.allowed)
            self.assertEqual(decision.scope, "once")

        asyncio.run(scenario())
        self.assertEqual(
            [event.type for event in store.events],
            ["approval.requested", "approval.resolved"],
        )
        requested = store.events[0].data["details"]["risk"]
        self.assertEqual(requested["level"], "high")
        self.assertEqual(requested["scopes"], ["once", "task"])


class ManagementRouteTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.data = Path(self.temporary.name)
        self.management = object.__new__(MobileManagement)
        self.management.data = self.data

    def tearDown(self):
        self.temporary.cleanup()

    def test_profile_routes_round_trip(self):
        async def scenario():
            status, snapshot = await self.management.get("/mobile/profiles", {})
            self.assertEqual(status, 200)
            self.assertEqual(snapshot["active_id"], "default")
            status, created = await self.management.post(
                "/mobile/profiles/create", {"name": "Personal Two"}
            )
            self.assertEqual(status, 201)
            created_id = next(
                item["id"] for item in created["profiles"] if item["name"] == "Personal Two"
            )
            status, active = await self.management.post(
                "/mobile/profiles/active", {"id": created_id}
            )
            self.assertEqual(status, 200)
            self.assertEqual(active["active_id"], created_id)
            status, updated = await self.management.post(
                "/mobile/profiles/update",
                {"id": created_id, "display_name": "Jo"},
            )
            self.assertEqual(status, 200)
            self.assertEqual(updated["active"]["display_name"], "Jo")
            status, removed = await self.management.post(
                "/mobile/profiles/delete", {"id": created_id}
            )
            self.assertEqual(status, 200)
            self.assertEqual(removed["active_id"], "default")

        asyncio.run(scenario())

    def test_approval_audit_returns_newest_events(self):
        session = types.SimpleNamespace(id="session-1")
        older = Event(
            session_id="session-1",
            type="approval.resolved",
            data={"request_id": "r1", "allowed": True},
            created_at="2026-01-01T00:00:00+00:00",
        )
        newer = Event(
            session_id="session-1",
            type="approval.requested",
            data={"request_id": "r2", "details": {"tool": "write_file"}},
            created_at="2026-01-02T00:00:00+00:00",
        )
        ignored = Event(
            session_id="session-1",
            type="message.created",
            data={},
            created_at="2026-01-03T00:00:00+00:00",
        )
        store = types.SimpleNamespace(
            list_sessions=lambda limit=500: [session],
            list_events=lambda session_id: [older, ignored, newer],
        )
        self.management.runtime = types.SimpleNamespace(store=store)

        async def scenario():
            return await self.management.get("/mobile/approvals/audit", {"limit": ["10"]})

        status, audit = asyncio.run(scenario())
        self.assertEqual(status, 200)
        self.assertEqual([event["id"] for event in audit["events"]], [newer.id, older.id])
        self.assertEqual(audit["events"][0]["type"], "approval.requested")
        self.assertEqual(audit["events"][0]["session_id"], "session-1")


class QvacProviderTests(unittest.TestCase):
    def test_qvac_is_an_optional_local_openai_compatible_provider(self):
        self.assertEqual(ProviderProtocol.QVAC.value, "qvac")
        self.assertTrue(self_hosted_endpoint("http://127.0.0.1:11435/v1", ProviderProtocol.QVAC))
        profile = next(item for item in BUILTIN_PROVIDER_PROFILES if item.id == "qvac")
        self.assertEqual(profile.protocol, ProviderProtocol.QVAC)
        self.assertEqual(profile.base_url, "http://127.0.0.1:11435/v1")
        self.assertEqual(profile.model, "")
        config = ProviderConfig(
            id="qvac-local",
            base_url="http://127.0.0.1:11435/v1",
            model="local-model",
            protocol=ProviderProtocol.QVAC,
        )
        provider = create_provider(config, timeout=1.0)
        self.assertIsInstance(provider, QVACProvider)


if __name__ == "__main__":
    unittest.main()
