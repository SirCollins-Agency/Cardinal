"""Cardinal Intelligence Fabric tests (stdlib unittest; run on host and in CI).

Run: python -m unittest discover -s "for Android/tests" -p "test_cardinal_*.py"
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ANDROID_DIR = Path(__file__).resolve().parents[1]
if str(ANDROID_DIR) not in sys.path:
    sys.path.insert(0, str(ANDROID_DIR))

import cardinal_bench as bench  # noqa: E402
import cardinal_cbor as cbor  # noqa: E402
import cardinal_fabric as fabric  # noqa: E402
import cardinal_graph as graph  # noqa: E402

# Shared with cardinal-core-rust/tests (cross-language golden vectors).
VECTOR_ENVELOPE_1_HEX = (
    "ab017363617264696e616c2d656e76656c6f70652f31025000112233445566778899aabbccddeeff"
    "036b61756469742e726f757465046863617264696e616c051b0000019b2dcd7c0006666661627269"
    "6307a2016464656d6f020308677472757374656409400a010ba166736f7572636567766563746f7273"
)
VECTOR_ENVELOPE_1_HASH = "3600afef4ae72a46250473b56563e6b640c03ab85a2e59071139463547d3ee12"
VECTOR_ENVELOPE_2_HEX = (
    "ab017363617264696e616c2d656e76656c6f70652f310250ffeeddccbbaa99887766554433221100"
    "037167726170682e6e6f64652e757073657274046863617264696e616c051b0000019b2dcd7c0106"
    "6764656661756c7407aa01666e5f64656d6f02646e6f74650377436f6e7465787420696e2e204163"
    "74696f6e206f75742e046764656661756c7405647573657206fb3feccccccccccccd07a0081b0000"
    "019b2dcd7c0109f60aa2616e26647461677382616161620864757365720958203600afef4ae72a46"
    "250473b56563e6b640c03ab85a2e59071139463547d3ee120a020ba0"
)
VECTOR_ENVELOPE_2_HASH = "bbb852296454a498f202a1e30f094753249dff9542abeae0d801a7f8f52e0e3d"


class CborTests(unittest.TestCase):
    def test_rfc8949_vectors(self):
        vectors = [
            (0, "00"), (1, "01"), (10, "0a"), (23, "17"), (24, "1818"), (100, "1864"),
            (1000, "1903e8"), (1000000, "1a000f4240"), (1000000000000, "1b000000e8d4a51000"),
            (-1, "20"), (-10, "29"), (-100, "3863"), (-1000, "3903e7"), (1.0, "f93c00"),
            (1.5, "f93e00"), (65504.0, "f97bff"), (100000.0, "fa47c35000"),
            (1.1, "fb3ff199999999999a"), (0.0, "f90000"), (-0.0, "f98000"),
            (float("inf"), "f97c00"), (float("-inf"), "f9fc00"),
            (b"", "40"), (b"\x01\x02\x03\x04", "4401020304"), ("", "60"), ("a", "6161"),
            ("IETF", "6449455446"), (["a", {"b": "c"}], "826161a161626163"),
            ({"a": 1, "b": [2, 3]}, "a26161016162820203"),
        ]
        for value, expected in vectors:
            with self.subTest(value=value):
                self.assertEqual(cbor.dumps_hex(value), expected)
                decoded = cbor.loads_hex(expected)
                if isinstance(value, float):
                    self.assertEqual(decoded, value)
                    self.assertEqual(math.copysign(1.0, decoded), math.copysign(1.0, value))
                else:
                    self.assertEqual(decoded, value)
                    self.assertIs(type(decoded), type(value))

    def test_canonical_maps_and_nan(self):
        self.assertEqual(cbor.dumps_hex({"b": 1, "a": 2}), "a2616102616201")
        self.assertEqual(cbor.dumps_hex({10: 1, 100: 2, "a": 3}), "a30a01186402616103")
        self.assertEqual(cbor.dumps_hex(float("nan")), "f97e00")
        self.assertEqual(cbor.dumps_hex(cbor.CBORTag(1, 1363896240)), "c11a514b67b0")
        self.assertTrue(cbor.is_canonical(cbor.dumps({"x": [1, 2, {"z": None}]})))
        self.assertFalse(cbor.is_canonical(bytes.fromhex("a2616201616102")))
        self.assertEqual(cbor.loads_hex("9f0102ff"), [1, 2])

    def test_bignums_and_errors(self):
        for value in (2 ** 64, 2 ** 80 + 7, -(2 ** 64) - 1, -(2 ** 100)):
            self.assertEqual(cbor.loads(cbor.dumps(value)), value)
        for bad in (b"", b"\x18", b"\x01\x01", b"\xa2\x61a\x01\x61a\x02", b"\xfa\x00\x00"):
            with self.assertRaises(cbor.CBORError):
                cbor.loads(bad)
        with self.assertRaises(cbor.CBORError):
            cbor.dumps(object())

    def test_int_key_map_roundtrip(self):
        value = {"1": {"2": [1, {"3": None}]}}
        encoded = cbor.encode_int_key_map(value)
        self.assertEqual(encoded, {1: {2: [1, {3: None}]}})
        self.assertEqual(cbor.decode_int_key_map(cbor.loads(cbor.dumps(encoded))), {"1": {"2": [1, {"3": None}]}})


class GoldenVectorTests(unittest.TestCase):
    def test_envelope_vectors(self):
        first = {
            1: "cardinal-envelope/1", 2: bytes.fromhex("00112233445566778899aabbccddeeff"),
            3: "audit.route", 4: "cardinal", 5: 1766000000000, 6: "fabric",
            7: {1: "demo", 2: 3}, 8: "trusted", 9: b"", 10: 1, 11: {"source": "vectors"},
        }
        encoded = cbor.dumps(first)
        self.assertEqual(encoded.hex(), VECTOR_ENVELOPE_1_HEX)
        digest = hashlib.sha256(encoded).hexdigest()
        self.assertEqual(digest, VECTOR_ENVELOPE_1_HASH)
        second = {
            1: "cardinal-envelope/1", 2: bytes.fromhex("ffeeddccbbaa99887766554433221100"),
            3: "graph.node.upsert", 4: "cardinal", 5: 1766000000001, 6: "default",
            7: {1: "n_demo", 2: "note", 3: "Context in. Action out.", 4: "default", 5: "user",
                6: 0.9, 7: {}, 8: 1766000000001, 9: None,
                10: {"tags": ["a", "b"], "n": -7}},
            8: "user", 9: bytes.fromhex(digest), 10: 2, 11: {},
        }
        encoded2 = cbor.dumps(second)
        self.assertEqual(encoded2.hex(), VECTOR_ENVELOPE_2_HEX)
        self.assertEqual(hashlib.sha256(bytes.fromhex(digest) + encoded2).hexdigest(), VECTOR_ENVELOPE_2_HASH)


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = graph.CardinalGraph(self.temp.name)
        self.a = self.store.add_node(
            kind="note", label="Project alpha plan", workspace="work",
            data={"text": "launch checklist", "priority": 2}, taint="user", ts_ms=1000,
        )
        self.b = self.store.add_node(
            kind="entity", label="Alice", workspace="work", taint="user", ts_ms=2000,
        )
        self.edge = self.store.add_edge(
            src=self.a["node_id"], dst=self.b["node_id"], kind="mentions", ts_ms=3000,
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_chain_and_audit(self):
        chain = self.store.verify_chain()
        self.assertTrue(chain["ok"], chain)
        self.assertEqual(chain["events"], 3)
        receipt = self.store.record_audit("route", "route_request", {"model": "qwen"})
        self.assertTrue(self.store.verify_chain()["ok"])
        log = self.store.audit_log()
        self.assertEqual(log[0]["kind"], "audit.route")
        self.assertEqual(log[0]["hash"], receipt["hash"])

    def test_tamper_detection(self):
        connection = sqlite3.connect(self.store.db_path)
        raw = connection.execute("SELECT cbor FROM events WHERE seq = 2").fetchone()[0]
        tampered = bytearray(raw)
        tampered[-1] ^= 0x01
        connection.execute("UPDATE events SET cbor = ? WHERE seq = 2", (bytes(tampered),))
        connection.commit()
        connection.close()
        chain = self.store.verify_chain()
        self.assertFalse(chain["ok"])
        self.assertTrue(any("event 2" in error for error in chain["errors"]))

    def test_query_neighbors_forget_projection(self):
        self.assertEqual([item["node_id"] for item in self.store.query("alpha")], [self.a["node_id"]])
        self.assertEqual(len(self.store.query(workspace="work", node_kind="entity")), 1)
        self.assertEqual(len(self.store.query(taint="user", text="Alice")), 1)
        neighbor = self.store.neighbors(self.b["node_id"], depth=1)
        self.assertEqual(len(neighbor["nodes"]), 2)
        self.assertEqual(len(neighbor["edges"]), 1)
        self.assertEqual(self.store.get_node(self.a["node_id"])["data"]["priority"], 2)
        with self.assertRaises(ValueError):
            self.store.add_edge(src=self.a["node_id"], dst="n_missing", kind="mentions")
        before = self.store.stats()
        rebuilt = self.store.rebuild_projection()
        self.assertEqual((rebuilt["nodes_after"], rebuilt["edges_after"]),
                         (before["nodes"], before["edges"]))
        self.store.forget(self.a["node_id"])
        self.assertIsNone(self.store.get_node(self.a["node_id"]))
        self.assertEqual(self.store.edges(), [])
        self.assertTrue(self.store.verify_chain()["ok"])
        with self.assertRaises(KeyError):
            self.store.forget("n_missing")

    def test_ttl_visibility_and_prune(self):
        expiring = self.store.add_node(
            kind="evidence", label="temporary snippet", taint="untrusted",
            ttl_s=10, ts_ms=1000,
        )
        self.assertEqual(len(self.store.query("temporary", now_ms=5000)), 1)
        self.assertEqual(len(self.store.query("temporary", now_ms=20000)), 0)
        # A non-expiring edge to an expiring node must not survive the prune as a dangling edge.
        self.store.add_edge(
            src=self.a["node_id"], dst=expiring["node_id"], kind="cites", ts_ms=2000,
        )
        self.store.prune_expired(now_ms=12000)
        self.assertIsNone(self.store.get_node(expiring["node_id"]))
        self.assertEqual([edge["edge_id"] for edge in self.store.edges()], [self.edge["edge_id"]])
        stats = self.store.stats()
        rebuilt = self.store.rebuild_projection()
        self.assertEqual(
            (rebuilt["nodes_after"], rebuilt["edges_after"]),
            (stats["nodes"], stats["edges"]),
        )
        self.assertTrue(self.store.verify_chain()["ok"])

    def test_prune_removes_expired_edge_and_forget_accepts_expired_node(self):
        stale = self.store.add_node(
            kind="fact", label="stale fact", taint="user", ttl_s=5, ts_ms=1000,
        )
        self.store.add_edge(
            src=stale["node_id"], dst=self.a["node_id"], kind="mentions",
            ttl_s=5, ts_ms=1000,
        )
        self.assertEqual(len(self.store.edges(node_id=stale["node_id"], include_expired=True)), 1)
        self.store.prune_expired(now_ms=10000)
        self.assertEqual(self.store.edges(node_id=stale["node_id"], include_expired=True), [])
        expired = self.store.add_node(
            kind="fact", label="left until forgotten", taint="user", ttl_s=5, ts_ms=1000,
        )
        self.assertIsNone(self.store.get_node(expired["node_id"], now_ms=20000))
        receipt = self.store.forget(expired["node_id"])
        self.assertEqual(receipt["kind"], "graph.node.forget")
        self.assertIsNone(self.store.get_node(expired["node_id"], include_expired=True))
        self.assertTrue(self.store.verify_chain()["ok"])

    def test_blobs_and_thread_export_import(self):
        blob = self.store.store_blob(b"cardinal payload", "text/plain")
        self.assertEqual(self.store.get_blob(blob["digest"]), b"cardinal payload")
        self.assertEqual(blob["uri"], f"cas://sha256/{blob['digest']}")
        exported = self.store.export_thread()
        summary = graph.CardinalGraph.validate_thread(exported["bundle"])
        self.assertEqual(summary["events"], 3)
        self.assertEqual(summary["head"], exported["head"])
        with tempfile.TemporaryDirectory() as other_dir:
            other = graph.CardinalGraph(other_dir)
            imported = other.import_thread(exported["bundle"])
            self.assertEqual(imported["nodes"], 2)
            self.assertEqual(other.get_blob(blob["digest"]), b"cardinal payload")
            self.assertTrue(other.verify_chain()["ok"])
            self.assertEqual(len(other.query("alpha")), 1)
        tampered = bytearray(exported["bundle"])
        position = bytes(tampered).find(b"launch checklist")
        self.assertGreater(position, 0)
        tampered[position] ^= 0x01
        with self.assertRaises((ValueError, cbor.CBORError)):
            graph.CardinalGraph.validate_thread(bytes(tampered))
        blob_tampered = bytearray(exported["bundle"])
        blob_position = bytes(blob_tampered).find(b"cardinal payload")
        self.assertGreater(blob_position, 0)
        blob_tampered[blob_position] ^= 0x01
        with self.assertRaises((ValueError, cbor.CBORError)):
            graph.CardinalGraph.validate_thread(bytes(blob_tampered))

    def test_secret_nodes_excluded_from_export(self):
        self.store.add_node(kind="fact", label="secret token", taint="secret")
        exported = self.store.export_thread()
        self.assertEqual(exported["nodes"], 2)
        self.assertNotIn(b"secret token", exported["bundle"])
        full = self.store.export_thread(include_secret=True, include_blobs=False)
        self.assertEqual(full["nodes"], 3)
        self.assertIn(b"secret token", full["bundle"])

    def test_export_file(self):
        target = Path(self.temp.name) / "exports" / "thread.cardinal-thread"
        result = self.store.export_thread(target)
        self.assertTrue(target.is_file())
        self.assertEqual(result["bytes"], target.stat().st_size)
        self.assertTrue(graph.CardinalGraph.validate_thread(target.read_bytes())["head"])

    def test_forget_cascade_false_rejects_incident_edges(self):
        before = self.store.stats()
        with self.assertRaisesRegex(ValueError, "incident edges"):
            self.store.forget(self.a["node_id"], cascade=False)
        self.assertIsNotNone(self.store.get_node(self.a["node_id"]))
        self.assertEqual(len(self.store.edges()), 1)
        self.assertEqual(self.store.stats()["events"], before["events"])
        self.assertTrue(self.store.verify_chain()["ok"])

        isolated = self.store.add_node(kind="note", label="isolated", ts_ms=4000)
        self.store.forget(isolated["node_id"], cascade=False)
        self.assertIsNone(self.store.get_node(isolated["node_id"]))
        self.assertEqual(len(self.store.edges()), 1)
        self.assertTrue(self.store.verify_chain()["ok"])

        other = self.store.add_node(kind="note", label="other", ts_ms=5000)
        other_edge = self.store.add_edge(
            src=self.b["node_id"], dst=other["node_id"], kind="supports", ts_ms=6000
        )
        with self.assertRaises(ValueError):
            self.store.forget(self.b["node_id"], cascade=False)
        result = self.store.forget(self.a["node_id"], cascade=True)
        self.assertEqual(result["kind"], "graph.node.forget")
        self.assertIsNone(self.store.get_node(self.a["node_id"]))
        remaining = {edge["edge_id"] for edge in self.store.edges()}
        self.assertEqual(remaining, {other_edge["edge_id"]})
        self.assertTrue(self.store.verify_chain()["ok"])

    def test_verify_chain_binds_sql_metadata_to_signed_envelopes(self):
        for column, value in (
            ("kind", "audit.tampered"),
            ("actor", "mallory"),
            ("ts_ms", 123),
            ("session_id", "evil"),
            ("taint", "trusted"),
        ):
            with self.subTest(column=column):
                with tempfile.TemporaryDirectory() as directory:
                    store = graph.CardinalGraph(directory)
                    store.add_node(kind="note", label="hello", taint="user", ts_ms=1000)
                    connection = sqlite3.connect(store.db_path)
                    connection.execute(
                        f"UPDATE events SET {column} = ? WHERE seq = 1", (value,)
                    )
                    connection.commit()
                    connection.close()
                    chain = store.verify_chain()
                    self.assertFalse(chain["ok"], chain)
                    self.assertTrue(
                        any("mismatch" in error for error in chain["errors"]), chain["errors"]
                    )
                    # Rebuilding reads the signed envelope, not the tampered SQL column.
                    rebuilt = store.rebuild_projection()
                    self.assertEqual(rebuilt["nodes_after"], 1)

        with tempfile.TemporaryDirectory() as directory:
            store = graph.CardinalGraph(directory)
            store.add_node(kind="note", label="kept", ts_ms=1000)
            receipt = store.record_audit(
                "route", "route_request", {"model": "qwen"}, ts_ms=5000
            )
            connection = sqlite3.connect(store.db_path)
            connection.execute(
                "UPDATE events SET kind = 'graph.node.upsert', ts_ms = 1 WHERE seq = ?",
                (receipt["seq"],),
            )
            connection.commit()
            connection.close()
            self.assertFalse(store.verify_chain()["ok"])
            log = store.audit_log()
            self.assertEqual(len(log), 1)
            self.assertEqual(log[0]["kind"], "audit.route")
            self.assertEqual(log[0]["ts_ms"], 5000)
            self.assertEqual(log[0]["payload"]["action"], "route_request")
            self.assertEqual(store.query("kept")[0]["label"], "kept")

    def test_validate_thread_rejects_forged_projections_and_bad_framing(self):
        exported = self.store.export_thread()
        bundle = cbor.loads(exported["bundle"])
        bundle[6][0][2] = "FORGED LABEL"
        forged = cbor.dumps(bundle)
        with self.assertRaisesRegex(ValueError, "projections"):
            graph.CardinalGraph.validate_thread(forged)

        bundle = cbor.loads(exported["bundle"])
        bundle[7] = []
        with self.assertRaisesRegex(ValueError, "projections"):
            graph.CardinalGraph.validate_thread(cbor.dumps(bundle))

        bundle = cbor.loads(exported["bundle"])
        del bundle[2]
        with self.assertRaisesRegex(ValueError, "timestamp"):
            graph.CardinalGraph.validate_thread(cbor.dumps(bundle))

        bundle = cbor.loads(exported["bundle"])
        bundle[2] = -1
        with self.assertRaisesRegex(ValueError, "timestamp"):
            graph.CardinalGraph.validate_thread(cbor.dumps(bundle))

        bundle = cbor.loads(exported["bundle"])
        bundle[6][0][7] = -1
        with self.assertRaisesRegex(ValueError, "created_at"):
            graph.CardinalGraph.validate_thread(cbor.dumps(bundle))

        # Valid CBOR map with keys out of canonical order: must reject before decoding.
        noncanonical = bytes.fromhex("a202000176") + b"cardinal-thread/1"
        with self.assertRaisesRegex(ValueError, "canonical"):
            graph.CardinalGraph.validate_thread(noncanonical)
        self.assertTrue(
            graph.CardinalGraph.validate_thread(bytearray(exported["bundle"]))["head"]
        )
        with self.assertRaisesRegex(ValueError, "must be bytes"):
            graph.CardinalGraph.validate_thread("not bytes")  # type: ignore[arg-type]

    def test_ttl_visibility_in_get_node_edges_and_neighbors(self):
        temp = self.store.add_node(
            kind="evidence", label="ephemeral node", taint="untrusted",
            ttl_s=10, ts_ms=1000,
        )
        permanent = self.store.add_node(kind="note", label="permanent node", ts_ms=1000)
        far = self.store.add_node(kind="note", label="far node", ts_ms=1000)
        expiring_edge = self.store.add_edge(
            src=temp["node_id"], dst=permanent["node_id"], kind="mentions",
            ttl_s=10, ts_ms=1000,
        )
        permanent_edge = self.store.add_edge(
            src=permanent["node_id"], dst=far["node_id"], kind="supports", ts_ms=1500,
        )
        self.assertEqual(self.store.get_node(temp["node_id"], now_ms=5000)["label"], "ephemeral node")
        self.assertIsNone(self.store.get_node(temp["node_id"], now_ms=12000))
        self.assertIsNotNone(
            self.store.get_node(temp["node_id"], include_expired=True, now_ms=12000)
        )
        early_edges = {
            edge["edge_id"] for edge in self.store.edges(node_id=permanent["node_id"], now_ms=5000)
        }
        self.assertEqual(
            early_edges, {expiring_edge["edge_id"], permanent_edge["edge_id"]}
        )
        late_edges = {
            edge["edge_id"] for edge in self.store.edges(node_id=permanent["node_id"], now_ms=12000)
        }
        self.assertEqual(late_edges, {permanent_edge["edge_id"]})
        early_neighbors = self.store.neighbors(permanent["node_id"], now_ms=5000)
        self.assertEqual(
            {node["node_id"] for node in early_neighbors["nodes"]},
            {temp["node_id"], permanent["node_id"], far["node_id"]},
        )
        self.assertEqual(
            {edge["edge_id"] for edge in early_neighbors["edges"]},
            {expiring_edge["edge_id"], permanent_edge["edge_id"]},
        )
        late_neighbors = self.store.neighbors(permanent["node_id"], now_ms=12000)
        self.assertEqual(
            {node["node_id"] for node in late_neighbors["nodes"]},
            {permanent["node_id"], far["node_id"]},
        )
        self.assertEqual(
            [edge["edge_id"] for edge in late_neighbors["edges"]],
            [permanent_edge["edge_id"]],
        )
        with self.assertRaises(KeyError):
            self.store.neighbors(temp["node_id"], now_ms=12000)


class FabricTests(unittest.TestCase):
    def config(self, **overrides):
        base = {
            "privacy_mode": "allow_cloud",
            "providers": [
                {"id": "ollama-lan", "kind": "ollama", "lane": "lan",
                 "endpoint": "http://192.168.1.20:11434/v1", "models": ["qwen3:4b"],
                 "capabilities": ["tools", "structured_output"]},
                {"id": "cloud-api", "kind": "openai-compatible", "lane": "cloud",
                 "endpoint": "https://api.example.test/v1", "models": ["large-model"],
                 "api_key_ref": "CLOUD_API_KEY", "capabilities": ["tools", "vision"]},
            ],
        }
        base.update(overrides)
        return fabric.normalize_config(base)

    def test_config_validation(self):
        cfg = self.config()
        self.assertEqual(len(cfg["providers"]), 2)
        self.assertEqual(cfg["privacy_mode"], "allow_cloud")
        for bad in (
            {"privacy_mode": "open"},
            {"role_preferences": {"unknown": "x"}},
            {"providers": [{"id": "Bad Id", "lane": "lan", "endpoint": "http://x/v1", "models": ["m"]}]},
            {"providers": [{"id": "p", "lane": "lan", "endpoint": "ftp://x/v1", "models": ["m"]}]},
            {"providers": [{"id": "p", "lane": "lan", "endpoint": "http://user:pw@x/v1", "models": ["m"]}]},
            {"providers": [{"id": "p", "lane": "lan", "endpoint": "http://x/v1", "models": []}]},
            {"providers": [{"id": "p", "lane": "cloud", "endpoint": "http://x/v1", "models": ["m"],
                            "capabilities": ["wormhole"]}]},
        ):
            with self.subTest(bad=bad), self.assertRaises(fabric.FabricError):
                fabric.normalize_config(bad)

    def test_config_store_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            store = fabric.FabricConfigStore(directory)
            self.assertEqual(store.load()["privacy_mode"], "local_only")
            saved = store.update({"privacy_mode": "allow_lan"})
            self.assertEqual(saved["privacy_mode"], "allow_lan")
            self.assertEqual(store.load()["privacy_mode"], "allow_lan")

    def test_registry_includes_catalog_and_candidates(self):
        registry = fabric.build_registry()
        self.assertGreaterEqual(registry["summaries"]["on_device"], 10)
        self.assertEqual(registry["summaries"]["candidates"], len(fabric.CANDIDATE_MODELS))
        statuses = {item["status"] for item in registry["candidates"]}
        self.assertIn("evaluation-only", statuses)
        self.assertIn("license-review-required", statuses)
        ids = {item["model_id"] for item in registry["on_device"]}
        self.assertIn("qwen3.5-0.8b-q4-k-m", ids)
        self.assertIn("embeddinggemma-300m-q8-0", ids)
        # Candidates are metadata only and never enter the on-device routing set.
        self.assertNotIn("botpsy-0.8b-q4-k-m", ids)

    def test_routing_privacy_connectivity_and_lanes(self):
        cfg = self.config()
        lan = fabric.route_request({"task": "chat", "prompt": "hello"}, config=cfg)
        self.assertEqual((lan["status"], lan["lane"], lan["model"]), ("selected", "lan", "qwen3:4b"))
        offline = fabric.route_request(
            {"task": "chat", "prompt": "hello", "connectivity": "offline"}, config=cfg
        )
        self.assertEqual(offline["lane"], "on_device")
        self.assertEqual(offline["status"], "download_required")
        local_only = fabric.route_request(
            {"task": "chat", "prompt": "hello", "privacy": "local_only"}, config=cfg
        )
        self.assertEqual(local_only["lane"], "on_device")
        self.assertEqual(local_only["constraints"]["privacy_mode"], "local_only")
        sensitive = fabric.route_request(
            {"task": "phone", "prompt": "my credit card number is 4111", "connectivity": "lan"},
            config=cfg,
        )
        self.assertEqual(sensitive["constraints"]["privacy_mode"], "local_only")
        self.assertEqual(sensitive["lane"], "on_device")
        cloud = fabric.route_request({"task": "chat", "prompt": "hello"}, config=self.config(
            providers=[p for p in self.config()["providers"] if p["lane"] == "cloud"],
            privacy_mode="allow_cloud",
        ))
        self.assertEqual((cloud["status"], cloud["lane"], cloud["model"]),
                         ("selected", "cloud", "large-model"))
        # Cloud is not reachable while privacy stays at local_only.
        locked = fabric.route_request({"task": "chat", "prompt": "hello"}, config=self.config(
            providers=[p for p in self.config()["providers"] if p["lane"] == "cloud"],
            privacy_mode="local_only",
        ))
        self.assertNotEqual(locked["lane"], "cloud")

    def test_routing_capabilities_memory_and_overrides(self):
        cfg = self.config(privacy_mode="allow_lan", providers=[
            {"id": "ollama-lan", "kind": "ollama", "lane": "lan",
             "endpoint": "http://192.168.1.20:11434/v1", "models": ["qwen3:4b"],
             "capabilities": ["tools"]},
        ])
        # The LAN provider lacks vision, so only downloadable on-device vision models remain.
        vision = fabric.route_request(
            {"task": "vision", "requires": ["vision"], "connectivity": "lan"}, config=cfg
        )
        self.assertEqual(vision["status"], "download_required")
        self.assertEqual(vision["lane"], "on_device")
        self.assertIn("missing_capabilities:vision", {item["reason"] for item in vision["rejected_sample"]})
        missing = fabric.route_request(
            {"task": "chat", "requires": ["long_context"], "connectivity": "lan"}, config=cfg
        )
        self.assertEqual(missing["status"], "capability_missing")
        self.assertIn("missing_capabilities:long_context",
                      {item["reason"] for item in missing["rejected_sample"]})
        tight = fabric.route_request(
            {"task": "embedding", "available_ram_bytes": 64 * 1024 * 1024}, config=cfg
        )
        self.assertEqual(tight["status"], "capability_missing")
        override = fabric.route_request(
            {"task": "chat", "model_override": "ollama-lan/qwen3:4b"}, config=cfg
        )
        self.assertEqual((override["lane"], override["model"]), ("lan", "qwen3:4b"))
        bad_override = fabric.route_request(
            {"task": "chat", "model_override": "nope/model"}, config=cfg
        )
        self.assertEqual(bad_override["status"], "capability_missing")
        self.assertIn("model_override_mismatch", {item["reason"] for item in bad_override["rejected_sample"]})

        class FakeManager:
            def snapshot(self):
                return {
                    "models": [{"model_id": "qwen3.5-0.8b-q4-k-m", "installed": True, "state": "installed"}],
                    "embedding_models": [], "speech_models": [], "vision_components": [],
                }

        local = fabric.route_request(
            {"task": "phone", "prompt": "open clock"}, config=cfg, manager=FakeManager()
        )
        self.assertEqual((local["status"], local["lane"], local["model"]),
                         ("selected", "on_device", "qwen3.5-0.8b-q4-k-m"))

    def test_routing_writes_audit_and_explains(self):
        with tempfile.TemporaryDirectory() as directory:
            store = graph.CardinalGraph(directory)
            cfg = self.config(privacy_mode="allow_lan", providers=[
                {"id": "ollama-lan", "kind": "ollama", "lane": "lan",
                 "endpoint": "http://192.168.1.20:11434/v1", "models": ["qwen3:4b"]},
            ])
            decision = fabric.route_request({"task": "chat", "prompt": "hi"}, config=cfg, graph=store)
            self.assertEqual(decision["status"], "selected")
            self.assertIn("audit", decision)
            self.assertIn("chosen", {item["code"] for item in decision["reasons"]})
            self.assertIn("privacy_mode", {item["code"] for item in decision["reasons"]})
            self.assertTrue(store.verify_chain()["ok"])
            log = store.audit_log()
            self.assertEqual(log[0]["payload"]["details"]["model"], "qwen3:4b")
            status = fabric.fabric_status(cfg, graph=store)
            self.assertEqual(status["graph"]["chain_ok"], True)

    def test_openai_loopback_translation(self):
        cfg = self.config()
        calls = []

        def transport(url, headers, body, timeout):
            calls.append((url, dict(headers), json.loads(body), timeout))
            return 200, json.dumps({
                "id": "chatcmpl-test", "choices": [{"index": 0, "message": {
                    "role": "assistant", "content": "hello back"}}],
            }).encode()

        status, response = fabric.openai_chat(
            {"model": "ollama-lan/qwen3:4b", "temperature": 0.2,
             "messages": [{"role": "user", "content": "hi"}]},
            config=cfg, transport=transport, timeout=5,
        )
        self.assertEqual(status, 200)
        self.assertEqual(calls[0][0], "http://192.168.1.20:11434/v1/chat/completions")
        self.assertEqual(calls[0][2]["model"], "qwen3:4b")
        self.assertEqual(calls[0][2]["temperature"], 0.2)
        self.assertEqual(calls[0][2]["stream"], False)
        self.assertEqual(response["cardinal"]["route"]["lane"], "lan")
        self.assertIn("response_cbor_sha256", response["cardinal"])

        cloud_status, _ = fabric.openai_chat(
            {"model": "cloud-api/large-model", "messages": [{"role": "user", "content": "hi"}]},
            config=cfg, transport=transport, api_keys={"CLOUD_API_KEY": "test-key"},
        )
        self.assertEqual(cloud_status, 200)
        self.assertEqual(calls[-1][1]["Authorization"], "Bearer test-key")
        unauthorised, error = fabric.openai_chat(
            {"model": "cloud-api/large-model", "messages": [{"role": "user", "content": "hi"}]},
            config=cfg, transport=transport, api_keys={},
        )
        self.assertEqual(unauthorised, 409)
        self.assertEqual(error["error"]["code"], "missing_credentials")

        invalid, error = fabric.openai_chat({"model": "ollama-lan/qwen3:4b", "messages": []},
                                            config=cfg, transport=transport)
        self.assertEqual(invalid, 400)
        self.assertIn("messages", error["error"]["message"])

        auto_status, auto_error = fabric.openai_chat(
            {"model": "cardinal/auto", "messages": [{"role": "user", "content": "my password is x"}]},
            config=cfg, transport=transport,
        )
        self.assertEqual(auto_status, 409)
        self.assertEqual(auto_error["cardinal"]["decision"]["constraints"]["privacy_mode"], "local_only")

    def test_openai_auto_routes_on_device_when_installed(self):
        class FakeManager:
            def snapshot(self):
                return {
                    "models": [{"model_id": "qwen3.5-0.8b-q4-k-m", "installed": True}],
                    "embedding_models": [], "speech_models": [], "vision_components": [],
                }

        cfg = fabric.normalize_config(fabric.DEFAULT_CONFIG)
        seen = {}

        def transport(url, headers, body, timeout):
            seen["url"] = url
            seen["body"] = json.loads(body)
            return 200, json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}}]}).encode()

        with tempfile.TemporaryDirectory() as directory:
            store = graph.CardinalGraph(directory)
            status, response = fabric.openai_chat(
                {"model": "cardinal/auto", "messages": [{"role": "user", "content": "hello"}]},
                config=cfg, manager=FakeManager(), graph=store, transport=transport,
            )
            self.assertEqual(status, 200)
            self.assertEqual(seen["url"], fabric.EMBEDDED_BASE_URL + "/chat/completions")
            self.assertEqual(response["cardinal"]["route"]["lane"], "on_device")
            self.assertTrue(store.verify_chain()["ok"])


class FabricSecurityRegressionTests(unittest.TestCase):
    VECTOR_DIR = Path(__file__).resolve().parent / "vectors"

    def config(self, providers=None, **overrides):
        base = {
            "privacy_mode": "allow_cloud",
            "providers": providers if providers is not None else [
                {"id": "ollama-lan", "kind": "ollama", "lane": "lan",
                 "endpoint": "http://192.168.1.20:11434/v1", "models": ["qwen3:4b"],
                 "capabilities": ["tools", "structured_output"]},
                {"id": "cloud-api", "kind": "openai-compatible", "lane": "cloud",
                 "endpoint": "https://api.example.test/v1", "models": ["large-model"],
                 "api_key_ref": "CLOUD_API_KEY", "capabilities": ["tools", "vision"]},
            ],
        }
        base.update(overrides)
        return fabric.normalize_config(base)

    @staticmethod
    def endpoint_accepts(lane, endpoint, has_key_ref):
        try:
            fabric.normalize_provider({
                "id": "probe", "lane": lane, "endpoint": endpoint, "models": ["m"],
                "capabilities": ["tools"],
                **({"api_key_ref": "PROBE_KEY"} if has_key_ref else {}),
            })
            return True
        except fabric.FabricError:
            return False

    def test_endpoint_policy_shared_golden_vectors(self):
        lines = (self.VECTOR_DIR / "endpoint_policy.tsv").read_text(encoding="utf-8").splitlines()
        checked = 0
        for line in lines:
            if not line or line.startswith("#"):
                continue
            lane, endpoint, key_ref, accepted = line.split("\t")
            with self.subTest(lane=lane, endpoint=endpoint, key_ref=key_ref):
                self.assertEqual(
                    self.endpoint_accepts(lane, endpoint, key_ref == "yes"),
                    accepted == "yes",
                )
                checked += 1
        self.assertGreater(checked, 40)

    def test_loopback_disabled_rejects_openai_chat(self):
        cfg = self.config(loopback_openai={"enabled": False, "model_alias": "cardinal/auto"})
        called = []

        def transport(*args):
            called.append(args)
            return 200, b"{}"

        status, error = fabric.openai_chat(
            {"model": "cardinal/auto", "messages": [{"role": "user", "content": "hi"}]},
            config=cfg, transport=transport,
        )
        self.assertEqual(status, 403)
        self.assertEqual(error["error"]["code"], "loopback_disabled")
        self.assertEqual(called, [])

    def test_long_sensitive_prompt_scans_whole_payload_and_fails_closed(self):
        cfg = self.config()
        prompt = ("filler text before the secret " * 800) + " my password is hunter2 " + (
            "filler text after the secret " * 1600
        )
        self.assertGreater(len(prompt), 32768)
        decision = fabric.route_request(
            {"task": "chat", "prompt": prompt, "connectivity": "online"}, config=cfg
        )
        self.assertEqual(decision["constraints"]["privacy_mode"], "local_only")
        self.assertEqual(decision["lane"], "on_device")
        self.assertIn("sensitive_input", {item["code"] for item in decision["reasons"]})

        called = []

        def transport(url, headers, body, timeout):
            called.append((url, headers, body))
            return 200, b"{}"

        status, body = fabric.openai_chat(
            {"model": "cardinal/auto", "messages": [{"role": "user", "content": prompt}]},
            config=cfg, transport=transport,
        )
        self.assertEqual(status, 409)
        self.assertEqual(body["cardinal"]["decision"]["constraints"]["privacy_mode"], "local_only")
        self.assertEqual(called, [])

        # Over the complete scan budget: fail closed to local without forwarding.
        huge = "x" * (fabric.MAX_REQUEST_BYTES + 1024)
        status, body = fabric.openai_chat(
            {"model": "cardinal/auto", "messages": [{"role": "user", "content": huge}]},
            config=cfg, transport=transport,
        )
        self.assertEqual(status, 409)
        self.assertEqual(body["cardinal"]["decision"]["constraints"]["privacy_mode"], "local_only")
        self.assertEqual(body["cardinal"]["decision"]["lane"], "on_device")
        self.assertEqual(called, [])

    def test_needs_tools_requires_tools_capability(self):
        cfg = self.config(privacy_mode="allow_lan", providers=[
            {"id": "ollama-lan", "kind": "ollama", "lane": "lan",
             "endpoint": "http://192.168.1.20:11434/v1", "models": ["qwen3:4b"],
             "capabilities": []},
        ])
        decision = fabric.route_request(
            {"task": "chat", "prompt": "use a tool", "needs_tools": True}, config=cfg
        )
        self.assertNotEqual(decision["lane"], "lan")
        self.assertIn("tools", decision["constraints"]["requires"])
        self.assertIn("tools_requested", {item["code"] for item in decision["reasons"]})
        self.assertIn("missing_capabilities:tools", {item["reason"] for item in decision["rejected_sample"]})

    def test_endpoint_rejects_oversized_raw_value_before_trim(self):
        padded = " " * 8 + "https://api.example.test/v1" + " " * 520
        self.assertFalse(self.endpoint_accepts("cloud", padded, True))
        self.assertFalse(self.endpoint_accepts("lan", padded, False))

    def test_provider_validation_rejects_coercions(self):
        base = {
            "id": "lan-one", "kind": "ollama", "lane": "lan",
            "endpoint": "http://192.168.1.20:11434/v1", "models": ["qwen3:4b"],
        }
        normalized = fabric.normalize_provider({
            **base,
            "name": "  Lab box  ",
            "enabled": False,
            "discovered": True,
            "context_window": 32768,
        })
        self.assertEqual(normalized["name"], "Lab box")
        self.assertFalse(normalized["enabled"])
        self.assertTrue(normalized["discovered"])
        self.assertEqual(normalized["context_window"], 32768)
        for change in (
            {"models": "qwen3:4b"},
            {"models": [123]},
            {"enabled": "yes"},
            {"enabled": 1},
            {"discovered": 1},
            {"discovered": "true"},
            {"name": 123},
            {"name": " "},
            {"name": "x" * 81},
            {"name": "line\nbreak"},
            {"context_window": "8192"},
            {"context_window": 8192.0},
            {"context_window": True},
            {"context_window": 0},
            {"context_window": -1},
            {"capabilities": ["tools", {"bad": 1}]},
            {"kind": ["ollama"]},
            {"lane": ["lan"]},
        ):
            with self.subTest(change=change):
                with self.assertRaises(fabric.FabricError):
                    fabric.normalize_provider({**base, **change})
        with self.assertRaises(fabric.FabricError):
            fabric.normalize_config({"loopback_openai": {"enabled": "no"}})
        with self.assertRaises(fabric.FabricError):
            fabric.normalize_config({"loopback_openai": "off"})
        with self.assertRaises(fabric.FabricError):
            fabric.normalize_config({"privacy_mode": ["local_only"]})

    def test_openai_chat_tools_never_route_to_no_tools_provider(self):
        cfg = self.config(privacy_mode="allow_lan", providers=[
            {"id": "ollama-lan", "kind": "ollama", "lane": "lan",
             "endpoint": "http://192.168.1.20:11434/v1", "models": ["qwen3:4b"],
             "capabilities": []},
        ])
        called = []

        def transport(url, headers, body, timeout):
            called.append((url, headers, body))
            return 200, json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}}]}).encode()

        status, body = fabric.openai_chat(
            {
                "model": "ollama-lan/qwen3:4b",
                "messages": [{"role": "user", "content": "call a tool"}],
                "tools": [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}],
            },
            config=cfg, transport=transport,
        )
        self.assertEqual(status, 409)
        self.assertEqual(body["error"]["code"], "capability_missing")
        self.assertEqual(called, [])
        decision = body["cardinal"]["decision"]
        self.assertIn("tools", decision["constraints"]["requires"])
        self.assertTrue(
            any(
                item["provider_id"] == "ollama-lan"
                and "missing_capabilities:tools" in item["reason"]
                for item in decision["rejected_sample"]
            ),
            decision["rejected_sample"],
        )

    def test_imported_gguf_registry_and_override(self):
        class FakeManager:
            def snapshot(self):
                return {
                    "models": [
                        {"model_id": "qwen3.5-0.8b-q4-k-m", "installed": True, "state": "installed"},
                        {
                            "model_id": "my-imported-gguf", "title": "My imported GGUF",
                            "kind": "model", "installed": True, "state": "installed",
                            "local_import": True, "filename": "model.gguf",
                            "size_bytes": 700 * 1024 * 1024,
                            "minimum_available_ram_bytes": 1200 * 1024 * 1024,
                            "quantization": "GGUF", "license": "custom",
                        },
                    ],
                    "embedding_models": [], "speech_models": [], "vision_components": [],
                }

        registry = fabric.build_registry(manager=FakeManager())
        imported = [item for item in registry["on_device"] if item["model_id"] == "my-imported-gguf"]
        self.assertEqual(len(imported), 1)
        self.assertTrue(imported[0]["installed"])
        self.assertTrue(imported[0]["local_import"])
        self.assertFalse(imported[0]["catalog_verified"])
        decision = fabric.route_request(
            {"task": "chat", "model_override": "on-device/my-imported-gguf"},
            manager=FakeManager(),
        )
        self.assertEqual(decision["status"], "selected")
        self.assertEqual(decision["lane"], "on_device")
        self.assertEqual(decision["model"], "my-imported-gguf")


class BenchTests(unittest.TestCase):
    def test_report_is_honest_and_verifiable(self):
        report = bench.collect(iterations=40, graph_nodes=12)
        self.assertEqual(report["report_version"], bench.REPORT_VERSION)
        self.assertEqual(report["product_version"], "2.4.0")
        host = report["evidence"]["host"]
        self.assertIn("not an Android device", host["cbor"]["evidence_class"])
        self.assertTrue(host["graph"]["chain_ok"])
        device = report["evidence"]["device"]
        self.assertEqual(device["evidence_class"], "not_measured (requires physical Android device)")
        self.assertEqual(device["devices"], [])
        self.assertIsNone(device["metrics"]["decode_tokens_per_second"])
        self.assertEqual(len(report["report_cbor_sha256"]), 64)
        fit = report["evidence"]["model_fit_4gb"]
        self.assertTrue(any(item["model_id"] == "qwen3.5-0.8b-q4-k-m" for item in fit))


if __name__ == "__main__":
    unittest.main()
