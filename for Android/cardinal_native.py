"""Bridge from the embedded Python engine to the packaged Rust cardinal-core runtime.

On Android (Chaquopy) this calls `com.origin.cardinal.core.CardinalCore`, whose Kotlin object
loads `libcardinal_core.so` built from `cardinal-core-rust`. On host CPython tests the bridge
is absent and callers fall back to their pure-Python implementations, while the same Rust
crate is covered by `cargo test`.
"""

from __future__ import annotations

import json
from typing import Any

_bridge: Any = None
_checked = False


def _android_bridge() -> Any:
    global _bridge, _checked
    if _checked:
        return _bridge
    _checked = True
    try:
        from java import jclass  # type: ignore[import-not-found]

        _bridge = jclass("com.origin.cardinal.core.CardinalCore")
    except Exception:
        _bridge = None
    return _bridge


def reset_cache_for_tests() -> None:
    """Forget the cached Android bridge (useful for unit tests with a fake runtime)."""
    global _bridge, _checked
    _bridge = None
    _checked = False


def available() -> bool:
    return _android_bridge() is not None


def status() -> dict[str, Any]:
    """Runtime status of the native core; always returns a JSON-serializable mapping."""
    bridge = _android_bridge()
    if bridge is None:
        return {
            "available": False,
            "library": "cardinal_core",
            "runtime": "host-python",
            "error": "not running inside the Android Chaquopy runtime",
        }
    try:
        value = json.loads(str(bridge.statusJson()))
    except Exception as error:
        return {
            "available": False,
            "library": "cardinal_core",
            "runtime": "android-native",
            "error": f"native status failed: {error}",
        }
    if not isinstance(value, dict):
        return {
            "available": False,
            "library": "cardinal_core",
            "runtime": "android-native",
            "error": "native status returned a non-object",
        }
    value.setdefault("library", "cardinal_core")
    value.setdefault("runtime", "android-native")
    return value


def verify_thread(raw: bytes) -> dict[str, Any] | None:
    """Verify a `.cardinal-thread` bundle with Rust, or return None on host Python."""
    bridge = _android_bridge()
    if bridge is None:
        return None
    try:
        value = json.loads(str(bridge.verifyThread(bytes(raw))))
    except Exception as error:
        return {
            "ok": False,
            "available": False,
            "library": "cardinal_core",
            "error": f"native verification failed: {error}",
        }
    if not isinstance(value, dict):
        return {
            "ok": False,
            "available": False,
            "library": "cardinal_core",
            "error": "native verification returned a non-object",
        }
    return value
