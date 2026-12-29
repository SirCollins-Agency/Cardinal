# QVAC provider audit and optional adapter

Cardinal 2.4.0 adds QVAC as an **optional provider protocol** behind Cardinal's existing provider
interface. It is not a replacement for the native llama.cpp runtime and it does not change
Cardinal's agent, workspace, awareness, approval or privacy architecture.

## Boundary

- Protocol value: `qvac` (`ProviderProtocol.QVAC`).
- Transport: `QVACProvider` subclasses `OpenAICompatibleProvider` and speaks the standard
  OpenAI-compatible Chat Completions and `/models` endpoints.
- Default endpoint: `http://127.0.0.1:11435/v1`. It is treated as a loopback, keyless, local
  server like Ollama: no API key is required on loopback, the endpoint appears in the local
  provider list, and it can be selected for model listing and optional transcription through the
  OpenAI-compatible path.
- Built-in profile: `QVAC (local, optional)` with an empty default model; the user picks or
  types a model after the server reports its catalog.
- Android: the same protocol/preset is available in the Kotlin setup, including keyless model
  catalog fetch. The existing gateway, permission, egress-approval, local-only privacy and
  workspace rules still apply to every request. A QVAC request is never silently substituted for
  a failed native llama.cpp call or vice versa.

## Packaging audit

- **No QVAC SDK or server binary is bundled in the APK.** Cardinal ships only the small Python
  adapter class and configuration entries. QVAC is expected to run as a separate, user-supplied
  local server (or another OpenAI-compatible endpoint the user explicitly configures).
- The native on-device inference path remains llama.cpp/GGUF through the existing JNI libraries.
  Removing or ignoring the optional QVAC adapter does not change APK ABI libraries, model storage,
  startup path or default provider selection.
- No new third-party Python package, Rust crate or Gradle dependency was added for QVAC.
- This keeps base APK size and the existing Android 8.0+ / `arm64-v8a` / `x86_64` packaging
  baseline unchanged.

## Licence audit

- Cardinal's adapter code (`src/agent_workspace/providers/qvac.py` and configuration wiring) is
  original code distributed under Cardinal's Apache-2.0 licence.
- No QVAC source code, SDK, model weights or binary is redistributed here, so no QVAC licence
  text or notice is added to the APK. If a user installs a QVAC server or related runtime
  separately, that server and any models it serves remain governed by their own licences; the
  user is responsible for reviewing them.
- QVAC is an interoperability label for an optional local provider. Its use here does not imply
  endorsement, partnership or trademark rights; project names and marks remain their owners'
  property.

## Performance audit

- No on-device QVAC benchmark is claimed in this repository. `docs/BENCHMARKS.md` continues to mark
  device metrics as not measured until a physical-device run is recorded.
- The adapter adds no in-process inference, native library load or background work. Requests are
  ordinary HTTP calls to the configured endpoint and reuse Cardinal's existing streaming,
  context-budget, approval and prompt-cache paths.
- The main cost difference is external: QVAC runs as a separate local server, which may add HTTP
  and process-launch overhead and memory pressure outside Cardinal's process. Before considering
  QVAC as a replacement for the native llama.cpp runtime, record on a physical device:
  time to first token, decode tokens/second, peak RSS of the combined app+server, cold-start
  latency, thermal throttling and battery drain, and compare against the bundled llama.cpp path
  with the same model and context size.
- Until such evidence exists, the native llama.cpp runtime remains the default on-device
  inference path and QVAC stays opt-in.

## Configuration and tests

1. Start a QVAC local server that exposes an OpenAI-compatible endpoint (default
   `http://127.0.0.1:11435/v1`).
2. In Cardinal, add/select the **QVAC (local, optional)** provider profile, keep or adjust the
   endpoint, and fetch/choose a model.
3. Send a normal message; Cardinal's one neutral chat surface handles it like any other provider.

Regression coverage lives in `for Android/tests/test_cardinal_vnext.py` (protocol value, local
endpoint classification, built-in profile, factory selection and adapter type) alongside the
existing provider/gateway tests.
