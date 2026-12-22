from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _updater():
    path = ROOT / "scripts" / "_update_amazon.py"
    spec = importlib.util.spec_from_file_location("test_amazon_catalog_updater", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    scripts_dir = str(ROOT / "scripts")
    sys.path.insert(0, scripts_dir)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(scripts_dir)
    return module


OPENAI_CARD = """# GPT-6 Luna

## ![OpenAI logo](openai.png) OpenAI — GPT-6 Luna

+ **Model lifecycle:** Active
+ **Context window:** 1,050,000 tokens
+ **Max output tokens:** 128,000
+ **Knowledge cutoff:** May 18, 2026

**Reasoning effort**

Set reasoning effort to low, medium, high, or max.

| **Input modalities** | **Output modalities** |
| --- | --- |
| ![Not supported](icon-no.png) Audio | ![Not supported](icon-no.png) Embedding |
| ![Supported](icon-yes.png) Image | ![Not supported](icon-no.png) Image |
| ![Supported](icon-yes.png) Text | ![Supported](icon-yes.png) Text |

## Endpoints and APIs supported

**Endpoint support**

| **Endpoint** | **Supported** |
| --- | --- |
| bedrock-runtime | ![supported](icon-yes.png) |
| bedrock-mantle | ![supported](icon-yes.png) |

**APIs supported on the `bedrock-runtime` endpoint**

| **Messages** | **Responses** | **Chat Completions** | **Converse** | **Invoke** |
| --- | --- | --- | --- | --- |
| ![not-supported](icon-no.png) | ![supported](icon-yes.png) | ![supported](icon-yes.png) | ![supported](icon-yes.png) | ![supported](icon-yes.png) |

**APIs supported on the `bedrock-mantle` endpoint**

| **Messages** | **Responses** | **Chat Completions** | **Converse** | **Invoke** |
| --- | --- | --- | --- | --- |
| ![not-supported](icon-no.png) | ![supported](icon-yes.png) | ![supported](icon-yes.png) | ![not-supported](icon-no.png) | ![not-supported](icon-no.png) |

**Response streaming** and **JSON Schema output** are supported.

| **Supported** | **Not Supported** |
| --- | --- |
| ![Supported](icon-yes.png) Client-side tool calling | ![Not supported](icon-no.png) Irrelevant feature |

## Call the model

| **Endpoint** | **Model ID** | **In-Region endpoint URL** | **Geo inference ID** | **Global inference ID** |
| --- | --- | --- | --- | --- |
| bedrock-mantle | openai.gpt-6-luna | https://bedrock-mantle.{region}.api.aws/openai/v1 | Not supported | Not supported |
| bedrock-runtime | openai.gpt-6-luna | Not supported | us.openai.gpt-6-luna | global.openai.gpt-6-luna |
"""

AI21_CARD = """# Jamba 1.5 Large

## ![AI21 Labs logo](ai21.png) AI21 Labs — Jamba 1.5 Large

+ **Model lifecycle:** Active
+ **Context window:** 256K tokens
+ **Max output tokens:** 4K
+ **Knowledge cutoff:** Mar 2024

| **Input Modalities** | **Output Modalities** |
| --- | --- |
| ![Supported](icon-yes.png) Text | ![Supported](icon-yes.png) Text |

## Endpoints and APIs supported

**Endpoint support**

| **Endpoint** | **Supported** |
| --- | --- |
| bedrock-runtime | ![supported](icon-yes.png) |
| bedrock-mantle | ![not-supported](icon-no.png) |

**APIs supported on the `bedrock-runtime` endpoint**

| **Messages** | **Responses** | **Chat Completions** | **Converse** | **Invoke** |
| --- | --- | --- | --- | --- |
| ![not-supported](icon-no.png) | ![not-supported](icon-no.png) | ![not-supported](icon-no.png) | ![supported](icon-yes.png) | ![supported](icon-yes.png) |

## Programmatic Access

| **Endpoint** | **Model ID** | **In-Region endpoint URL** |
| --- | --- | --- |
| bedrock-runtime | `ai21.jamba-1-5-large-v1:0` | `https://bedrock-runtime.{region}.amazonaws.com` |
"""


def test_inventory_discovery_and_openai_bedrock_card_parsing():
    updater = _updater()
    index = (
        "[GPT-6 Luna](model-card-openai-gpt-6-luna.md), "
        "[Jamba](model-card-ai21-jamba.md), "
        "[duplicate](model-card-openai-gpt-6-luna.md)"
    )
    assert updater.discover_model_card_urls(index) == [
        updater.BEDROCK_DOCS_BASE + "model-card-openai-gpt-6-luna.md",
        updater.BEDROCK_DOCS_BASE + "model-card-ai21-jamba.md",
    ]

    model = updater.parse_bedrock_model_card(OPENAI_CARD, "https://aws.example/luna")
    assert model is not None
    assert model["provider"] == "amazon"
    assert model["model_id"] == "openai.gpt-6-luna"
    assert model["display_name"] == "GPT-6 Luna"
    assert model["extra"]["bedrock_model_provider"] == "OpenAI"
    assert "nova_pricing" not in model["extra"]
    assert model["context_window"] == 1_050_000
    assert model["max_output_tokens"] == 128_000
    assert model["input_modalities"] == ["image", "text"]
    assert model["output_modalities"] == ["text"]
    assert model["supports_vision"] is True
    assert model["supports_function_calling"] is True
    assert model["supports_chat_completion"] is True
    assert model["supports_responses_api"] is True
    assert model["supports_streaming"] is True
    assert model["supports_json_mode"] is True
    assert model["supports_reasoning"] is True
    assert model["supports_reasoning_effort"] is True
    assert model["aliases"] == [
        "us.openai.gpt-6-luna",
        "global.openai.gpt-6-luna",
    ]
    assert model["extra"]["endpoints"] == [
        {
            "base_url": updater.BEDROCK_RUNTIME_URL,
            "protocol": "aws-bedrock",
            "auth": "sigv4",
            "source": "https://aws.example/luna",
        },
        {
            "base_url": "https://bedrock-mantle.{region}.api.aws/openai/v1",
            "protocol": "aws-bedrock-mantle",
            "auth": "bearer",
            "source": "https://aws.example/luna",
        },
    ]


def test_bedrock_catalog_is_queryable_through_the_registry():
    import llmcapa

    luna = llmcapa.get("openai.gpt-6-luna", provider="bedrock")
    mistral = llmcapa.get("mistral.magistral-small-2509", provider="bedrock")
    assert luna.provider == "amazon"
    assert luna.context_window == 1_050_000
    assert luna.extra["bedrock_model_provider"] == "OpenAI"
    assert mistral.extra["bedrock_model_provider"] == "Mistral AI"


def test_non_openai_bedrock_cards_are_parsed_and_merged_with_existing_catalog(
    monkeypatch, tmp_path
):
    import json

    updater = _updater()
    jamba = updater.parse_bedrock_model_card(AI21_CARD, "https://aws.example/jamba")
    assert jamba is not None
    assert jamba["model_id"] == "ai21.jamba-1-5-large-v1:0"
    assert jamba["extra"]["bedrock_model_provider"] == "AI21 Labs"
    assert jamba["context_window"] == 256_000
    assert jamba["max_output_tokens"] == 4_000
    assert jamba["supports_chat_completion"] is True
    assert jamba["extra"]["supported_bedrock_endpoints"] == ["bedrock-runtime"]

    catalog = tmp_path / "amazon.json"
    catalog.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "provider": "amazon",
                        "model_id": "openai.gpt-6-luna",
                        "display_name": "old name",
                        "context_window": 1,
                        "supports_function_calling": True,
                        "pricing": {"input_per_1m": 0.5, "output_per_1m": 1.0},
                        "aliases": [],
                        "extra": {"curated_note": "keep"},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(updater, "OUT", catalog)
    monkeypatch.setattr(updater, "add_bedrock_claude_models", lambda _models: 0)
    monkeypatch.setattr(
        updater,
        "fetch_amazon_computer_use_models",
        lambda: {
            "toolset": frozenset(),
            "20251124": frozenset(),
            "20250124": frozenset(),
        },
    )
    result = updater.build(
        {"nova-micro-v1": {"input": 0.1, "output": 0.2}},
        [
            updater.parse_bedrock_model_card(OPENAI_CARD, "https://aws.example/luna"),
            jamba,
        ],
    )
    by_id = {model["model_id"]: model for model in result}
    luna = by_id["openai.gpt-6-luna"]
    assert luna["display_name"] == "GPT-6 Luna"
    assert luna["context_window"] == 1_050_000
    assert luna["supports_function_calling"] is True
    assert luna["pricing"] == {"input_per_1m": 0.5, "output_per_1m": 1.0}
    assert luna["extra"]["curated_note"] == "keep"
    assert "ai21.jamba-1-5-large-v1:0" in by_id
    assert "nova-micro-v1" in by_id


def test_overview_api_matrix_is_parsed_without_endpoint_api_section():
    updater = _updater()
    card = """# Kimi K3.1 Pro - Highspeed

## ![Moonshot AI logo](moonshot.png) Moonshot AI — Kimi K3.1 Pro - Highspeed

| **Input Modalities** | **Output Modalities** | **[APIs supported](apis.html)** | **[Endpoints supported](endpoints.html)** |
| --- | --- | --- | --- |
| ![supported](icon-yes.png) Image | ![supported](icon-yes.png) Text | ![supported](icon-yes.png) Responses | ![supported](icon-yes.png) bedrock-runtime |
| ![supported](icon-yes.png) Text | ![supported](icon-yes.png) Text | ![supported](icon-yes.png) Chat Completions |  |

## Pricing

| **Inference option** | **Input** | **Output** | **Cache read** | **Cache write (30 min)** |
| --- | --- | --- | --- | --- |
| Global CRIS | $4.00 | $20.00 | $0.20 | $5.00 |
| US CRIS | $4.40 | $22.00 | $0.22 | $5.50 |
| IN CRIS | $4.40 | $22.00 | $0.22 | $5.50 |

*All prices are per 1 million tokens. Pricing shown is for the Standard tier.*

## Programmatic Access

| **Endpoint** | **Model ID** | **In-Region endpoint URL** |
| --- | --- | --- |
| bedrock-runtime | `moonshotai.kimi-k3.1` | `https://bedrock-runtime.{region}.amazonaws.com` |
"""

    model = updater.parse_bedrock_model_card(card, "https://aws.example/kimi")

    assert model is not None
    assert model["model_id"] == "moonshotai.kimi-k3.1"
    assert model["supports_chat_completion"] is True
    assert model["supports_responses_api"] is True
    assert model["input_modalities"] == ["image", "text"]
    assert model["pricing"] == {
        "input_per_1m": 4.0,
        "output_per_1m": 20.0,
        "currency": "USD",
    }
    assert model["extra"]["published_token_pricing_tiers"] == [
        {
            "tier": "Global CRIS",
            "rates_usd_per_1m_tokens": {
                "input": 4.0,
                "output": 20.0,
                "cache read": 0.2,
                "cache write (30 min)": 5.0,
            },
        },
        {
            "tier": "US CRIS",
            "rates_usd_per_1m_tokens": {
                "input": 4.4,
                "output": 22.0,
                "cache read": 0.22,
                "cache write (30 min)": 5.5,
            },
        },
        {
            "tier": "IN CRIS",
            "rates_usd_per_1m_tokens": {
                "input": 4.4,
                "output": 22.0,
                "cache read": 0.22,
                "cache write (30 min)": 5.5,
            },
        },
    ]
    assert model["extra"]["bedrock_token_pricing_source"] == "https://aws.example/kimi"

    backfilled = updater._merge_official_model({"pricing": None, "extra": {}}, model)
    assert backfilled["pricing"] == model["pricing"]
    curated = {"pricing": {"input_per_1m": 1.0}, "extra": {}}
    assert (
        updater._merge_official_model(curated, model)["pricing"] == curated["pricing"]
    )


CLAUDE_CARD_WITH_GLOBAL_PROFILE = """# Claude Opus 4.5

## Programmatic Access

| **Endpoint** | **Model ID** | **Endpoint URL** | **Geo Inference ID** | **Global Inference ID** |
| --- | --- | --- | --- | --- |
| bedrock-runtime | N/A | `https://bedrock-runtime.{region}.amazonaws.com` | `us.anthropic.claude-opus-4-5-20251101-v1:0` | `global.anthropic.claude-opus-4-5-20251101-v1:0` |
| bedrock-mantle | `anthropic.claude-opus-4-5` | `https://bedrock-mantle.{region}.api.aws` | N/A | N/A |
"""

CLAUDE_CARD_WITHOUT_GLOBAL_PROFILE = """# Claude Sonnet 4

## Programmatic Access

| **Endpoint** | **Model ID** | **Endpoint URL** |
| --- | --- | --- |
| bedrock-runtime | `anthropic.claude-sonnet-4-20250514-v1:0` | `https://bedrock-runtime.{region}.amazonaws.com` |
"""


def test_bedrock_claude_models_are_derived_from_model_cards():
    updater = _updater()
    index = (
        "[Opus 4.5](model-card-anthropic-claude-opus-4-5.md), "
        "[Sonnet 4](model-card-anthropic-claude-sonnet-4.md), "
        "[Luna](model-card-openai-gpt-6-luna.md)"
    )
    pages = {
        updater.MODEL_CARDS_URL: index,
        updater.BEDROCK_DOCS_BASE
        + "model-card-anthropic-claude-opus-4-5.md": CLAUDE_CARD_WITH_GLOBAL_PROFILE,
        updater.BEDROCK_DOCS_BASE
        + "model-card-anthropic-claude-sonnet-4.md": CLAUDE_CARD_WITHOUT_GLOBAL_PROFILE,
    }
    requested = []

    def fetcher(url: str) -> str:
        requested.append(url)
        return pages[url]

    assert updater.discover_bedrock_claude_models(fetcher) == {
        "anthropic.claude-opus-4-5-20251101-v1:0": (
            "claude-opus-4-5",
            "anthropic-claude-opus-4-5",
        )
    }
    # The non-Anthropic card is never fetched.
    assert not any("openai" in url for url in requested)


def test_anthropic_catalog_id_derivation():
    updater = _updater()
    assert (
        updater._anthropic_catalog_id("anthropic.claude-opus-4-6-v1")
        == "claude-opus-4-6"
    )
    assert (
        updater._anthropic_catalog_id("anthropic.claude-haiku-4-5-20251001-v1:0")
        == "claude-haiku-4-5"
    )
    assert updater._anthropic_catalog_id("anthropic.claude-opus-5-5") == (
        "claude-opus-5-5"
    )


def test_mirror_claude_effort_values_syncs_flag_and_values():
    updater = _updater()
    anthropic_models = {
        "claude-opus-4-7": {
            "supports_reasoning_effort": True,
            "reasoning_effort_values": ["low", "medium", "high", "xhigh", "max"],
        },
        "claude-opus-4-6": {
            "supports_reasoning_effort": True,
            "reasoning_effort_values": ["low", "medium", "high", "max"],
        },
        "claude-sonnet-4-5": {"supports_reasoning_effort": False},
    }
    models = [
        {  # stale copied values are refreshed
            "model_id": "anthropic.claude-opus-4-7",
            "supports_reasoning_effort": True,
            "reasoning_effort_values": ["low", "medium", "high", "max"],
        },
        {  # versioned Bedrock id resolves to the same catalog record
            "model_id": "anthropic.claude-opus-4-6-v1",
            "supports_reasoning_effort": False,
        },
        {  # unsupported counterpart clears stale values
            "model_id": "anthropic.claude-sonnet-4-5-20250929-v1:0",
            "supports_reasoning_effort": True,
            "reasoning_effort_values": ["low"],
        },
        {  # no anthropic counterpart: untouched
            "model_id": "anthropic.claude-unknown-1",
            "supports_reasoning_effort": True,
            "reasoning_effort_values": ["low"],
        },
        {  # non-Claude record: untouched
            "model_id": "amazon.nova-pro-v1:0",
            "supports_reasoning_effort": False,
        },
    ]
    changed = updater.mirror_claude_effort_values(models, anthropic_models)
    assert changed == 3
    assert models[0]["reasoning_effort_values"] == [
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    assert models[1]["supports_reasoning_effort"] is True
    assert models[1]["reasoning_effort_values"] == ["low", "medium", "high", "max"]
    assert models[2]["supports_reasoning_effort"] is False
    assert "reasoning_effort_values" not in models[2]
    assert models[3]["reasoning_effort_values"] == ["low"]
    assert "reasoning_effort_values" not in models[4]


def test_amazon_claude_effort_values_match_anthropic_catalog():
    import json

    updater = _updater()
    amazon = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "amazon.json").read_text(encoding="utf-8")
    )
    anthropic = {
        model["model_id"]: model
        for model in json.loads(
            (ROOT / "src" / "llmcapa" / "data" / "anthropic.json").read_text(
                encoding="utf-8"
            )
        )["models"]
    }
    for model in amazon["models"]:
        model_id = str(model.get("model_id", ""))
        if not model_id.startswith("anthropic."):
            continue
        source = anthropic.get(updater._anthropic_catalog_id(model_id))
        if source is None:
            continue
        assert model.get("reasoning_effort_values") == source.get(
            "reasoning_effort_values"
        ), model_id
        assert model.get("supports_reasoning_effort") == source.get(
            "supports_reasoning_effort"
        ), model_id


