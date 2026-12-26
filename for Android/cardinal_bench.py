"""Reproducible evidence harness for Cardinal 1.0.0 (stdlib only).

What it does measure on the machine that runs it:

* deterministic CBOR encode / decode / hash throughput on realistic envelope payloads;
* SQLite context-graph append, text query, neighbor traversal, thread export and chain verify;
* explainable routing latency over the on-device catalog and configured providers.

What it deliberately does **not** fabricate: token generation speed, RAM use of llama.cpp on a
phone, thermal throttling, accessibility latency or battery drain. Those require a physical
Android device and are represented as ``not_measured`` unless a device report is supplied.
Run ``python cardinal_bench.py --json out.json`` and attach the file to the release evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import sys
import tempfile
import time
import tracemalloc
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cardinal_cbor as cbor
import cardinal_fabric as fabric
import cardinal_graph as graph

REPORT_VERSION = "cardinal-bench/1"


def _ns_per_op(function, iterations: int) -> dict[str, Any]:
    samples: list[int] = []
    start = time.perf_counter_ns()
    for index in range(iterations):
        before = time.perf_counter_ns()
        function(index)
        samples.append(time.perf_counter_ns() - before)
    total = time.perf_counter_ns() - start
    samples.sort()
    return {
        "iterations": iterations,
        "total_ms": round(total / 1_000_000, 3),
        "ns_per_op_median": samples[len(samples) // 2],
        "ns_per_op_p95": samples[min(len(samples) - 1, int(len(samples) * 0.95))],
    }


def _envelope_payload(index: int) -> dict[int, Any]:
    return {
        1: "cardinal-envelope/1",
        2: index.to_bytes(16, "big"),
        3: "graph.node.upsert",
        4: "cardinal",
        5: 1_766_000_000_000 + index,
        6: "bench",
        7: {1: f"n_{index:08x}", 2: "note", 3: f"Benchmark node {index}", 4: "default",
            5: "derived", 6: 0.9, 7: {"source": "cardinal_bench"}, 8: 1_766_000_000_000 + index,
            9: None, 10: {"text": "Context in. Action out.", "tokens": [index % 251, index % 127]}},
        8: "derived", 9: bytes(32), 10: index + 1, 11: {"source": "cardinal_bench"},
    }


def benchmark_cbor(iterations: int = 2000) -> dict[str, Any]:
    payloads = [_envelope_payload(index) for index in range(64)]
    encoded = [cbor.dumps(item) for item in payloads]
    sample = cbor.dumps(payloads[0])

    def encode(index: int) -> None:
        cbor.dumps(payloads[index % len(payloads)])

    def decode(index: int) -> None:
        cbor.loads(encoded[index % len(encoded)])

    return {
        "evidence_class": "host-cpu (not an Android device)",
        "sample_bytes": len(sample),
        "sample_sha256": hashlib.sha256(sample).hexdigest(),
        "encode": _ns_per_op(encode, iterations),
        "decode": _ns_per_op(decode, iterations),
    }


def benchmark_graph(nodes: int = 200, queries: int = 200) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="cardinal-bench-") as directory:
        store = graph.CardinalGraph(directory)
        tracemalloc.start()
        started = time.perf_counter_ns()
        created = []
        for index in range(nodes):
            receipt = store.add_node(
                kind="note" if index % 2 else "fact",
                label=f"Benchmark node {index} about topic {index % 17}",
                workspace="bench",
                data={"text": f"Cardinal context node {index}", "ordinal": index},
                taint="derived",
                ts_ms=1_766_000_000_000 + index,
            )
            created.append(receipt["node_id"])
        edges_started = time.perf_counter_ns()
        for index in range(1, nodes):
            store.add_edge(src=created[index - 1], dst=created[index], kind="follows",
                           taint="derived", ts_ms=1_766_000_000_000 + index)
        edges_ns = time.perf_counter_ns() - edges_started
        write_ns = time.perf_counter_ns() - started
        query_started = time.perf_counter_ns()
        for index in range(queries):
            store.query(f"topic {index % 17}", limit=20)
        query_ns = time.perf_counter_ns() - query_started
        neighbor_started = time.perf_counter_ns()
        store.neighbors(created[nodes // 2], depth=2, limit=50)
        neighbor_ns = time.perf_counter_ns() - neighbor_started
        export_started = time.perf_counter_ns()
        exported = store.export_thread()
        export_ns = time.perf_counter_ns() - export_started
        verify_started = time.perf_counter_ns()
        chain = store.verify_chain()
        verify_ns = time.perf_counter_ns() - verify_started
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        assert chain["ok"] and exported["events"] == nodes * 2 - 1
        return {
            "evidence_class": "host-cpu (not an Android device)",
            "nodes": nodes,
            "edges": nodes - 1,
            "append_total_ms": round(write_ns / 1_000_000, 3),
            "append_us_per_node": round(write_ns / nodes / 1000, 3),
            "edge_append_ms": round(edges_ns / 1_000_000, 3),
            "query": {
                "queries": queries,
                "total_ms": round(query_ns / 1_000_000, 3),
                "us_per_query": round(query_ns / queries / 1000, 3),
            },
            "neighbors_depth2_ms": round(neighbor_ns / 1_000_000, 3),
            "export_thread_bytes": exported["bytes"],
            "export_ms": round(export_ns / 1_000_000, 3),
            "verify_chain_ms": round(verify_ns / 1_000_000, 3),
            "python_peak_bytes": peak,
            "chain_ok": chain["ok"],
        }


def benchmark_routing(iterations: int = 300) -> dict[str, Any]:
    config = fabric.normalize_config(fabric.DEFAULT_CONFIG)
    requests = [
        {"task": "chat", "prompt": "Summarize this note"},
        {"task": "phone", "prompt": "Open the clock app"},
        {"task": "embedding", "prompt": "find relevant passages"},
        {"task": "vision", "prompt": "what is on screen", "requires": ["vision"]},
        {"task": "summary", "prompt": "password reset token"},
    ]
    outputs: list[dict[str, Any]] = []

    def route(index: int) -> None:
        outputs.append(fabric.route_request(requests[index % len(requests)], config=config))

    result = _ns_per_op(route, iterations)
    result["evidence_class"] = "host-cpu (not an Android device)"
    result["sample_statuses"] = sorted({item["status"] for item in outputs})
    result["sample_lane"] = sorted({str(item["lane"]) for item in outputs})
    return result


def model_fit_table(available_ram_bytes: int = 4 * 1024 ** 3) -> list[dict[str, Any]]:
    registry = fabric.build_registry()
    rows = []
    for model in registry["on_device"]:
        required = int(model["minimum_available_ram_bytes"])
        rows.append({
            "model_id": model["model_id"], "kind": model["kind"],
            "minimum_available_ram_bytes": required,
            "fits_4gb_available": required <= available_ram_bytes - 512 * 1024 ** 2,
            "installed": model["installed"], "license": model["license"],
        })
    return sorted(rows, key=lambda item: item["minimum_available_ram_bytes"])


def not_measured_device_matrix() -> dict[str, Any]:
    """Placeholders that must be replaced by a real device run before claiming device evidence."""
    return {
        "evidence_class": "not_measured (requires physical Android device)",
        "devices": [],
        "metrics": {
            "time_to_first_token_ms": None,
            "decode_tokens_per_second": None,
            "peak_rss_mb": None,
            "cold_launch_ms": None,
            "accessibility_action_ms": None,
            "battery_drain_pct_per_hour": None,
            "thermal_throttle_after_minutes": None,
        },
        "note": "Run the release APK on a 4 GB arm64 device and fill this section; never report "
                "emulator or host numbers as device inference evidence.",
    }


def collect(iterations: int = 1500, graph_nodes: int = 150) -> dict[str, Any]:
    cpu = "unknown"
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.lower().startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    report = {
        "report_version": REPORT_VERSION,
        "product_version": fabric.PRODUCT_VERSION,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "processor": cpu,
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
        },
        "evidence": {
            "host": {
                "cbor": benchmark_cbor(min(iterations, 5000)),
                "graph": benchmark_graph(max(20, min(graph_nodes, 500))),
                "routing": benchmark_routing(300),
            },
            "device": not_measured_device_matrix(),
            "model_fit_4gb": model_fit_table(),
        },
    }
    canonical = cbor.dumps(cbor.encode_int_key_map(report))
    report["report_cbor_sha256"] = hashlib.sha256(canonical).hexdigest()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", type=Path, help="write the JSON report to this path")
    parser.add_argument("--iterations", type=int, default=1500)
    parser.add_argument("--graph-nodes", type=int, default=150)
    arguments = parser.parse_args(argv)
    report = collect(arguments.iterations, arguments.graph_nodes)
    text = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        arguments.json.write_text(text, encoding="utf-8")
        print(f"wrote {arguments.json} ({len(text.encode('utf-8'))} bytes)")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
