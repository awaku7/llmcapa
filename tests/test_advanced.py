import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import llmcapa
from llmcapa import Capability, PromptCacheCapability, ToolSearchCapability


def test_estimate_cost():
    # Test model with pricing
    gpt = llmcapa.get("gpt-4o-2024-08-06", provider="openai")
    assert gpt.pricing is not None

    # input_per_1m = 2.5, output_per_1m = 10.0
    res = gpt.estimate_cost(input_tokens=1000000, output_tokens=1000000)
    assert res["cost"] == 12.5
    assert res["currency"] == "USD"

    # A second priced model from another provider.
    claude = llmcapa.get("claude-sonnet-4-6", provider="anthropic")
    res2 = claude.estimate_cost(input_tokens=1000, output_tokens=1000)
    assert res2["cost"] == 0.018
    assert res2["currency"] == "USD"


def test_estimate_cost_treats_unknown_rates_as_zero():
    cap = Capability(
        provider="test",
        model_id="unknown-pricing",
        pricing={"input_per_1m": None, "output_per_1m": None, "currency": "USD"},
    )
    assert cap.estimate_cost(input_tokens=1000, output_tokens=1000) == {
        "cost": 0.0,
        "currency": "USD",
    }


def test_can_be_replaced_by():
    chat = llmcapa.get("chat-latest", provider="openai")
    full = llmcapa.get("gpt-5.2", provider="openai")
    gemini = llmcapa.get("gemini-3.5-flash")

    # chat-latest and gpt-5.2 share the same context window (400k) and
    # gpt-5.2 covers every feature of chat-latest, so it can replace it.
    assert chat.can_be_replaced_by(full) is True

    # gemini-3.5-flash has larger context window (1M) but lacks file_input and responses_api.
    # So chat-latest cannot be replaced by gemini-3.5-flash if we require all features.
    assert chat.can_be_replaced_by(gemini) is False

    # If we only require vision and function_calling, gemini-3.5-flash can replace chat-latest.
    assert (
        chat.can_be_replaced_by(
            gemini, required_features=["vision", "function_calling"]
        )
        is True
    )

    # Check with specific required features
    assert (
        chat.can_be_replaced_by(full, required_features=["vision", "function_calling"])
        is True
    )


def test_feature_enum():
    from llmcapa import Feature

    gpt4o = llmcapa.get("gpt-4o")
    assert gpt4o.supports(Feature.LLMC_FEAT_VISION) is True
    assert gpt4o.supports(Feature.LLMC_FEAT_REASONING_EFFORT) is False
    assert gpt4o.supports("vision") is True

    from llmcapa import ReasoningEffort

    assert ReasoningEffort.LLMC_EFFORT_LOW == "low"
    assert ReasoningEffort.LLMC_EFFORT_MEDIUM == "medium"
    assert ReasoningEffort.LLMC_EFFORT_HIGH == "high"

    assert ReasoningEffort.LLMC_EFFORT_NONE == "none"
    assert ReasoningEffort.LLMC_EFFORT_MINIMAL == "minimal"
    assert ReasoningEffort.LLMC_EFFORT_XHIGH == "xhigh"


def test_grok47_is_available_on_xai_and_openrouter():
    direct = llmcapa.get("grok-4.7", provider="xai")
    gateway = llmcapa.get("grok-4.7", provider="openrouter")
    assert direct.model_id == "grok-4.7"
    assert gateway.model_id == "x-ai/grok-4.7"
    assert direct.context_window == gateway.context_window == 500000
    assert direct.supports_reasoning is True
    assert direct.reasoning_effort_values == ["low", "medium", "high", "xhigh"]
    assert direct.supports_responses_api is True
    assert direct.pricing["input_per_1m"] == 2.0
    assert direct.pricing["output_per_1m"] == 6.0
    assert direct.extra["long_input_per_1m"] == 4.0
    assert direct.extra["long_output_per_1m"] == 12.0


def test_gpt6_astra_supports_reasoning_effort():
    cap = llmcapa.get("gpt-6-astra")
    assert cap.supports_reasoning_effort is True
    assert cap.supports("reasoning_effort") is True
    assert cap.reasoning_effort_values == ["low", "medium", "high", "xhigh", "max"]


def test_gpt6_luna_supports_reasoning_effort():
    cap = llmcapa.get("gpt-6-luna")
    assert cap.supports_reasoning_effort is True
    assert cap.supports("reasoning_effort") is True
    assert cap.reasoning_effort_values == [
        "none",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]


def test_tool_search_support_is_model_and_provider_specific():
    assert llmcapa.get("gpt-5.4", provider="openai").supports("tool_search") is True
    assert (
        llmcapa.get("gpt-5.4-mini", provider="openai").supports("tool_search") is True
    )
    assert llmcapa.get("gpt-5.2", provider="openai").supports("tool_search") is False
    assert llmcapa.get("gpt-6-luna", provider="openai").supports("tool_search") is True

    assert (
        llmcapa.get("gpt-5.5", provider="azure-openai").supports("tool_search") is True
    )
    # Azure Foundry publishes this OpenAI model under the azure-openai provider.
    assert (
        llmcapa.get("gpt-5.4", provider="azure-openai").supports("tool_search") is True
    )


