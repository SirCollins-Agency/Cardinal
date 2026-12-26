"""Host-side tests for the embedded Python -> Kotlin -> Rust native bridge.

Run: python -m unittest discover -s "for Android/tests" -p "test_cardinal_*.py"
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ANDROID_DIR = Path(__file__).resolve().parents[1]
if str(ANDROID_DIR) not in sys.path:
    sys.path.insert(0, str(ANDROID_DIR))

import cardinal_graph as graph  # noqa: E402
import cardinal_native as native  # noqa: E402


class FakeBridge:
    def __init__(self, status=None, verify=None):
        self.status_value = status if status is not None else json.dumps(
            {"available": True, "version": "cardinal-core/2.1.0"}
        )
        self.verify_value = verify if verify is not None else json.dumps(
            {"ok": True, "version": "cardinal-core/2.1.0", "events": 0}
        )

    def statusJson(self):
        if isinstance(self.status_value, Exception):
            raise self.status_value
        return self.status_value

    def verifyThread(self, raw):
        if isinstance(self.verify_value, Exception):
            raise self.verify_value
        return self.verify_value


class NativeBridgeTests(unittest.TestCase):
    def setUp(self):
        native.reset_cache_for_tests()
        self._original_bridge = native._bridge
        self._original_checked = native._checked

    def tearDown(self):
        native._bridge = self._original_bridge
        native._checked = self._original_checked

    def install(self, bridge):
        native._bridge = bridge
        native._checked = True

    def test_host_fallback_is_reported_honestly(self):
        self.install(None)
        self.assertFalse(native.available())
        status = native.status()
        self.assertFalse(status["available"])
        self.assertEqual(status["runtime"], "host-python")
        self.assertIn("Chaquopy", status["error"])
        self.assertIsNone(native.verify_thread(b""))

    def test_android_status_and_verification_pass_through(self):
        self.install(FakeBridge())
        self.assertTrue(native.available())
        self.assertEqual(native.status()["version"], "cardinal-core/2.1.0")
        result = native.verify_thread(b"bundle")
        self.assertTrue(result["ok"])
        self.assertEqual(result["events"], 0)

    def test_malformed_or_failing_bridge_results_are_reported(self):
        self.install(FakeBridge(status="not json", verify=RuntimeError("boom")))
        self.assertFalse(native.status()["available"])
        self.assertIn("native status failed", native.status()["error"])
        result = native.verify_thread(b"bundle")
        self.assertFalse(result["ok"])
        self.assertIn("native verification failed", result["error"])

    def test_non_object_bridge_results_are_rejected(self):
        self.install(FakeBridge(status="[]", verify="[]"))
        self.assertFalse(native.status()["available"])
        self.assertIn("non-object", native.status()["error"])
        result = native.verify_thread(b"bundle")
        self.assertFalse(result["ok"])
        self.assertIn("non-object", result["error"])

    def test_graph_validation_and_export_fail_closed_when_native_rejects(self):
        self.install(FakeBridge(verify=json.dumps(
            {"ok": False, "error": "cardinal-thread verification failed: tampered"}
        )))
        with tempfile.TemporaryDirectory() as directory:
            store = graph.CardinalGraph(directory)
            with self.assertRaisesRegex(ValueError, "native cardinal-core verification failed"):
                store.validate_thread(b"bundle")
            with self.assertRaisesRegex(ValueError, "failed native cardinal-core verification"):
                store.export_thread()


if __name__ == "__main__":
    unittest.main()