def test_bedrock_tool_search_support_normalizes_bedrock_ids():
    updater = _updater()
    # Documented generations, in plain and versioned Bedrock ID shapes.
    assert updater.bedrock_tool_search_support("anthropic.claude-opus-4-6-v1") is True
    assert (
        updater.bedrock_tool_search_support("anthropic.claude-haiku-4-5-20251001-v1:0")
        is True
    )
    assert updater.bedrock_tool_search_support("anthropic.claude-fable-5-2") is True
    # Regional cross-Region inference prefixes are stripped first.
    assert (
        updater.bedrock_tool_search_support(
            "us.anthropic.claude-opus-4-5-20251101-v1:0"
        )
        is True
    )
    assert updater.bedrock_tool_search_support("eu.anthropic.claude-sonnet-4-5") is True
    assert (
        updater.bedrock_tool_search_support("global.anthropic.claude-mythos-5") is True
    )
    # AWS's guide states Opus 4.1 and earlier do not support tool search.
    assert (
        updater.bedrock_tool_search_support("anthropic.claude-opus-4-1-20250805-v1:0")
        is False
    )
    assert updater.bedrock_tool_search_support("us.anthropic.claude-opus-4-1") is False
    # Models the compatibility list does not cover stay unknown.
    assert (
        updater.bedrock_tool_search_support("anthropic.claude-3-haiku-20240307-v1:0")
        is None
    )
    assert (
        updater.bedrock_tool_search_support("anthropic.claude-sonnet-4-20250514-v1:0")
        is None
    )
    # Non-Claude Bedrock records are outside the documented scope.
    assert updater.bedrock_tool_search_support("amazon.nova-pro-v1:0") is None
    assert updater.bedrock_tool_search_support("openai.gpt-6-luna") is None
    assert updater.bedrock_tool_search_support("") is None