def test_tool_search_detail_is_provider_specific():
    openai = llmcapa.tool_search_detail("gpt-5.4", provider="openai")
    assert openai is not None
    assert openai.execution == ("server", "client")
    assert openai.deferred_scope == "definition"
    assert openai.api_surfaces == ("responses",)

    anthropic = llmcapa.tool_search_detail("claude-opus-4-5", provider="anthropic")
    assert anthropic is not None
    assert anthropic.deferred_scope == "definition"
    assert anthropic.api_surfaces == ("messages",)
    assert anthropic.variants == ("regex", "bm25")

    google = llmcapa.tool_search_detail("gemini-3.6-flash", provider="google")
    assert google is not None
    assert google.deferred_scope == "schema"
    assert google.api_surfaces == ("interactions",)
    assert google.status == "preview"


def test_tool_search_support_anthropic_and_google_catalog_values():
    # Anthropic's official model compatibility list (checked 2026-11-27).
    assert (
        llmcapa.get("claude-haiku-4-5", provider="anthropic").supports("tool_search")
        is True
    )
    # The models the list excludes (Opus 4.1 and earlier, Sonnet 4) are
    # retired and removed from the catalog; every remaining Anthropic
    # record is a supported model.
    for cap in llmcapa.list_models(provider="anthropic"):
        assert cap.supports("tool_search") is True

    # Google's official supported-models list for Tool Retrieval.
    assert (
        llmcapa.get("gemini-4-hydrogen", provider="google").supports("tool_search")
        is True
    )
    # A model marked unsupported carries no detail object.
    assert llmcapa.tool_search_detail("gpt-5.2", provider="openai") is None


def test_tool_search_support_deepseek_and_openrouter_catalog_values():
    deepseek_flash = llmcapa.get("deepseek-flash", provider="deepseek")
    assert deepseek_flash.supports("tool_search") is True
    assert deepseek_flash.tool_search is not None
    assert deepseek_flash.tool_search.execution == ("client",)
    assert deepseek_flash.tool_search.api_surfaces == ("responses", "messages")

    deepseek_pro = llmcapa.get("deepseek-v4-pro", provider="deepseek")
    assert deepseek_pro.supports("tool_search") is False
    assert deepseek_pro.tool_search is None

    openrouter = llmcapa.get("openai/gpt-5.4", provider="openrouter")
    assert openrouter.supports("tool_search") is True
    assert openrouter.tool_search is not None
    assert openrouter.tool_search.execution == ("server",)
    assert openrouter.tool_search.api_surfaces == ("responses", "messages")
    assert openrouter.tool_search.variants == ("regex",)
    assert openrouter.tool_search.status == "beta"


def test_tool_search_support_meta_and_amazon_catalog_values():
    # Meta's official tool-calling documentation: tool search runs on
    # the Responses and Messages APIs with any model that supports tool
    # calling; only the parameter schema is deferred, while the tool
    # name and description stay visible.
    spark = llmcapa.get("muse-spark-1.3", provider="meta")
    assert spark.supports("tool_search") is True
    assert spark.tool_search is not None
    assert spark.tool_search.deferred_scope == "schema"
    assert spark.tool_search.execution == ("server", "client")
    assert spark.tool_search.api_surfaces == ("responses", "messages")

    # Muse Glimmer is open weights for local agents; the Model API does
    # not serve it, so its tool search support stays unknown.
    glimmer = llmcapa.get("muse-glimmer-30b", provider="meta")
    assert glimmer.supports("tool_search") is None
    assert glimmer.tool_search is None

    # Bedrock's profile spans two surfaces: Claude models on the
    # Messages surface (InvokeModel, not Converse; regex and BM25
    # variants; server or client execution) and OpenAI models on the
    # Responses surface (client-side tool search only). The top-level
    # execution is the intersection -- client only -- and the
    # per-surface detail lives in extra.
    opus = llmcapa.get("anthropic.claude-opus-4-6-v1", provider="amazon")
    assert opus.supports("tool_search") is True
    assert opus.tool_search is not None
    assert opus.tool_search.deferred_scope == "definition"
    assert opus.tool_search.execution == ("client",)
    assert opus.tool_search.api_surfaces == ("messages", "responses")
    assert opus.tool_search.variants is None
    assert opus.tool_search.extra["execution_by_surface"] == {
        "messages": ["server", "client"],
        "responses": ["client"],
    }
    assert opus.tool_search.extra["variants_by_surface"] == {
        "messages": ["regex", "bm25"]
    }

    # OpenAI's Bedrock guide documents client-side tool_search for
    # OpenAI models on the Responses surface.
    gpt = llmcapa.get("openai.gpt-5.5", provider="amazon")
    assert gpt.supports("tool_search") is True
    assert gpt.tool_search is not None
    assert gpt.tool_search.api_surfaces == ("messages", "responses")

    # An OpenAI record without function calling stays unknown.
    sol = llmcapa.get("openai.gpt-6.1-sol", provider="amazon")
    assert sol.supports("tool_search") is None
    assert sol.tool_search is None

    # Claude 3 Haiku predates the documented compatibility cut, so its
    # Bedrock record stays unknown rather than unsupported.
    haiku3 = llmcapa.get("anthropic.claude-3-haiku-20240307-v1:0", provider="amazon")
    assert haiku3.supports("tool_search") is None
    assert haiku3.tool_search is None


