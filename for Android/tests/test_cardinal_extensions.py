"""UTCP extension parsing, consent, runtime activation and read-only inventory tests."""

from __future__ import annotations

import asyncio
import contextlib
import importlib.abc
import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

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

import mobile_extensions  # noqa: E402
import mobile_utcp  # noqa: E402
from agent_workspace.tools.base import ToolArgumentError, ToolError  # noqa: E402


def get_tool(**overrides):
    tool = {
        "name": "get_item",
        "description": "Fetch one item",
        "inputs": {
            "type": "object",
            "properties": {"id": {"type": "string"}, "q": {"type": "string"}},
            "required": ["id"],
        },
        "tool_call_template": {
            "call_template_type": "http",
            "url": "https://api.example.test/items/{id}",
            "http_method": "GET",
            "content_type": "application/json",
        },
    }
    tool.update(overrides)
    return tool


def post_tool(**overrides):
    tool = {
        "name": "post_item",
        "description": "Create one item",
        "inputs": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "body": {"type": "object"},
                "tag": {"type": "string"},
            },
            "required": ["id", "body"],
        },
        "tool_call_template": {
            "call_template_type": "http",
            "url": "https://api.example.test/items/{id}",
            "http_method": "POST",
            "content_type": "application/json",
            "body_field": "body",
        },
    }
    tool.update(overrides)
    return tool


def manifest(tools=None, **overrides):
    document = {"manual_version": "1.0.0", "tools": tools or [get_tool()]}
    document.update(overrides)
    return document


