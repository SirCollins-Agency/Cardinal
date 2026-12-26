# ADR 0003: Rust shared core compiled into the Android runtime

- Status: Accepted
- Date: 2026-12-26

## Context

Cardinal needs one trustworthy implementation of deterministic CBOR, hashing, envelope/audit
verification and routing policy shared between the Android runtime and host tooling, without
growing the APK with a second heavyweight runtime or leaving the Rust crate as test-only code.

## Decision

Maintain `cardinal-core-rust` as a dependency-free crate (`rlib` + `staticlib`). CMake cross-
compiles it for each shipped Android ABI (`aarch64-linux-android`, `x86_64-linux-android`) and links
it with `cardinal_core_jni.cpp` into `libcardinal_core.so`. Kotlin `CardinalCore` loads the library
with `System.loadLibrary("cardinal_core")`; engine startup checks availability and logs its version.
Python calls it through Chaquopy (`cardinal_native.py`) for `.cardinal-thread` verification and
canonical-CBOR checks, failing closed on native rejection. Host CPython tests use pure-Python
fallbacks plus `cargo test` golden vectors.

## Consequences

- Rust code is packaged, loaded and invoked at runtime for real verification paths.
- Two ABIs are built and asserted present in CI; final `.so` uses `--gc-sections`,
  `--exclude-libs,ALL` and 16 KB page alignment.
- Unsafe pointer code is confined to `ffi.rs` and guarded with `catch_unwind`.
- CMake build requires a Rust toolchain with Android targets in CI/development environments.
- If the native library is unavailable, Kotlin reports it and engine startup records/refuses rather
  than silently pretending the Rust core is active.
