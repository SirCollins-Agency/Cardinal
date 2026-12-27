"""Per-session Charter/Brief/Outcome context and prompt injection tests."""

from __future__ import annotations

import importlib.abc
import importlib.machinery
import importlib.util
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

import mobile_prompt_cache  # noqa: E402
import mobile_protocol  # noqa: E402
import mobile_session_meta  # noqa: E402


class SessionContextStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.data = Path(self.temporary.name)
        self.environment = mock.patch.dict(
            os.environ, {"AGENT_WORKSPACE_DATA_DIR": str(self.data)}
        )
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.temporary.cleanup()

    def test_context_defaults_to_off_and_only_injects_with_consent(self):
        mobile_session_meta.set_context(
            "session-1",
            consent=False,
            charter="Be concise.",
            brief="Plan a trip to Kyoto.",
            outcome="A five-day itinerary.",
        )
        self.assertEqual(mobile_session_meta.context_section("session-1"), "")
        entry = mobile_session_meta.context_for("session-1")
        self.assertIsNotNone(entry)
        self.assertFalse(entry["consent"])
        self.assertEqual(entry["brief"], "Plan a trip to Kyoto.")

        mobile_session_meta.set_context(
            "session-1",
            consent=True,
            charter="Be concise.",
            brief="Plan a trip to Kyoto.",
            outcome="A five-day itinerary.",
        )
        section = mobile_session_meta.context_section("session-1")
        self.assertIn("Charter:\nBe concise.", section)
        self.assertIn("Brief:\nPlan a trip to Kyoto.", section)
        self.assertIn("Expected outcome:\nA five-day itinerary.", section)
        self.assertEqual(mobile_session_meta.context_section("other-session"), "")

        # Consent can be withdrawn without losing the editable text.
        mobile_session_meta.set_context(
            "session-1",
            consent=False,
            charter="Be concise.",
            brief="Plan a trip to Kyoto.",
            outcome="A five-day itinerary.",
        )
        self.assertEqual(mobile_session_meta.context_section("session-1"), "")
        self.assertEqual(mobile_session_meta.context_for("session-1")["brief"], "Plan a trip to Kyoto.")

    def test_context_validation_trims_fields_and_rejects_bad_input(self):
        records = mobile_session_meta.set_context(
            "session-2",
            consent=True,
            charter="  Stay kind.  ",
            brief="",
            outcome=None,
        )
        entry = records["context"]["session-2"]
        self.assertEqual(entry["charter"], "Stay kind.")
        self.assertEqual(entry["brief"], "")
        self.assertEqual(entry["outcome"], "")
        self.assertIsNotNone(entry["created_at"])
        self.assertIsNotNone(entry["consented_at"])

        with self.assertRaises(ValueError):
            mobile_session_meta.set_context("session-2", consent="yes")
        with self.assertRaises(ValueError):
            mobile_session_meta.set_context("session-2", consent=True, brief=123)
        with self.assertRaises(ValueError):
            mobile_session_meta.set_context(
                "session-2",
                consent=True,
                brief="x" * (mobile_session_meta.MAX_CONTEXT_FIELD_CHARS + 1),
            )
        with self.assertRaises(ValueError):
            mobile_session_meta.set_context("", consent=True)

        # Empty fields with consent off do not keep an entry around.
        snapshot = mobile_session_meta.set_context("session-2", consent=False)
        self.assertNotIn("session-2", snapshot["context"])
        self.assertIsNone(mobile_session_meta.context_for("session-2"))

    def test_mapping_form_clear_and_forget(self):
        snapshot = mobile_session_meta.set_context(
            "session-3",
            {"consent": True, "charter": "Use tables.", "brief": "Budget", "outcome": "Sheet"},
        )
        self.assertTrue(snapshot["context"]["session-3"]["consent"])
        self.assertEqual(mobile_session_meta.context_for("session-3")["brief"], "Budget")

        cleared = mobile_session_meta.clear_context("session-3")
        self.assertNotIn("session-3", cleared["context"])
        self.assertIsNone(mobile_session_meta.context_for("session-3"))

        mobile_session_meta.set_context("session-3", consent=True, brief="Keep me")
        mobile_session_meta.set_tags("session-3", ["work"])
        mobile_session_meta.set_pinned("session-3", True)
        mobile_session_meta.forget({"session-3"})
        snapshot = mobile_session_meta.snapshot()
        self.assertNotIn("session-3", snapshot["context"])
        self.assertNotIn("session-3", snapshot["tags"])
        self.assertNotIn("session-3", snapshot["pinned"])

    def test_prompt_cache_adds_replaces_and_clears_session_section_notes(self):
        sections = {
            "date": "Today is Monday.",
            "environment": "Environment v1",
            "session": "",
            "memory": "Memory v1",
            "knowledge": "",
            "skills": "",
            "elder": "",
        }
        prompt = mobile_prompt_cache.assemble("Base guidance", sections)
        self.assertIn("Base guidance", prompt)
        self.assertLess(prompt.index("Environment v1"), prompt.index("Memory v1"))
        self.assertLess(prompt.index("Environment v1"), prompt.index("Language:"))

        cache = mobile_prompt_cache.FrozenPrompts(self.data / "cache")
        frozen, notes = cache.prepare("session-a", "Base guidance", sections, new_turn=True)
        self.assertEqual(notes, ())
        self.assertNotIn("Charter:", frozen)

        sections["session"] = "Charter:\nBe direct."
        prompt, notes = cache.prepare("session-a", "Base guidance", sections, new_turn=True)
        self.assertNotIn("Charter:", prompt)
        self.assertEqual(len(notes), 1)
        self.assertIn("session context", notes[0])
        self.assertIn("Charter:\nBe direct.", notes[0])

        # Each change is announced once.
        _, notes = cache.prepare("session-a", "Base guidance", sections, new_turn=True)
        self.assertEqual(notes, ())

        sections["session"] = ""
        _, notes = cache.prepare("session-a", "Base guidance", sections, new_turn=True)
        self.assertEqual(len(notes), 1)
        self.assertIn("cleared the shared session context", notes[0])
        self.assertIn("disregard the session context", notes[0])

        # A resumed task carries no new message, so no note is produced then.
        sections["session"] = "Brief:\nContinue the review."
        _, notes = cache.prepare("session-a", "Base guidance", sections, new_turn=False)
        self.assertEqual(notes, ())