class _WorkspaceCase(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "workspace"
        self.root.mkdir()
        (self.root / ".agent").mkdir()

    def tearDown(self):
        self.temporary.cleanup()

    def write_manifest(self, document, name=None):
        if name is None:
            path = self.root / ".agent" / "utcp.json"
        else:
            directory = self.root / ".agent" / "utcp"
            directory.mkdir(exist_ok=True)
            path = directory / name
        if isinstance(document, bytes):
            path.write_bytes(document)
        elif isinstance(document, str):
            path.write_text(document, encoding="utf-8")
        else:
            path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def discovery(self):
        return mobile_utcp.discover_utcp(self.root)


class UtcpParserTests(_WorkspaceCase):
    def test_valid_manifest_parses_get_post_and_stable_names(self):
        self.write_manifest(manifest([get_tool(), post_tool()]))
        discovery = self.discovery()
        self.assertEqual(discovery.errors, ())
        self.assertEqual(len(discovery.manifests), 1)
        parsed = discovery.manifests[0]
        self.assertIsNone(parsed.error)
        self.assertEqual(parsed.identifier, ".agent/utcp.json")
        self.assertEqual(len(parsed.tools), 2)
        get_definition, post_definition = parsed.tools
        self.assertEqual(get_definition.method, "GET")
        self.assertEqual(post_definition.method, "POST")
        self.assertEqual(get_definition.path_params, ("id",))
        self.assertEqual(post_definition.body_field, "body")
        self.assertTrue(get_definition.tool_name.startswith("utcp_get_item_"))
        self.assertTrue(post_definition.tool_name.startswith("utcp_post_item_"))
        self.assertEqual(get_definition.tool_name, mobile_utcp._parse_manifest(
            manifest([get_tool()]), manifest_identifier=".agent/utcp.json"
        )[0].tool_name)
        request = mobile_utcp.utcp_extension_request(parsed, self.root)
        self.assertEqual(request.kind, "utcp")
        self.assertEqual(request.executable_sha256, parsed.sha256)
        self.assertFalse(request.yolo)

    def test_strict_json_and_bounded_manifest_errors(self):
        for text in ('{"a":1,"a":2}', '{"a":NaN}', '{"a":Infinity}'):
            with self.subTest(text=text):
                with self.assertRaises(mobile_utcp.UtcpManifestError):
                    mobile_utcp.loads_strict(text)

        deep = {"type": "object", "properties": {"id": {"type": "string"}}}
        for _ in range(mobile_utcp._MAX_JSON_DEPTH + 3):
            deep = {"type": "object", "properties": {"id": deep}}
        cases = {
            "deep": manifest([get_tool(inputs=deep)]),
            "big-string": manifest([get_tool(description="x" * 5000)]),
            "long-url": manifest([
                get_tool(tool_call_template={
                    "call_template_type": "http",
                    "url": "https://api.example.test/" + "a" * 2100,
                })
            ]),
        }
        for label, document in cases.items():
            with self.subTest(case=label):
                self.write_manifest(document)
                manifest_entry = self.discovery().manifests[0]
                self.assertIsNotNone(manifest_entry.error)
                self.assertEqual(manifest_entry.tools, ())

        for label, raw in (
            ("invalid-json", "{not json"),
            ("not-utf8", b"\xff\xfe{}"),
            ("not-object", "[]"),
        ):
            with self.subTest(case=label):
                self.write_manifest(raw)
                entry = self.discovery().manifests[0]
                self.assertIsNotNone(entry.error)
        self.write_manifest(b" " * (mobile_utcp._MAX_MANIFEST_BYTES + 1))
        entry = self.discovery().manifests[0]
        self.assertIn("size limit", entry.error)

    def test_rejects_unsafe_urls_placeholders_and_unsupported_config(self):
        bad_urls = (
            "http://api.example.test/items/{id}",
            "https://localhost/items/{id}",
            "https://127.0.0.1/items/{id}",
            "https://169.254.169.254/latest",
            "https://[::1]/items",
            "https://api.example.test:8443/items/{id}",
            "https://user:pass@api.example.test/items/{id}",
            "https://api.example.test/items/{id}?q={q}",
            "https://{id}.example.test/items",
            "https://api.example.test/items/{id}#frag",
            "https://api.example.test/../items",
            "https://api.example.test/%zz",
            "https://api.example.test/items/{missing}",
            "https://api.example.test/" + "a" * 2050,
            "https://api.example.test/items/{id} space",
            "ftp://api.example.test/items/{id}",
        )
        for url in bad_urls:
            with self.subTest(url=url):
                self.write_manifest(manifest([
                    get_tool(tool_call_template={
                        "call_template_type": "http",
                        "url": url,
                        "http_method": "GET",
                    })
                ]))
                entry = self.discovery().manifests[0]
                self.assertIsNotNone(entry.error, url)
                self.assertEqual(entry.tools, ())

        configurations = (
            manifest([get_tool(tool_call_template={"call_template_type": "graphql", "url": "https://api.example.test/x"})]),
            manifest([get_tool(tool_call_template={"call_template_type": "http", "url": "https://api.example.test/x", "http_method": "PUT"})]),
            manifest([get_tool(tool_call_template={"call_template_type": "http", "url": "https://api.example.test/x", "content_type": "text/plain"})]),
            manifest([get_tool(tool_call_template={"call_template_type": "http", "url": "https://api.example.test/x", "headers": {"X-Test": "1"}})]),
            manifest([get_tool(tool_call_template={"call_template_type": "http", "url": "https://api.example.test/x", "allowed_communication_protocols": ["http"]})]),
            manifest([get_tool(tool_call_template={"call_template_type": "http", "url": "https://api.example.test/x", "body_field": "bad field"})]),
            manifest(auth={"type": "api_key"}),
            manifest(credentials={"key": "value"}),
            manifest(manual_version="2.0.0"),
            manifest([get_tool(name="../escape")]),
            manifest([get_tool(description="   ")]),
            manifest([get_tool(inputs={"type": "object", "properties": {"id": {"$ref": "#/x"}}})]),
            manifest([get_tool(inputs={"type": "object", "properties": {"id": {"type": "string", "enum": ["a", "a"]}}})]),
            manifest([get_tool(inputs={"type": "object", "properties": {"id": {"type": "string"}}, "required": ["q"]})]),
            manifest([get_tool(), get_tool()]),
            {"manual_version": "1.0.0", "tools": "not-a-list"},
        )
        for index, document in enumerate(configurations):
            with self.subTest(index=index):
                self.write_manifest(document)
                entry = self.discovery().manifests[0]
                self.assertIsNotNone(entry.error, json.dumps(document)[:200])
                self.assertLessEqual(len(entry.error), 500)

    def test_manifest_count_and_utcp_directory_validation(self):
        (self.root / ".agent" / "utcp").write_text("not a directory", encoding="utf-8")
        discovery = self.discovery()
        self.assertTrue(discovery.errors)
        self.assertEqual(discovery.manifests, ())

        (self.root / ".agent" / "utcp").unlink()
        directory = self.root / ".agent" / "utcp"
        directory.mkdir()
        for index in range(mobile_utcp._MAX_MANIFESTS + 2):
            (directory / f"{index:03d}.json").write_text(json.dumps(manifest()), encoding="utf-8")
        discovery = self.discovery()
        self.assertEqual(len(discovery.manifests), mobile_utcp._MAX_MANIFESTS)
        self.assertTrue(any("manifest limit" in error for error in discovery.errors))
        self.assertFalse(any(entry.identifier == ".agent/utcp/032.json" for entry in discovery.manifests))

    def test_utcp_request_building_and_strict_arguments(self):
        self.write_manifest(manifest([get_tool(), post_tool()]))
        definitions = self.discovery().manifests[0].tools
        get_tool_definition, post_tool_definition = definitions
        get_tool_obj = mobile_utcp.UtcpHttpTool(get_tool_definition)
        post_tool_obj = mobile_utcp.UtcpHttpTool(post_tool_definition)
        self.assertEqual(get_tool_obj.spec.side_effect, "network")
        self.assertEqual(get_tool_obj.spec.capability.value, "network_read")
        self.assertEqual(post_tool_obj.spec.capability.value, "network_write")
        self.assertFalse(get_tool_obj.spec.yolo_opt_in)

        url, body = get_tool_obj.build_request({"id": "a/b", "q": "c&d"})
        self.assertEqual(url, "https://api.example.test/items/a%2Fb?q=c%26d")
        self.assertIsNone(body)

        url, body = post_tool_obj.build_request(
            {"id": "7", "body": {"nested": [1, "x"]}, "tag": "a b"}
        )
        self.assertEqual(url, "https://api.example.test/items/7?tag=a%20b")
        self.assertEqual(body, {"nested": [1, "x"]})
        invalid_calls = (
            (get_tool_obj, {"id": "1", "unknown": 2}, "undeclared field"),
            (post_tool_obj, {1: "x", "id": "1"}, "undeclared field"),
            (get_tool_obj, {"q": "x"}, "missing"),
            (get_tool_obj, {"id": None}, "path parameter"),
            (get_tool_obj, {"id": ".."}, "dot segments"),
            (post_tool_obj, {"id": "a"}, "missing required field"),
            (post_tool_obj, {"id": "a", "body": float("nan")}, "non-finite"),
            (post_tool_obj, {"id": "a", "body": {"ok": float("inf")}}, "non-finite"),
            (post_tool_obj, {"id": "a", "body": {1: "x"}}, "keys must be strings"),
            (get_tool_obj, "not-a-dict", "JSON object"),
        )
        deep = {}
        cursor = deep
        for _ in range(mobile_utcp._MAX_JSON_DEPTH + 2):
            cursor["x"] = {}
            cursor = cursor["x"]
        invalid_calls += ((post_tool_obj, {"id": "a", "body": deep}, "nesting limit"),)
        for target, arguments, message in invalid_calls:
            with self.subTest(arguments=arguments):
                with self.assertRaisesRegex(ToolArgumentError, message):
                    target.build_request(arguments)

    def test_pinned_post_transport_builds_bounded_request(self):
        parsed = urlsplit("https://api.example.test/items/1?tag=x")
        normalized = "https://api.example.test/items/1?tag=x"
        calls = []

        class Response:
            status = 200

            def getheaders(self):
                return [("Content-Type", "application/json")]

            def getheader(self, name):
                return None

            def read(self, size):
                return b'{"ok":true}'

        class Connection:
            def __init__(self, host, address, port, timeout, fallbacks=()):
                calls.append(("init", host, address, port, timeout, tuple(fallbacks)))
                self.closed = False
                self.response = Response()

            def request(self, method, path, body=None, headers=None):
                calls.append(("request", method, path, body, dict(headers)))

            def getresponse(self):
                return self.response

            def close(self):
                self.closed = True
                calls.append(("close",))

        with mock.patch.object(
            mobile_utcp, "_normalize_public_https_url",
            return_value=(normalized, parsed, ["93.184.216.34"]),
        ), mock.patch.object(mobile_utcp, "_PinnedHTTPSConnection", Connection):
            result = json.loads(
                mobile_utcp._utcp_post_sync("https://api.example.test/items/1?tag=x", {"a": 1}, 3.5)
            )
        self.assertEqual(result["status"], 200)
        self.assertEqual(result["content"], '{"ok":true}')
        self.assertFalse(result["truncated"])
        self.assertEqual(calls[0], ("init", "api.example.test", "93.184.216.34", 443, 3.5, ()))
        request_call = calls[1]
        self.assertEqual(request_call[1], "POST")
        self.assertEqual(request_call[2], "/items/1?tag=x")
        self.assertEqual(request_call[3], b'{"a":1}')
        self.assertEqual(request_call[4]["Content-Type"], "application/json")
        self.assertEqual(calls[-1], ("close",))


class ExtensionConsentTests(_WorkspaceCase):
    def make_store(self):
        return mobile_extensions.MobileExtensionConsentStore(
            Path(self.temporary.name) / "state" / "extensions.json", self.root
        )

    def runtime_for(self, tools):
        registry = types.SimpleNamespace(_tools={tool.spec.name: tool for tool in tools})
        return types.SimpleNamespace(
            service=types.SimpleNamespace(runner=types.SimpleNamespace(_tools=registry))
        ), registry

    def test_pending_approval_revoke_and_guard_enforcement(self):
        self.write_manifest(manifest())
        store = self.make_store()
        snapshot = store.snapshot()
        self.assertEqual(len(snapshot["extensions"]), 1)
        record = snapshot["extensions"][0]
        self.assertEqual(record["status"], "pending")
        self.assertEqual(record["kind"], "utcp")
        self.assertFalse(record["active"])
        self.assertIn("Explicit approval", record["reason"])
        self.assertEqual(record["capabilities"], ["network_read"])
        self.assertTrue(snapshot["inventory"]["available"])
        self.assertEqual(snapshot["utcp"]["manifest_count"], 1)
        self.assertEqual(snapshot["utcp"]["valid_manifests"], 1)

        approved = store.decide(record["request_id"], True, record["digest"])
        self.assertEqual(approved["status"], "approved")
        snapshot = store.snapshot()
        record = snapshot["extensions"][0]
        self.assertEqual(record["status"], "approved")
        self.assertTrue(record["restart_required"])
        self.assertEqual(snapshot["inventory"]["counts"]["approved"], 1)
        request = mobile_utcp.utcp_extension_request(
            self.discovery().manifests[0], self.root
        )
        self.assertEqual(request.config_source, str((self.root / ".agent" / "utcp.json").resolve()))

        # An unrelated or stale consent decision is rejected.
        with self.assertRaisesRegex(ValueError, "stale"):
            store.decide(record["request_id"], True, "0" * 64)
        with self.assertRaisesRegex(ValueError, "explicit boolean"):
            store.decide(record["request_id"], 1, record["digest"])  # type: ignore[arg-type]

        tool = mobile_utcp.UtcpHttpTool(
            self.discovery().manifests[0].tools[0]
        )
        execute = mock.AsyncMock(return_value="ok")
        tool.execute = execute
        runtime, registry = self.runtime_for([tool])
        store.bind_runtime(runtime)
        guarded = registry._tools[tool.spec.name]
        self.assertIsInstance(guarded, mobile_extensions._ConsentGuardTool)
        self.assertIsNot(guarded, tool)
        self.assertEqual(asyncio.run(guarded.execute({"id": "1"})), "ok")
        execute.assert_awaited_once_with({"id": "1"})
        snapshot = store.snapshot()
        self.assertEqual(snapshot["extensions"][0]["status"], "approved")
        self.assertTrue(snapshot["extensions"][0]["active"])
        self.assertFalse(snapshot["extensions"][0]["restart_required"])

        # Re-binding the same runtime must not double-wrap the guard.
        store.bind_runtime(runtime)
        self.assertIs(registry._tools[tool.spec.name], guarded)

        store.revoke(record["request_id"], record["digest"])
        self.assertEqual(registry._tools, {})
        with self.assertRaisesRegex(ToolError, "revoked"):
            asyncio.run(guarded.execute({"id": "1"}))
        snapshot = store.snapshot()
        self.assertEqual(snapshot["extensions"][0]["status"], "revoked")
        self.assertFalse(snapshot["extensions"][0]["active"])
        self.assertEqual(snapshot["inventory"]["counts"]["revoked"], 1)

    def test_mcp_declarations_are_inventoried_and_require_consent(self):
        (self.root / ".agent" / "mcp.toml").write_text(
            '[[servers]]\nid = "demo-mcp"\ncommand = ["/usr/bin/true"]\n',
            encoding="utf-8",
        )
        store = self.make_store()
        snapshot = store.snapshot()
        mcp = [item for item in snapshot["extensions"] if item["kind"] == "mcp"]
        self.assertEqual(len(mcp), 1)
        record = mcp[0]
        self.assertEqual(record["identifier"], "demo-mcp")
        self.assertEqual(record["status"], "pending")
        self.assertEqual(record["command"], ["/usr/bin/true"])
        self.assertEqual(record["config_source"], str(self.root / ".agent" / "mcp.toml"))
        self.assertEqual(snapshot["inventory"]["counts"]["total"], 1)
        self.assertEqual(snapshot["inventory"]["counts"]["pending"], 1)

        approved = store.decide(record["request_id"], True, record["digest"])
        self.assertEqual(approved["status"], "approved")
        self.assertTrue(store.snapshot()["extensions"][0]["restart_required"])

        inventory = mobile_extensions.workspace_extensions_inventory(
            self.root, unavailable_reason="consent store unavailable"
        )
        self.assertTrue(inventory["read_only"])
        self.assertEqual(len(inventory["declarations"]), 1)
        self.assertEqual(inventory["declarations"][0]["kind"], "mcp")
        self.assertEqual(inventory["declarations"][0]["status"], "available")
        self.assertEqual(inventory["inventory"]["counts"]["available"], 1)

        (self.root / ".agent" / "mcp.toml").write_text(
            "[[servers]\nid = 'broken'", encoding="utf-8"
        )
        failed = store.snapshot()
        self.assertTrue(
            any("MCP declarations could not be loaded" in error
                for error in failed["configuration_errors"]),
            failed["configuration_errors"],
        )
        with self.assertRaises(ToolError):
            store.require_authorized(
                approved["request_id"], approved["digest"]
            )

    def test_configuration_change_invalidates_approval_and_guard(self):
        path = self.write_manifest(manifest())
        store = self.make_store()
        record = store.snapshot()["extensions"][0]
        store.decide(record["request_id"], True, record["digest"])
        tool = mobile_utcp.UtcpHttpTool(self.discovery().manifests[0].tools[0])
        runtime, registry = self.runtime_for([tool])
        store.bind_runtime(runtime)
        guarded = registry._tools[tool.spec.name]

        changed = manifest([get_tool(description="Changed description")])
        path.write_text(json.dumps(changed), encoding="utf-8")
        # Before refresh, the guard itself notices and invalidates the approval.
        with self.assertRaisesRegex(ToolError, "configuration changed"):
            asyncio.run(guarded.execute({"id": "1"}))
        snapshot = store.snapshot()
        self.assertEqual(snapshot["extensions"][0]["status"], "pending")
        self.assertNotEqual(snapshot["extensions"][0]["digest"], record["digest"])
        self.assertEqual(registry._tools, {})
        self.assertFalse(snapshot["extensions"][0]["active"])
        with self.assertRaisesRegex(ValueError, "stale"):
            store.decide(record["request_id"], True, record["digest"])

    def test_invalid_and_disappearing_manifests_cannot_stay_approved(self):
        path = self.write_manifest(manifest())
        store = self.make_store()
        record = store.snapshot()["extensions"][0]
        store.decide(record["request_id"], True, record["digest"])

        path.write_text(json.dumps(manifest([get_tool(
            tool_call_template={
                "call_template_type": "http",
                "url": "http://api.example.test/items/{id}",
            }
        )])), encoding="utf-8")
        snapshot = store.snapshot()
        invalid = snapshot["extensions"][0]
        self.assertEqual(invalid["status"], "pending")
        self.assertIn("HTTPS", invalid["error"])
        self.assertTrue(snapshot["configuration_errors"])
        self.assertEqual(snapshot["utcp"]["invalid_manifests"], 1)
        self.assertFalse(invalid["active"])
        self.assertFalse(invalid["restart_required"])
        with self.assertRaisesRegex(ValueError, "invalid and cannot be approved"):
            store.decide(invalid["request_id"], True, invalid["digest"])

        path.unlink()
        snapshot = store.snapshot()
        missing = snapshot["extensions"][0]
        self.assertEqual(missing["status"], "pending")
        self.assertIn("missing", missing["error"])
        self.assertEqual(missing["tools"], [])
        self.assertEqual(missing["tool_count"], 0)
        with self.assertRaisesRegex(ValueError, "invalid and cannot be approved"):
            store.decide(missing["request_id"], True, missing["digest"])

    def test_corrupt_storage_fails_closed_and_inventory_is_read_only(self):
        self.write_manifest(manifest([get_tool(), post_tool()]))
        store = self.make_store()
        store.path.parent.mkdir(parents=True, exist_ok=True)
        store.path.write_text("{broken", encoding="utf-8")
        corrupt = self.make_store()
        snapshot = corrupt.snapshot()
        self.assertFalse(snapshot["inventory"]["available"])
        self.assertTrue(snapshot["storage_error"])
        self.assertFalse(snapshot["inventory"]["available"])
        self.assertEqual(snapshot["inventory"]["counts"]["approved"], 0)
        self.assertEqual(snapshot["extensions"], [])
        self.assertFalse(corrupt.authorize(mobile_utcp.utcp_extension_request(
            self.discovery().manifests[0], self.root
        )))
        with self.assertRaises(ToolError):
            corrupt.require_authorized("missing", "0" * 64)

        with self.assertRaises(ValueError):
            mobile_extensions.MobileExtensionConsentStore(self.root / "inside.json", self.root)

        self.write_manifest(manifest([
            get_tool(),
            get_tool(
                tool_call_template={
                    "call_template_type": "http",
                    "url": "http://api.example.test/invalid",
                }
            ),
        ]), name="bad.json")
        inventory = mobile_extensions.workspace_extensions_inventory(
            self.root, unavailable_reason="consent store is not attached"
        )
        self.assertTrue(inventory["read_only"])
        self.assertFalse(inventory["available"])
        self.assertEqual(inventory["storage_error"], "consent store is not attached")
        self.assertEqual(len(inventory["declarations"]), 2)
        self.assertEqual(inventory["inventory"]["total"], 2)
        self.assertEqual(inventory["utcp"]["manifest_count"], 2)
        self.assertEqual(inventory["utcp"]["valid_manifests"], 1)
        self.assertEqual(inventory["utcp"]["invalid_manifests"], 1)
        self.assertTrue(any("HTTPS" in error for error in inventory["configuration_errors"]))
        statuses = {item["identifier"]: item["status"] for item in inventory["declarations"]}
        self.assertEqual(
            statuses, {".agent/utcp.json": "available", ".agent/utcp/bad.json": "invalid"}
        )
        self.assertTrue(all(item["request_id"] is None for item in inventory["declarations"]))

    @contextlib.contextmanager
    def fake_core_runtime(self, build):
        from agent_workspace.application import runtime as core_runtime

        replacements = {
            "load_mcp_servers": lambda *a, **k: (),
            "load_custom_tool_definitions": lambda *a, **k: (),
            "_load_model_optimizer": lambda *a, **k: [],
            "_load_prompt_assembler": lambda *a, **k: [],
            "load_scheduled_tasks": lambda *a, **k: (),
            "load_openapi_file": lambda *a, **k: (),
            "build_runtime_async": build,
        }
        originals = {name: getattr(core_runtime, name) for name in replacements}
        for name, value in replacements.items():
            setattr(core_runtime, name, value)
        try:
            yield core_runtime
        finally:
            for name, value in originals.items():
                setattr(core_runtime, name, value)

    def test_runtime_activation_extra_tools_and_startup_failure_fallback(self):
        self.write_manifest(manifest())
        store = self.make_store()
        record = store.snapshot()["extensions"][0]
        store.decide(record["request_id"], True, record["digest"])
        self.write_manifest(manifest([
            get_tool(
                tool_call_template={
                    "call_template_type": "http",
                    "url": "http://api.example.test/not-https",
                }
            )
        ]), name="invalid.json")

        calls = []

        async def build(workspace, database, provider_config, **options):
            tools = list(options.get("extra_tools") or ())
            calls.append([tool.spec.name for tool in tools])
            registry = types.SimpleNamespace(
                _tools={tool.spec.name: tool for tool in tools}
            )
            runtime = types.SimpleNamespace(
                service=types.SimpleNamespace(
                    runner=types.SimpleNamespace(_tools=registry)
                ),
                mcp=None,
            )
            return runtime

        with self.fake_core_runtime(build):
            runtime = asyncio.run(
                mobile_extensions.build_mobile_runtime_async(
                    self.root, None, None, extension_consents=store
                )
            )
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(calls[0]), 1)
        self.assertTrue(calls[0][0].startswith("utcp_get_item_"))
        store.bind_runtime(runtime)
        registry = runtime.service.runner._tools
        self.assertIsInstance(
            registry._tools[calls[0][0]], mobile_extensions._ConsentGuardTool
        )
        self.assertTrue(store.snapshot()["extensions"][0]["active"])
        self.assertTrue(any(
            "HTTPS" in error for error in store.snapshot()["configuration_errors"]
        ))

        # A runtime whose registry rejects the extra tools is retried without extensions.
        calls.clear()

        async def failing_first_build(workspace, database, provider_config, **options):
            tools = list(options.get("extra_tools") or ())
            calls.append([tool.spec.name for tool in tools])
            if tools:
                raise ToolError("cannot register extension tools")
            return types.SimpleNamespace(
                service=types.SimpleNamespace(
                    runner=types.SimpleNamespace(_tools=types.SimpleNamespace(_tools={}))
                ),
                mcp=None,
            )

        fallback_store = mobile_extensions.MobileExtensionConsentStore(
            Path(self.temporary.name) / "state2.json", self.root
        )
        fallback_record = next(
            item for item in fallback_store.snapshot()["extensions"]
            if item["identifier"] == ".agent/utcp.json"
        )
        fallback_store.decide(
            fallback_record["request_id"], True, fallback_record["digest"]
        )
        with self.fake_core_runtime(failing_first_build):
            resumed = asyncio.run(
                mobile_extensions.build_mobile_runtime_async(
                    self.root, None, None, extension_consents=fallback_store
                )
            )
        self.assertIsNotNone(resumed)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(calls[0]), 1)
        self.assertEqual(calls[1], [])
        self.assertIn(
            ".agent/utcp.json", fallback_store._runtime_errors
        )
        self.assertIn("UTCP tools could not be registered", fallback_store._runtime_errors[".agent/utcp.json"])


if __name__ == "__main__":
    unittest.main()
