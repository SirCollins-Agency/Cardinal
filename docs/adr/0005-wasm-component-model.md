# ADR 0005: WASM Component Model assessment — not adopted in 1.0

- Status: Accepted
- Date: 2026-12-26

## Context

WASM Component Model (WIT interfaces, canonical ABI) could isolate plugins or share logic across
languages in a sandboxed module. Cardinal's mobile runtime is Kotlin + Chaquopy Python + Java/Kotlin
native bridges, with Rust already cross-compiled for Android ABIs and invoked through a narrow C
ABI/JNI boundary.

## Assessment

- **Benefits:** portable sandboxed components, typed WIT interfaces, potentially language-neutral
  plugin host.
- **Costs for 1.0:** requires a wasm runtime (e.g. Wasmtime/wasm3) and component tooling in the
  APK or host; adds APK size, ABI/build complexity, runtime startup/memory overhead, and a second
  integration path alongside the existing Chaquopy/Python extension runtime; no concrete 1.0
  feature requires sandboxed untrusted third-party code execution.
- **Existing boundary already sufficient:** the Rust core's runtime role (CBOR/hash/verification)
  is small, dependency-free and directly linkable as a native static library for both shipped
  Android ABIs. Python graph/fabric code interoperates through the Kotlin `CardinalCore` JNI bridge
  and has host test fallbacks.

## Decision

Do not add a WASM runtime or Component Model dependency in 1.0. Keep the native Rust static library
plus C ABI/JNI boundary. Record WIT/WASM Component Model as a future option for a plugin/extension
sandbox if a concrete requirement emerges (for example third-party tool execution with strict
resource limits). Re-evaluate with measured APK size, startup, battery and memory impact on
3.5–4 GB devices before adopting.

## Consequences

- No wasm runtime/toolchain added to the build or APK.
- Plugin sandboxing is not provided by WASM in 1.0; existing tools/MCP follow the app's approval and
  execution-mode model.
- Future adoption would require a dedicated ADR and benchmark evidence.
