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
