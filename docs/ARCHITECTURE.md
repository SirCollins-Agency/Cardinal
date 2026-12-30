# Architecture

Cardinal keeps the mature upstream Android runtime and wraps it in a new identity, a shared Rust
core, and the Intelligence Fabric. Existing Kotlin/WebView/Chaquopy paths remain the product
runtime; the Rust core is compiled into the APK and invoked, not merely tested separately.

```
┌────────────────────────────────────────────────────────────────────────────┐
│ Android app (Kotlin, package com.origin.cardinal)                         │
│  WebView UI  ──  Kotlin bridges  ──  Chaquopy Python 3.12 engine          │
│                         │                    │                              │
│                         │ System.loadLibrary │ jclass("...CardinalCore")   │
│                         ▼                    ▼                              │
│              libcardinal_core.so  ◄── libcardinal_core.a (Rust staticlib) │
│              JNI wrapper + Rust core (CBOR, SHA-256, thread verify)       │
│                                                                             │
│  llama.cpp JNI libs (CPU, armv8.2 dotprod, optional Adreno OpenCL)        │
└────────────────────────────────────────────────────────────────────────────┘
```

## Layers

| Layer | Location | Responsibility |
|---|---|---|
| UI | `for Android/web_companion/` | HTML/CSS/JS interface served to the WebView; no framework, no TypeScript build step |
| App shell | `for Android/kotlin_app/src/main/kotlin/com/origin/cardinal/` | WebView host, services, accessibility, Keystore, local-model bridge, updater |
| Embedded engine | `src/agent_workspace/`, `for Android/*.py` | Python 3.12 agent runner, tools, providers, gateway, workspaces, fabric |
| Native inference | `for Android/kotlin_app/src/main/cpp/` | JNI bridge to pinned llama.cpp and mtmd (vision) |
| Shared core | `cardinal-core-rust/` | Dependency-free Rust: deterministic CBOR, SHA-256, envelopes, graph/thread validation, routing policy |
| Fabric | `for Android/cardinal_fabric.py`, `cardinal_graph.py`, `cardinal_cbor.py`, `cardinal_native.py` | Registry/routing, SQLite graph, CBOR records, native bridge |
| Docs/schema | `docs/`, `schemas/` | Architecture, ADRs, CDDL, benchmark policy, release verification |

## Strangler rebrand

The upstream 2.9.0 runtime is preserved behind the new package and signing identity rather than
rewritten. The package/namespace moved from `com.agentworkspace.mobile` to
`com.origin.cardinal`; JNI symbols, resource paths, updater URLs and issue links were renamed.
A few internal wire identifiers are intentionally retained for compatibility (for example the
pairing URI scheme and mDNS service type documented in the desktop-pairing docs). Cardinal 2.5.0
keeps Cardinal 1.0.0's package and signing key, so it upgrades earlier Cardinal releases in place
and installs side by side with upstream builds. In 2.5.0 the WebView UI presents one neutral
General-default chat/agent surface: read-only and plan-first remain optional constraints in the
context sheet, a workspace chip opens a mid-chat workspace sheet, approvals show risk previews and
scoped consent with an audit log, and the Profile page manages local-first identities, avatars,
preferences and privacy. Session context still lives in `session-meta.json` and is injected only
with consent; profile details are stored in `profile/profile-v1.json` and appended only with
explicit consent (and never when local-only is on); optional profile-scoped memory separates
phone notes per active profile when enabled. The unified model path keeps provider profiles plus
downloaded/imported GGUF models; the Ambient Scene Manager selects exactly one T0–T3 scene with a circuit breaker and poster
continuity, the Profile module adds layered local identities/presence and a separate assistant
identity, and optional QVAC is a loopback OpenAI-compatible provider adapter
(`qvac`, see [QVAC.md](QVAC.md)) behind the same provider interface, not a replacement for the
native llama.cpp runtime.

## Rust runtime integration

1. `cargo test --manifest-path cardinal-core-rust/Cargo.toml` runs unit and golden-vector tests on
   the host.
2. CMake (`for Android/kotlin_app/src/main/cpp/CMakeLists.txt`) invokes
   `cargo build --locked --release --lib --target <aarch64-linux-android|x86_64-linux-android>`
   for each shipped ABI, producing `libcardinal_core.a`.
