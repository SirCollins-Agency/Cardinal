# Benchmarks and evidence policy

The benchmark harness is `for Android/cardinal_bench.py` (standard library, runnable on host and
in CI). It produces a machine-readable report with a canonical-CBOR SHA-256 digest.

```bash
python3 "for Android/cardinal_bench.py" --json /tmp/cardinal-bench.json --iterations 1500 --graph-nodes 150
python3 -W error::ResourceWarning -m unittest discover -s "for Android/tests" -p "test_cardinal_*.py"
cargo test --manifest-path cardinal-core-rust/Cargo.toml
```

## What is measured now (host CPU only)

- `cbor`: canonical encoding/decoding throughput.
- `graph`: SQLite graph event/node/query workload on host filesystem.
- `routing`: deterministic fabric `route_request` decisions across representative tasks.
- `model_fit_4gb`: catalog fit table against a 4 GiB available-memory reference (pure arithmetic).

Every host result is labeled `evidence_class: "host-cpu (not an Android device)"`. Host timings
must not be quoted as phone performance.

## What is NOT measured yet

`not_measured_device_matrix()` returns explicit nulls and an empty device list until a real phone
run is recorded:

| Metric | Status |
|---|---|
| `time_to_first_token_ms` | not measured (requires physical Android device) |
| `decode_tokens_per_second` | not measured |
| `peak_rss_mb` | not measured |
| `cold_launch_ms` | not measured |
| `accessibility_action_ms` | not measured |
| `battery_drain_pct_per_hour` | not measured |
| `thermal_throttle_after_minutes` | not measured |

Physical-device benchmark runs must record device model, Android version, ABI, RAM class, APK
version/commit and exact workload before claiming a result. Emulator or host numbers must never be
reported as on-device inference evidence.

## Accessibility and device validation

Accessibility-service flows, phone-control latency and TalkBack announcements require a physical
Android device with the service enabled. No such validation is claimed in this repository or in
the release notes for 2.5.0. QVAC remains an optional external local server adapter with no claimed
on-device benchmark; see [QVAC.md](QVAC.md) for the performance comparison criteria before any
replacement of the native llama.cpp runtime.

## Regression tests that *are* run in CI

- Python Cardinal unit tests (CBOR, graph, fabric routing, native bridge, GGUF imports, memory
  recovery, context-budget recovery, neutral mode, prompt latency, profiles, approval risk/audit,
  QVAC adapter, avatar assets/presence, lifecycle/config recovery, scene manager, side threads, capability registry): `for Android/tests/test_cardinal_*.py` (126 tests at time of writing).
- Web localization tests (catalog completeness, English fallback, error localization):
  `node "for Android/tests/web_i18n.test.cjs"`.
- Rust unit + golden-vector tests including C ABI FFI: `cardinal-core-rust` (`cargo test`).
- Kotlin JVM tests for context planning (including 3.5 GB RAM-class plans):
  `./gradlew testDebugUnitTest`.
- APK packaging check for `lib/arm64-v8a/libcardinal_core.so` and
  `lib/x86_64/libcardinal_core.so`.
- Signed release verification: `apksigner verify` before publishing `Cardinal-android.apk`.

When adding device results, preserve the report JSON, device metadata and commit SHA in the
release notes or a linked artifact; do not edit historical results silently.
