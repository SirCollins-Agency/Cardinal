"""Cardinal Intelligence Fabric: model-independent capability registry and explainable routing.

The fabric does not run inference itself. It describes every model and provider lane the app can
use, evaluates a request's constraints (privacy, connectivity, role, capabilities, available RAM,
installed models) deterministically, and returns a decision with explicit reasons and rejected
alternatives. Decisions are recorded in the graph's hash-chained audit log.

Lanes:

* ``on_device`` — verified GGUF / ONNX catalogs downloaded into the app and executed by llama.cpp
  or the native bridges (the only lane available in ``local_only`` privacy mode);
* ``lan`` — Ollama, LocalAI or any OpenAI-compatible server on the user's local network;
* ``cloud`` — an OpenAI-compatible API the user explicitly enables (opt-in only).

JSON is used for config and API responses; decisions are also stored as canonical CBOR events.
Pure standard library at import time so it works in Chaquopy and host tests.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import cardinal_cbor as cbor
import cardinal_native

FABRIC_VERSION = "cardinal-fabric/1"
PRODUCT_VERSION = "2.5.0"
PRIVACY_RANK = {"local_only": 0, "allow_lan": 1, "allow_cloud": 2}
TASKS = frozenset({"chat", "phone", "summary", "subagent", "embedding", "speech", "vision", "research"})
CAPABILITIES = frozenset({
    "tools", "structured_output", "vision", "multimodal", "long_context", "speech", "embedding",
})
PROVIDER_KINDS = frozenset({"ollama", "localai", "openai-compatible"})
PROVIDER_LANES = frozenset({"lan", "cloud"})
EMBEDDED_BASE_URL = "http://127.0.0.1:8080/embedded-qwen/v1"
MAX_REQUEST_BYTES = 1024 * 1024
_IDENTIFIER = re.compile(r"^[a-z][a-z0-9._-]{0,47}$")
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}$")

# Candidate models verified against the Hugging Face API on 2026-12-26. Candidates are NOT
# bundled and are NOT selectable by the router until converted, pinned by SHA-256 and licensed
# for redistribution. See docs/fabric/CANDIDATES.md.
CANDIDATE_MODELS: tuple[dict[str, Any], ...] = (
    {
        "model_id": "botpsy-0.8b-q4-k-m",
        "title": "QVAC BotPsy 0.8B · Q4_K_M",
        "repository": "qvac/BotPsy-0.8B-GGUFs",
        "filename": "botpsy-0.8b-q4_k_m-imat.gguf",
        "license": "Apache-2.0",
        "status": "evaluation-only",
        "tags": ["qwen3_5", "tool-calling", "agentic", "gguf"],
        "notes": "Official QVAC GGUF repository verified; imag/instruct projector and runtime "
                 "compatibility not yet audited, so Cardinal does not pin or download it.",
    },
    {
        "model_id": "botpsy-0.8b-q8-0",
        "title": "QVAC BotPsy 0.8B · Q8_0",
        "repository": "qvac/BotPsy-0.8B-GGUFs",
        "filename": "botpsy-0.8b-q8_0.gguf",
        "license": "Apache-2.0",
        "status": "evaluation-only",
        "tags": ["qwen3_5", "tool-calling", "gguf"],
        "notes": "Same repository as q4_k_m; needs device benchmark before catalog promotion.",
    },
    {
        "model_id": "minicpm5-1b",
        "title": "MiniCPM5 1B",
        "repository": "openbmb/MiniCPM5-1B",
        "filename": None,
        "license": "Apache-2.0",
        "status": "conversion-required",
        "tags": ["llama", "tool-calling", "long-context"],
        "notes": "No official GGUF in the base repository at verification time; third-party GGUF "
                 "conversions exist but are not pinned by Cardinal. Conversion recipe required.",
    },
    {
        "model_id": "lfm2.5-1.2b-thinking",
        "title": "LFM2.5 1.2B Thinking",
        "repository": "LiquidAI/LFM2.5-1.2B-Thinking",
        "filename": None,
        "license": "other (LFM Open License — review required)",
        "status": "license-review-required",
        "tags": ["lfm2", "reasoning"],
        "notes": "License is not Apache/MIT/Gemma-compatible by default; redistribution terms must "
                 "be reviewed before any packaging or download.",
    },
    {
        "model_id": "functiongemma-270m-it",
        "title": "FunctionGemma 270M IT",
        "repository": "google/functiongemma-270m-it",
        "filename": None,
        "license": "Gemma Terms of Use",
        "status": "gated-manual",
        "tags": ["gemma3", "function-calling"],
        "notes": "Upstream repository is gated (manual approval); not downloadable by the app "
                 "without user-accepted terms. Third-party GGUF exists but is not official.",
    },
    {
        "model_id": "rwkv7-decision-2.9b-q5-k-m",
        "title": "RWKV7 Decision 2.9B · Q5_K_M",
        "repository": "RWKV-Agent-Lab/RWKV7-Decision-2.9B-GGUF",
        "filename": "RWKV7-Decision-2.9B-Q5_K_M.gguf",
        "license": "Apache-2.0",
        "status": "runtime-not-integrated",
        "tags": ["rwkv7", "llama.cpp", "text-classification"],
        "notes": "GGUF verified, but the model is a decision/classification head rather than a "
                 "chat agent; requiring a separate runtime path. Not selectable.",
    },
)

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "privacy_mode": "local_only",
    "providers": [],
    "role_preferences": {},
    "loopback_openai": {"enabled": True, "model_alias": "cardinal/auto"},
}


class FabricError(ValueError):
    """Invalid fabric input or configuration."""


# --------------------------------------------------------------------------- helpers
def _identifier(name: str, value: Any) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.match(value):
        raise FabricError(f"{name} must match {_IDENTIFIER.pattern}")
    return value


def _model_name(value: Any) -> str:
    if not isinstance(value, str) or not _MODEL_NAME.match(value):
        raise FabricError("invalid model name")
    return value


def _strict_bool(name: str, value: Any) -> bool:
    if type(value) is not bool:
        raise FabricError(f"{name} must be a boolean")
    return value


def _strict_optional_int(name: str, value: Any, *, minimum: int, maximum: int) -> int | None:
    if value is None:
        return None
    if type(value) is not int or not minimum <= value <= maximum:
        raise FabricError(f"{name} must be an integer from {minimum} to {maximum}")
    return value


def _is_lan_private_host(host: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """RFC1918 IPv4 or ULA IPv6 addresses that may use plain HTTP on the LAN."""
    if isinstance(host, ipaddress.IPv6Address) and host.ipv4_mapped is not None:
        host = host.ipv4_mapped
    if isinstance(host, ipaddress.IPv4Address):
        octets = host.packed
        return (
            octets[0] == 10
            or (octets[0] == 172 and 16 <= octets[1] <= 31)
            or (octets[0] == 192 and octets[1] == 168)
        )
    return (int(host) >> 121) == 0x7E


def _endpoint(value: Any, *, lane: str) -> str:
    if not isinstance(value, str) or len(value) > 512:
        raise FabricError("provider endpoint must be a URL string")
    raw = value.strip()
    if not raw or "?" in raw or "#" in raw:
        raise FabricError("provider endpoint must not contain a query or fragment")
    try:
        parsed = urllib.parse.urlsplit(raw)
        _ = parsed.port
    except ValueError as exc:
        raise FabricError("provider endpoint has an invalid host or port") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise FabricError("provider endpoint must be http(s) with a host")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise FabricError("provider endpoint must not embed credentials; use api_key_ref")
    authority = parsed.netloc
    if authority.startswith("["):
        if "]" not in authority or authority.split("]", 1)[1] == ":":
            raise FabricError("provider endpoint has an invalid port")
    elif authority.endswith(":"):
        raise FabricError("provider endpoint has an invalid port")
    hostname = parsed.hostname.lower().rstrip(".")
    try:
        host: ipaddress.IPv4Address | ipaddress.IPv6Address | None = ipaddress.ip_address(hostname)
    except ValueError:
        host = None
    if isinstance(host, ipaddress.IPv6Address) and host.ipv4_mapped is not None:
        host = host.ipv4_mapped
    loopback_name = hostname == "localhost" or hostname.endswith(".localhost")
    if loopback_name or (host is not None and (
        host.is_loopback or host.is_unspecified or host.is_link_local or host.is_multicast
    )):
        # Loopback endpoints are reserved for the app's own embedded runtime (/v1 surface).
        raise FabricError("provider endpoint may not be loopback or unspecified")
    if host is not None and lane != "lan" and (
        isinstance(host, ipaddress.IPv6Address)
        and (int(host) >> 121) == 0x7E
        or isinstance(host, ipaddress.IPv4Address)
        and (
            host.packed[0] == 10
            or (host.packed[0] == 172 and 16 <= host.packed[1] <= 31)
            or (host.packed[0] == 192 and host.packed[1] == 168)
        )
    ):
        raise FabricError("cloud provider endpoint may not be a private address")
    if lane == "cloud":
        if parsed.scheme != "https":
            raise FabricError("cloud provider endpoint must use HTTPS")
        if hostname.endswith(".local") or hostname.endswith(".internal"):
            raise FabricError("cloud provider endpoint may not be a local network name")
    elif parsed.scheme == "http":
        # Plain HTTP is only for a private LAN address (for example Ollama at
        # http://192.168.1.20:11434/v1), never for public hosts or loopback.
        if host is None or not _is_lan_private_host(host):
            raise FabricError("provider HTTP endpoint must be a private LAN address")
    path = parsed.path.rstrip("/")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def normalize_provider(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise FabricError("provider must be an object")
    provider_id = _identifier("provider id", raw.get("id"))
    kind = raw.get("kind", "openai-compatible")
    if not isinstance(kind, str) or kind not in PROVIDER_KINDS:
        raise FabricError(f"provider kind must be one of {sorted(PROVIDER_KINDS)}")
    lane = raw.get("lane")
    if not isinstance(lane, str) or lane not in PROVIDER_LANES:
        raise FabricError("provider lane must be lan or cloud")
    endpoint = _endpoint(raw.get("endpoint"), lane=lane)
    models_raw = raw.get("models")
    if not isinstance(models_raw, list) or not models_raw or len(models_raw) > 64:
        raise FabricError("provider models must be a non-empty list (max 64)")
    models = [_model_name(item) for item in models_raw]
    caps_raw = raw.get("capabilities", ["tools", "structured_output"])
    if not isinstance(caps_raw, list):
        raise FabricError("provider capabilities must be a list")
    capabilities = []
    for item in caps_raw:
        if not isinstance(item, str) or item not in CAPABILITIES:
            raise FabricError(f"unknown capability: {item!r}")
        if item not in capabilities:
            capabilities.append(item)
    api_key_ref = raw.get("api_key_ref")
    if api_key_ref is not None:
        if not isinstance(api_key_ref, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,64}", api_key_ref):
            raise FabricError("api_key_ref must be a credential reference name, not a secret")
    if api_key_ref and endpoint.startswith("http://"):
        raise FabricError("API credentials may not be sent over plain HTTP")
    name = raw.get("name")
    if name is None:
        name = provider_id
    elif (
        not isinstance(name, str)
        or not name.strip()
        or len(name) > 80
        or any(ord(character) < 32 or ord(character) == 127 for character in name)
    ):
        raise FabricError("provider name must be a non-empty string without control characters (max 80)")
    else:
        name = name.strip()
    enabled = _strict_bool("enabled", raw.get("enabled", True))
    discovered = _strict_bool("discovered", raw.get("discovered", False))
    context_window = _strict_optional_int(
        "context_window", raw.get("context_window"), minimum=1, maximum=1_000_000_000
    )
    return {
        "id": provider_id,
        "name": name,
        "kind": kind,
        "lane": lane,
        "endpoint": endpoint,
        "models": models,
        "capabilities": capabilities,
        "api_key_ref": api_key_ref,
        "enabled": enabled,
        "context_window": context_window,
        "discovered": discovered,
    }


def normalize_config(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise FabricError("config must be an object")
    privacy_mode = raw.get("privacy_mode", "local_only")
    if not isinstance(privacy_mode, str) or privacy_mode not in PRIVACY_RANK:
        raise FabricError("privacy_mode must be local_only, allow_lan or allow_cloud")
    providers_raw = raw.get("providers", [])
    if not isinstance(providers_raw, list) or len(providers_raw) > 32:
        raise FabricError("providers must be a list (max 32)")
    providers = []
    seen = set()
    for item in providers_raw:
        provider = normalize_provider(item)
        if provider["id"] in seen:
            raise FabricError(f"duplicate provider id: {provider['id']}")
        seen.add(provider["id"])
        providers.append(provider)
    roles_raw = raw.get("role_preferences", {})
    if not isinstance(roles_raw, Mapping):
        raise FabricError("role_preferences must be an object")
    role_preferences = {}
    for role, value in roles_raw.items():
        if not isinstance(role, str) or role not in TASKS:
            raise FabricError(f"unknown role preference: {role!r}")
        if value in (None, ""):
            continue
        role_preferences[role] = _model_name(value)
    if "loopback_openai" in raw and not isinstance(raw["loopback_openai"], Mapping):
        raise FabricError("loopback_openai must be an object")
    loopback = raw.get("loopback_openai")
    if not isinstance(loopback, Mapping):
        loopback = dict(DEFAULT_CONFIG["loopback_openai"])
    alias = loopback.get("model_alias", "cardinal/auto")
    if not isinstance(alias, str) or not re.fullmatch(r"[A-Za-z0-9._/-]{1,64}", alias):
        raise FabricError("invalid loopback model alias")
    enabled = _strict_bool("loopback_openai.enabled", loopback.get("enabled", True))
    return {
        "version": 1,
        "privacy_mode": privacy_mode,
        "providers": providers,
        "role_preferences": role_preferences,
        "loopback_openai": {"enabled": enabled, "model_alias": alias},
    }


class FabricConfigStore:
    """Atomic JSON config at <data>/config.json. Contains references, never API secrets."""

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "config.json"

    def load(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return normalize_config(DEFAULT_CONFIG)
        except (OSError, ValueError) as exc:
            raise FabricError(f"fabric config is unreadable: {exc}") from exc
        return normalize_config(raw)

    def save(self, config: Mapping[str, Any]) -> dict[str, Any]:
        normalized = normalize_config(config)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self.path)
        return normalized

    def update(self, changes: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(changes, Mapping):
            raise FabricError("config update must be an object")
        current = self.load()
        merged = {**current}
        for key in ("privacy_mode", "providers", "role_preferences", "loopback_openai"):
            if key in changes:
                merged[key] = changes[key]
        return self.save(merged)


# --------------------------------------------------------------------------- model registry
def _catalog_records(manager: Any = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    try:
        import mobile_model_catalog as catalog
    except Exception:  # pragma: no cover - host without Android catalogs
        return [], [], []
    records = []
    for item in catalog.MODEL_CATALOG:
        records.append({**item, "kind": "model", "role_family": "chat"})
    embedding = [{**item, "kind": "embedding", "role_family": "embedding"} for item in catalog.EMBEDDING_CATALOG]
    speech = [{**item, "kind": "speech_recognition", "role_family": "speech"} for item in catalog.SPEECH_CATALOG]
    return records, embedding, speech


def build_registry(manager: Any = None, config: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Describe on-device models, candidate models and configured provider lanes."""
    chat, embedding, speech = _catalog_records(manager)
    snapshot_models: dict[str, dict[str, Any]] = {}
    if manager is not None:
        try:
            snapshot = manager.snapshot()
            for bucket in ("models", "embedding_models", "speech_models", "vision_components"):
                for record in snapshot.get(bucket, []):
                    snapshot_models[record["model_id"]] = record
        except Exception:
            snapshot_models = {}
    on_device = []
    for record in [*chat, *embedding, *speech]:
        state = snapshot_models.get(record["model_id"], {})
        memory = int(record.get("minimum_available_ram_bytes") or record.get("size_bytes") or 0)
        if record["kind"] == "embedding":
            memory = max(int(record.get("size_bytes") or 0) + 256 * 1024 * 1024, 256 * 1024 * 1024)
        elif record["kind"] == "speech_recognition":
            memory = max(int(record.get("size_bytes") or 0) + 256 * 1024 * 1024, 256 * 1024 * 1024)
        capabilities = ["tools", "structured_output"] if record["kind"] == "model" else []
        if record.get("supports_vision"):
            capabilities += ["vision", "multimodal"]
        if record["kind"] == "embedding":
            capabilities.append("embedding")
        if record["kind"] == "speech_recognition":
            capabilities.append("speech")
        on_device.append({
            "model_id": record["model_id"],
            "title": record.get("title") or record["model_id"],
            "lane": "on_device",
            "runtime": "llama.cpp" if record["kind"] != "speech_recognition" else "sherpa-onnx",
            "kind": record["kind"],
            "role_family": record["role_family"],
            "quantization": record.get("quantization"),
            "size_bytes": record.get("size_bytes"),
            "minimum_available_ram_bytes": memory,
            "license": record.get("license"),
            "capabilities": sorted(set(capabilities)),
            "supports_vision": bool(record.get("supports_vision")),
            "installed": bool(state.get("installed", False)),
            "state": state.get("state", "not_installed"),
            "catalog_verified": True,
        })
    catalog_ids = {item["model_id"] for item in on_device}
    for model_id, record in sorted(snapshot_models.items()):
        if model_id in catalog_ids:
            continue
        if record.get("kind") not in {None, "model"}:
            continue
        if not record.get("local_import") and record.get("state") is None and not record.get("installed"):
            # A foreign snapshot entry that does not look like an imported GGUF model is ignored.
            if not record.get("filename"):
                continue
        capabilities = ["tools", "structured_output"]
        if record.get("supports_vision"):
            capabilities += ["vision", "multimodal"]
        on_device.append({
            "model_id": model_id,
            "title": record.get("title") or model_id,
            "lane": "on_device",
            "runtime": "llama.cpp",
            "kind": "model",
            "role_family": "chat",
            "quantization": record.get("quantization"),
            "size_bytes": record.get("size_bytes"),
            "minimum_available_ram_bytes": int(
                record.get("minimum_available_ram_bytes")
                or (record.get("size_bytes") or 0) + 512 * 1024 * 1024
            ),
            "license": record.get("license"),
            "capabilities": sorted(set(capabilities)),
            "supports_vision": bool(record.get("supports_vision")),
            "installed": bool(record.get("installed", False)),
            "state": record.get("state", "not_installed"),
            "catalog_verified": False,
            "local_import": bool(record.get("local_import", True)),
        })
    normalized = normalize_config(config) if config is not None else normalize_config(DEFAULT_CONFIG)
    return {
        "fabric_version": FABRIC_VERSION,
        "summaries": {
            "on_device": len(on_device),
            "installed_on_device": sum(1 for item in on_device if item["installed"]),
            "candidates": len(CANDIDATE_MODELS),
            "providers": len(normalized["providers"]),
            "enabled_providers": sum(1 for item in normalized["providers"] if item["enabled"]),
            "privacy_mode": normalized["privacy_mode"],
        },
        "on_device": on_device,
        "candidates": [dict(item) for item in CANDIDATE_MODELS],
        "providers": normalized["providers"],
        "role_preferences": normalized["role_preferences"],
    }


