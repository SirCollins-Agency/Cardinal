"""Optional QVAC (local OpenAI-compatible) provider adapter.

QVAC is kept as an optional provider protocol behind Cardinal's existing provider
interface. It speaks the same Chat Completions streaming dialect as the
OpenAI-compatible adapter, so it reuses that transport and does not replace the
native llama.cpp runtime or the Cardinal agent/awareness stack.
"""

from __future__ import annotations

from agent_workspace.providers.openai_compatible import OpenAICompatibleProvider


class QVACProvider(OpenAICompatibleProvider):
    """QVAC local runtime exposed over an OpenAI-compatible endpoint."""

    def __init__(
        self,
        provider_id: str,
        base_url: str,
        api_key: str | None = None,
        **kwargs,
    ) -> None:
        super().__init__(provider_id, base_url, api_key, **kwargs)
