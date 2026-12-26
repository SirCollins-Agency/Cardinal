"""Importing and discovering arbitrary GGUF files outside the pinned catalog."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ANDROID_DIR = Path(__file__).resolve().parents[1]
for path in (ANDROID_DIR, ANDROID_DIR.parent / "src"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

try:
    import httpx  # noqa: F401
except ImportError:  # lightweight checks job has no third-party dependencies
    import types

    stub = types.ModuleType("httpx")
    stub.AsyncClient = object
    stub.HTTPError = Exception
    stub.Timeout = object
    sys.modules.setdefault("httpx", stub)

from mobile_model_manager import ModelManager


class ImportedGgufTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "local-models"
        self.manager = ModelManager(self.root, catalog=[])

    def tearDown(self):
        self.temporary.cleanup()

    def _import(self, model_id="my-org.custom-model", content=b"GGUF" + b"\0" * 60):
        directory = self.root / model_id
        directory.mkdir(parents=True)
        (directory / "model.gguf").write_bytes(content)
        metadata = {
            "model_id": model_id,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "revision": "imported",
            "imported": True,
        }
        (directory / "installed.json").write_text(
            json.dumps(metadata), encoding="utf-8"
        )
        return directory

    def test_imported_gguf_is_listed_verified_and_selectable(self):
        directory = self._import()
        snapshot = self.manager.snapshot()
        record = next(item for item in snapshot["models"] if item["model_id"] == "my-org.custom-model")
        self.assertTrue(record["local_import"])
        self.assertTrue(record["installed"])
        self.assertEqual(record["state"], "installed")
        self.assertEqual(record["size_bytes"], 64)
        self.assertEqual(self.manager.installed_path("my-org.custom-model"), directory / "model.gguf")
        with self.assertRaisesRegex(ValueError, "Imported GGUF"):
            self.manager.start_download("my-org.custom-model")

    def test_bad_magic_symlink_and_metadata_are_rejected(self):
        self._import("bad-magic", b"NOPE" + b"\0" * 60)
        self._import("short", b"GGUF")
        self._import("bad-meta")
        marker = self.root / "bad-meta" / "installed.json"
        data = json.loads(marker.read_text())
        data["sha256"] = "0" * 64
        marker.write_text(json.dumps(data), encoding="utf-8")
        snapshot = self.manager.snapshot()
        by_id = {item["model_id"]: item for item in snapshot["models"]}
        self.assertFalse(by_id["bad-magic"]["installed"])
        self.assertFalse(by_id["short"]["installed"])
        self.assertFalse(by_id["bad-meta"]["installed"])
        with self.assertRaises(ValueError):
            self.manager.installed_path("bad-magic")
        with self.assertRaises(ValueError):
            self.manager.installed_path("short")

    def test_tampered_weights_fail_integrity_validation(self):
        directory = self._import()
        weights = directory / "model.gguf"
        self.manager.installed_path("my-org.custom-model")
        weights.write_bytes(b"GGUF" + b"x" * 60)
        with self.assertRaises(ValueError):
            self.manager.installed_path("my-org.custom-model")
        snapshot = self.manager.snapshot()
        record = next(item for item in snapshot["models"] if item["model_id"] == "my-org.custom-model")
        self.assertFalse(record["installed"])
        self.assertEqual(record["state"], "failed")

    def test_remove_deletes_imported_model_and_state(self):
        directory = self._import()
        self.manager.remove("my-org.custom-model")
        self.assertFalse(directory.exists())
        self.assertFalse(any(item["model_id"] == "my-org.custom-model" for item in self.manager.snapshot()["models"]))
        self.assertNotIn("my-org.custom-model", self.manager._states)


if __name__ == "__main__":
    unittest.main()

class PrivacyRouteImportedModelTests(unittest.TestCase):
    def test_arbitrary_imported_model_is_selected_when_installed(self):
        import mobile_privacy_route as route

        imported = {
            "model_id": "my-org.custom-model",
            "installed": True,
            "kind": "model",
            "minimum_available_ram_bytes": 1024,
        }
        chosen = route.choose([imported], available=8 * 1024 ** 3)
        self.assertEqual(chosen["model_id"], "my-org.custom-model")
        self.assertIsNone(route.choose([dict(imported, installed=False)], available=8 * 1024 ** 3))

    def test_catalog_preference_still_ranks_before_unknown_imports(self):
        import mobile_privacy_route as route

        known = {
            "model_id": "qwen3.5-0.8b-q4-k-m",
            "installed": True,
            "kind": "model",
            "minimum_available_ram_bytes": 1024,
        }
        imported = {
            "model_id": "my-org.custom-model",
            "installed": True,
            "kind": "model",
            "minimum_available_ram_bytes": 1024,
        }
        self.assertEqual(
            route.choose([imported, known], available=8 * 1024 ** 3)["model_id"],
            "qwen3.5-0.8b-q4-k-m",
        )