# --------------------------------------------------------------------------- routing
def _prompt_profile(request: Mapping[str, Any]) -> tuple[bool, list[str], list[str]]:
    """Infer hard requirements from explicit fields and a short privacy heuristic."""
    text = str(request.get("prompt") or "")
    requires = list(request.get("requires") or [])
    for item in requires:
        if item not in CAPABILITIES:
            raise FabricError(f"unknown capability: {item!r}")
    reasons: list[str] = []
    sensitive = bool(request.get("sensitive")) or bool(
        re.search(r"\b(?:password|passcode|otp|seed phrase|private key|ssn|social security|"
                  r"bank card|credit card|card number|passport|medical record)\b", text, re.I)
    )
    if sensitive and "sensitive_input" not in requires:
        reasons.append("sensitive_input")
    needs_tools = "tools" in requires or bool(request.get("needs_tools"))
    if needs_tools and "tools" not in requires:
        requires.append("tools")
    return sensitive, sorted(set(requires)), reasons + (["tools_requested"] if needs_tools else [])


def _occupies_memory(candidate: Mapping[str, Any], available_ram: int | None, reserve: int) -> tuple[bool, str]:
    if available_ram is None:
        return True, "ram_unknown"
    memory = int(candidate.get("minimum_available_ram_bytes") or 0)
    if memory > max(0, available_ram - reserve):
        return False, f"needs_{memory}_bytes_available_{available_ram}_reserve_{reserve}"
    return True, "fits_available_ram"