def test_apply_bedrock_tool_search_sets_only_the_flag():
    updater = _updater()
    models = [
        {"model_id": "anthropic.claude-opus-4-6-v1"},
        {  # a stale wrong value is corrected, and no detail object remains
            "model_id": "anthropic.claude-opus-4-1-20250805-v1:0",
            "supports_tool_search": True,
            "tool_search": {"execution": ["server"]},
        },
        {  # unknown generation: untouched, stale value kept as-is
            "model_id": "anthropic.claude-sonnet-4-20250514-v1:0",
            "supports_tool_search": True,
        },
        {"model_id": "amazon.nova-pro-v1:0"},
    ]
    changed = updater.apply_bedrock_tool_search(models)
    assert changed == 2
    assert models[0]["supports_tool_search"] is True
    assert "tool_search" not in models[0]
    assert models[1]["supports_tool_search"] is False
    assert "tool_search" not in models[1]
    assert models[2]["supports_tool_search"] is True
    assert "supports_tool_search" not in models[3]

    from llmcapa._masters import tool_search_profile

    profile = tool_search_profile("amazon")
    assert profile is not None
    # Top-level execution is the intersection of the two surfaces:
    # client only. Server execution exists on the Messages surface
    # alone, and the regex/BM25 variants are Messages-surface names,
    # so both live in extra keyed by surface.
    assert profile.execution == ("client",)
    assert profile.deferred_scope == "definition"
    assert profile.api_surfaces == ("messages", "responses")
    assert profile.variants is None
    assert profile.extra["execution_by_surface"] == {
        "messages": ["server", "client"],
        "responses": ["client"],
    }
    assert profile.extra["variants_by_surface"] == {"messages": ["regex", "bm25"]}


