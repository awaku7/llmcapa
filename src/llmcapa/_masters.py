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

import json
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


# API endpoint descriptors shared by catalog records, in first-appearance
# order. Catalog records store extra["endpoints"] as a list of indexes
# into this table; the load paths expand the indexes back to the full
# descriptor dicts, so SDK output is unchanged. The table is append-only:
# existing indexes never change. A descriptor that is not in the table
# (for example, one newly written by a provider update script) is stored
# expanded and passes through the loader untouched.
ENDPOINTS: tuple[dict, ...] = (
    {
        "base_url": "https://api.ai21.com/studio/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.ai21.com/docs/overview",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-4-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-4-6.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-4-7.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/anthropic/v1/messages",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-4-7.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-4-8.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/anthropic/v1/messages",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-4-8.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-5.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/anthropic/v1/messages",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-5-5.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/anthropic/v1/messages",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-5-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-4-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-4-6.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/anthropic/v1/messages",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5-5.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/anthropic/v1/messages",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-ai21-labs-jamba-1-5-large.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-ai21-labs-jamba-1-5-mini.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-2-5-sonic.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-2-lite.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-amazon-nova-multimodal-embeddings.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-2-sonic.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-canvas.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-lite.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-micro.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-pro.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-reel.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-titan-text-embeddings-v2-2.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-titan-multimodal-embeddings-g1.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-titan-embeddings-g1---text.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-titan-text-embeddings-v2.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-3-haiku.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-fable-5.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/anthropic/v1/messages",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-fable-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-fable-5-1.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/anthropic/v1/messages",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-fable-5-1.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-4-5.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/anthropic/v1/messages",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-4-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/anthropic/v1/messages",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-5-5.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/anthropic/v1/messages",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-mythos-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-mythos-5-1.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-opus-4-1.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-4.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-cohere-command-r-plus.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-cohere-command-r.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-cohere-embed-english.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-cohere-embed-multilingual.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-cohere-embed-v4.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-cohere-rerank-3-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-deepseek-deepseek-r1.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-deepseek-deepseek-v3-1.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-deepseek-deepseek-v3-2.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-google-gemma-3-12b-it.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-google-gemma-3-27b-pt.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-google-gemma-3-4b-it.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-google-gemma-4-26b-a4b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-google-gemma-4-31b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-google-gemma-4-e2b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-luma-ai-ray2.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-3-1-405b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-3-1-70b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-3-1-8b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-3-2-11b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-3-2-1b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-3-2-3b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-3-2-90b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-3-3-70b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-3-70b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-3-8b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-4-maverick-17b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-meta-llama-4-scout-17b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-minimax-minimax-m2.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-minimax-minimax-m2-1.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-minimax-minimax-m2-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-devstral-2-123b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-magistral-small-2509.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-ministral-14b-3-0.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-ministral-3b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-ministral-3-8b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-mistral-7b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-mistral-large.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-mistral-large-3.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-mistral-small.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-mixtral-8x7b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-pixtral-large.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-voxtral-mini-3b-2507.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-mistral-ai-voxtral-small-24b-2507.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-moonshot-ai-kimi-k2-thinking.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-moonshot-ai-kimi-k2-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-moonshot-ai-kimi-k3.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-nvidia-nvidia-nemotron-nano-12b-v2-vl-bf16.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-nvidia-nemotron-nano-3-30b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-nvidia-nvidia-nemotron-nano-9b-v2.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-nvidia-nemotron-super-3-120b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-54.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-54.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-55.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-55.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-cyber.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-cyber.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-luna.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-luna.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-sol.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-sol.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-terra.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-terra.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-astra.md",
    },
    {
        "base_url": "https://bedrock-mantle.us-east-1.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-astra.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-luna.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-luna.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-sol.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-sol.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-1-sol.md",
    },
    {
        "base_url": "https://bedrock-mantle.us-east-1.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-1-sol.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-1-terra.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-1-terra.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-daybreak-blue-56-sol.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-daybreak-blue-56-sol.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-oss-120b.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-oss-120b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-oss-20b.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-oss-20b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-oss-safeguard-120b.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-oss-safeguard-120b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-oss-safeguard-20b.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-oss-safeguard-20b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-qwen-qwen3-235b-a22b-2507.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-qwen-qwen3-32b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-qwen-qwen3-coder-30b-a3b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-qwen-qwen3-coder-480b-a35b-instruct.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-qwen-qwen3-coder-next.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-qwen-qwen3-next-80b-a3b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-qwen-qwen3-vl-235b-a22b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-diffusion-3-5-large.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-conservative-upscale.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-creative-upscale.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-fast-upscale.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-control-sketch.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-control-structure.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-core-1-0.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-erase-object.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-inpaint.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-remove-background.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-search-and-recolor.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-search-and-replace.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-style-guide.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-ultra-1-0.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-outpaint.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-stability-ai-stable-image-style-transfer.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-twelvelabs-marengo-embed-v2-7.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-twelvelabs-marengo-embed-3-0.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-twelvelabs-pegasus-v1-2.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-twelvelabs-pegasus-v1-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-writer-palmyra-vision-7b.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-writer-palmyra-x4.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-writer-palmyra-x5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-xai-grok-4-3.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-xai-grok-4-6.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-xai-grok-4-7.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-zai-glm-4-7.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-zai-glm-4-7-flash.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-zai-glm-5.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-zai-glm-5-3.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-moonshot-ai-kimi-k3-1-highspeed.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-fable-5-2.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-mythos-5-2.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-2-astra.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-2-astra.md",
    },
    {
        "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
        "protocol": "aws-bedrock",
        "auth": "sigv4",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-2-sol.md",
    },
    {
        "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
        "protocol": "aws-bedrock-mantle",
        "auth": "bearer",
        "source": "https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-2-sol.md",
    },
    {
        "base_url": "https://qianfan.baidubce.com/v2",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://cloud.baidu.com/doc/QIANFAN/",
    },
    {
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://www.volcengine.com/docs/82379",
    },
    {
        "path": "/chat/completions",
        "protocol": "openai-compatible",
        "base_url": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
        "auth": "bearer",
        "source": "https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/index.md",
    },
    {
        "path": "/embeddings",
        "protocol": "openai-compatible",
        "base_url": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
        "auth": "bearer",
        "source": "https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/index.md",
    },
    {
        "path": "/ai/run/@cf/cloudflare/clairic",
        "protocol": "workers-ai-rest",
        "url_template": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/cloudflare/clairic",
        "auth": "bearer",
        "source": "https://developers.cloudflare.com/workers-ai/models/clairic/",
    },
    {
        "path": "/ai/run/@cf/cloudflare/clef",
        "protocol": "systemone-compatible",
        "url_template": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/cloudflare/clef",
        "auth": "bearer",
        "source": "https://developers.cloudflare.com/workers-ai/models/clef/",
    },
    {
        "path": "/ai/run/@cf/cloudflare/clef-flash",
        "protocol": "systemone-compatible",
        "url_template": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/cloudflare/clef-flash",
        "auth": "bearer",
        "source": "https://developers.cloudflare.com/workers-ai/models/clef-flash/",
    },
    {
        "path": "/responses",
        "protocol": "openai-compatible",
        "base_url": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
        "auth": "bearer",
        "source": "https://developers.cloudflare.com/workers-ai/configuration/open-ai-compatibility/index.md",
    },
    {
        "base_url": "https://api.cohere.com/v2",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.cohere.com/reference",
    },
    {
        "base_url": "https://api.fireworks.ai/inference/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.fireworks.ai/",
    },
    {
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "protocol": "google-generative-language",
        "auth": "api-key",
        "source": "https://ai.google.dev/api",
    },
    {
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "protocol": "google-generative-language",
        "auth": "api-key",
        "source": "https://aistudio.google.com/docs/decisions-api",
    },
    {
        "base_url": "https://api.groq.com/openai/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://console.groq.com/docs/",
    },
    {
        "auth": "bearer",
        "base_url": "http://localhost:8080/v1",
        "protocol": "openai-compatible",
        "source": "https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md",
    },
    {
        "auth": "bearer",
        "base_url": "http://localhost:1234/v1",
        "protocol": "openai-compatible",
        "source": "https://lmstudio.ai/docs/developer/openai-compat",
    },
    {
        "base_url": "https://api.meta.ai/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://dev.meta.ai/docs/models",
    },
    {
        "base_url": "https://api.novita.ai/v3/openai",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://novita.ai/docs/",
    },
    {
        "base_url": "https://integrate.api.nvidia.com/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.api.nvidia.com/nim/",
    },
    {
        "base_url": "http://localhost:11434/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.ollama.com/capabilities/structured-outputs",
    },
    {
        "base_url": "https://api.openai.com/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://platform.openai.com/docs/api-reference",
    },
    {
        "base_url": "https://api.perplexity.ai",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.perplexity.ai/",
    },
    {
        "base_url": "https://inference.poolside.ai/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.poolside.ai/api/openai-api-examples",
    },
    {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://www.alibabacloud.com/help/en/model-studio/",
    },
    {
        "base_url": "https://api.reka.ai/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.reka.ai/",
    },
    {
        "base_url": "https://models.relace.ai",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.relace.ai/docs/introduction",
    },
    {
        "base_url": "https://api.sakana.ai",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://console.sakana.ai/models",
    },
    {
        "base_url": "https://api.sarashina.ai/v1",
        "path": "/embeddings",
        "protocol": "sarashina-embeddings",
        "auth": "bearer",
        "source": "https://docs.sarashina.ai/api-reference/embeddings",
    },
    {
        "base_url": "https://api.sarashina.ai/v1",
        "path": "/chat/completions",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.sarashina.ai/api-reference/chat-completions",
    },
    {
        "base_url": "https://api.sarashina.ai/v1",
        "path": "/rerank",
        "protocol": "sarashina-rerank",
        "auth": "bearer",
        "source": "https://docs.sarashina.ai/api-reference/rerank",
    },
    {
        "base_url": "https://api.sarashina.ai/v1",
        "path": "/translate",
        "protocol": "sarashina-translate",
        "auth": "bearer",
        "source": "https://docs.sarashina.ai/api-reference/translate",
    },
    {
        "base_url": "https://api.siliconflow.com/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.siliconflow.com/en/userguide/quickstart",
    },
    {
        "base_url": "https://api.siliconflow.cn/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.siliconflow.com/",
    },
    {
        "base_url": "https://api.hunyuan.cloud.tencent.com/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://cloud.tencent.com/document/product/1729",
    },
    {
        "base_url": "https://api.together.xyz/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.together.ai/reference",
    },
    {
        "base_url": "https://api.upstage.ai/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://developers.upstage.ai/docs/getting-started",
    },
    {
        "base_url": "https://ai-gateway.vercel.sh/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://vercel.com/docs/ai-gateway/sdks-and-apis/openai-chat-completions/structured-outputs",
    },
    {
        "base_url": "https://{location}-aiplatform.googleapis.com/v1/projects/{project}/locations/{location}/publishers/google/models",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://cloud.google.com/vertex-ai/generative-ai/docs/model-reference",
    },
    {
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://ai.google.dev/api",
    },
    {
        "base_url": "https://{location}-aiplatform.googleapis.com/v1/projects/{project}/locations/{location}/publishers/google/models",
        "protocol": "google-generative-ai",
        "auth": "bearer",
        "source": "https://cloud.google.com/vertex-ai/generative-ai/docs/model-reference",
    },
    {
        "auth": "bearer",
        "base_url": "http://localhost:8000/v1",
        "protocol": "openai-compatible",
        "source": "https://docs.vllm.ai/en/stable/serving/openai_compatible_server.html",
    },
    {
        "base_url": "https://api.writer.com/v1",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://dev.writer.com/home/models",
    },
    {
        "base_url": "https://api.z.ai/api/paas/v4",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.z.ai/guides/overview/pricing",
    },
    {
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "protocol": "openai-compatible",
        "auth": "bearer",
        "source": "https://docs.z.ai/guides/capabilities/struct-output",
    },
    {
        "auth": "bearer",
        "base_url": "http://localhost:1234/v1",
        "protocol": "openai-compatible",
        "source": "https://lmstudio.ai/docs/developer/openai-compat/structured-output",
    },
)


_ENDPOINT_IDS: dict[str, int] = {
    json.dumps(endpoint, ensure_ascii=False, sort_keys=True): index
    for index, endpoint in enumerate(ENDPOINTS)
}


def endpoint_ref(endpoint: dict) -> int | None:
    """Return the master index for *endpoint*, or None if not registered."""
    return _ENDPOINT_IDS.get(json.dumps(endpoint, ensure_ascii=False, sort_keys=True))


def expand_endpoints(cap: Capability) -> Capability:
    """Expand master references in extra["endpoints"] to descriptor dicts."""
    endpoints = cap.extra.get("endpoints")
    if not isinstance(endpoints, list) or not any(
        type(entry) is int for entry in endpoints
    ):
        return cap
    expanded = [
        (
            dict(ENDPOINTS[entry])
            if type(entry) is int and 0 <= entry < len(ENDPOINTS)
            else entry
        )
        for entry in endpoints
    ]
    return replace(cap, extra={**cap.extra, "endpoints": expanded})