def route_request(
    request: Mapping[str, Any],
    *,
    config: Mapping[str, Any] | None = None,
    manager: Any = None,
    graph: Any = None,
    recorded_by: str = "fabric",
) -> dict[str, Any]:
    """Choose a model/provider lane for ``request`` and explain every constraint applied."""
    if not isinstance(request, Mapping):
        raise FabricError("request must be an object")
    normalized = normalize_config(config) if config is not None else normalize_config(DEFAULT_CONFIG)
    task = request.get("task", "chat")
    if task not in TASKS:
        raise FabricError(f"unknown task role: {task!r}")
    sensitive, requires, profile_reasons = _prompt_profile(request)
    requested_privacy = request.get("privacy")
    if requested_privacy is not None and requested_privacy not in PRIVACY_RANK:
        raise FabricError("privacy must be local_only, allow_lan or allow_cloud")
    privacy_mode = normalized["privacy_mode"]
    if requested_privacy is not None and PRIVACY_RANK[requested_privacy] < PRIVACY_RANK[privacy_mode]:
        privacy_mode = requested_privacy
    if sensitive:
        privacy_mode = "local_only"
    connectivity = request.get("connectivity", "online")
    if connectivity not in {"offline", "lan", "online"}:
        raise FabricError("connectivity must be offline, lan or online")
    available_ram = request.get("available_ram_bytes")
    if available_ram is not None:
        try:
            available_ram = int(available_ram)
        except (TypeError, ValueError) as exc:
            raise FabricError("available_ram_bytes must be an integer") from exc
        if available_ram < 0:
            raise FabricError("available_ram_bytes must be non-negative")
    reserve = int(request.get("memory_reserve_bytes", 512 * 1024 * 1024))
    model_override = request.get("model_override")
    if model_override is not None:
        _model_name(model_override)
    registry = build_registry(manager=manager, config=normalized)

    reasons: list[dict[str, str]] = [
        {"code": "task", "detail": task},
        {"code": "privacy_mode", "detail": privacy_mode},
        {"code": "connectivity", "detail": connectivity},
    ]
    for code in profile_reasons:
        reasons.append({"code": code, "detail": "hard constraint inferred from the request"})

    candidates: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    def reject(candidate: dict[str, Any], code: str) -> None:
        rejected.append({**candidate, "status": "rejected", "reason": code})

    # ---- on-device lane
    compatible_families = {
        "embedding": {"embedding"}, "speech": {"speech"}, "vision": {"chat"},
    }.get(task, {"chat"})
    for model in registry["on_device"]:
        candidate = {
            "model": model["model_id"], "lane": "on_device", "runtime": model["runtime"],
            "provider_id": "on-device", "endpoint": None, "score": 0.0,
            "kind": model["kind"], "role_family": model["role_family"],
            "minimum_available_ram_bytes": model["minimum_available_ram_bytes"],
            "installed": model["installed"], "capabilities": model["capabilities"],
            "license": model["license"], "title": model["title"],
        }
        candidates.append(candidate)
        if model["role_family"] not in compatible_families:
            reject(candidate, "role_mismatch")
            continue
        if model_override and model_override not in {model["model_id"], f"on-device/{model['model_id']}"}:
            reject(candidate, "model_override_mismatch")
            continue
        missing = [cap for cap in requires if cap not in model["capabilities"]]
        if task == "vision" and "vision" not in model["capabilities"]:
            missing.append("vision")
        if missing:
            reject(candidate, "missing_capabilities:" + ",".join(sorted(set(missing))))
            continue
        fits, fit_reason = _occupies_memory(candidate, available_ram, reserve)
        if not fits:
            reject(candidate, fit_reason)
            continue
        score = 10.0
        if model["installed"]:
            score += 100.0
        # Capability-ranked preference, deterministic.
        memory = int(model["minimum_available_ram_bytes"])
        if task in {"phone", "summary"}:
            score -= memory / (1024 ** 3) * 4.0
        elif task == "vision":
            score += memory / (1024 ** 3) * 3.0
        else:
            score += memory / (1024 ** 3) * 2.0
        if model["quantization"] == "Q4_K_M":
            score += 0.5
        if "vision" in requires and model["supports_vision"]:
            score += 2.0
        preference = normalized["role_preferences"].get(task)
        if preference and preference in {model["model_id"], f"on-device/{model['model_id']}"}:
            score += 40.0
            reasons.append({"code": "role_preference", "detail": f"{task} prefers {model['model_id']}"})
        candidate["score"] = round(score, 3)
        candidate["status"] = "ready" if model["installed"] else "download_required"

    # ---- remote lanes (embedding and speech stay on-device in 1.0)
    for provider in ([] if task in {"embedding", "speech"} else registry["providers"]):
        lane = provider["lane"]
        base = {
            "lane": lane, "runtime": "openai-compatible", "provider_id": provider["id"],
            "endpoint": provider["endpoint"], "kind": provider["kind"], "score": 0.0,
            "installed": True, "capabilities": provider["capabilities"],
        }
        if not provider["enabled"]:
            reject({**base, "model": "*"}, "provider_disabled")
            continue
        if lane == "lan" and privacy_mode not in {"allow_lan", "allow_cloud"}:
            reject({**base, "model": "*"}, "privacy_local_only")
            continue
        if lane == "cloud" and privacy_mode != "allow_cloud":
            reject({**base, "model": "*"}, "cloud_not_enabled")
            continue
        if connectivity == "offline":
            reject({**base, "model": "*"}, "offline")
            continue
        if lane == "cloud" and connectivity == "lan":
            reject({**base, "model": "*"}, "lan_only_connectivity")
            continue
        if lane == "cloud" and not provider.get("api_key_ref"):
            reject({**base, "model": "*"}, "missing_credentials")
            continue
        missing = [cap for cap in requires if cap not in provider["capabilities"]]
        if task == "vision" and "vision" not in provider["capabilities"]:
            missing.append("vision")
        if missing:
            reject({**base, "model": "*"}, "missing_capabilities:" + ",".join(sorted(set(missing))))
            continue
        for model_name in provider["models"]:
            candidate = {**base, "model": model_name, "capabilities": list(provider["capabilities"])}
            candidates.append(candidate)
            qualified = f"{provider['id']}/{model_name}"
            if model_override and model_override not in {qualified, model_name}:
                reject(candidate, "model_override_mismatch")
                continue
            score = 40.0
            if lane == "lan":
                score += 15.0
            preference = normalized["role_preferences"].get(task)
            if preference and preference in {qualified, model_name}:
                score += 40.0
                reasons.append({"code": "role_preference", "detail": f"{task} prefers {qualified}"})
            candidate["score"] = round(score, 3)
            candidate["status"] = "ready"

    # Choose deterministically; ready candidates beat download-required candidates.
    lane_rank = {"on_device": 0, "lan": 1, "cloud": 2}
    usable = [item for item in candidates if item.get("score", 0) > 0 and item.get("status") in {"ready", "download_required"}]
    usable.sort(key=lambda item: (-item["score"], lane_rank[item["lane"]], item["model"]))
    ready = [item for item in usable if item["status"] == "ready"]
    chosen = ready[0] if ready else (usable[0] if usable else None)

    decision: dict[str, Any] = {
        "version": FABRIC_VERSION,
        "product_version": PRODUCT_VERSION,
        "request_id": secrets.token_hex(8),
        "created_at_ms": int(time.time() * 1000),
        "task": task,
        "status": "selected" if chosen and chosen["status"] == "ready" else (
            "download_required" if chosen else "capability_missing"
        ),
        "lane": chosen["lane"] if chosen else None,
        "runtime": chosen["runtime"] if chosen else None,
        "provider_id": chosen["provider_id"] if chosen else None,
        "model": chosen["model"] if chosen else None,
        "endpoint": chosen["endpoint"] if chosen else None,
        "reasons": reasons,
        "constraints": {
            "privacy_mode": privacy_mode,
            "connectivity": connectivity,
            "sensitive": sensitive,
            "requires": requires,
            "available_ram_bytes": available_ram,
            "memory_reserve_bytes": reserve,
            "model_override": model_override,
        },
        "alternatives": [
            {
                "model": item["model"], "lane": item["lane"], "provider_id": item["provider_id"],
                "status": item["status"], "score": item["score"],
            }
            for item in usable[:6]
        ],
    }
    if chosen and chosen["status"] == "ready":
        decision["reasons"].append({
            "code": "chosen", "detail": f"{chosen['provider_id']}/{chosen['model']} "
            f"score={chosen['score']} lane={chosen['lane']}",
        })
    elif chosen:
        decision["reasons"].append({
            "code": "download_required",
            "detail": f"{chosen['model']} is the best fit but is not installed yet",
        })
    else:
        decision["reasons"].append({
            "code": "capability_missing",
            "detail": "no model or provider satisfies the privacy, connectivity and capability constraints",
        })
    decision["rejected_sample"] = [
        {"model": item["model"], "lane": item["lane"], "provider_id": item["provider_id"],
         "reason": item["reason"]}
        for item in rejected[:20]
    ]
    if graph is not None:
        receipt = graph.record_audit(
            "route", "route_request",
            {key: decision[key] for key in ("request_id", "task", "status", "lane", "runtime",
                                           "provider_id", "model")}
            | {"constraints": decision["constraints"], "reasons": [
                item["code"] for item in decision["reasons"]]},
            actor=recorded_by,
        )
        decision["audit"] = {"seq": receipt["seq"], "hash": receipt["hash"]}
    return decision