def test_amazon_catalog_tool_search_matches_derivation():
    import json

    updater = _updater()
    amazon = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "amazon.json").read_text(encoding="utf-8")
    )
    for model in amazon["models"]:
        # Records carry only the flag; the detail profile is master data.
        assert "tool_search" not in model
        expected = updater.bedrock_tool_search_support(str(model.get("model_id", "")))
        if expected is None:
            expected = updater.bedrock_openai_tool_search_support(model)
        assert model.get("supports_tool_search") == expected, model["model_id"]


def test_bedrock_openai_tool_search_support_scopes_to_documented_records():
    updater = _updater()
    base = {
        "model_id": "openai.gpt-5.5",
        "supports_responses_api": True,
        "supports_function_calling": True,
        "extra": {"bedrock_model_provider": "OpenAI"},
    }
    assert updater.bedrock_openai_tool_search_support(base) is True
    # Function calling is required; without it support stays unknown.
    assert (
        updater.bedrock_openai_tool_search_support(
            {**base, "supports_function_calling": False}
        )
        is None
    )
    # Responses support is required.
    assert (
        updater.bedrock_openai_tool_search_support(
            {**base, "supports_responses_api": False}
        )
        is None
    )
    # Other providers' Responses-capable records are not documented.
    assert (
        updater.bedrock_openai_tool_search_support(
            {
                **base,
                "model_id": "xai.grok-4.3",
                "extra": {"bedrock_model_provider": "xAI"},
            }
        )
        is None
    )
    # Records without the Bedrock provider key stay unknown.
    assert updater.bedrock_openai_tool_search_support({**base, "extra": {}}) is None


def test_apply_bedrock_tool_search_covers_openai_responses_records():
    updater = _updater()
    models = [
        {  # documented: OpenAI record with Responses + function calling
            "model_id": "openai.gpt-5.5",
            "supports_responses_api": True,
            "supports_function_calling": True,
            "extra": {"bedrock_model_provider": "OpenAI"},
        },
        {  # no function calling: stays unknown
            "model_id": "openai.gpt-6.1-sol",
            "supports_responses_api": True,
            "supports_function_calling": False,
            "extra": {"bedrock_model_provider": "OpenAI"},
        },
        {  # another provider's Responses record: stays unknown
            "model_id": "xai.grok-4.3",
            "supports_responses_api": True,
            "supports_function_calling": True,
            "extra": {"bedrock_model_provider": "xAI"},
        },
    ]
    changed = updater.apply_bedrock_tool_search(models)
    assert changed == 1
    assert models[0]["supports_tool_search"] is True
    assert "tool_search" not in models[0]
    assert "supports_tool_search" not in models[1]
    assert "supports_tool_search" not in models[2]


CLAUDE_CACHE_CARD = """# Claude Example

## Capabilities and Features

**Features supported using `bedrock-runtime` endpoint**

| **Supported** | **Not Supported** |
| --- | --- |
| + ![supported](icon-yes.png) [Explicit Prompt Caching](prompt-caching.html#prompt-caching-explicit) — Yes<br />+ ![supported](icon-yes.png) [Response streaming](streaming.html) — Yes | + ![not-supported](icon-no.png) [Implicit Prompt Caching](prompt-caching.html#prompt-caching-implicit) — No |

**Explicit Prompt Caching using `bedrock-runtime` endpoint**

| **Explicit Prompt Caching supported** | **Min tokens per cache checkpoint** | **Max cache checkpoints per request** | **Supported TTL** | **Fields that accept prompt cache checkpoints** |
| --- | --- | --- | --- | --- |
| Yes | 1,024 | 4 | 5 minutes, 1 hour | system, messages, and tools |
"""

