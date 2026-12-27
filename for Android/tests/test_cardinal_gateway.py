"""Gateway auth/scope boundaries for /v1/*, /mobile/fabric/* and /mobile/extensions/*."""

from __future__ import annotations

import asyncio
import contextlib
import http.client
import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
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

import cardinal_fabric as fabric  # noqa: E402
import mobile_extensions  # noqa: E402
import mobile_gateway  # noqa: E402
from mobile_management import MobileManagement  # noqa: E402

STARTUP_TOKEN = "startup-token-for-gateway-tests"
UTCP_MANIFEST = {
    "manual_version": "1.0.0",
    "tools": [
        {
            "name": "get_item",
            "description": "Fetch one item",
            "inputs": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
            },
            "tool_call_template": {
                "call_template_type": "http",
                "url": "https://api.example.test/items/{id}",
                "http_method": "GET",
                "content_type": "application/json",
            },
        }
    ],
}


class _FakeModels:
    def snapshot(self):
        return {"models": [], "embedding_models": [], "speech_models": [], "vision_components": []}

    def aclose(self):
        return None


class _Controller:
    default_model = "cardinal/auto"
    default_reasoning_effort = "auto"
    base_url = ""

    def __init__(self, runtime, consents=None):
        self.runtime = runtime
        self.extension_consents = consents

    @contextlib.asynccontextmanager
    async def maintenance(self):
        yield

    def status(self):
        return {
            "state": "ready",
            "active_task_id": None,
            "queued_tasks": 0,
        }


class _Harness:
    """Run a real MobileGateway with a minimal management object in a loop thread."""

    def __init__(self, root: Path, config: dict | None = None):
        self.root = root
        self.workspace = root / "workspace"
        self.workspace.mkdir(parents=True, exist_ok=True)
        (self.workspace / ".agent").mkdir(exist_ok=True)
        (self.workspace / ".agent" / "utcp.json").write_text(
            json.dumps(UTCP_MANIFEST), encoding="utf-8"
        )
        self.data = root / "data"
        self.data.mkdir(parents=True, exist_ok=True)
        self.clock = [1000.0]
        self.store = fabric.FabricConfigStore(self.data / "fabric")
        if config is not None:
            self.store.save(config)
        self.extension_store = mobile_extensions.MobileExtensionConsentStore(
            self.data / "extensions.json", self.workspace
        )
        registry = types.SimpleNamespace(_tools={})
        self.mgmt_runtime = types.SimpleNamespace(
            service=types.SimpleNamespace(
                _execution_workspace=str(self.workspace),
                runner=types.SimpleNamespace(_tools=registry),
            )
        )
        self.controller = _Controller(self.mgmt_runtime, self.extension_store)
        self.management = object.__new__(MobileManagement)
        self.management.runtime = self.mgmt_runtime
        self.management.controller = self.controller
        self.management.workspace = self.workspace
        self.management.data = self.data
        self.management.models = _FakeModels()
        self.management.require_idle = lambda: None
        self.management._job = None

        self.gateway_runtime = types.SimpleNamespace(
            service=types.SimpleNamespace(), database=None
        )
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        try:
            self.gateway = asyncio.run_coroutine_threadsafe(
                self._create_gateway(), self.loop
            ).result(timeout=10)
        except BaseException:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join(timeout=5)
            self.loop.close()
            raise
        self.port = self.gateway._server.server_address[1]

    async def _create_gateway(self):
        gateway = mobile_gateway.MobileGateway(
            self.gateway_runtime,
            self.controller,
            host="127.0.0.1",
            port=0,
            token=STARTUP_TOKEN,
            clock=lambda: self.clock[0],
        )
        gateway.start()
        gateway.management = self.management
        return gateway

    def close(self):
        self.gateway.management = None
        self.gateway.stop()
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)
        self.loop.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        payload: object | None = None,
        raw_body: bytes | None = None,
        headers: dict[str, str] | None = None,
        content_length: int | None = None,
    ):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        request_headers = dict(headers or {})
        if token is not None:
            request_headers["Authorization"] = f"Bearer {token}"
        if raw_body is not None:
            body = raw_body
            request_headers.setdefault("Content-Type", "application/json")
        elif payload is not None:
            body = json.dumps(payload).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        else:
            body = None
        if content_length is not None:
            request_headers["Content-Length"] = str(content_length)
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        raw = response.read()
        status = response.status
        connection.close()
        return status, json.loads(raw) if raw else None


class GatewayBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.harness: _Harness | None = None

    def tearDown(self):
        if self.harness is not None:
            self.harness.close()
        self.temporary.cleanup()

    def start(self, config: dict | None = None) -> _Harness:
        self.harness = _Harness(self.root, config)
        return self.harness

    def issue(self, h: _Harness, *scopes: str, ttl: float | None = 3600.0) -> str:
        return h.gateway.issue_token(scopes=tuple(scopes), ttl_seconds=ttl)

    def test_gateway_auth_host_token_ttl_and_revocation(self):
        h = self.start()
        status, body = h.request("GET", "/health")
        self.assertEqual(status, 401)
        self.assertEqual(body, {"error": "unauthorized"})

        status, body = h.request(
            "GET", "/health", headers={"Host": "evil.example"}
        )
        self.assertEqual(status, 400)
        self.assertEqual(body, {"error": "invalid host header"})

        read = self.issue(h, "read")
        status, body = h.request("GET", "/health", token=read)
        self.assertEqual((status, body), (200, {"ok": True, "mobile": True}))

        expired = self.issue(h, "read", ttl=10.0)
        status, _ = h.request("GET", "/health", token=expired)
        self.assertEqual(status, 200)
        h.clock[0] += 11
        status, _ = h.request("GET", "/health", token=expired)
        self.assertEqual(status, 401)

        revoked = self.issue(h, "read")
        self.assertTrue(h.gateway.revoke_token(revoked))
        status, _ = h.request("GET", "/health", token=revoked)
        self.assertEqual(status, 401)

        with self.assertRaises(ValueError):
            h.gateway.issue_token(scopes=("admin",))
        with self.assertRaises(ValueError):
            h.gateway.issue_token(scopes=("read",), ttl_seconds=0)

    def test_v1_models_and_chat_require_scopes_and_enforce_loopback(self):
        config = fabric.normalize_config(
            {
                "privacy_mode": "allow_lan",
                "loopback_openai": {"enabled": False, "model_alias": "cardinal/auto"},
                "providers": [
                    {
                        "id": "ollama-lan",
                        "kind": "ollama",
                        "lane": "lan",
                        "endpoint": "http://192.168.1.20:11434/v1",
                        "models": ["qwen3:4b"],
                        "capabilities": [],
                    }
                ],
            }
        )
        h = self.start(config)
        read = self.issue(h, "read")
        write = self.issue(h, "write")
        approval = self.issue(h, "approval")

        # /v1/models needs read scope; loopback disabled maps to 403.
        for token in (None, write, approval):
            with self.subTest(models_token=token):
                status, body = h.request("GET", "/v1/models", token=token)
                self.assertEqual(status, 401)
        status, body = h.request("GET", "/v1/models", token=read)
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "loopback_disabled")

        # /v1/chat/completions needs write scope.
        chat = {
            "model": "cardinal/auto",
            "messages": [{"role": "user", "content": "hello"}],
        }
        for token in (None, read, approval):
            with self.subTest(chat_token=token):
                status, body = h.request(
                    "POST", "/v1/chat/completions", token=token, payload=chat
                )
                self.assertEqual(status, 401)
        status, body = h.request(
            "POST", "/v1/chat/completions", token=write, payload=chat
        )
        self.assertEqual(status, 403)
        self.assertEqual(body["error"]["code"], "loopback_disabled")

        # Request JSON validation happens before the fabric call.
        status, body = h.request(
            "POST", "/v1/chat/completions", token=write, raw_body=b"{broken"
        )
        self.assertEqual((status, body), (400, {"error": "invalid JSON"}))
        status, body = h.request(
            "POST", "/v1/chat/completions", token=write, payload=[chat]
        )
        self.assertEqual((status, body), (400, {"error": "body must be a JSON object"}))
        status, body = h.request(
            "POST",
            "/v1/chat/completions",
            token=write,
            raw_body=b"",
            content_length=mobile_gateway._MAX_BODY_BYTES + 1,
        )
        self.assertEqual(status, 413)
        self.assertEqual(body, {"error": "payload too large"})

        # Enabling loopback exposes models and routes provider requests.
        updated = h.store.update(
            {"loopback_openai": {"enabled": True, "model_alias": "cardinal/auto"}}
        )
        self.assertTrue(updated["loopback_openai"]["enabled"])
        status, body = h.request("GET", "/v1/models", token=read)
        self.assertEqual(status, 200)
        model_ids = {item["id"] for item in body["data"]}
        self.assertIn("cardinal/auto", model_ids)
        self.assertIn("ollama-lan/qwen3:4b", model_ids)

        # A no-tools LAN provider may not serve a tools request.
        status, body = h.request(
            "POST",
            "/v1/chat/completions",
            token=write,
            payload={
                "model": "ollama-lan/qwen3:4b",
                "messages": [{"role": "user", "content": "call a tool"}],
                "tools": [
                    {
                        "type": "function",
                        "function": {"name": "lookup", "parameters": {"type": "object"}},
                    }
                ],
            },
        )
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["code"], "capability_missing")
        self.assertIn("tools", body["cardinal"]["decision"]["constraints"]["requires"])

    def test_fabric_key_delete_clears_provider_reference(self):
        h = self.start(
            fabric.normalize_config(
                {
                    "privacy_mode": "allow_cloud",
                    "providers": [{
                        "id": "cloud-api", "kind": "openai-compatible", "lane": "cloud",
                        "endpoint": "https://api.example.test/v1", "models": ["large-model"],
                        "capabilities": ["tools"],
                    }],
                }
            )
        )

        class Credentials:
            def __init__(self):
                self.values = {}

            def set(self, key, value):
                self.values[key] = value

            def get(self, key):
                return self.values.get(key)

            def delete(self, key):
                self.values.pop(key, None)

        credentials = Credentials()
        h.management._fabric_credentials = lambda: credentials
        writer_approver = self.issue(h, "write", "approval")
        status, body = h.request(
            "POST", "/mobile/fabric/providers/key", token=writer_approver,
            payload={"provider_id": "cloud-api", "api_key": "test-secret-value"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["config"]["providers"][0]["api_key_ref"], "cloud-api")
        self.assertEqual(
            credentials.values[h.management._fabric_key_target("cloud-api")],
            "test-secret-value",
        )
        status, body = h.request(
            "POST", "/mobile/fabric/providers/key/delete", token=writer_approver,
            payload={"provider_id": "cloud-api"},
        )
        self.assertEqual(status, 200)
        self.assertIsNone(body["config"]["providers"][0]["api_key_ref"])
        self.assertNotIn(h.management._fabric_key_target("cloud-api"), credentials.values)
        self.assertIsNone(h.store.load()["providers"][0]["api_key_ref"])
        status, body = h.request("GET", "/mobile/fabric/config", token=self.issue(h, "read"))
        self.assertEqual(status, 200)
        self.assertIsNone(body["config"]["providers"][0]["api_key_ref"])

    def test_fabric_config_and_extension_routes_require_scopes(self):
        h = self.start(
            fabric.normalize_config(
                {
                    "privacy_mode": "allow_lan",
                    "loopback_openai": {"enabled": True, "model_alias": "cardinal/auto"},
                }
            )
        )
        read = self.issue(h, "read")
        write = self.issue(h, "write")
        approval = self.issue(h, "approval")
        writer_approver = self.issue(h, "write", "approval")

        # GET /mobile/fabric/config requires read scope.
        status, _ = h.request("GET", "/mobile/fabric/config", token=write)
        self.assertEqual(status, 401)
        status, body = h.request("GET", "/mobile/fabric/config", token=read)
        self.assertEqual(status, 200)
        self.assertTrue(body["config"]["loopback_openai"]["enabled"])

        # POST /mobile/fabric/config requires write and approval scopes.
        change = {"loopback_openai": {"enabled": False, "model_alias": "cardinal/auto"}}
        for token in (write, approval, read):
            with self.subTest(config_token=token):
                status, body = h.request(
                    "POST", "/mobile/fabric/config", token=token, payload=change
                )
                self.assertEqual(status, 401)
        self.assertTrue(h.store.load()["loopback_openai"]["enabled"])
        status, body = h.request(
            "POST", "/mobile/fabric/config", token=writer_approver, payload=change
        )
        self.assertEqual(status, 200)
        self.assertFalse(body["config"]["loopback_openai"]["enabled"])
        self.assertFalse(h.store.load()["loopback_openai"]["enabled"])

        # /mobile/fabric/openai/chat is a write-scope translation route that also enforces
        # the loopback setting; read-only tokens cannot reach it.
        chat = {"model": "cardinal/auto", "messages": [{"role": "user", "content": "hi"}]}
        status, _ = h.request(
            "POST", "/mobile/fabric/openai/chat", token=read, payload=chat
        )
        self.assertEqual(status, 401)
        for token in (write, writer_approver):
            with self.subTest(chat_token=token):
                status, body = h.request(
                    "POST", "/mobile/fabric/openai/chat", token=token, payload=chat
                )
                self.assertEqual(status, 403)
                self.assertEqual(body["error"]["code"], "loopback_disabled")

        # GET /mobile/extensions requires read and returns the UTCP consent inventory.
        status, _ = h.request("GET", "/mobile/extensions", token=write)
        self.assertEqual(status, 401)
        status, body = h.request("GET", "/mobile/extensions", token=read)
        self.assertEqual(status, 200)
        self.assertEqual(len(body["extensions"]), 1)
        record = body["extensions"][0]
        self.assertEqual(record["kind"], "utcp")
        self.assertEqual(record["status"], "pending")
        self.assertEqual(body["utcp"]["manifest_count"], 1)

        # Resolve requires approval; revoke requires write and approval.
        resolve_payload = {
            "request_id": record["request_id"],
            "allowed": True,
            "digest": record["digest"],
        }
        status, _ = h.request(
            "POST", "/mobile/extensions/resolve", token=write, payload=resolve_payload
        )
        self.assertEqual(status, 401)
        status, body = h.request(
            "POST", "/mobile/extensions/resolve", token=approval, payload=resolve_payload
        )
        self.assertEqual(status, 200)
        approved = body["extensions"][0]
        self.assertEqual(approved["status"], "approved")

        # Invalid decisions map to a 400 JSON error through dispatch().
        status, body = h.request(
            "POST",
            "/mobile/extensions/resolve",
            token=approval,
            payload={
                "request_id": approved["request_id"],
                "allowed": "yes",
                "digest": approved["digest"],
            },
        )
        self.assertEqual(status, 400)
        self.assertIn("explicit boolean", body["error"])

        revoke_payload = {
            "request_id": approved["request_id"],
            "digest": approved["digest"],
        }
        for token in (write, approval):
            with self.subTest(revoke_token=token):
                status, _ = h.request(
                    "POST", "/mobile/extensions/revoke", token=token, payload=revoke_payload
                )
                self.assertEqual(status, 401)
        status, body = h.request(
            "POST",
            "/mobile/extensions/revoke",
            token=writer_approver,
            payload=revoke_payload,
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["extensions"][0]["status"], "revoked")
        self.assertFalse(body["extensions"][0]["active"])

        # Without a consent store the same route reports read-only workspace inventory.
        h.controller.extension_consents = None
        status, body = h.request("GET", "/mobile/extensions", token=read)
        self.assertEqual(status, 200)
        self.assertTrue(body["read_only"])
        self.assertFalse(body["available"])
        self.assertEqual(body["inventory"]["total"], 1)
        self.assertEqual(body["declarations"][0]["status"], "available")

    def test_session_meta_context_routes_persist_and_require_scopes(self):
        h = self.start()
        read = self.issue(h, "read")
        write = self.issue(h, "write")
        payload = {
            "session_id": "session-context",
            "context": {
                "consent": True,
                "charter": "Answer plainly.",
                "brief": "Review the release.",
                "outcome": "A signed APK.",
            },
        }
        with mock.patch.dict(os.environ, {"AGENT_WORKSPACE_DATA_DIR": str(h.data)}):
            status, _ = h.request(
                "POST", "/mobile/session-meta/context", token=read, payload=payload
            )
            self.assertEqual(status, 401)
            status, _ = h.request(
                "POST", "/mobile/session-meta/context", payload=payload
            )
            self.assertEqual(status, 401)

            status, body = h.request(
                "POST", "/mobile/session-meta/context", token=write, payload=payload
            )
            self.assertEqual(status, 200)
            entry = body["context"]["session-context"]
            self.assertTrue(entry["consent"])
            self.assertEqual(entry["brief"], "Review the release.")
            self.assertIsNotNone(entry["consented_at"])

            status, body = h.request("GET", "/mobile/session-meta", token=read)
            self.assertEqual(status, 200)
            self.assertEqual(body["context"]["session-context"]["outcome"], "A signed APK.")
            status, _ = h.request("GET", "/mobile/session-meta", token=write)
            self.assertEqual(status, 401)

            status, body = h.request(
                "POST",
                "/mobile/session-meta/context",
                token=write,
                payload={"session_id": "session-context", "consent": "yes"},
            )
            self.assertEqual(status, 400)
            self.assertIn("consent", body["error"])

            status, body = h.request(
                "POST",
                "/mobile/session-meta/context/clear",
                token=read,
                payload={"session_id": "session-context"},
            )
            self.assertEqual(status, 401)
            status, body = h.request(
                "POST",
                "/mobile/session-meta/context/clear",
                token=write,
                payload={"session_id": "session-context"},
            )
            self.assertEqual(status, 200)
            self.assertNotIn("session-context", body["context"])
            status, body = h.request("GET", "/mobile/session-meta", token=read)
            self.assertNotIn("session-context", body["context"])

    def test_management_dispatch_maps_permission_error_to_403(self):
        class _DeniedManagement(MobileManagement):
            async def get(self, path, query):
                raise PermissionError("fabric access denied")

            async def post(self, path, payload):
                raise PermissionError("fabric access denied")

        management = object.__new__(_DeniedManagement)
        for method in ("GET", "POST"):
            status, body = asyncio.run(
                _DeniedManagement.dispatch(management, method, "/anything", {})
            )
            self.assertEqual(status, 403)
            self.assertEqual(body, {"error": "fabric access denied"})


if __name__ == "__main__":
    unittest.main()