# --------------------------------------------------------------------------- OpenAI-compatible loopback
class _PayloadTooLarge(FabricError):
    """The request text exceeds the full-scan budget; routing must fail closed to local."""


def _content_text(content: Any) -> list[str]:
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, Mapping) and part.get("type") in {"text", "input_text"}:
                parts.append(str(part.get("text") or part.get("content") or ""))
            elif isinstance(part, Mapping) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return parts
    if isinstance(content, Mapping):
        return _content_text(list(content.values()))
    return []


def _message_text(payload: Mapping[str, Any], *, max_bytes: int | None = None) -> str:
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages:
        raise FabricError("messages must be a non-empty list")
    chunks: list[str] = []
    total = 0
    oversized = False
    for message in messages:
        if not isinstance(message, Mapping):
            raise FabricError("each message must be an object")
        role = message.get("role", "user")
        if role not in {"system", "user", "assistant", "tool", "developer"}:
            raise FabricError("unsupported message role")
        piece = list(_content_text(message.get("content")))
        tool_calls = message.get("tool_calls")
        if isinstance(tool_calls, list):
            for call in tool_calls:
                if isinstance(call, Mapping):
                    function = call.get("function")
                    if isinstance(function, Mapping):
                        piece.extend(
                            str(function.get(key) or "") for key in ("name", "arguments")
                        )
        for text in piece:
            if max_bytes is not None:
                total += len(text.encode("utf-8"))
                if total > max_bytes:
                    oversized = True
                    chunks = []
                    continue
            if not oversized:
                chunks.append(text)
    if oversized:
        raise _PayloadTooLarge("request text exceeds the scan budget")
    return "\n".join(chunks)