NOVA_CACHE_CARD = """# Nova Example

## Capabilities and Features

**Features supported using `bedrock-runtime` endpoint**

| **Supported** | **Not Supported** |
| --- | --- |
| + ![supported](icon-yes.png) [Implicit Prompt Caching](prompt-caching.html#prompt-caching-implicit) — Yes<br />+ ![supported](icon-yes.png) [Explicit Prompt Caching](prompt-caching.html#prompt-caching-explicit) — Yes | + ![not-supported](icon-no.png) [Intelligent prompt routing](prompt-routing.html) — No |

**Implicit and Explicit Prompt Caching using `bedrock-runtime` endpoint**

| **Explicit Prompt Caching supported** | **Min tokens per cache checkpoint** | **Max cache checkpoints per request** | **Supported TTL** | **Fields that accept prompt cache checkpoints** |
| --- | --- | --- | --- | --- |
| Yes | 1K* | 4 | 5 minutes | system and messages |

*\\* Amazon Nova models support a maximum of 20K tokens for prompt caching.*
"""

OPENAI_CACHE_CARD = """# GPT Example

## Capabilities and Features

| **Supported** | **Not Supported** |
| --- | --- |
| + ![supported](icon-yes.png) [Implicit Prompt Caching](#prompt-caching) — Yes (Responses, Chat Completions, InvokeModel, and Converse APIs)<br />+ ![supported](icon-yes.png) [Explicit Prompt Caching](#prompt-caching) — Yes (Responses and Chat Completions APIs) | + ![not-supported](icon-no.png) [Batch inference](batch.html) — No |
"""

PROMPT_CACHING_PAGE = """# Prompt caching

| **Model name** | **Model ID** | **Release Type** | **Minimum number of tokens per cache checkpoint** | **Maximum number of cache checkpoints or writes per request** | **Supported TTL** | **Fields that accept prompt cache breakpoints** |
| --- | --- | --- | --- | --- | --- | --- |
| Claude Sonnet 4.6 | `anthropic.claude-sonnet-4-6` | GA | 1,024 | 4 | 5 minutes, 1 hour | system, messages, and tools |
| GPT-6 Sol | `openai.gpt-6-sol` | GA | 1,024 | 4 | 30 minutes | See the model card |
"""


def test_parse_prompt_caching_from_claude_card_table():
    updater = _updater()
    cache = updater._parse_prompt_caching(CLAUDE_CACHE_CARD)
    assert cache is not None
    assert cache["explicit"] is True
    assert cache["implicit"] is False
    assert cache["min_tokens"] == 1024
    assert cache["max_checkpoints"] == 4
    assert cache["ttls"] == ["5m", "1h"]
    assert cache["fields"] == ["system", "messages", "tools"]
    runtime = cache["endpoints"]["bedrock-runtime"]
    assert runtime["min_tokens"] == 1024
    assert runtime["implicit"] is False
    assert updater._prompt_cache_flag(cache) is True


def test_parse_prompt_caching_nova_k_notation_and_fields():
    updater = _updater()
    cache = updater._parse_prompt_caching(NOVA_CACHE_CARD)
    assert cache is not None
    assert cache["explicit"] is True
    assert cache["implicit"] is True
    # Nova cards write the minimum as "1K*" with a footnote marker.
    assert cache["min_tokens"] == 1000
    assert cache["ttls"] == ["5m"]
    assert cache["fields"] == ["system", "messages"]


def test_parse_prompt_caching_openai_feature_api_scopes():
    updater = _updater()
    cache = updater._parse_prompt_caching(OPENAI_CACHE_CARD)
    assert cache is not None
    assert cache["explicit"] is True
    assert cache["implicit"] is True
    assert cache["explicit_apis"] == ["chat_completions", "responses"]
    assert cache["implicit_apis"] == [
        "chat_completions",
        "responses",
        "invoke",
        "converse",
    ]
    assert "endpoints" not in cache


def test_parse_prompt_caching_unstated_and_html_input():
    updater = _updater()
    # A card that never mentions prompt caching stays unknown.
    assert updater._parse_prompt_caching("# Llama\n\nNo caching here.\n") is None
    # An HTML error page is not a model card; never scrape values from it.
    assert (
        updater._parse_prompt_caching("<!DOCTYPE html>\n<html>Prompt Caching</html>")
        is None
    )


def test_parse_prompt_caching_page_rows():
    updater = _updater()
    rows = updater._parse_prompt_caching_page(PROMPT_CACHING_PAGE)
    assert rows["anthropic.claude-sonnet-4-6"] == {
        "min_tokens": 1024,
        "max_checkpoints": 4,
        "ttls": ["5m", "1h"],
    }
    assert rows["openai.gpt-6-sol"]["ttls"] == ["30m"]


def test_enrich_prompt_cache_from_page_fills_and_creates():
    updater = _updater()
    rows = updater._parse_prompt_caching_page(PROMPT_CACHING_PAGE)
    models = [
        {
            "model_id": "openai.gpt-6-sol",
            "aliases": [],
            "prompt_cache": {"explicit": True, "implicit": True},
        },
        {"model_id": "anthropic.claude-sonnet-4-6", "aliases": []},
        {"model_id": "meta.llama3-3-70b-instruct-v1:0", "aliases": []},
    ]
    changed = updater.enrich_prompt_cache_from_page(models, rows)
    assert changed == 2
    assert models[0]["prompt_cache"]["ttls"] == ["30m"]
    assert models[0]["prompt_cache"]["min_tokens"] == 1024
    # A guide-listed model with no card detail gains an explicit-only entry.
    assert models[1]["prompt_cache"]["explicit"] is True
    assert models[1]["supports_prompt_cache"] is True
    # Unlisted models stay unknown.
    assert "prompt_cache" not in models[2]