def test_tool_search_capability_round_trip():
    detail = ToolSearchCapability.from_dict(
        {
            "execution": ["server", "client"],
            "deferred_scope": "definition",
            "api_surfaces": ["messages"],
            "variants": ["regex", "bm25"],
            "future_field": "kept",
        }
    )
    assert detail.execution == ("server", "client")
    assert detail.extra == {"future_field": "kept"}
    assert detail.to_dict()["api_surfaces"] == ["messages"]

    cap = Capability.from_dict(
        {
            "provider": "anthropic",
            "model_id": "example",
            "supports_tool_search": True,
            "tool_search": {"deferred_scope": "definition"},
        }
    )
    assert cap.tool_search is not None
    assert Capability.from_dict(cap.to_dict()).tool_search == cap.tool_search
    # The detail object is omitted from the dict form when unset.
    assert "tool_search" not in Capability(provider="x", model_id="y").to_dict()


def test_prompt_cache_capability_round_trip():
    detail = PromptCacheCapability.from_dict(
        {
            "explicit": True,
            "implicit": False,
            "min_tokens": 1024,
            "max_checkpoints": 4,
            "ttls": ["5m", "1h"],
            "fields": ["system", "messages", "tools"],
            "endpoints": {"bedrock-runtime": {"explicit": True, "min_tokens": 1024}},
            "future_field": "kept",
        }
    )
    assert detail.ttls == ("5m", "1h")
    assert detail.fields == ("system", "messages", "tools")
    assert detail.extra == {"future_field": "kept"}
    assert detail.to_dict()["ttls"] == ["5m", "1h"]

    cap = Capability.from_dict(
        {
            "provider": "amazon",
            "model_id": "example",
            "supports_prompt_cache": True,
            "prompt_cache": {"explicit": True, "implicit": False},
        }
    )
    assert cap.prompt_cache is not None
    assert cap.supports("prompt_cache") is True
    assert Capability.from_dict(cap.to_dict()).prompt_cache == cap.prompt_cache
    # The flag and detail object are omitted from the dict form when unset.
    plain = Capability(provider="x", model_id="y").to_dict()
    assert "prompt_cache" not in plain
    assert "supports_prompt_cache" not in plain
    assert Capability(provider="x", model_id="y").supports("prompt_cache") is None


def test_bedrock_prompt_cache_catalog_values():
    # Sonnet 4.6's card states explicit caching with 5m/1h TTLs and no
    # implicit caching.
    sonnet = llmcapa.get("anthropic.claude-sonnet-4-6", provider="amazon")
    assert sonnet.supports("prompt_cache") is True
    assert sonnet.prompt_cache is not None
    assert sonnet.prompt_cache.explicit is True
    assert sonnet.prompt_cache.implicit is False
    assert sonnet.prompt_cache.min_tokens == 1024
    assert sonnet.prompt_cache.ttls == ("5m", "1h")

    # GPT-6 Sol's only TTL is 30 minutes (guide table).
    sol = llmcapa.get("openai.gpt-6-sol", provider="amazon")
    assert sol.prompt_cache is not None
    assert sol.prompt_cache.ttls == ("30m",)

    # Llama cards state nothing about prompt caching: unknown, not False.
    llama = llmcapa.get("meta.llama3-1-405b-instruct-v1:0", provider="amazon")
    assert llama.supports("prompt_cache") is None
    assert llama.prompt_cache is None


def test_reasoning_mode_is_separate_from_reasoning_effort():
    cap = llmcapa.get("gpt-5.6")
    assert cap.supports("reasoning_mode") is True
    assert cap.get_reasoning_mode_values() == ["standard", "pro"]
    assert llmcapa.get_reasoning_mode_values("gpt-5.6") == ["standard", "pro"]
    assert llmcapa.ReasoningMode.LLMC_MODE_PRO == "pro"

    luna = llmcapa.get("gpt-6-luna", provider="openai")
    assert luna.supports_reasoning_mode is True
    assert luna.reasoning_mode_values == ["standard", "pro"]
    assert luna.get_reasoning_effort_values() != luna.get_reasoning_mode_values()

    unsupported = llmcapa.get("gpt-5.4", provider="openai")
    assert unsupported.supports("reasoning_mode") is None
    assert unsupported.get_reasoning_mode_values() == []


