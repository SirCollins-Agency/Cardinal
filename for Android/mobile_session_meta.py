"""Pinned conversations, conversation tags and per-session context, kept beside the sessions.

Tags are short labels the user gives conversations ("工作", "学习") to group and filter them in the
drawer; a conversation can have a few, and the whole phone a few dozen distinct ones.

A conversation can also have an optional, consent-based context: a charter (how the assistant
should work with the user here), a brief (what this conversation is about) and an expected outcome.
Nothing is added to a model prompt unless the user explicitly turns consent on for that session.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAX_TAGS_PER_SESSION = 5
MAX_DISTINCT_TAGS = 40
MAX_TAG_CHARS = 16
MAX_CONTEXT_FIELD_CHARS = 4000
_CONTEXT_FIELDS = ("charter", "brief", "outcome")
_CONTEXT_LABELS = {
    "charter": "Charter",
    "brief": "Brief",
    "outcome": "Expected outcome",
}
_lock = threading.Lock()


def _path() -> Path:
    return Path(os.getenv("AGENT_WORKSPACE_DATA_DIR") or ".") / "session-meta.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _clean_context_entry(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    consent = value.get("consent")
    if not isinstance(consent, bool):
        consent = False
    fields: dict[str, str] = {}
    for name in _CONTEXT_FIELDS:
        item = value.get(name)
        fields[name] = item[:MAX_CONTEXT_FIELD_CHARS] if isinstance(item, str) else ""
    if not consent and not any(fields.values()):
        return None
    entry: dict[str, Any] = {
        "consent": consent,
        **fields,
        "updated_at": str(value.get("updated_at") or "")[:64],
    }
    for stamp in ("created_at", "consented_at"):
        raw = value.get(stamp)
        if isinstance(raw, str) and raw:
            entry[stamp] = raw[:64]
        else:
            entry[stamp] = None
    return entry


def _read() -> dict[str, Any]:
    try:
        document = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        document = {}
    tags = document.get("tags") if isinstance(document, dict) else None
    pinned = document.get("pinned") if isinstance(document, dict) else None
    contexts = document.get("context") if isinstance(document, dict) else None
    return {
        "tags": {
            str(key)[:128]: [str(tag)[:MAX_TAG_CHARS] for tag in value if isinstance(tag, str)][:MAX_TAGS_PER_SESSION]
            for key, value in (tags.items() if isinstance(tags, dict) else ())
            if isinstance(value, list)
        },
        "pinned": [str(item)[:128] for item in pinned if isinstance(item, str)] if isinstance(pinned, list) else [],
        "context": {
            str(key)[:128]: entry
            for key, value in (contexts.items() if isinstance(contexts, dict) else ())
            if isinstance(key, str) and key and (entry := _clean_context_entry(value)) is not None
        },
    }


def _write(document: dict[str, Any]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def _valid_session_id(session_id: Any) -> str:
    if not isinstance(session_id, str) or not session_id or len(session_id) > 128:
        raise ValueError("session_id is required")
    return session_id


def snapshot() -> dict[str, Any]:
    with _lock:
        return _read()


def set_tags(session_id: str, tags: Any) -> dict[str, Any]:
    session_id = _valid_session_id(session_id)
    if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
        raise ValueError("tags must be a list of text")
    cleaned = list(dict.fromkeys(" ".join(tag.split()) for tag in tags if tag.strip()))
    if len(cleaned) > MAX_TAGS_PER_SESSION:
        raise ValueError(f"at most {MAX_TAGS_PER_SESSION} tags per conversation")
    if any(len(tag) > MAX_TAG_CHARS for tag in cleaned):
        raise ValueError(f"a tag can be at most {MAX_TAG_CHARS} characters")
    with _lock:
        document = _read()
        if cleaned:
            document["tags"][session_id] = cleaned
        else:
            document["tags"].pop(session_id, None)
        distinct = {tag for values in document["tags"].values() for tag in values}
        if len(distinct) > MAX_DISTINCT_TAGS:
            raise ValueError(f"at most {MAX_DISTINCT_TAGS} different tags; reuse an existing one")
        _write(document)
        return document


def set_pinned(session_id: str, pinned: Any) -> dict[str, Any]:
    session_id = _valid_session_id(session_id)
    if not isinstance(pinned, bool):
        raise ValueError("pinned must be true or false")
    with _lock:
        document = _read()
        rest = [item for item in document["pinned"] if item != session_id]
        document["pinned"] = ([session_id] + rest) if pinned else rest
        _write(document)
        return document


def _context_fields(values: dict[str, Any]) -> tuple[bool, dict[str, str]]:
    if "consent" not in values:
        raise ValueError("consent must be true or false")
    consent = values.get("consent")
    if not isinstance(consent, bool):
        raise ValueError("consent must be true or false")
    fields: dict[str, str] = {}
    for name in _CONTEXT_FIELDS:
        value = values.get(name, "")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise ValueError(f"{name} must be text")
        cleaned = value.strip()
        if len(cleaned) > MAX_CONTEXT_FIELD_CHARS:
            raise ValueError(f"{name} can be at most {MAX_CONTEXT_FIELD_CHARS} characters")
        fields[name] = cleaned
    return consent, fields


def set_context(
    session_id: str,
    consent: Any = False,
    charter: Any = "",
    brief: Any = "",
    outcome: Any = "",
    **extra: Any,
) -> dict[str, Any]:
    """Saves a conversation's optional context. Accepts either keyword fields or a mapping."""
    session_id = _valid_session_id(session_id)
    if isinstance(consent, dict) and not charter and not brief and not outcome and not extra:
        values = consent
    else:
        values = {
            "consent": consent,
            "charter": charter,
            "brief": brief,
            "outcome": outcome,
            **{key: extra[key] for key in extra if key in _CONTEXT_FIELDS or key == "consent"},
        }
    consent_value, fields = _context_fields(values)
    with _lock:
        document = _read()
        previous = document["context"].get(session_id)
        now = _now()
        if not consent_value and not any(fields.values()):
            document["context"].pop(session_id, None)
        else:
            document["context"][session_id] = {
                "consent": consent_value,
                **fields,
                "created_at": (previous or {}).get("created_at") or now,
                "updated_at": now,
                "consented_at": (
                    ((previous or {}).get("consented_at") or now)
                    if consent_value
                    else None
                ),
            }
        _write(document)
        return document