def test_amazon_catalog_prompt_cache_records():
    import json

    updater = _updater()
    amazon = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "amazon.json").read_text(encoding="utf-8")
    )
    by_id = {model["model_id"]: model for model in amazon["models"]}

    sonnet = by_id["anthropic.claude-sonnet-4-6"]["prompt_cache"]
    assert sonnet["explicit"] is True
    assert sonnet["implicit"] is False
    assert sonnet["min_tokens"] == 1024
    assert sonnet["max_checkpoints"] == 4
    assert sonnet["ttls"] == ["5m", "1h"]
    assert sonnet["endpoints"]["bedrock-runtime"]["min_tokens"] == 1024

    gpt = by_id["openai.gpt-6-sol"]["prompt_cache"]
    assert gpt["explicit"] is True
    assert gpt["ttls"] == ["30m"]
    assert gpt["min_tokens"] == 1024

    nova = by_id["amazon.nova-pro-v1:0"]["prompt_cache"]
    assert nova["implicit"] is True
    assert nova["min_tokens"] == 1000

    # The two Haiku 4.5 records describe the same model and must agree.
    for model_id in (
        "anthropic.claude-haiku-4-5",
        "anthropic.claude-haiku-4-5-20251001-v1:0",
    ):
        assert by_id[model_id]["supports_prompt_cache"] is True
        assert by_id[model_id]["prompt_cache"]["min_tokens"] == 4096

    # Cards that say nothing about prompt caching stay unknown.
    assert "prompt_cache" not in by_id["meta.llama3-1-405b-instruct-v1:0"]

    for model in amazon["models"]:
        if "prompt_cache" in model:
            assert model.get("supports_prompt_cache") == updater._prompt_cache_flag(
                model["prompt_cache"]
            ), model["model_id"]


COMBINED_ENDPOINT_CACHE_CARD = """# Claude Example

## Capabilities and Features

**Features supported using `bedrock-runtime` endpoint**

| **Supported** | **Not Supported** |
| --- | --- |
| + ![supported](icon-yes.png) [Response streaming](streaming.html) — Yes | + ![not-supported](icon-no.png) [Implicit Prompt Caching](prompt-caching.html#prompt-caching-implicit) — No |

***Prompt caching using `bedrock-runtime` and `bedrock-mantle` endpoints***

| **Prompt caching supported** | **Min tokens per cache checkpoint** | **Max cache checkpoints per request** | **Supported TTL** | **Fields that accept prompt cache checkpoint** |
| --- | --- | --- | --- | --- |
| Yes | 512 | 4 | 5 minutes, 1 hour | system, messages, and tools |
"""


def test_parse_prompt_caching_combined_endpoint_heading():
    updater = _updater()
    cache = updater._parse_prompt_caching(COMBINED_ENDPOINT_CACHE_CARD)
    assert cache is not None
    # The table header drops the word "Explicit" and states a plain Yes;
    # for these cards the table still describes explicit caching.
    assert cache["explicit"] is True
    assert cache["implicit"] is False
    assert cache["min_tokens"] == 512
    assert cache["ttls"] == ["5m", "1h"]
    # One heading naming two endpoints applies the detail to both.
    assert cache["endpoints"]["bedrock-runtime"]["explicit"] is True
    assert cache["endpoints"]["bedrock-mantle"]["min_tokens"] == 512
    assert updater._prompt_cache_flag(cache) is True


def test_enrich_prompt_cache_sets_support_on_existing_detail():
    updater = _updater()
    rows = updater._parse_prompt_caching_page(PROMPT_CACHING_PAGE)
    models = [
        {
            "model_id": "anthropic.claude-sonnet-4-6",
            "aliases": [],
            "prompt_cache": {"implicit": False},
        }
    ]
    changed = updater.enrich_prompt_cache_from_page(models, rows)
    assert changed == 1
    cache = models[0]["prompt_cache"]
    assert cache["explicit"] is True
    assert cache["min_tokens"] == 1024
    assert models[0]["supports_prompt_cache"] is True


def test_amazon_catalog_prompt_cache_fable_records():
    import json

    amazon = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "amazon.json").read_text(encoding="utf-8")
    )
    by_id = {model["model_id"]: model for model in amazon["models"]}
    for model_id in (
        "anthropic.claude-fable-5-1",
        "anthropic.claude-fable-5-2",
        "anthropic.claude-mythos-5-1",
        "anthropic.claude-mythos-5-2",
    ):
        model = by_id[model_id]
        assert model["supports_prompt_cache"] is True
        assert model["prompt_cache"]["explicit"] is True
        assert model["prompt_cache"]["min_tokens"] == 512


OVERVIEW_CARD = """# Llama 3.1 405B Instruct

## ![Meta logo](meta.png) Meta — Llama 3.1 405B Instruct

+ **Model lifecycle:** Active
+ **Context window:** 128,000 tokens
+ **Max output tokens:** 4,096

| **Input Modalities** | **Output Modalities** | **APIs supported** | **Endpoints supported** |
| --- | --- | --- | --- |
| ![Not supported](icon-no.png) Audio | ![Not supported](icon-no.png) Embedding | ![not-supported](icon-no.png) Responses — No | ![supported](icon-yes.png) bedrock-runtime — Yes |
| ![Not supported](icon-no.png) Embedding | ![Not supported](icon-no.png) Image | ![not-supported](icon-no.png) Chat Completions — No | ![not-supported](icon-no.png) bedrock-mantle — No |
| ![Supported](icon-yes.png) Image | ![Supported](icon-yes.png) Text | ![not-supported](icon-no.png) Invoke — No |  |
| ![Supported](icon-yes.png) Text |  | ![supported](icon-yes.png) Converse — Yes |  |

## Call the model

| **Endpoint** | **Model ID** | **In-Region endpoint URL** | **Geo inference ID** | **Global inference ID** |
| --- | --- | --- | --- | --- |
| bedrock-runtime | meta.llama3-1-405b-instruct-v1:0 | https://bedrock-runtime.{region}.amazonaws.com/model/meta.llama3-1-405b-instruct-v1:0/invoke | us.meta.llama3-1-405b-instruct-v1:0 | Not supported |
"""


def test_parse_api_surfaces_from_endpoint_tables():
    updater = _updater()
    model = updater.parse_bedrock_model_card(OPENAI_CARD, "https://aws.example/luna")
    assert model is not None
    assert model["api_surfaces"] == {
        "bedrock-runtime": {
            "messages": False,
            "responses": True,
            "chat_completions": True,
            "converse": True,
            "invoke": True,
        },
        "bedrock-mantle": {
            "messages": False,
            "responses": True,
            "chat_completions": True,
            "converse": False,
            "invoke": False,
        },
    }
    assert model["supports_invoke"] is True