def test_openai_updater_merges_image_profile_ref(tmp_path, monkeypatch):
    import json

    scripts_path = str(Path(__file__).resolve().parents[1] / "scripts")
    sys.path.insert(0, scripts_path)
    try:
        import _update_openai
    finally:
        sys.path.remove(scripts_path)

    from llmcapa._masters import IMAGE_PROFILES

    ref = 70  # the image profile index stored for gpt-image-1
    profile = IMAGE_PROFILES[ref]
    data_path = tmp_path / "openai.json"
    data_path.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "model_id": "gpt-image-1",
                        "provider": "openai",
                        "image": ref,
                        "extra": {},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    entry = {
        "model_id": "gpt-image-1",
        "provider": "openai",
        "image": {
            "generation": True,
            "endpoints": {"image_api_generations": True},
        },
        "extra": {},
    }
    monkeypatch.setattr(_update_openai, "DATA", data_path)
    monkeypatch.setattr(_update_openai, "detail", lambda _path: dict(entry))

    def fake_fetch(url):
        if url == _update_openai.MODELS_URL:
            return "- [GPT Image 1](/api/docs/models/gpt-image-1.md)"
        return "no tables here"

    monkeypatch.setattr(_update_openai, "fetch", fake_fetch)

    _update_openai.main()

    updated = json.loads(data_path.read_text(encoding="utf-8"))
    image = updated["models"][0]["image"]
    assert isinstance(image, dict)
    assert image["accepts_image_input"] == profile["accepts_image_input"]
    assert image["source_url"] == profile["source_url"]
    assert image["endpoints"] == {"image_api_generations": True}


