"""Master data shared by catalog records.

Some capability details are determined by the provider (and its API
surface), not by the individual model. Those profiles live here once, as
master data; catalog records carry only the flat support flag, and the
load paths (Registry and the SQLite CatalogIndex) attach the profile for
providers that have one. A profile attached here is identical for every
model of the provider, so a provider-level change is made in this table
only. Records that carry an explicit detail in their source data keep
it: expansion only fills in a missing profile.
"""

from __future__ import annotations

from dataclasses import replace

from .models import Capability, ToolSearchCapability

# Tool search (deferred tool loading) detail per provider, keyed by the
# provider name used in catalog records. Values use the on-disk
# ToolSearchCapability dict shape.
TOOL_SEARCH_PROFILES: dict[str, dict] = {
    "anthropic": {
        "api_surfaces": ["messages"],
        "deferred_scope": "definition",
        "execution": ["server", "client"],
        "variants": ["regex", "bm25"],
    },
    "azure-foundry": {
        "api_surfaces": ["responses"],
        "deferred_scope": "definition",
        "execution": ["server", "client"],
    },
    "deepseek": {
        "api_surfaces": ["responses", "messages"],
        "execution": ["client"],
        "extra": {
            "protocol": "client-side deferred tool loading",
            "source_urls": [
                "https://api-docs.deepseek.com/guides/tool_calls/",
                "https://api-docs.deepseek.com/guides/responses_api/",
            ],
        },
    },
    "google": {
        "api_surfaces": ["interactions"],
        "deferred_scope": "schema",
        "execution": ["server", "client"],
        "status": "preview",
    },
    "openai": {
        "api_surfaces": ["responses"],
        "deferred_scope": "definition",
        "execution": ["server", "client"],
    },
    "openrouter": {
        "api_surfaces": ["responses", "messages"],
        "deferred_scope": "definition",
        "execution": ["server"],
        "extra": {
            "model_scope": "any upstream model",
            "source_url": "https://openrouter.ai/docs/guides/features/server-tools/tool-search",
        },
        "status": "beta",
        "variants": ["regex"],
    },
}


def tool_search_profile(provider: str) -> ToolSearchCapability | None:
    """Return the master tool search profile for *provider*, if any."""
    raw = TOOL_SEARCH_PROFILES.get(provider)
    if raw is None:
        return None
    return ToolSearchCapability.from_dict(raw)


def expand_tool_search(cap: Capability) -> Capability:
    """Attach the provider master profile when a record carries only the flag."""
    if cap.tool_search is None and cap.supports_tool_search:
        profile = tool_search_profile(cap.provider)
        if profile is not None:
            return replace(cap, tool_search=profile)
    return cap
