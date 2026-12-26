"""Regression tests for local-model chat-start memory recovery.

The bridge must let a chat start even when the conservative memory estimate has no
automatic candidate, retry generation with smaller contexts, and report the adopted
context so Python stops trying the larger allocation. Standard-library unittest so it
runs both in the lightweight checks job and in the full Android job.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path

ANDROID_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = ANDROID_DIR.parent
for path in (ANDROID_DIR, REPO_DIR / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))


def _load_local_provider():
    if importlib.util.find_spec("jsonschema") is not None and importlib.util.find_spec("httpx") is not None:
        import android_adapter.local_provider as module

        return module

    # The checks job has no third-party dependencies. Stub only the modules needed
    # at import time; these tests never touch schemas or HTTP.
    jsonschema = types.ModuleType("jsonschema")
    jsonschema.__path__ = []

    class DummyValidator:
        def __init__(self, *args, **kwargs):
            pass

        def iter_errors(self, instance):
            return []

    class SchemaError(Exception):
        pass

    class ValidationError(Exception):
        pass

    jsonschema.Draft202012Validator = DummyValidator
    jsonschema.SchemaError = SchemaError
    jsonschema.ValidationError = ValidationError
    jsonschema.exceptions = types.SimpleNamespace(
        SchemaError=SchemaError, ValidationError=ValidationError
    )
    sys.modules["jsonschema"] = jsonschema
    sys.modules["jsonschema.exceptions"] = jsonschema.exceptions

    trained = types.ModuleType("mobile_trained_model")
    trained.LOCAL_MODEL_CATALOG = ()
    sys.modules.setdefault("mobile_trained_model", trained)

    agent_workspace = types.ModuleType("agent_workspace")
    agent_workspace.__path__ = []
    sys.modules.setdefault("agent_workspace", agent_workspace)

    config = types.ModuleType("agent_workspace.config")

    class ProviderConfig:
        pass

    class ProviderProtocol:
        OPENAI_COMPATIBLE = "openai-compatible"

    config.ProviderConfig = ProviderConfig
    config.ProviderProtocol = ProviderProtocol
    sys.modules["agent_workspace.config"] = config

    core = types.ModuleType("agent_workspace.core")
    core.__path__ = []
    sys.modules["agent_workspace.core"] = core
    models = types.ModuleType("agent_workspace.core.models")
    for name in (
        "ContentTrust",
        "DeltaKind",
        "ProviderDelta",
        "ProviderRequest",
        "Role",
        "ToolCall",
        "Usage",
        "ChatMessage",
        "ImagePart",
    ):
        setattr(models, name, type(name, (), {}))
    sys.modules["agent_workspace.core.models"] = models

    providers = types.ModuleType("agent_workspace.providers")
    providers.__path__ = []
    sys.modules["agent_workspace.providers"] = providers
    base = types.ModuleType("agent_workspace.providers.base")

    class ProviderError(RuntimeError):
        def __init__(self, message, *, status_code=None, context_exceeded=False, **_kwargs):
            self.status_code = status_code
            self.context_exceeded = context_exceeded
            super().__init__(message)

    base.ProviderError = ProviderError
    sys.modules["agent_workspace.providers.base"] = base

    import android_adapter.local_provider as module

    return module


lp = _load_local_provider()
MODEL = "qwen3.5-0.8b-q4-k-m"


class PlannedContextTests(unittest.TestCase):
    def test_legacy_memory_error_no_longer_blocks_auto_start(self):
        plan = {"error": {"code": "insufficient_memory", "message": "Not enough available memory"}}
        self.assertEqual(lp._planned_context_size(plan, MODEL, 0), 4096)

    def test_legacy_memory_error_keeps_explicit_context(self):
        plan = {"error": {"code": "insufficient_memory", "message": "Not enough available memory"}}
        self.assertEqual(lp._planned_context_size(plan, MODEL, 16384), 16384)

    def test_advisory_infeasible_auto_plan_is_accepted(self):
        plan = {
            "context_size": 4096,
            "model_max_context_tokens": 262144,
            "feasible": False,
            "reason": "memory estimate is tight",
        }
        self.assertEqual(lp._planned_context_size(plan, MODEL, 0), 4096)

    def test_explicit_context_clamped_to_installed_model_maximum_is_accepted(self):
        plan = {
            "context_size": 8192,
            "model_max_context_tokens": 8192,
            "configured_context_tokens": 65536,
            "context_clamped": True,
            "feasible": False,
        }
        self.assertEqual(lp._planned_context_size(plan, "my-org.custom-model", 65536), 8192)

    def test_plan_larger_than_explicit_request_is_rejected(self):
        plan = {
            "context_size": 16384,
            "model_max_context_tokens": 32768,
            "feasible": True,
        }
        with self.assertRaises(lp.ProviderError):
            lp._planned_context_size(plan, "my-org.custom-model", 8192)

    def test_other_errors_and_malformed_plans_still_fail(self):
        with self.assertRaises(lp.ProviderError):
            lp._planned_context_size(
                {"error": {"code": "model_not_installed", "message": "Missing model"}}, MODEL, 0
            )
        with self.assertRaises(lp.ProviderError):
            lp._planned_context_size(
                {"context_size": 4096, "model_max_context_tokens": 262144, "feasible": "no"},
                MODEL,
                0,
            )
        with self.assertRaises(lp.ProviderError):
            lp._planned_context_size({"context_size": 256}, MODEL, 0)


class _Bridge:
    def __init__(self, plan):
        self.plan = plan
        self.calls = 0

    def contextPlan(self, model_id, configured, memory_mode):  # noqa: N802 - JNI name
        self.calls += 1
        return json.dumps(self.plan)


class ContextPlanRecoveryTests(unittest.TestCase):
    def provider(self, bridge, configured=0, context_size=4096):
        provider = lp.EmbeddedQwenProvider(
            "embedded-qwen", bridge=bridge, context_size=context_size
        )
        provider._configured_context_tokens = configured
        provider._context_plan_pending = True
        provider._context_plan_model_id = MODEL
        provider._context_plan = {
            "error": {"code": "insufficient_memory", "message": "Not enough available memory"}
        }
        return provider

    def test_deferred_legacy_plan_recovers_on_first_message(self):
        bridge = _Bridge(
            {"error": {"code": "insufficient_memory", "message": "Not enough available memory"}}
        )
        provider = self.provider(bridge)
        self.assertTrue(provider.ensure_context_plan_ready(MODEL, retry=True))
        self.assertTrue(provider.context_plan_ready)
        self.assertEqual(provider._context_size, 4096)
        self.assertIsNone(provider.context_plan_error)

    def test_deferred_plan_adopts_advisory_context(self):
        bridge = _Bridge(
            {
                "context_size": 4096,
                "model_max_context_tokens": 262144,
                "feasible": False,
                "reason": "memory estimate is tight",
            }
        )
        provider = self.provider(bridge, configured=0, context_size=8192)
        self.assertTrue(provider.ensure_context_plan_ready(MODEL, retry=True))
        self.assertEqual(provider._context_size, 4096)

    def test_reduced_native_context_is_adopted(self):
        provider = lp.EmbeddedQwenProvider("embedded-qwen", context_size=8192)
        provider._token_measurement_cache = (("cached",), {})
        provider._adopt_context(
            {"context_size": 1024, "context_fallback": True, "error": {"code": "context_exceeded"}},
            MODEL,
        )
        self.assertEqual(provider._context_size, 1024)
        self.assertIsNone(provider._token_measurement_cache)

    def test_adoption_ignores_larger_or_invalid_contexts(self):
        for value in (16384, 256, "1024", None, 262144):
            with self.subTest(value=value):
                provider = lp.EmbeddedQwenProvider("embedded-qwen", context_size=8192)
                provider._adopt_context({"context_size": value}, MODEL)
                self.assertEqual(provider._context_size, 8192)


class ArbitraryGgufTests(unittest.TestCase):
    def setUp(self):
        self._role = lp.Role
        lp.Role = types.SimpleNamespace(
            SYSTEM="system", USER="user", ASSISTANT="assistant", TOOL="tool"
        )

    def tearDown(self):
        lp.Role = self._role

    class _Message:
        def __init__(self, role, text, images=(), tool_calls=()):
            self.role = role
            self.content = text
            self.images = tuple(images)
            self.tool_calls = tuple(tool_calls)

        def provider_content(self):
            return self.content

    class _Request:
        def __init__(self, model, messages, tools=()):
            self.model = model
            self.messages = tuple(messages)
            self.tools = tuple(tools)
            self.max_output_tokens = None
            self.temperature = None

    def test_arbitrary_model_id_and_family_limit(self):
        self.assertTrue(lp.valid_model_id("my-org.custom-model"))
        self.assertTrue(lp.valid_model_id("qwen3-custom"))
        self.assertFalse(lp.valid_model_id("../escape"))
        self.assertFalse(lp.valid_model_id("Upper"))
        self.assertFalse(lp.valid_model_id("a" * 97))
        self.assertEqual(lp.family_context_limit("qwen3-custom"), lp.MAX_CONTEXT_TOKENS)
        self.assertEqual(lp._known_family("my-org.custom-model"), "generic")
        # A filename prefix alone must not force a legacy family template/parser.
        self.assertEqual(lp._known_family("qwen3-custom"), "generic")
        self.assertEqual(lp._known_family("qwen3.5-custom"), "generic")
        self.assertEqual(lp._known_family("gemma-4-custom"), "generic")
        self.assertEqual(lp._known_family("qwen3-1.7b-q4-k-m"), "qwen3")
        self.assertEqual(lp._known_family("qwen3.5-2b-q4-k-m"), "qwen35")
        self.assertEqual(lp._known_family("gemma-4-e2b-q4-0"), "gemma4")

    def test_generic_prompt_uses_installed_chat_template(self):
        request = self._Request(
            "my-org.custom-model",
            [self._Message(lp.Role.SYSTEM, "Be brief."),
             self._Message(lp.Role.USER, "Hello")],
        )
        rendered = []

        def renderer(messages):
            rendered.append(messages)
            return "<template>hello</template>"

        prompt = lp.build_qwen_prompt(request, renderer=renderer)
        self.assertEqual(prompt, "<template>hello</template>")
        self.assertEqual(rendered[0][0], {"role": "system", "content": "Be brief."})
        self.assertEqual(rendered[0][1], {"role": "user", "content": "Hello"})

    def test_generic_prompt_falls_back_to_chatml_when_template_unavailable(self):
        schema = {"type": "object", "properties": {"q": {"type": "string"}}}
        tool = types.SimpleNamespace(
            name="search_docs",
            description="Search docs",
            input_schema=schema,
            advertised_input_schema=schema,
            side_effect="read",
            to_openai=lambda: {
                "type": "function",
                "function": {"name": "search_docs", "description": "Search docs", "parameters": schema},
            },
        )
        request = self._Request(
            "my-org.custom-model",
            [self._Message(lp.Role.USER, "Find the docs")],
            [tool],
        )
        prompt = lp.build_qwen_prompt(request, renderer=lambda messages: None)
        self.assertIn("<|im_start|>system\n", prompt)
        self.assertIn("search_docs", prompt)
        self.assertIn("<|im_start|>user\nFind the docs<|im_end|>\n", prompt)
        self.assertTrue(prompt.endswith("<|im_start|>assistant\n"))

    def test_generic_renderer_uses_bridge_template_result(self):
        class Bridge:
            def __init__(self):
                self.calls = []

            def renderChatTemplate(self, model, messages):
                self.calls.append((model, json.loads(messages)))
                return json.dumps({"prompt": "<from-native>"})

        bridge = Bridge()
        provider = lp.EmbeddedQwenProvider("embedded-qwen", bridge=bridge, context_size=4096)
        request = self._Request(
            "my-org.custom-model",
            [self._Message(lp.Role.USER, "Hi")],
        )
        self.assertEqual(provider._render_prompt(request), "<from-native>")
        self.assertEqual(bridge.calls[0][0], "my-org.custom-model")
        self.assertEqual(bridge.calls[0][1], [{"role": "user", "content": "Hi"}])

    def test_generic_parser_accepts_xml_and_json_tool_calls(self):
        schema = {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}
        tool = types.SimpleNamespace(
            name="search_docs",
            description="Search docs",
            input_schema=schema,
            advertised_input_schema=schema,
            side_effect="read",
            to_openai=lambda: {
                "type": "function",
                "function": {"name": "search_docs", "description": "Search docs", "parameters": schema},
            },
        )
        class Validator:
            def __init__(self, schema):
                self.schema = schema

            @staticmethod
            def check_schema(schema):
                pass

            def validate(self, value):
                if self.schema.get("required") and not set(self.schema["required"]) <= set(value):
                    raise ValueError("missing required")
        original = lp.Draft202012Validator
        original_tool_call = lp.ToolCall
        original_delta = lp.ProviderDelta
        self.addCleanup(setattr, lp, "Draft202012Validator", original)
        self.addCleanup(setattr, lp, "ToolCall", original_tool_call)
        self.addCleanup(setattr, lp, "ProviderDelta", original_delta)
        class FakeToolCall:
            def __init__(self, id, name, arguments):
                self.id, self.name, self.arguments = id, name, arguments

        class FakeDelta:
            def __init__(self, kind, **kwargs):
                self.kind = kind
                self.__dict__.update(kwargs)

        lp.Draft202012Validator = Validator
        lp.ToolCall = FakeToolCall
        lp.ProviderDelta = FakeDelta
        lp.DeltaKind = types.SimpleNamespace(TOOL_CALL="tool_call", TEXT="text", REASONING="reasoning")
        request = self._Request(
            "my-org.custom-model",
            [self._Message(lp.Role.USER, "Find it")],
            [tool],
        )
        deltas = lp.parse_qwen_output(
            '<tool_call>{"name":"search_docs","arguments":{"q":"x"}}</tool_call>',
            request,
            "req1",
        )
        self.assertEqual(deltas[-1].tool_call.name, "search_docs")
        self.assertEqual(deltas[-1].tool_call.arguments, {"q": "x"})


    def test_prefixed_unknown_gguf_uses_its_own_chat_template(self):
        request = self._Request(
            "qwen3.5-custom-finetune",
            [self._Message(lp.Role.USER, "Hello")],
        )
        cells = []

        def renderer(messages):
            cells.append(messages)
            return "<|custom|>Hello"

        prompt = lp.build_qwen_prompt(request, renderer=renderer)
        self.assertEqual(prompt, "<|custom|>Hello")
        self.assertEqual(len(cells), 1)

    def test_generic_prompt_falls_back_when_native_template_fails(self):
        class Bridge:
            def renderChatTemplate(self, model, messages):
                return json.dumps({"error": {"code": "chat_template_unsupported", "message": "no jinja"}})

        provider = lp.EmbeddedQwenProvider(
            "embedded-qwen", bridge=Bridge(), context_size=4096
        )
        request = self._Request(
            "my-org.custom-model",
            [self._Message(lp.Role.USER, "Hello")],
        )
        prompt = provider._render_prompt(request)
        self.assertTrue(prompt.startswith("<|im_start|>user\nHello<|im_end|>\n"))
        self.assertTrue(prompt.endswith("<|im_start|>assistant\n"))


if __name__ == "__main__":
    unittest.main()
