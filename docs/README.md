# Cardinal documentation

Cardinal 2.5.0 (`com.origin.cardinal`) is a branded, signed Android universal adaptive agent built
on the mature Agent Workspace for Android 2.9.0 runtime (Apache-2.0). It adds the Cardinal
Intelligence Fabric, a packaged Rust core, arbitrary GGUF support, context-budget recovery that
avoids terminal context errors, English-first localization with fallbacks, MCP/UTCP extension
inventory with explicit consent, verified graph/thread integrity, a unified Models Hub and
picker, an instant persistent-outbox conversation surface with Android lifecycle recovery, an
Ambient Scene Manager with T0–T3 fallback tiers, layered local identities with generated avatars
and presence, background side threads, additive Fastlane signed AAB/Play automation, consent-based per-session Charter/Brief/Outcome context, one neutral General-default
chat/agent surface, a workspace chip with mid-chat workspace handling, a local-first Profile
module, risk-based approval previews and audit, first-prompt latency improvements, and an
optional QVAC local OpenAI-compatible provider adapter alongside the native llama.cpp runtime.

- [ARCHITECTURE.md](ARCHITECTURE.md) — component map, data flow, runtime boundaries.
- [INTELLIGENCE_FABRIC.md](INTELLIGENCE_FABRIC.md) — model registry, explainable routing and
  the separate opt-in OpenAI-compatible loopback translation surface.
- [QVAC.md](QVAC.md) — optional QVAC provider boundary plus packaging, licence and performance
  audit; llama.cpp remains the native on-device runtime.
- [GRAPH.md](GRAPH.md) — SQLite event-sourced graph, typed projections, TTL, blobs and
  `.cardinal-thread` bundles.
- [CBOR.md](CBOR.md) — deterministic CBOR encoding rules and golden vectors.
- [MODEL_POLICY.md](MODEL_POLICY.md) — on-device, LAN and cloud model policy; arbitrary GGUF
  imports; memory/context behavior on Android 8+ with 3.5–4 GB+ RAM.
- [BENCHMARKS.md](BENCHMARKS.md) — what the harness measures, what is deliberately not claimed.
- [RELEASE.md](RELEASE.md) — APK pipeline, verification and release URLs.
- [FASTLANE.md](FASTLANE.md) — Android Fastlane lanes, signed AAB builds, Play Store metadata and
  manually triggered track uploads.
- [fabric/CANDIDATES.md](fabric/CANDIDATES.md) and [fabric/candidates.json](fabric/candidates.json)
  — evaluated but unbundled candidate models and their licence status.
- [adr/](adr/) — Architecture Decision Records, including TypeScript and the WASM Component Model
  assessment.
- [../schemas/cardinal.cddl](../schemas/cardinal.cddl) — CDDL schema for internal CBOR records.
- [../CHANGELOG.md](../CHANGELOG.md) — Cardinal 2.5.0 and inherited upstream history.

## Verification honesty

Device-dependent claims (inference speed, RAM high-water marks, accessibility latency, battery and
thermal behavior) are **not measured in this repository** until a physical-device run is recorded
in [BENCHMARKS.md](BENCHMARKS.md). Host tests cover codec, graph, routing, memory planning and
regression behavior; CI builds and verifies the APK (using the release key when signing secrets
are configured, otherwise publishing a verified debug-signed fallback) and verifies both ABI
copies of `libcardinal_core.so`.

## Supported baseline

- Android 8.0+ (API 26+).
- 64-bit `arm64-v8a` (preferred) or `x86_64`. 32-bit phones are not supported.
- 3.5–4 GB+ RAM class; 4 GB recommended. On 3.5–4 GB phones prefer the 0.8B Q4 catalog model or a
  small imported GGUF. Chat start is not blocked by a conservative preflight estimate; native
  allocation failures are retried on CPU and with smaller contexts down to 512 tokens.
- Single base APK; no multi-GB model weights bundled. Models, speech assets and the optional
  Linux toolchain are verified on-demand downloads.

## Upstream attribution

Cardinal is a fork of [Agent Workspace for Android](https://github.com/WhitePepperLambSoup/agent-workspace-android)
2.9.0 under Apache-2.0. See [../NOTICE](../NOTICE), [../LICENSE](../LICENSE) and
[../for Android/THIRD_PARTY_NOTICES.md](../for%20Android/THIRD_PARTY_NOTICES.md).
