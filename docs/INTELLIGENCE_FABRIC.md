# Intelligence Fabric

The Intelligence Fabric is Cardinal's model-independent capability registry and deterministic,
explainable router. It does not run inference. It describes every lane the app can use, evaluates
request constraints, returns a decision with explicit reasons and rejected alternatives, and records
the decision in the graph's hash-chained audit log.

Implementation: `for Android/cardinal_fabric.py`, with management routes in
`for Android/mobile_management.py` (authenticated `/mobile/fabric/*`) and a separate, opt-in
loopback OpenAI-compatible translation surface in `for Android/mobile_gateway.py` (`/v1/models`,
`/v1/chat/completions`). Normal Cardinal chats do not use `/v1/*`; they stay on the app
runner/provider boundary described in [ARCHITECTURE.md](ARCHITECTURE.md).

## Lanes

| Lane | Runtime | Notes |
|---|---|---|
| `on_device` | llama.cpp (chat/vision), sherpa-onnx (speech), native embeddings | Only lane available in `local_only` privacy mode |
| `lan` | Ollama, LocalAI, OpenAI-compatible server on private network | Requires `privacy_mode` `allow_lan` or higher and LAN connectivity |
| `cloud` | User-enabled OpenAI-compatible API | Requires `allow_cloud`; opt-in only |

JSON is used for configuration and HTTP APIs. Audit events are stored as canonical CBOR records
in the event-sourced graph.

## Registry

`build_registry(manager, config)` returns deterministic descriptions:

- catalog chat/embedding/speech models (`mobile_model_catalog.py`), merged with installed-state
  snapshots from the model manager;
- installed arbitrary imported GGUF models discovered by the model manager;
- candidate models from `CANDIDATE_MODELS` (evaluation-only metadata, never bundled or
  router-selectable; see [fabric/CANDIDATES.md](fabric/CANDIDATES.md));
- configured provider lanes with validated endpoints, lanes, capabilities and opaque API key
  references (never raw keys in config).

Capability values: `tools`, `structured_output`, `vision`, `multimodal`, `long_context`, `speech`,
`embedding`. Task roles: `chat`, `phone`, `summary`, `subagent`, `embedding`, `speech`, `vision`,
`research`.

## Routing

`route_request(request, config=..., manager=..., graph=...)` reads:

- `task` (default `chat`), `prompt`, `requires` (capability list), `needs_tools`
- `privacy` (`local_only`, `allow_lan`, `allow_cloud`), influenced by config `privacy_mode`
- `connectivity` (`offline`, `lan`, `online`), default `online`
- `available_ram_bytes` and `memory_reserve_bytes` (default 512 MiB)
- `model_override`, `sensitive`

Hard rules:

- Sensitive input (keyword heuristic for passwords, OTPs, keys, card/ID numbers, medical records,
  or explicit `sensitive: true`) forces `local_only`.
- `local_only` excludes LAN and cloud lanes; `offline` excludes cloud.
- Role/capability mismatches and insufficient RAM reject candidates with explicit reason codes.
- Installed on-device models are preferred; when no installed catalog model fits, an installed
  arbitrary imported model can be selected/fallback rather than leaving the local lane empty.
- Cloud opt-in is explicit; no provider is contacted during routing.
- Every decision includes ordered `reasons`, `rejected` alternatives, and an audit reference when a
  graph is supplied.

Decisions are deterministic for the same registry, config and request inputs.

## Configuration store

`FabricConfigStore(root)` reads/writes `<app-data>/fabric/config.json` atomically. It validates:

- `version: 1`
- `privacy_mode`: `local_only` | `allow_lan` | `allow_cloud` (default `local_only`)
- `providers`: up to 32 entries with `id`, `kind` (`ollama`, `localai`, `openai-compatible`),
  `lane` (`lan` | `cloud`), `endpoint` (http/https, no embedded credentials/query/fragment),
  non-empty `models` (max 64), `capabilities`, `api_key_ref`, `enabled`, optional
  `context_window`; endpoints may be http only when intended for the configured lane rules
- `role_preferences`: optional per-task model overrides
- `loopback_openai`: `enabled` and `model_alias` (default `cardinal/auto`)

Provider API keys are stored separately through the existing Keystore-backed credential store under
`cardinal-fabric:<provider_id>`; config only stores references.

## Loopback OpenAI-compatible translation (separate opt-in surface)

These routes are intentionally outside the normal app chat path: they exist for external
OpenAI-compatible loopback clients, are disabled unless `loopback_openai.enabled` is true, and do
not replace the runner/provider boundary used by Cardinal's own conversations.

`/v1/models` lists the alias and available lanes. `/v1/chat/completions`:

- requires a client-supplied model name: `cardinal/auto` routes through the fabric,
  `on-device/<model_id>` or `<provider_id>/<model>` selects an explicit lane subject to the same
  privacy constraints;
- translates the request to the selected upstream (OpenAI-compatible JSON) or local provider;
- records audit events for request/response/transport errors;
- returns a JSON response with `cardinal` metadata including route decision summary and
  `response_cbor_sha256` computed over the canonical-CBOR encoding of the response object.

## HTTP surface

Authenticated management routes (`/mobile/fabric/*`):

- `GET /mobile/fabric/status` — version, registry summaries, candidates, `native_core` status,
  optional graph stats.
- `GET/POST /mobile/fabric/config` — read/update normalized config.
- `GET /mobile/fabric/candidates` — evaluation-only candidate manifest.
- `POST /mobile/fabric/route` — route a request and record audit.
- `POST /mobile/fabric/providers/key` and `/providers/key/delete` — store/delete a provider key.
- `POST /mobile/fabric/openai/chat` — service-side translation endpoint.
- Graph routes under `/mobile/fabric/graph/*` (see [GRAPH.md](GRAPH.md)).
- `POST /mobile/fabric/benchmark` — host-side benchmark report trigger.

## Honest scope

The fabric is a control/translation layer, not a claim that every provider or model has been
device-tested. Shared logic has cross-language golden vectors; Python and Rust routing policies
are tested on the host. Physical-device latency/token-rate measurements remain unclaimed in
[BENCHMARKS.md](BENCHMARKS.md).