def test_openai_effort_parser_accepts_current_markdown_syntax(monkeypatch):
    scripts_path = str(Path(__file__).resolve().parents[1] / "scripts")
    sys.path.insert(0, scripts_path)
    try:
        import _update_openai
        from _update_openai import (
            parse_computer_use_capability,
            parse_reasoning_effort_values,
            parse_reasoning_mode_values,
            parse_supported_tools,
        )
    finally:
        sys.path.remove(scripts_path)

    values = "`none`, `low`, `medium` (default), `high`, `xhigh`, and `max`."
    assert parse_reasoning_effort_values(f"reasoning.effort supports {values}") == [
        "none",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    assert parse_reasoning_effort_values(f"Reasoning.effort supports: {values}") == [
        "none",
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    tools_page = (
        "## Supported tools\n- function_calling\n- tool_search\n"
        "- computer_use\n\n## Snapshots\n"
    )
    supported_tools = parse_supported_tools(tools_page)
    assert supported_tools == {"function_calling", "tool_search", "computer_use"}
    computer_use = parse_computer_use_capability(
        "gpt-5.4", "/api/docs/models/gpt-5.4.md", supported_tools
    )
    assert computer_use is not None
    assert computer_use["supported"] is True
    assert computer_use["native"] is True
    assert computer_use["provider"] == "openai"
    assert computer_use["model"] == "gpt-5.4"
    assert computer_use["api_type"] == "responses"
    assert computer_use["tool_type"] == "computer_use"
    assert computer_use["source_url"] == (
        "https://developers.openai.com/api/docs/models/gpt-5.4"
    )
    assert computer_use["checked_at"]
    assert parse_computer_use_capability("gpt-5.4-nano", "/unused.md", set()) is None
    assert parse_computer_use_capability("unknown", "/unused.md", None) is None

    model_page = """# GPT-5.4

Model ID: `gpt-5.4`
Input modalities: text, image
Output modalities: text

## Endpoints
| Endpoint | Route | Support |
| --- | --- | --- |
| Responses | `v1/responses` | Supported |

## Supported tools
- function_calling
- computer_use

## Snapshots
- `gpt-5.4-2026-03-05`
"""
    monkeypatch.setattr(_update_openai, "fetch", lambda _url: model_page)
    entry = _update_openai.detail("/api/docs/models/gpt-5.4.md")
    assert entry["computer_use"]["supported"] is True
    assert entry["computer_use"]["model"] == "gpt-5.4"

    assert parse_supported_tools("No supported tools section") is None
    assert parse_reasoning_mode_values("gpt-5.6-sol", True) == ["standard", "pro"]
    assert parse_reasoning_mode_values("gpt-6-luna", True) == ["standard", "pro"]
    assert parse_reasoning_mode_values("gpt-5.4", True) == []
    assert parse_reasoning_mode_values("gpt-6-luna", False) == []

    refreshed = _update_openai.preserve_curated_decision(
        {
            "decision": {"decision": True},
            "output_modalities": ["text", "decision"],
        },
        {"output_modalities": ["text"]},
    )
    assert refreshed["decision"] == {"decision": True}
    assert refreshed["output_modalities"] == ["text", "decision"]


def test_azure_tool_search_support_requires_responses_api_and_excludes_nano():
    scripts_path = str(Path(__file__).resolve().parents[1] / "scripts")
    sys.path.insert(0, scripts_path)
    try:
        from _update_azure_foundry import azure_tool_search_support
    finally:
        sys.path.remove(scripts_path)

    assert azure_tool_search_support("gpt-5.4", True) is True
    assert azure_tool_search_support("gpt-5.6-luna", True) is True
    assert azure_tool_search_support("gpt-5.4-nano", True) is False
    assert azure_tool_search_support("gpt-4.1", True) is None
    assert azure_tool_search_support("gpt-6-luna", False) is None


def test_anthropic_tool_search_support_follows_official_compatibility():
    scripts_path = str(Path(__file__).resolve().parents[1] / "scripts")
    sys.path.insert(0, scripts_path)
    try:
        from _update_anthropic import anthropic_tool_search_support
    finally:
        sys.path.remove(scripts_path)

    # Listed by Anthropic's official model compatibility (checked 2026-11-27).
    assert anthropic_tool_search_support("claude-opus-4-5") is True
    assert anthropic_tool_search_support("claude-haiku-4-5-20251001") is True
    assert anthropic_tool_search_support("claude-fable-5-2") is True
    assert anthropic_tool_search_support("claude-opus-5-6") is True
    # The docs state Opus 4.1 and earlier do not support the tool.
    assert anthropic_tool_search_support("claude-opus-4-1") is False
    assert anthropic_tool_search_support("claude-opus-4") is False
    assert anthropic_tool_search_support("claude-3-opus-20240229") is False
    # Models the list does not cover stay unknown.
    assert anthropic_tool_search_support("claude-sonnet-4") is None
    assert anthropic_tool_search_support("claude-3-5-sonnet-20241022") is None


def test_google_tool_search_support_follows_official_model_list():
    scripts_path = str(Path(__file__).resolve().parents[1] / "scripts")
    sys.path.insert(0, scripts_path)
    try:
        from _update_google import google_tool_search_support, parse_tool_search_models
    finally:
        sys.path.remove(scripts_path)

    # The supported set is parsed from Google's official Tool Retrieval
    # page; this fixture mirrors its Supported models section.
    supported = parse_tool_search_models(
        "## Supported models\n\n"
        "* [`gemini-4-carbon`](/docs/models/gemini-4-carbon)\n"
        "* [`gemini-4-neon`](/docs/models/gemini-4-neon)\n"
        "* [`gemini-4-hydrogen`](/docs/models/gemini-4-hydrogen)\n"
        "* [`gemini-4-argon`](/docs/models/gemini-4-argon)\n"
        "* [`gemini-3.8-flash`](/docs/models/gemini-3.8-flash)\n"
        "* [`gemini-3.6-flash`](/docs/models/gemini-3.6-flash)\n"
    )
    assert google_tool_search_support("gemini-4-hydrogen", supported) is True
    assert google_tool_search_support("gemini-3.6-flash", supported) is True
    # Anything else stays unknown, including other Gemini 3.x models.
    assert google_tool_search_support("gemini-3.7-flash", supported) is None
    assert google_tool_search_support("gemini-2.5-pro", supported) is None


def test_tool_search_detail_attached_from_master():
    from llmcapa._masters import TOOL_SEARCH_PROFILES, tool_search_profile

    # Every provider that ships a master profile resolves its detail
    # through the public helper even though records no longer carry it.
    for provider, model_id in (
        ("openai", "gpt-5.4"),
        ("anthropic", "claude-opus-4-5"),
        ("google", "gemini-3.6-flash"),
        ("meta", "muse-spark-1.3"),
        ("amazon", "anthropic.claude-opus-4-6-v1"),
    ):
        detail = llmcapa.tool_search_detail(model_id, provider)
        assert detail is not None
        assert detail == tool_search_profile(provider)
    assert set(TOOL_SEARCH_PROFILES) == {
        "openai",
        "azure-foundry",
        "anthropic",
        "google",
        "openrouter",
        "deepseek",
        "meta",
        "amazon",
    }


def test_expand_tool_search_only_fills_missing():
    from llmcapa._masters import expand_tool_search, tool_search_profile

    base = {"provider": "openai", "model_id": "example", "supports_tool_search": True}
    filled = expand_tool_search(Capability.from_dict(base))
    assert filled.tool_search == tool_search_profile("openai")

    explicit = Capability.from_dict({**base, "tool_search": {"execution": ["client"]}})
    assert expand_tool_search(explicit) is explicit

    unknown = Capability.from_dict({**base, "provider": "example-provider"})
    assert expand_tool_search(unknown) is unknown

    unsupported = Capability.from_dict(
        {"provider": "openai", "model_id": "example", "supports_tool_search": False}
    )
    assert expand_tool_search(unsupported) is unsupported


def test_expand_endpoints_expands_refs_and_keeps_dicts():
    from llmcapa._masters import ENDPOINTS, endpoint_ref, expand_endpoints

    custom = {"base_url": "https://example.invalid/v1", "protocol": "custom"}
    cap = Capability.from_dict(
        {
            "provider": "openai",
            "model_id": "example",
            "extra": {"endpoints": [endpoint_ref(ENDPOINTS[0]), custom]},
        }
    )
    expanded = expand_endpoints(cap)
    assert expanded.extra["endpoints"][0] == ENDPOINTS[0]
    assert expanded.extra["endpoints"][0] is not ENDPOINTS[0]
    assert expanded.extra["endpoints"][1] is custom

    plain = Capability.from_dict({"provider": "openai", "model_id": "plain"})
    assert expand_endpoints(plain) is plain


def test_catalog_endpoint_refs_are_valid_and_expand_via_public_api():
    import json
    from importlib import resources

    from llmcapa._masters import ENDPOINTS

    for entry in resources.files("llmcapa.data").iterdir():
        if not entry.name.endswith(".json"):
            continue
        payload = json.loads(entry.read_bytes().decode("utf-8"))
        lists = []
        if isinstance(payload, dict) and "models" in payload:
            lists = [
                (model.get("extra") or {}).get("endpoints")
                for model in payload["models"]
            ]
        elif isinstance(payload, dict) and isinstance(
            payload.get("extra_defaults"), dict
        ):
            lists = [payload["extra_defaults"].get("endpoints")]
        for endpoints in lists:
            for item in endpoints or []:
                assert not isinstance(item, int) or 0 <= item < len(ENDPOINTS)

    cap = llmcapa.get("gpt-5.2", provider="openai")
    assert cap.extra["endpoints"][0]["base_url"] == "https://api.openai.com/v1"


def test_expand_profile_refs_expands_refs_and_keeps_dicts():
    from llmcapa._masters import DOCUMENT_PROFILES, expand_profile_refs

    record = {"model_id": "example", "document": 0, "image": {"generation": True}}
    expanded = expand_profile_refs(record)
    assert expanded["document"] == DOCUMENT_PROFILES[0]
    assert expanded["document"] is not DOCUMENT_PROFILES[0]
    assert expanded["image"] == {"generation": True}
    assert record["document"] == 0  # the input record is not mutated
    plain = {"model_id": "example", "document": {"accepts_file": True}}
    assert expand_profile_refs(plain) is plain


def test_expand_huggingface_tags_expands_refs_and_keeps_strings():
    from llmcapa._masters import (
        HUGGINGFACE_TAGS,
        encode_huggingface_tags,
        expand_huggingface_tags,
        huggingface_tag_ref,
    )

    ref = huggingface_tag_ref("license:apache-2.0")
    assert ref is not None
    assert HUGGINGFACE_TAGS[ref] == "license:apache-2.0"
    record = {"extra": {"huggingface_tags": [ref, "unregistered-tag"]}}
    expanded = expand_huggingface_tags(record)
    assert expanded["extra"]["huggingface_tags"] == [
        "license:apache-2.0",
        "unregistered-tag",
    ]
    assert record["extra"]["huggingface_tags"][0] == ref
    plain = {"extra": {"huggingface_tags": ["diffusion"]}}
    assert expand_huggingface_tags(plain) is plain

    encoded = encode_huggingface_tags(
        {"extra": {"huggingface_tags": ["license:apache-2.0"]}}
    )
    assert encoded["extra"]["huggingface_tags"] == [ref]
    assert expand_huggingface_tags(encoded)["extra"]["huggingface_tags"] == [
        "license:apache-2.0"
    ]

    import pytest

    with pytest.raises(ValueError, match="unregistered Hugging Face tag"):
        encode_huggingface_tags({"extra": {"huggingface_tags": ["new-tag"]}})


def test_expand_extra_string_refs_expands_refs_and_keeps_strings():
    from llmcapa._masters import (
        EXTRA_STRING_PROFILES,
        expand_extra_string_refs,
        extra_string_ref,
    )

    source = EXTRA_STRING_PROFILES["structured_output_source"][0]
    ref = extra_string_ref("structured_output_source", source)
    assert ref == 0
    record = {"extra": {"structured_output_source": ref, "other_key": 3}}
    expanded = expand_extra_string_refs(record)
    assert expanded["extra"]["structured_output_source"] == source
    assert expanded["extra"]["other_key"] == 3
    assert record["extra"]["structured_output_source"] == ref
    plain = {"extra": {"structured_output_source": source}}
    assert expand_extra_string_refs(plain) is plain


def test_catalog_extra_string_refs_are_valid_and_expand_via_public_api():
    import json

    from llmcapa._masters import EXTRA_STRING_FIELDS, EXTRA_STRING_PROFILES

    data_dir = Path(llmcapa.__file__).resolve().parent / "data"
    checked = 0
    for path in sorted(data_dir.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        for record in payload.get("models", []):
            extra = record.get("extra") or {}
            for key in EXTRA_STRING_FIELDS:
                value = extra.get(key)
                if type(value) is int:
                    checked += 1
                    assert 0 <= value < len(EXTRA_STRING_PROFILES[key])
    assert checked > 4000

    capability = llmcapa.get("alfred", provider="ollama")
    assert isinstance(capability.extra["structured_output_source"], str)
    assert capability.extra["structured_output_source"].startswith("https://")
    assert capability.extra["structured_output_scope"].startswith("local Ollama API")


def test_catalog_huggingface_tag_refs_are_valid_and_expand_via_public_api():
    import json

    from llmcapa._masters import HUGGINGFACE_TAGS

    data_dir = Path(llmcapa.__file__).resolve().parent / "data"
    payload = json.loads((data_dir / "huggingface.json").read_text(encoding="utf-8"))
    checked = 0
    for record in payload["models"]:
        tags = (record.get("extra") or {}).get("huggingface_tags")
        if tags is None:
            continue
        checked += 1
        assert all(
            type(tag) is int and 0 <= tag < len(HUGGINGFACE_TAGS) for tag in tags
        )
    assert checked > 3000

    capability = llmcapa.get(
        "Diffuspace/Clover-35B-A3B-Preview", provider="huggingface"
    )
    tags = capability.extra["huggingface_tags"]
    assert all(isinstance(tag, str) for tag in tags)
    assert "diffusion" in tags


def test_catalog_profile_refs_are_valid_and_expand_via_public_api():
    import json
    from importlib import resources

    from llmcapa._masters import CAPABILITY_PROFILES

    checked = 0
    for entry in resources.files("llmcapa.data").iterdir():
        if not entry.name.endswith(".json"):
            continue
        payload = json.loads(entry.read_bytes().decode("utf-8"))
        models = payload.get("models") if isinstance(payload, dict) else payload
        for model in models or []:
            for field, table in CAPABILITY_PROFILES.items():
                value = model.get(field)
                if type(value) is int:
                    assert 0 <= value < len(table), (entry.name, field, value)
                    checked += 1
    # Provider refreshes retire models and may change their metadata; keep a
    # broad floor so this checks real profile coverage without pinning a stale
    # pre-refresh model count.
    assert checked > 1800

    document = llmcapa.get("nova-2-lite-v1", provider="amazon").document
    assert document is not None and document.accepts_file is True
    embedding = llmcapa.get("text-embedding-3-large", provider="openai").embedding
    assert embedding is not None and embedding.dimensions == 3072


def test_azure_foundry_selects_supported_tasks_and_modalities():
    scripts_path = str(Path(__file__).resolve().parents[1] / "scripts")
    sys.path.insert(0, scripts_path)
    try:
        from _update_azure_foundry import (
            build_entry,
            is_supported_catalog_item,
        )
    finally:
        sys.path.remove(scripts_path)

    assert is_supported_catalog_item(
        {"systemCatalogData": {"inferenceTasks": ["chat-completion"]}}
    )
    assert is_supported_catalog_item({"tags": {"task": "responses"}})
    assert is_supported_catalog_item(
        {"systemCatalogData": {"inferenceTasks": ["feature-extraction"]}}
    )
    assert is_supported_catalog_item(
        {"systemCatalogData": {"inferenceTasks": ["text-to-image"]}}
    )
    assert is_supported_catalog_item(
        {"systemCatalogData": {"inferenceTasks": "text-to-speech"}}
    )
    assert is_supported_catalog_item(
        {
            "systemCatalogData": {
                "inferenceTasks": ["vendor-new-task"],
                "inputModalities": ["audio"],
                "outputModalities": ["text"],
            }
        }
    )
    assert not is_supported_catalog_item(
        {
            "systemCatalogData": {
                "inferenceTasks": ["translation"],
                "inputModalities": ["text"],
                "outputModalities": ["text"],
            }
        }
    )
    assert not is_supported_catalog_item({"systemCatalogData": {"inferenceTasks": []}})
    assert is_supported_catalog_item(
        {"name": "gpt-5.4", "source": "ssr_card"}, {"gpt-5.4"}
    )
    assert not is_supported_catalog_item(
        {"name": "unknown", "source": "ssr_card"}, set()
    )

    image_model = build_entry(
        {
            "name": "bfl-image-model",
            "systemCatalogData": {
                "publisher": "black forest labs",
                "inferenceTasks": ["text-to-image"],
                "inputModalities": ["text"],
                "outputModalities": ["image"],
            },
        },
        {},
    )
    assert image_model["supports_chat_completion"] is False
    assert image_model["input_modalities"] == ["text"]
    assert image_model["output_modalities"] == ["image"]

    speech_model = build_entry(
        {
            "name": "speech-model",
            "systemCatalogData": {
                "inferenceTasks": "text-to-speech",
                "inputModalities": ["text"],
                "outputModalities": ["audio"],
            },
        },
        {},
    )
    assert speech_model["supports_chat_completion"] is False
    assert speech_model["supports_audio_output"] is True

    embedding_model = build_entry(
        {
            "name": "embedding-model",
            "systemCatalogData": {
                "inferenceTasks": ["feature-extraction"],
                "inputModalities": ["text"],
            },
        },
        {},
    )
    assert embedding_model["output_modalities"] == ["embedding"]


def test_google_thinking_controls_are_provider_specific():
    budget = llmcapa.get("gemini-2.5-flash", provider="google")
    assert budget.supports_thinking_budget is True
    assert budget.get_thinking_budget_values() == {
        "type": "token_range",
        "min": 0,
        "max": 24576,
    }
    assert budget.get_thinking_control()["parameter"] == "thinking_budget"

    level = llmcapa.get("gemini-3-flash-preview", provider="google")
    assert level.supports_thinking_level is True
    assert level.get_thinking_level_values() == ["minimal", "low", "medium", "high"]
    assert level.get_thinking_control()["parameter"] == "thinking_level"


def test_tokenizer_name():
    gpt = llmcapa.get("gpt-5.2", provider="openai")
    assert gpt.tokenizer_name == "GPT"


def test_estimate_tokens():
    # The retired catalog models that carried the tiktoken encoding names
    # are gone, so exercise the estimator with synthetic records.
    gpt4o = Capability(
        provider="test", model_id="o200k-model", tokenizer_name="o200k_base"
    )
    gpt4 = Capability(
        provider="test", model_id="cl100k-model", tokenizer_name="cl100k_base"
    )

    # English
    eng = "Hello world! This is a test."
    assert gpt4o.estimate_tokens(eng) == 8
    assert gpt4.estimate_tokens(eng) == 8

    # Japanese
    jp = "こんにちは世界。これはテストです。"
    assert gpt4o.estimate_tokens(jp) == 8
    assert gpt4.estimate_tokens(jp) == 11

    # Russian (Cyrillic)
    ru = "Привет, мир! Это тест."
    assert gpt4o.estimate_tokens(ru) == 8
    assert gpt4.estimate_tokens(ru) == 12

    # Hindi (Devanagari)
    hi = "नमस्ते दुनिया! यह एक परीक्षण है।"
    assert gpt4o.estimate_tokens(hi) == 11
    assert gpt4.estimate_tokens(hi) == 33


def test_features_list():
    gpt = llmcapa.get("gpt-4o")
    feats = gpt.features()
    assert "vision" in feats
    assert "chat_completion" in feats
    assert "text_input" in feats
    assert "text_output" in feats
    assert "image_input" in feats
    assert "image_output" not in feats
    assert "multimodal" in feats
    assert "reasoning_effort" not in feats

    # A model with documented effort values reports the feature.
    astra = llmcapa.get("gpt-6-astra", provider="openai")
    assert "reasoning_effort" in astra.features()


def test_openrouter_current_image_generation_routes_are_in_bundled_catalog():
    text_only = llmcapa.get("recraft/recraft-v4.1-flash", provider="openrouter")
    assert text_only.input_modalities == ["text"]
    assert text_only.output_modalities == ["image"]
    assert text_only.supports("image_output")
    assert not text_only.supports("vision")

    image_edit = llmcapa.get("qwen/qwen-image-3-pro", provider="openrouter")
    assert image_edit.input_modalities == ["text", "image"]
    assert image_edit.output_modalities == ["image"]
    assert image_edit.supports("image_output")
    assert image_edit.supports("vision")


def test_openrouter_cache(tmp_path, monkeypatch):
    # Mock home directory to use tmp_path
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))

    # First fetch should hit the API and create cache
    count = llmcapa.fetch_openrouter(cache_ttl=3600)
    assert count > 100

    cache_file = tmp_path / ".llmcapa" / "openrouter_cache.json"
    assert cache_file.exists()

    # Modify cache file to verify second fetch reads from cache
    import json

    data = json.loads(cache_file.read_text(encoding="utf-8"))
    # Keep only 1 model in cache
    data = data[:1]
    cache_file.write_text(json.dumps(data), encoding="utf-8")

    # Second fetch with TTL should read from cache (only 1 model registered)
    reg = llmcapa.Registry()
    count2 = reg.fetch_openrouter(cache_ttl=3600)
    assert count2 == 1

    # Registry startup uses the bundled snapshot; the on-disk fetch cache is
    # only consumed by an explicit fetch_openrouter() call.
    reg3 = llmcapa.Registry()
    reg3.providers()
    assert (
        reg3.get("google/gemini-3.1-pro-preview", provider="openrouter").provider
        == "openrouter"
    )


def test_structured_output_capabilities_are_independent_and_nullable():
    unknown = Capability(provider="custom", model_id="unknown")
    assert unknown.supports_json_mode is None
    assert unknown.supports_json_schema is None
    assert unknown.supports("json_schema") is None

    json_only = Capability(
        provider="deepseek",
        model_id="json-only",
        supports_json_mode=True,
        supports_json_schema=False,
    )
    assert json_only.supports("json_mode") is True
    assert json_only.supports("json_schema") is False
    assert json_only.features() and "json_schema" not in json_only.features()

    schema = Capability(
        provider="openai",
        model_id="schema-model",
        supports_json_mode=True,
        supports_json_schema=True,
    )
    assert schema.supports("json_schema") is True
    assert "json_schema" in schema.features()


def test_structured_output_lookup_is_provider_scoped():
    llmcapa.register(
        Capability(
            provider="structured-a",
            model_id="same-model",
            supports_json_mode=True,
            supports_json_schema=True,
        )
    )
    llmcapa.register(
        Capability(
            provider="structured-b",
            model_id="same-model",
            supports_json_mode=True,
            supports_json_schema=False,
        )
    )
    assert llmcapa.supports_json_schema("same-model", "structured-a") is True
    assert llmcapa.supports_json_schema("same-model", "structured-b") is False


def test_capability_roundtrip_preserves_json_schema():
    cap = Capability(
        provider="test",
        model_id="schema-roundtrip",
        supports_json_mode=None,
        supports_json_schema=True,
    )
    restored = Capability.from_dict(cap.to_dict())
    assert restored.supports_json_mode is None
    assert restored.supports_json_schema is True