def test_parse_api_surfaces_from_overview_table():
    updater = _updater()
    model = updater.parse_bedrock_model_card(OVERVIEW_CARD, "https://aws.example/llama")
    assert model is not None
    # The overview states APIs without an endpoint split; the card
    # supports exactly one endpoint, so the matrix is attributed to it.
    assert model["api_surfaces"] == {
        "bedrock-runtime": {
            "responses": False,
            "chat_completions": False,
            "converse": True,
            "invoke": False,
        }
    }
    assert model["supports_invoke"] is False
    # Converse-only per the card: no Invoke body format is recorded.
    assert updater.bedrock_invoke_format(model) is None


def test_bedrock_invoke_format_families():
    updater = _updater()

    def fmt(model_id, **extra):
        model = {"model_id": model_id, "supports_invoke": True, **extra}
        return updater.bedrock_invoke_format(model)

    assert fmt("anthropic.claude-sonnet-4-6") == {
        "format": "anthropic_messages",
        "system": "field",
        "tools": True,
    }
    assert fmt("amazon.nova-pro-v1:0")["format"] == "nova_messages"
    assert fmt("amazon.titan-text-express-v1") == {
        "format": "titan_text",
        "system": "prompt",
        "tools": False,
    }
    assert fmt("openai.gpt-6-sol")["format"] == "openai_chat_completions"
    assert fmt("meta.llama3-3-70b-instruct-v1:0") == {
        "format": "llama_prompt",
        "system": "prompt",
        "tools": False,
    }
    assert fmt("mistral.mistral-large-3-675b-instruct")["format"] == "mistral_chat"
    assert fmt("mistral.mistral-small-2402-v1:0")["format"] == "mistral_completion"
    assert fmt("cohere.command-r-v1:0") == {
        "format": "cohere_chat",
        "system": None,
        "tools": None,
    }
    assert fmt("deepseek.v3.2") == {
        "format": "deepseek_messages",
        "system": None,
        "tools": None,
    }
    assert fmt("deepseek.r1-v1:0")["format"] == "deepseek_prompt"
    # Unverified families and non-Invoke shapes stay unknown.
    assert fmt("qwen.qwen3-32b-v1:0") is None
    assert fmt("amazon.nova-sonic-v1:0") is None
    assert fmt("amazon.titan-embed-text-v2:0") is None
    # Invoke not offered -> no format, whatever the family.
    assert (
        updater.bedrock_invoke_format(
            {"model_id": "anthropic.claude-sonnet-4-6", "supports_invoke": False}
        )
        is None
    )
    assert (
        updater.bedrock_invoke_format({"model_id": "anthropic.claude-sonnet-4-6"})
        is None
    )


def test_amazon_catalog_api_surfaces_and_invoke_format():
    import json

    amazon = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "amazon.json").read_text(encoding="utf-8")
    )
    by_id = {model["model_id"]: model for model in amazon["models"]}
    assert sum(1 for m in amazon["models"] if "api_surfaces" in m) >= 78
    assert sum(1 for m in amazon["models"] if "invoke_format" in m) >= 46
    assert sum(1 for m in amazon["models"] if "supports_invoke" in m) >= 91

    sonnet = by_id["anthropic.claude-sonnet-4-6"]
    # The card's Messages column is the Messages API surface: No on both
    # endpoints, while InvokeModel accepts the Messages body format.
    assert sonnet["api_surfaces"]["bedrock-runtime"]["messages"] is False
    assert sonnet["api_surfaces"]["bedrock-mantle"]["messages"] is False
    assert sonnet["api_surfaces"]["bedrock-runtime"]["invoke"] is True
    assert sonnet["invoke_format"] == {
        "format": "anthropic_messages",
        "system": "field",
        "tools": True,
    }
    llama = by_id["meta.llama3-1-405b-instruct-v1:0"]
    assert llama["api_surfaces"]["bedrock-runtime"]["invoke"] is False
    assert "invoke_format" not in llama
    assert by_id["openai.gpt-6-sol"]["invoke_format"]["format"] == (
        "openai_chat_completions"
    )
    assert by_id["amazon.nova-pro-v1:0"]["invoke_format"]["format"] == "nova_messages"
    assert (
        by_id["mistral.mistral-large-3-675b-instruct"]["invoke_format"]["format"]
        == "mistral_chat"
    )


def test_apply_bedrock_invoke_format_clears_stale_format():
    updater = _updater()
    withdrawn = {
        "model_id": "anthropic.claude-sonnet-4-6",
        "supports_invoke": False,
        "invoke_format": {
            "format": "anthropic_messages",
            "system": "field",
            "tools": True,
        },
    }
    unknown = {
        "model_id": "anthropic.claude-sonnet-4-6",
        "invoke_format": {
            "format": "anthropic_messages",
            "system": "field",
            "tools": True,
        },
    }
    updater.apply_bedrock_invoke_format([withdrawn, unknown])
    assert "invoke_format" not in withdrawn
    # Unknown availability keeps the recorded format.
    assert "invoke_format" in unknown


def test_amazon_catalog_surface_flags_match_matrix():
    import json

    amazon = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "amazon.json").read_text(encoding="utf-8")
    )
    for model in amazon["models"]:
        surfaces = model.get("api_surfaces")
        if not surfaces:
            continue

        def offered(matrix, *apis):
            return any(
                endpoint.get(api) for endpoint in matrix.values() for api in apis
            )

        expected = {
            "supports_anthropic_api": offered(surfaces, "messages"),
            "supports_responses_api": offered(surfaces, "responses"),
            "supports_chat_completion": offered(
                surfaces, "messages", "chat_completions", "converse"
            ),
            "supports_invoke": offered(surfaces, "invoke"),
        }
        for flag, want in expected.items():
            if model.get(flag) is not None:
                assert model[flag] == want, (model["model_id"], flag)
    by_id = {model["model_id"]: model for model in amazon["models"]}
    # Corrected 2026-12: both cards say the Messages API surface is No on
    # every endpoint; the flags had kept an older card's Yes.
    assert by_id["anthropic.claude-sonnet-4-6"]["supports_anthropic_api"] is False
    assert by_id["anthropic.claude-opus-4-6-v1"]["supports_anthropic_api"] is False


