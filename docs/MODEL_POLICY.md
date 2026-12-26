# Model policy

Cardinal's default on-device runtime is pinned llama.cpp (`7fe450e19305b828c199d602c23a8337aaa1f03b`)
through JNI with ARMv8.2 dot-product and optional Adreno OpenCL builds. MNN is tracked as a
benchmarked alternative, not a 1.0 runtime gate; see
[adr/0006-on-device-runtime.md](adr/0006-on-device-runtime.md).

## Device baseline

- Android 8.0+ (API 26+).
- `arm64-v8a` (preferred) or `x86_64`; single base APK; no bundled model weights.
- 3.5–4 GB+ RAM class supported, 4 GB recommended. On 3.5–4 GB phones, use the 0.8B Q4 catalog
  model or a similarly small imported GGUF. Gemma 4 E2B and 2B Q8 models need more free memory.
- Local models are optional: cloud and LAN lanes are first-class, with `local_only` privacy mode
  restricting routing to on-device lanes.

## Catalog vs arbitrary GGUF

Trained/catalog models are preferred defaults, but being a trained or allowlisted model is not a
barrier to using any downloaded or imported GGUF.

Catalog entries (`for Android/mobile_model_catalog.py`) pin revision, filename, byte size, SHA-256,
license and memory estimates for the official model set. Model IDs for **all** local models use the
safe pattern `[a-z0-9][a-z0-9.-]{0,95}` and must not contain `..`.

Imported GGUF handling:

- Import selects a single `model.gguf` file, requires app-private storage paths, rejects symlinks
  and path escapes, validates GGUF magic and file size (16 bytes to 16 GiB), computes and stores
  SHA-256 in `installed.json`, and copies into `<app-data>/local-models/<model_id>/`.
- The model manager discovers valid imported directories, exposes `local_import` entries, rejects
  tampered/missing digests or symlinks, blocks download paths for imported models, and removes
  imported models cleanly.
- The Python provider accepts any valid model ID and falls back to GGUF metadata and chat templates
  through llama.cpp (`llama_model_desc`, `llama_model_meta_val_str`, `llama_model_chat_template`,
  `llama_model_n_ctx_train`, `llama_model_n_params`, `llama_chat_apply_template`). Unsupported
  chat templates fall back to ChatML. Generic models use JSON `<tool_call>` tool calls without a
  GBNF grammar and the existing JSON fallback parser; family rendering/parsing shortcuts apply only
  to exact known catalog identities.
- The native bridge inspects metadata to establish the trained context limit and reports
  `model_context_limit_source`; generic imports default to 32768 context when metadata is
  unavailable, bounded by 512..1,048,576 tokens.

## Local memory and context behavior

The goal is that starting a conversation with any installed model never fails with preflight
messages such as "Not enough available memory for a local model context" or "The phone does not
have enough free memory for this on-device model." The native engine may still report a real
allocation failure after attempts, but conservative estimates must not block the start.

- Automatic context planning selects the largest supported preset up to 32768 with balanced memory
  rules, else falls back to 4096 (or the model's 512 floor). It marks `feasible` as advisory and
  records `memory_estimate_advisory`.
- Explicit requests above the installed GGUF trained context are clamped and reported
  (`configured_context_tokens`, `context_clamped`) instead of blocking the conversation.
- Python maps legacy `insufficient_memory` plan errors to the configured or automatic context and
  retries deferred plans when the first message starts.
- The Kotlin bridge attempts native allocation even when the estimate is tight; it retries a GPU
  failure once on CPU, halves context on `insufficient_memory`/`context_limit_exceeded` down to 512
  tokens, releases the prompt cache, and last-resort unloads/rebuilds the engine at 512 tokens.
- The response reports the effective `context_size` and `context_fallback`; Python adopts the
  reduced context for subsequent token budgeting.
- Vertex/context budget: Python `max_output_tokens = min(maximum, 8192, max(128, context_size // 4))`.
- Android `lowMemory` and measured free swap (extended mode) remain inputs to recommendations;
  they do not hard-block chat start.

Memory estimate model (`for Android/kotlin_app/src/main/kotlin/com/origin/cardinal/localmodels/`):

- 512 MiB RAM headroom, 384 MiB text compute reserve, 256 MiB vision compute reserve, 448 MiB GPU
  reserve for GPU lanes.
- Verified catalog shapes use pinned GGUF digest/size to estimate KV/recurrent/compute costs;
  unverified/imported models use conservative allowances (`128 KiB/token` KV) so they are never
  under-counted.

These are version-1.0 estimates and policy, not a promise of a specific token throughput on a
specific phone. Device measurements belong in [BENCHMARKS.md](BENCHMARKS.md).

## LAN and cloud lanes

- Ollama, LocalAI and other OpenAI-compatible servers are optional LAN providers (HTTP only on
  private addresses/ranges per existing app settings).
- Cloud lanes are opt-in. Fabric `privacy_mode` defaults to `local_only`.
- Provider configuration stores credential references; raw API keys live only in the Android
  Keystore-backed credential store.

## Candidate models

Evaluated candidates are documented in [fabric/CANDIDATES.md](fabric/CANDIDATES.md) with a machine
manifest at [fabric/candidates.json](fabric/candidates.json). They are not bundled, not
auto-downloaded and not router-selectable in 1.0 until a pinned SHA-256, license review and device
evaluation are complete.