def default_transport(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - explicit user endpoint
            return int(response.status), response.read(MAX_REQUEST_BYTES * 4)
    except urllib.error.HTTPError as error:
        return int(error.code), error.read(MAX_REQUEST_BYTES * 4)


def openai_chat(
    payload: Mapping[str, Any],
    *,
    config: Mapping[str, Any] | None = None,
    manager: Any = None,
    graph: Any = None,
    route_context: Mapping[str, Any] | None = None,
    transport: Callable[[str, Mapping[str, str], bytes, float], tuple[int, bytes]] | None = None,
    api_keys: Mapping[str, str] | None = None,
    embedded_base_url: str = EMBEDDED_BASE_URL,
    timeout: float = 120.0,
) -> tuple[int, dict[str, Any]]:
    """Translate one OpenAI ``/chat/completions`` request through the fabric.

    ``model`` may be ``cardinal/auto`` (route by constraints), an on-device catalog model id,
    ``on-device/<id>``, or ``<provider_id>/<remote_model>`` for a configured LAN/cloud provider.
    A JSON body is still the edge format here; the decision and response digest are audited in
    canonical CBOR. Returns ``(http_status, response_body)``.
    """
    if not isinstance(payload, Mapping):
        return 400, {"error": {"message": "request body must be a JSON object", "type": "invalid_request_error"}}
    normalized = normalize_config(config) if config is not None else normalize_config(DEFAULT_CONFIG)
    if not normalized["loopback_openai"]["enabled"]:
        return 403, {"error": {
            "message": "the OpenAI-compatible loopback endpoint is disabled in Fabric settings",
            "type": "cardinal_policy_error", "code": "loopback_disabled",
        }}
    alias = normalized["loopback_openai"]["model_alias"]
    model = payload.get("model")
    if not isinstance(model, str) or not model:
        return 400, {"error": {"message": "model is required", "type": "invalid_request_error"}}
    oversized = False
    try:
        prompt_text = _message_text(payload, max_bytes=MAX_REQUEST_BYTES)
    except _PayloadTooLarge:
        # If the request is too large to scan completely, fail closed to local routing
        # instead of accepting a partially scanned (truncated) prompt.
        prompt_text = ""
        oversized = True
    except FabricError as exc:
        return 400, {"error": {"message": str(exc), "type": "invalid_request_error"}}
    context = dict(route_context or {})
    if context.get("prompt"):
        context["prompt"] = str(context["prompt"]) + (("\n" + prompt_text) if prompt_text else "")
    else:
        context["prompt"] = prompt_text
    if isinstance(payload.get("tools"), list) and payload["tools"]:
        # A request offering tools requires a lane/provider that supports tool calling.
        context["needs_tools"] = True
    if oversized:
        context["sensitive"] = True
    decision: dict[str, Any]
    if model in {alias, "auto", "cardinal-auto"}:
        try:
            decision = route_request(context, config=normalized, manager=manager, graph=graph)
        except FabricError as exc:
            return 400, {"error": {"message": str(exc), "type": "invalid_request_error"}}
        if decision["status"] != "selected":
            code = "capability_missing" if decision["status"] == "capability_missing" else "model_not_ready"
            return 409, {
                "error": {
                    "message": "no ready lane satisfies the request constraints",
                    "type": "cardinal_route_error", "code": code,
                },
                "cardinal": {"decision": decision},
            }
        lane = decision["lane"]
        provider_id = decision["provider_id"]
        upstream_model = decision["model"]
    elif model.startswith("on-device/"):
        model_id = model.split("/", 1)[1]
        decision = route_request({**context, "task": context.get("task", "chat"), "model_override": f"on-device/{model_id}"},
                                 config=normalized, manager=manager, graph=graph)
        if decision["model"] != model_id or decision["status"] != "selected":
            return 409, {"error": {"message": "on-device model is not ready", "type": "cardinal_route_error",
                                   "code": "model_not_ready"}, "cardinal": {"decision": decision}}
        lane, provider_id, upstream_model = "on_device", "on-device", model_id
    elif "/" in model and model.split("/", 1)[0] in {item["id"] for item in normalized["providers"]}:
        provider_id, upstream_model = model.split("/", 1)
        decision = route_request(
            {**context, "model_override": model},
            config=normalized, manager=manager, graph=graph,
        )
        if decision["provider_id"] != provider_id or decision["status"] != "selected":
            code = "capability_missing" if decision["status"] == "capability_missing" else "provider_not_ready"
            return 409, {"error": {"message": "provider/model is not ready under current constraints",
                                   "type": "cardinal_route_error", "code": code},
                         "cardinal": {"decision": decision}}
        lane = decision["lane"]
    else:
        # Treat as an on-device catalog id.
        decision = route_request(
            {**context, "model_override": f"on-device/{model}"},
            config=normalized, manager=manager, graph=graph,
        )
        if decision["status"] != "selected":
            return 404, {"error": {"message": f"model {model!r} is not available on any ready lane",
                                   "type": "model_not_found"}, "cardinal": {"decision": decision}}
        lane, provider_id, upstream_model = "on_device", "on-device", decision["model"]

    provider = next((item for item in normalized["providers"] if item["id"] == provider_id), None)
    base = embedded_base_url if lane == "on_device" else provider["endpoint"]  # type: ignore[index]
    url = base.rstrip("/") + "/chat/completions"
    upstream_payload: dict[str, Any] = {
        "model": upstream_model,
        "messages": payload["messages"],
        "stream": False,
    }
    for key in ("temperature", "top_p", "max_tokens", "max_completion_tokens", "tools", "tool_choice",
                "response_format", "stop", "seed"):
        if key in payload:
            upstream_payload[key] = payload[key]
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "User-Agent": f"Cardinal-Android/{PRODUCT_VERSION}"}
    if lane != "on_device":
        ref = provider.get("api_key_ref") if provider else None  # type: ignore[union-attr]
        key = (api_keys or {}).get(ref) if ref else None
        if lane == "cloud" and not key:
            return 409, {"error": {"message": "credentials for this provider are not available",
                                   "type": "cardinal_auth_error", "code": "missing_credentials"}}
        if key:
            headers["Authorization"] = f"Bearer {key}"
    body = json.dumps(upstream_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > 4 * MAX_REQUEST_BYTES:
        return 413, {"error": {"message": "request body is too large", "type": "invalid_request_error"}}
    if decision.get("audit") is None and graph is not None:
        receipt = graph.record_audit("openai", "chat_request", {
            "request_id": decision.get("request_id"), "lane": lane, "provider_id": provider_id,
            "model": upstream_model,
        })
        decision["audit"] = {"seq": receipt["seq"], "hash": receipt["hash"]}
    try:
        status, raw = (transport or default_transport)(url, headers, body, timeout)
    except Exception as exc:  # noqa: BLE001 - surface upstream connectivity failure as JSON
        if graph is not None:
            graph.record_audit("openai", "chat_transport_error", {
                "lane": lane, "provider_id": provider_id, "error": type(exc).__name__,
            })
        return 502, {"error": {"message": "model endpoint could not be reached",
                               "type": "cardinal_upstream_error", "code": "upstream_unreachable"},
                     "cardinal": {"decision": decision}}
    if status >= 400 or not raw:
        return 502, {"error": {"message": f"model endpoint answered HTTP {status}",
                               "type": "cardinal_upstream_error"},
                     "cardinal": {"decision": decision}}
    try:
        response_body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return 502, {"error": {"message": "model endpoint returned invalid JSON",
                               "type": "cardinal_upstream_error"},
                     "cardinal": {"decision": decision}}
    if not isinstance(response_body, dict):
        return 502, {"error": {"message": "model endpoint returned a non-object response",
                               "type": "cardinal_upstream_error"}}
    response_body.setdefault("object", "chat.completion")
    response_body.setdefault("model", upstream_model)
    digest = cbor.digest_hex(cbor.encode_int_key_map(response_body))
    response_body["cardinal"] = {
        "version": FABRIC_VERSION,
        "route": {
            "request_id": decision.get("request_id"), "lane": lane, "provider_id": provider_id,
            "model": upstream_model, "status": decision.get("status"),
        },
        "response_cbor_sha256": digest,
        "transport": "loopback-openai-compatible",
    }
    if graph is not None:
        graph.record_audit("openai", "chat_response", {
            "request_id": decision.get("request_id"), "lane": lane, "model": upstream_model,
            "status": status, "response_cbor_sha256": digest,
        })
    return 200, response_body


def fabric_status(config: Mapping[str, Any] | None = None, *, manager: Any = None, graph: Any = None) -> dict[str, Any]:
    normalized = normalize_config(config) if config is not None else normalize_config(DEFAULT_CONFIG)
    registry = build_registry(manager=manager, config=normalized)
    output = {
        "version": FABRIC_VERSION,
        "product_version": PRODUCT_VERSION,
        "privacy_mode": normalized["privacy_mode"],
        "loopback_openai": normalized["loopback_openai"],
        "registry": {
            key: registry[key] for key in ("summaries", "on_device", "providers", "role_preferences")
        },
        "candidates": registry["candidates"],
        "storage": "canonical-cbor (RFC 8949 deterministic) + sqlite event log",
        "native_core": cardinal_native.status(),
    }
    if graph is not None:
        output["graph"] = graph.stats()
    return output
