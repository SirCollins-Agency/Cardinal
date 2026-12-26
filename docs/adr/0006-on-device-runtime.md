# ADR 0006: llama.cpp as the default on-device runtime; MNN as alternative

- Status: Accepted
- Date: 2026-12-26

## Context

Cardinal needs on-device GGUF chat, tool calling and optional vision on Android 8+ across arm64 and
x86_64, with 16 KB page compatibility, CPU fallback and optional Adreno GPU acceleration. The
upstream Android runtime already ships a pinned llama.cpp build with JNI, mtmd and memory/context
handling.

## Decision

Keep pinned llama.cpp (`7fe450e19305b828c199d602c23a8337aaa1f03b`) as the default and 1.0 runtime,
extended with GGUF metadata/chat-template inspection and generic GGUF support. Document MNN as a
benchmarked alternative for future evaluation; do not make MNN a 1.0 release gate or bundle an
additional inference runtime.

## Consequences

- One inference runtime to build, ship, secure and test; APK stays single-ABI-per-target.
- Generic GGUF support relies on llama.cpp metadata/template APIs with ChatML fallback.
- MNN remains unintegrated until a future ADR shows a concrete quality/performance/memory advantage
  on target devices without unacceptable APK or maintenance cost.
- Device benchmark claims remain unverified until measured on physical hardware; see
  [BENCHMARKS.md](../BENCHMARKS.md).