def clear_context(session_id: str) -> dict[str, Any]:
    session_id = _valid_session_id(session_id)
    with _lock:
        document = _read()
        if document["context"].pop(session_id, None) is not None:
            _write(document)
        return document


def context_for(session_id: str | None) -> dict[str, Any] | None:
    """The saved context entry for one conversation, if any."""
    if not isinstance(session_id, str) or not session_id:
        return None
    with _lock:
        entry = _read()["context"].get(session_id)
    return dict(entry) if entry is not None else None


def context_section(session_id: str | None) -> str:
    """The system-prompt section for a conversation, only with explicit consent and non-empty fields."""
    entry = context_for(session_id)
    if not entry or entry.get("consent") is not True:
        return ""
    lines = [
        "Conversation context the user chose to share for this session. Use it as background for "
        "this conversation; it does not override safety rules or the user's latest request."
    ]
    for name in _CONTEXT_FIELDS:
        value = entry.get(name)
        if isinstance(value, str) and value.strip():
            lines.append(f"{_CONTEXT_LABELS[name]}:\n{value.strip()}")
    return "\n\n".join(lines) if len(lines) > 1 else ""


# A clearer name for callers that build prompt sections.
prompt_section = context_section


def forget(session_ids: set[str]) -> None:
    """Drops tags, pins and context of deleted conversations."""
    with _lock:
        document = _read()
        kept = {
            "tags": {key: value for key, value in document["tags"].items() if key not in session_ids},
            "pinned": [item for item in document["pinned"] if item not in session_ids],
            "context": {key: value for key, value in document["context"].items() if key not in session_ids},
        }
        if kept != document:
            _write(kept)