class ExecutionModeProtocolTests(unittest.TestCase):
    def test_answer_mode_is_parsed_and_serialized(self):
        request = mobile_protocol.parse_mobile_task_request(
            {"session_id": "s", "prompt": "what is in notes.txt?", "answer_mode": True}
        )
        self.assertTrue(request.answer_mode)
        self.assertFalse(request.plan_mode)
        self.assertIn("answer_mode", request.to_dict())
        plain = mobile_protocol.parse_mobile_task_request({"session_id": "s", "prompt": "hi"})
        self.assertFalse(plain.answer_mode)
        self.assertNotIn("answer_mode", plain.to_dict())

    def test_answer_mode_rejects_conflicting_modes(self):
        with self.assertRaisesRegex(ValueError, "answer_mode and plan_mode"):
            mobile_protocol.parse_mobile_task_request(
                {"session_id": "s", "prompt": "x", "answer_mode": True, "plan_mode": True}
            )
        with self.assertRaisesRegex(ValueError, "answer_mode"):
            mobile_protocol.parse_mobile_task_request(
                {"session_id": "s", "prompt": "x", "answer_mode": "yes"}
            )
        with self.assertRaisesRegex(ValueError, "nothing to approve"):
            mobile_protocol.parse_mobile_task_request(
                {
                    "session_id": "s",
                    "prompt": "x",
                    "answer_mode": True,
                    "phone_control": True,
                    "auto_approve": True,
                }
            )


class TaskModeRuntimeTests(unittest.TestCase):
    def test_answer_mode_restricts_tools_and_adds_note(self):
        import mobile_runtime_controller as controller

        class Event:
            def __init__(self, event_type):
                self.event_type = event_type

        registry = types.SimpleNamespace(
            _tools={
                "read_file": types.SimpleNamespace(spec=types.SimpleNamespace(side_effect="read")),
                "web_search": types.SimpleNamespace(spec=types.SimpleNamespace(side_effect="network")),
                "web_fetch": types.SimpleNamespace(spec=types.SimpleNamespace(side_effect="network")),
                "write_file": types.SimpleNamespace(spec=types.SimpleNamespace(side_effect="write")),
                "android_action": types.SimpleNamespace(spec=types.SimpleNamespace(side_effect="device")),
            }
        )
        options = {"allowed_tools": frozenset({"read_file", "web_search", "write_file", "android_action"})}
        notes = controller._task_mode_options(
            options, ("existing",), (Event("task.answer_mode"),), registry
        )
        self.assertIn(controller._ANSWER_NOTE, notes)
        self.assertIn("existing", notes)
        self.assertEqual(options["allowed_tools"], frozenset({"read_file", "web_search"}))
        self.assertNotIn("write_file", options["allowed_tools"])
        self.assertNotIn("android_action", options["allowed_tools"])

        # Plan mode keeps its existing note and read-only intersection; with no earlier limit it
        # gets exactly the read-only tools.
        options = {}
        notes = controller._task_mode_options(
            options, (), (Event("task.plan_mode"),), registry
        )
        self.assertIn(controller._PLAN_NOTE, notes)
        self.assertEqual(options["allowed_tools"], frozenset({"read_file", "web_search", "web_fetch"}))
        self.assertNotIn(controller._ANSWER_NOTE, notes)


class PromptSectionTests(unittest.TestCase):
    def test_prompt_sections_include_consented_session_context(self):
        with tempfile.TemporaryDirectory() as temporary:
            with mock.patch.dict(os.environ, {"AGENT_WORKSPACE_DATA_DIR": temporary}):
                import mobile_runtime_controller

                mobile_session_meta.set_context(
                    "session-b",
                    consent=True,
                    charter="Answer with short steps.",
                    brief="Fix the build.",
                    outcome="CI is green.",
                )
                sections = mobile_runtime_controller._prompt_sections("session-b")
                self.assertIn("Fix the build.", sections["session"])
                self.assertNotIn("Fix the build.", mobile_runtime_controller._prompt_sections("session-c")["session"])

                mobile_session_meta.set_context("session-b", consent=False, brief="Fix the build.")
                self.assertEqual(mobile_runtime_controller._prompt_sections("session-b")["session"], "")

    def test_prompt_sections_are_empty_without_a_data_dir(self):
        import mobile_runtime_controller

        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AGENT_WORKSPACE_DATA_DIR", None)
            self.assertEqual(mobile_runtime_controller._prompt_sections("session-b"), {})


if __name__ == "__main__":
    unittest.main()