3. `cardinal_core_jni.cpp` wraps the C ABI in `cardinal-core-rust/src/ffi.rs` and links the
   static library into `libcardinal_core.so` (with `--gc-sections` and `--exclude-libs,ALL`,
   16 KB page alignment).
4. Kotlin `com.origin.cardinal.core.CardinalCore` calls `System.loadLibrary("cardinal_core")` on
   class initialization. `TermuxDaemonService` resolves it at engine start, records its
   `statusJson()` version in the startup log, and requires the library at engine start.
5. Python `for Android/cardinal_native.py` calls `CardinalCore.statusJson()`,
   `verifyThread(bytes)` from the Chaquopy runtime. `CardinalGraph.export_thread` and
   `validate_thread` fail closed if the native verifier rejects; `fabric_status()` includes
   `native_core` status. Host CPython tests have no Chaquopy bridge and use pure-Python
   implementations covered by the same golden vectors.

The Rust C ABI exposes `cardinal_core_version`, `cardinal_core_verify_thread`,
`cardinal_core_is_canonical` and `cardinal_core_sha256`. Pointer handling is confined to `ffi.rs`
and guarded with `catch_unwind`.

## Data and formats

- **Internal records:** canonical deterministic CBOR (RFC 8949) — trust envelopes, graph events,
  audit receipts and `.cardinal-thread` exports.
- **Truth store:** SQLite event log in app-private storage, hash-chained; nodes/edges are
  materialized projections that can be rebuilt from events.
- **Edge formats:** JSON at model/MCP/UI/export boundaries (configuration files, HTTP APIs,
  OpenAI-compatible loopback, `.cardinal-thread` export is CBOR).
- **Blobs:** content-addressed under the graph root by SHA-256 hex digest.

## Networking and privacy boundaries

The embedded engine listens on loopback only with a per-launch token; the WebView talks to it
through the local gateway. Normal Cardinal conversations stay on the app's runner/provider
boundary (WebView → local gateway → agent runner → selected provider) and do not route through
`/v1/*`. Those two paths are a separate, opt-in OpenAI-compatible translation surface in
`for Android/mobile_gateway.py`, disabled by default and active only when `loopback_openai.enabled`
is set; they exist for external loopback clients, not for the app's own chat UI. `local_only`
privacy mode only allows the on-device lane. LAN and cloud
providers are opt-in and represented by configurable lanes with explicit reasons in fabric routing
decisions. API keys are stored through the Android Keystore-backed credential store; fabric config
stores credential references, not raw keys.

## Build and test topology

- `.github/workflows/android.yml`:
  - `checks`: Python compile, JS parse, skill-pack validation, Cardinal Python unit tests.
  - `rust`: `cargo test` including FFI tests.
  - `android`: installs Android SDK/NDK/CMake and Rust Android targets, prepares pinned inputs,
    builds debug APK, asserts both `arm64-v8a` and `x86_64` `libcardinal_core.so` entries, runs
    Kotlin JVM tests, optionally builds the signed release, uploads artifacts.
  - `fastlane`: validates Fastlane DSL, release metadata and Play listing text.
  - `play` (`workflow_dispatch` only, credential-gated): uploads a signed AAB to a selected Google
    Play track; pushes never upload to Play.
  - `release` (main pushes and `workflow_dispatch`): selects the signed release APK when the
    signing secrets are configured, otherwise the debug-signed build; verifies the APK with
    `apksigner`, computes SHA-256/size, and creates or updates the `v2.5.0` GitHub Release with
    `Cardinal-android.apk` so the README download link always resolves to the latest build.
- Local host runs cannot build the APK without Android SDK/Gradle; see [RELEASE.md](RELEASE.md).

## Packages not adoped in 1.0

TypeScript and WASM Component Model were evaluated and deliberately not added to the runtime
dependency set; see [adr/0004-typescript-decision.md](adr/0004-typescript-decision.md) and
[adr/0005-wasm-component-model.md](adr/0005-wasm-component-model.md). MNN is documented as a
benchmarked alternative, not a 1.0 runtime; see [adr/0006-on-device-runtime.md](adr/0006-on-device-runtime.md).
