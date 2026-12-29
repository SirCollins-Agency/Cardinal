from __future__ import annotations

import threading
import time
from pathlib import Path

from agent_workspace.core.instructions import discover_workspace_instructions
from agent_workspace.core.skills import load_skills, render_skills_context
from agent_workspace.tools.paths import StrPath


_CONTEXT_CACHE: dict[tuple[object, ...], tuple[float, str]] = {}
_CONTEXT_CACHE_LOCK = threading.Lock()
_CONTEXT_CACHE_TTL_SECONDS = 5.0
_CONTEXT_CACHE_MAX_ENTRIES = 64


def clear_workspace_prompt_context_cache() -> None:
    with _CONTEXT_CACHE_LOCK:
        _CONTEXT_CACHE.clear()


def resolve_workspace_prompt_context(
    workspace: StrPath | None,
    *,
    custom_system_suffix: str = "",
    include_instructions: bool = True,
    include_skills: bool = True,
    max_total_bytes: int = 64 * 1024,
) -> str:
    """Workspace instructions and skills, cached briefly for turn latency.

    Discovery walks workspace metadata on every turn; the same prompt suffix is
    requested repeatedly by Android tasks. A short TTL keeps user edits visible
    while avoiding repeated filesystem scans on the first-response path.
    """
    key = (
        str(workspace) if workspace is not None else None,
        custom_system_suffix,
        bool(include_instructions),
        bool(include_skills),
        int(max_total_bytes),
    )
    now = time.monotonic()
    with _CONTEXT_CACHE_LOCK:
        cached = _CONTEXT_CACHE.get(key)
        if cached is not None and now - cached[0] < _CONTEXT_CACHE_TTL_SECONDS:
            return cached[1]
    value = _resolve_workspace_prompt_context_uncached(
        workspace,
        custom_system_suffix=custom_system_suffix,
        include_instructions=include_instructions,
        include_skills=include_skills,
        max_total_bytes=max_total_bytes,
    )
    with _CONTEXT_CACHE_LOCK:
        if len(_CONTEXT_CACHE) >= _CONTEXT_CACHE_MAX_ENTRIES:
            _CONTEXT_CACHE.pop(next(iter(_CONTEXT_CACHE)))
        _CONTEXT_CACHE[key] = (now, value)
    return value


def _resolve_workspace_prompt_context_uncached(
    workspace: StrPath | None,
    *,
    custom_system_suffix: str = "",
    include_instructions: bool = True,
    include_skills: bool = True,
    max_total_bytes: int = 64 * 1024,
) -> str:
    sections: list[str] = []

    if custom_system_suffix.strip():
        sections.append(custom_system_suffix.strip())

    if workspace is not None:
        try:
            root = Path(workspace).resolve()
        except (OSError, ValueError):
            root = None

        if root is not None and root.is_dir():
            if include_instructions and "# Workspace instructions" not in custom_system_suffix:
                instructions = discover_workspace_instructions(root)
                if instructions:
                    sections.append(instructions)

            if include_skills and "# Workspace skills" not in custom_system_suffix:
                try:
                    skills = load_skills(root)
                    if skills:
                        skills_context = render_skills_context(skills)
                        if skills_context:
                            sections.append(skills_context)
                except Exception:
                    pass

    combined = "\n\n".join(sections).strip()
    encoded = combined.encode("utf-8")
    if len(encoded) > max_total_bytes:
        combined = encoded[:max_total_bytes].decode("utf-8", errors="ignore").rstrip()
    return combined
