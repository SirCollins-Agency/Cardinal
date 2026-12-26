"""Context-budget recovery regression tests.

A model with a small context window must still receive a bounded request instead of ending
the turn with a context-budget error. Standard-library unittest with stubs for optional
third-party modules so the lightweight checks job can run it too.
"""

from __future__ import annotations

import importlib.abc
import importlib.machinery
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ANDROID_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = ANDROID_DIR.parent
if str(REPO_DIR / "src") not in sys.path:
    sys.path.insert(0, str(REPO_DIR / "src"))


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


def _load_runner():
    optional = {"jsonschema", "websockets", "pypdf", "cryptography", "httpx", "tomli_w", "PIL"}
    missing = {name for name in optional if importlib.util.find_spec(name) is None}
    if missing and not any(isinstance(finder, _StubFinder) for finder in sys.meta_path):
        sys.meta_path.insert(0, _StubFinder(missing))
    import agent_workspace.application.runner as runner

    return runner


runner_module = _load_runner()
from agent_workspace.core.models import (  # noqa: E402
    ChatMessage,
    ContentTrust,
    ImagePart,
    Role,
    ToolCall,
    ToolSpec,
)


def _system():
    return ChatMessage(role=Role.SYSTEM, content="You are a helpful assistant.")


def _tool():
    return ToolSpec(
        name="big_schema_tool",
        description="schema " * 2000,
        input_schema={
            "type": "object",
            "properties": {f"field_{index}": {"type": "string"} for index in range(60)},
        },
        side_effect="read",
    )


class ContextRecoveryTests(unittest.TestCase):
    def _bounded(self, messages, *, tools=(), max_context_bytes=2048):
        request, compaction = runner_module._bounded_provider_request(
            model="tiny-model",
            system_message=_system(),
            messages=list(messages),
            tools=tuple(tools),
            max_output_tokens=256,
            max_context_bytes=max_context_bytes,
        )
        return request, compaction

    def test_oversized_latest_message_becomes_bounded_request(self):
        original = "important detail " * 100_000
        messages = [ChatMessage(role=Role.USER, content=original, trust=ContentTrust.TRUSTED)]
        request, compaction = self._bounded(messages, tools=[_tool()])
        self.assertIsNotNone(compaction)
        self.assertTrue(compaction.recovery)
        self.assertIn(compaction.recovery, {"latest_message_shortened", "minimal_prompt", "minimal_prompt_over_budget", "tools_paused", "tools_paused_images_omitted"})
        self.assertLessEqual(request.metadata["estimated_context_bytes"], 2048)
        self.assertEqual(request.tools, ())
        self.assertEqual(messages[0].content, original, "in-memory history must stay intact")
        self.assertEqual(request.messages[-1].role, Role.USER)
        self.assertLess(len(request.messages[-1].content), len(original))
        self.assertIn("Context recovery", request.messages[1].content)

    def test_physically_tiny_budget_returns_smallest_honest_request(self):
        messages = [ChatMessage(role=Role.USER, content="hello", trust=ContentTrust.TRUSTED)]
        request, compaction = self._bounded(messages, tools=[_tool()], max_context_bytes=10)
        self.assertIsNotNone(compaction)
        self.assertEqual(compaction.recovery, "minimal_prompt_over_budget")
        self.assertEqual(request.tools, ())
        self.assertEqual(request.messages[-1].role, Role.USER)
        self.assertGreater(len(request.messages), 2)

    def test_images_are_dropped_before_giving_up(self):
        images = tuple(ImagePart("image/png", b"x" * 5000) for _ in range(3))
        messages = [
            ChatMessage(
                role=Role.USER,
                content="What is in these pictures?",
                trust=ContentTrust.TRUSTED,
                images=images,
            )
        ]
        request, compaction = self._bounded(messages, tools=[_tool()], max_context_bytes=2048)
        self.assertIsNotNone(compaction)
        self.assertEqual(compaction.recovery, "tools_paused_images_omitted")
        self.assertTrue(request.metadata.get("context_images_omitted"))
        self.assertEqual(request.messages[-1].images, ())
        self.assertLessEqual(request.metadata["estimated_context_bytes"], 2048)

    def test_tool_heavy_latest_turn_drops_matching_tool_traffic(self):
        messages = [
            ChatMessage(role=Role.USER, content="inspect the big file", trust=ContentTrust.TRUSTED),
            ChatMessage(
                role=Role.ASSISTANT,
                content="",
                trust=ContentTrust.TRUSTED,
                tool_calls=(
                    ToolCall(
                        id="call-1",
                        name="big_schema_tool",
                        arguments={"path": "notes.txt"},
                    ),
                ),
            ),
            ChatMessage(
                role=Role.TOOL,
                content="result " * 100_000,
                tool_call_id="call-1",
                trust=ContentTrust.UNTRUSTED_DATA,
            ),
        ]
        request, compaction = self._bounded(messages, tools=[_tool()], max_context_bytes=2048)
        self.assertIsNotNone(compaction)
        self.assertIn(compaction.recovery, {"latest_message_shortened", "minimal_prompt", "minimal_prompt_over_budget"})
        self.assertEqual(request.tools, ())
        self.assertFalse(any(message.tool_calls or message.tool_call_id for message in request.messages))
        self.assertTrue(all(message.role is not Role.TOOL for message in request.messages))
        self.assertTrue(any(message.role is Role.USER for message in request.messages))
        self.assertLessEqual(request.metadata["estimated_context_bytes"], 2048)

    def test_multi_turn_history_never_raises_context_budget_error(self):
        messages = [
            ChatMessage(role=Role.USER, content="old question", trust=ContentTrust.TRUSTED),
            ChatMessage(role=Role.ASSISTANT, content="old answer", trust=ContentTrust.TRUSTED),
            ChatMessage(role=Role.USER, content="new " * 40_000, trust=ContentTrust.TRUSTED),
        ]
        for budget in (1, 32, 256, 2048, 8192):
            with self.subTest(budget=budget):
                request, compaction = self._bounded(
                    messages, tools=[_tool()], max_context_bytes=budget
                )
                self.assertIsNotNone(compaction)
                self.assertTrue(compaction.recovery)
                self.assertTrue(request.messages)
                self.assertNotIn(
                    "context byte budget exhausted",
                    request.messages[-1].content,
                )
                self.assertNotIn(
                    "remaining input token budget cannot fit",
                    request.messages[-1].content,
                )


if __name__ == "__main__":
    unittest.main()