def test_merge_official_model_matrix_backed_flags_refresh():
    updater = _updater()
    existing = {"model_id": "x", "supports_anthropic_api": True}
    # With a parsed API matrix, a documented No replaces a stale Yes.
    official = {
        "model_id": "x",
        "supports_anthropic_api": False,
        "api_surfaces": {"bedrock-runtime": {"messages": False}},
    }
    merged = updater._merge_official_model(existing, official)
    assert merged["supports_anthropic_api"] is False
    # supports_invoke comes from the same card parse, so it refreshes
    # together with the matrix-backed flags.
    merged = updater._merge_official_model(
        {"model_id": "x", "supports_invoke": True},
        {
            "model_id": "x",
            "supports_invoke": False,
            "api_surfaces": {"bedrock-runtime": {"invoke": False}},
        },
    )
    assert merged["supports_invoke"] is False
    # Without the matrix, the conservative keep still applies.
    merged = updater._merge_official_model(
        existing, {"model_id": "x", "supports_anthropic_api": False}
    )
    assert merged["supports_anthropic_api"] is True


def test_parse_openai_reasoning_effort_section():
    updater = _updater()
    model = updater.parse_bedrock_model_card(OPENAI_CARD, "https://aws.example/luna")
    assert model is not None
    assert model["reasoning_effort_values"] == ["low", "medium", "high", "max"]
    assert model["reasoning_detail"] == {
        "forms": ["effort"],
        "surfaces": ["responses", "chat_completions"],
    }


def test_bedrock_reasoning_detail_derivations():
    updater = _updater()

    def detail(model_id, **extra):
        return updater.bedrock_reasoning_detail({"model_id": model_id, **extra})

    dual = detail("anthropic.claude-sonnet-4-6")
    assert dual["forms"] == ["adaptive", "budget"]
    assert dual["budget_deprecated"] is True
    assert dual["can_disable"] is True
    assert dual["default_on"] is False
    adaptive_only = detail("anthropic.claude-opus-4-8")
    assert adaptive_only["forms"] == ["adaptive"]
    assert adaptive_only["default_on"] is False
    fable = detail("anthropic.claude-fable-5-1")
    assert fable["forms"] == ["adaptive"]
    assert fable["can_disable"] is False
    assert fable["default_on"] is True
    assert detail("anthropic.claude-opus-5-5")["can_disable"] is False
    assert detail("anthropic.claude-opus-5-5")["effort_default"] == "medium"
    # The 5.6 cards state the same adaptive-only control as Opus 5.5 for
    # both models; Sonnet 5.5 (below) is the one that can stop thinking.
    for model_id in ("anthropic.claude-opus-5-6", "anthropic.claude-sonnet-5-6"):
        detail56 = detail(model_id)
        assert detail56["forms"] == ["adaptive"]
        assert detail56["can_disable"] is False
        assert detail56["default_on"] is True
        assert detail56["effort_default"] == "medium"
    assert detail("anthropic.claude-sonnet-5-5")["can_disable"] is True
    # Opus 5 and Haiku 5.5 can disable only at effort high or below.
    for model_id in ("anthropic.claude-opus-5", "anthropic.claude-haiku-5-5"):
        conditioned = detail(model_id)
        assert conditioned["can_disable"] is True
        assert conditioned["extra"] == {"disable_condition": "effort_up_to_high"}
    # Sonnet 5's card and the Bedrock thinking table state its "disabled"
    # type turns thinking off with no effort condition.
    sonnet5 = detail("anthropic.claude-sonnet-5")
    assert sonnet5["can_disable"] is True
    assert "extra" not in sonnet5
    budget_only = detail("anthropic.claude-haiku-4-5")
    assert budget_only["forms"] == ["budget"]
    # Budget-only models have no documented Converse passthrough.
    assert "converse" not in budget_only["surfaces"]
    nova = detail("amazon.nova-2-lite-v1:0")
    assert nova == {
        "forms": ["effort"],
        "surfaces": ["converse"],
        "can_disable": True,
        "default_on": False,
    }
    # Undocumented families stay unknown.
    assert detail("qwen.qwen3-32b-v1:0") is None
    assert detail("deepseek.v3.2") is None


def test_amazon_catalog_reasoning_detail():
    import json

    amazon = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "amazon.json").read_text(encoding="utf-8")
    )
    by_id = {model["model_id"]: model for model in amazon["models"]}
    assert sum(1 for m in amazon["models"] if "reasoning_detail" in m) >= 24
    sonnet = by_id["anthropic.claude-sonnet-4-6"]
    assert sonnet["reasoning_detail"]["forms"] == ["adaptive", "budget"]
    assert sonnet["supports_thinking_budget"] is True
    opus48 = by_id["anthropic.claude-opus-4-8"]
    assert opus48["reasoning_detail"]["forms"] == ["adaptive"]
    assert opus48["supports_thinking_budget"] is False
    assert by_id["anthropic.claude-haiku-4-5"]["supports_thinking_budget"] is True
    sonnet5_detail = by_id["anthropic.claude-sonnet-5"]["reasoning_detail"]
    assert sonnet5_detail["can_disable"] is True
    assert "extra" not in sonnet5_detail
    assert (
        by_id["anthropic.claude-fable-5-2"]["reasoning_detail"]["can_disable"] is False
    )
    for model_id in ("anthropic.claude-opus-5-6", "anthropic.claude-sonnet-5-6"):
        record56 = by_id[model_id]
        assert record56["reasoning_detail"]["forms"] == ["adaptive"]
        assert record56["reasoning_detail"]["can_disable"] is False
        assert record56["reasoning_detail"]["effort_default"] == "medium"
        assert record56["supports_thinking_budget"] is False
        # The 5.6 cards list bedrock-runtime only (no bedrock-mantle).
        assert record56["extra"]["supported_bedrock_endpoints"] == ["bedrock-runtime"]
        assert record56["api_surfaces"]["bedrock-runtime"]["messages"] is True
    nova = by_id["amazon.nova-2-lite-v1:0"]
    assert nova["reasoning_effort_values"] == ["low", "medium", "high"]
    assert nova["supports_reasoning_effort"] is True
    gpt = by_id["openai.gpt-6-sol"]
    assert gpt["reasoning_effort_values"] == [
        "none",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    assert gpt["reasoning_detail"]["effort_default"] == "medium"
    # The budget flag agrees with the recorded forms for Claude records.
    for model in amazon["models"]:
        detail = model.get("reasoning_detail")
        if detail and model["model_id"].startswith("anthropic."):
            assert model["supports_thinking_budget"] == ("budget" in detail["forms"])
