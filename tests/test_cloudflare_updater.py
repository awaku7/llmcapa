"""Tests for the Cloudflare Workers AI official-docs updater."""

import importlib.util
from pathlib import Path

UPDATER_PATH = (
    Path(__file__).resolve().parents[1] / "scripts" / "_update_cloudflare_workers_ai.py"
)
_SPEC = importlib.util.spec_from_file_location(
    "cloudflare_workers_ai_updater", UPDATER_PATH
)
assert _SPEC is not None and _SPEC.loader is not None
_UPDATER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_UPDATER)


def test_parse_model_index_discovers_ids_from_official_markdown():
    text = """
## Workers AI Models
- [@cf/openai/gpt-oss-20b](https://developers.cloudflare.com/workers-ai/models/gpt-oss-20b/index.md): Reasoning model.
- [@cf/baai/bge-m3](https://developers.cloudflare.com/workers-ai/models/bge-m3/index.md): Embedding model.
"""

    refs = _UPDATER.parse_model_index(text)

    assert [ref["model_id"] for ref in refs] == [
        "@cf/baai/bge-m3",
        "@cf/openai/gpt-oss-20b",
    ]
    assert refs[1]["url"].endswith("/gpt-oss-20b/index.md")


def test_parse_responses_models_uses_official_compatibility_section():
    text = """
### Chat Completions and embeddings
Use `/v1/chat/completions` for text generation.

### Responses API for GPT-OSS
Only [gpt-oss-20b](https://developers.cloudflare.com/workers-ai/models/gpt-oss-20b/)
and [gpt-oss-120b](https://developers.cloudflare.com/workers-ai/models/gpt-oss-120b/)
are supported.

### AI Gateway
Other endpoint details.
"""

    assert _UPDATER.parse_responses_model_slugs(text) == {
        "gpt-oss-20b",
        "gpt-oss-120b",
    }


def test_parse_text_generation_model_uses_explicit_model_page_fields():
    model_id = "@cf/openai/gpt-oss-20b"
    model_ref = {
        "model_id": model_id,
        "url": "https://developers.cloudflare.com/workers-ai/models/gpt-oss-20b/index.md",
        "summary": "Reasoning model",
    }
    page = """---
title: gpt-oss-20b
---
# gpt-oss-20b

Text Generation • OpenAI

`@cf/openai/gpt-oss-20b`

- Cloudflare-hosted
- Batch
- Function calling
- Reasoning

| Model Info | |
| --- | --- |
| Context Window [↗](https://example.test) | 128,000 tokens |
| Function calling [↗](https://example.test) | Yes |
| Reasoning | `low``medium` (default)`high` |
| Unit Pricing | $0.20 per M input tokens, $0.30 per M output tokens |

OpenAI compatible endpoints include `/v1/chat/completions`.

Streaming — Send a request with stream enabled.
"""

    record = _UPDATER.parse_model_page(
        model_ref,
        page,
        responses_model_slugs={"gpt-oss-20b"},
        checked_at="2026-10-06",
    )

    assert record["model_id"] == model_id
    assert record["context_window"] == 128000
    assert record["supports_chat_completion"] is True
    assert record["supports_streaming"] is True
    assert record["supports_function_calling"] is True
    assert record["supports_reasoning"] is True
    assert record["supports_reasoning_effort"] is True
    assert record["supports_responses_api"] is True
    assert record["pricing"] == {
        "input_per_1m": 0.2,
        "output_per_1m": 0.3,
        "currency": "USD",
    }
    assert record["extra"]["cloudflare_task_type"] == "Text Generation"


def test_parse_embedding_and_image_task_types_without_guessing():
    base_ref = "https://developers.cloudflare.com/workers-ai/models/{}/index.md"
    embedding_id = "@cf/baai/bge-m3"
    embedding_page = """---
title: bge-m3
---
# bge-m3

Text Embeddings • BAAI

`@cf/baai/bge-m3`

- Cloudflare-hosted

| Model Info | |
| --- | --- |
| Context Window | 60,000 tokens |
| Unit Pricing | $0.0118 per M input tokens |
"""
    embedding = _UPDATER.parse_model_page(
        {
            "model_id": embedding_id,
            "url": base_ref.format("bge-m3"),
            "summary": "Embedding model",
        },
        embedding_page,
        responses_model_slugs=set(),
        checked_at="2026-10-06",
    )
    assert embedding["output_modalities"] == ["embedding"]
    assert embedding["pricing"]["input_per_1m"] == 0.0118
    assert embedding["supports_chat_completion"] is False

    unknown = _UPDATER.parse_model_page(
        {
            "model_id": "@cf/example/unknown-task",
            "url": base_ref.format("unknown-task"),
            "summary": "Unknown task type",
        },
        "# unknown-task\n\nUnlisted Task • Vendor\n\n`@cf/example/unknown-task`\n",
        responses_model_slugs=set(),
        checked_at="2026-10-06",
    )
    assert unknown["input_modalities"] == []
    assert unknown["output_modalities"] == []
    assert unknown["supports_chat_completion"] is False
    assert unknown["extra"]["cloudflare_task_type"] == "Unlisted Task"


def test_clef_models_keep_decision_metadata_during_official_refresh(monkeypatch):
    base_url = "https://developers.cloudflare.com/workers-ai/models/"
    pages = {
        f"{base_url}{name}/index.md": (
            f"---\\ntitle: {name}\\n---\\n# {name}\\n\\n"
            "Text Generation • Cloudflare\\n\\n"
            f"`@cf/cloudflare/{name}`\\n\\n"
            "- Cloudflare-hosted\\n- Vision\\n\\n"
            "| Model Info | |\\n| --- | --- |\\n"
            "| Context Window | 65,536 tokens |\\n"
            f"| Unit Pricing | ${price:.2f} per M input tokens |\\n"
        ).replace("\\n", "\n")
        for name, price in (("clef", 0.24), ("clef-flash", 0.09))
    }
    index = "\n".join(
        "- [@cf/cloudflare/{name}]({url}): Decision model".format(
            name=name, url=f"{base_url}{name}/index.md"
        )
        for name in ("clef", "clef-flash")
    )

    def offline_fetch(url):
        if url == _UPDATER.MODEL_INDEX_URL:
            return index
        if url == _UPDATER.OPENAI_COMPAT_URL:
            return "### Responses API\nNo Clef models listed.\n"
        return pages[url]

    monkeypatch.setattr(_UPDATER, "_fetch_text", offline_fetch)
    rows = _UPDATER.fetch_catalog()
    assert len(rows) == 2
    assert [row["model_id"] for row in rows] == [
        "@cf/cloudflare/clef",
        "@cf/cloudflare/clef-flash",
    ]
    for row, price in zip(rows, (0.24, 0.09)):
        assert row["output_modalities"] == ["decision"]
        assert row["supports_chat_completion"] is False
        assert row["supports_responses_api"] is False
        assert row["supports_json_mode"] is False
        assert row["pricing"]["input_per_1m"] == price
        assert row["pricing"]["output_per_1m"] == 0.0
        assert row["decision"]["max_questions"] == 64
        assert row["decision"]["question_kinds"] == ["noul", "choice", "score"]
        assert row["decision"]["endpoints"][0].endswith(row["model_id"])
        assert row["extra"]["endpoints"][0]["protocol"] == "systemone-compatible"
        assert "openai_compatible_base_url_template" not in row["extra"]


def test_non_decision_model_keeps_generic_cloudflare_mapping():
    row = {
        "model_id": "@cf/example/text-generation",
        "output_modalities": ["text"],
        "pricing": {"input_per_1m": 1.0, "output_per_1m": 2.0},
    }
    assert _UPDATER.enrich_clef_decision(row) is row
    assert row["output_modalities"] == ["text"]
    assert row["pricing"]["output_per_1m"] == 2.0


def test_clef_refresh_uses_new_published_input_rate_instead_of_static_price():
    record = {
        "model_id": "@cf/cloudflare/clef",
        "pricing": None,
        "output_modalities": ["text"],
        "extra": {
            "official_unit_pricing": "$0.30 per M input tokens",
            "official_catalog_checked_at": "2026-10-08",
            "openai_compatible_base_url_template": "https://unused.example.test",
        },
    }
    updated = _UPDATER.enrich_clef_decision(record)
    assert updated["pricing"] == {
        "input_per_1m": 0.30,
        "output_per_1m": 0.0,
        "currency": "USD",
    }
    assert updated["extra"]["official_unit_pricing"] == "$0.30 per M input tokens"
    assert "openai_compatible_base_url_template" not in updated["extra"]


def test_clef_refresh_does_not_guess_missing_price():
    record = {
        "model_id": "@cf/cloudflare/clef-flash",
        "pricing": None,
        "extra": {},
    }
    assert _UPDATER.enrich_clef_decision(record)["pricing"] is None


def test_parse_published_cached_input_pricing():
    published = (
        "$0.30 per M input tokens, $1.20 per M output tokens, "
        "$0.006 per M cached input tokens"
    )
    assert _UPDATER._parse_pricing(published, "Text Generation") == {
        "input_per_1m": 0.30,
        "output_per_1m": 1.20,
        "cached_input_per_1m": 0.006,
        "currency": "USD",
    }
    without_cache = "$0.20 per M input tokens, $0.30 per M output tokens"
    assert "cached_input_per_1m" not in _UPDATER._parse_pricing(
        without_cache, "Text Generation"
    )


def test_deepseek_cloudflare_cached_rate_is_in_bundled_catalog():
    import json

    catalog = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "llmcapa"
        / "data"
        / "cloudflare-workers-ai.json"
    )
    data = json.loads(catalog.read_text(encoding="utf-8"))
    model = next(
        row
        for row in data["models"]
        if row["model_id"] == "@cf/deepseek-ai/deepseek-v4.1-flash-1017"
    )
    assert model["pricing"]["input_per_1m"] == 0.3
    assert model["pricing"]["output_per_1m"] == 1.2
    assert model["pricing"]["cached_input_per_1m"] == 0.006


def test_parse_clairic_input_only_rate():
    assert _UPDATER._parse_pricing("$0.10 per M input tokens", "Text Generation") == {
        "input_per_1m": 0.1,
        "output_per_1m": 0.0,
        "currency": "USD",
    }


def test_promotional_price_wins_over_struck_through_standard_rate():
    published = (
        "$0.10 per M input tokens ~~$0.24~~ Promo<br>"
        "Promotional price until December 1, 2026, then $0.24 per M input tokens."
    )
    assert _UPDATER._parse_pricing(published, "Text Generation") == {
        "input_per_1m": 0.1,
        "output_per_1m": 0.0,
        "currency": "USD",
    }


def test_clairic_has_pricing_metadata_in_bundled_catalog():
    import json

    catalog = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "llmcapa"
        / "data"
        / "cloudflare-workers-ai.json"
    )
    models = json.loads(catalog.read_text(encoding="utf-8"))["models"]
    model = next(m for m in models if m["model_id"] == "@cf/cloudflare/clairic")
    assert isinstance(model["pricing"], dict)
    assert model["pricing"]["currency"] == "USD"


def test_clairic_normalized_as_rest_only_typed_extraction():
    from llmcapa.models import Capability

    record = {
        "provider": "cloudflare-workers-ai",
        "model_id": "@cf/cloudflare/clairic",
        "context_window": 65536,
        "max_output_tokens": 0,
        "output_modalities": ["text"],
        "pricing": {
            "input_per_1m": 0.1,
            "output_per_1m": 0.0,
            "currency": "USD",
        },
        "extra": {
            "official_unit_pricing": "$0.10 per M input tokens",
            "openai_compatible_base_url_template": "https://invalid.example",
        },
    }
    output = _UPDATER.enrich_clairic_extraction(record)
    assert output["output_modalities"] == ["extraction"]
    assert "openai_compatible_base_url_template" not in output["extra"]
    assert output["extra"]["specialized_task"] == "typed_extraction"
    assert output["extra"]["typed_extraction"]["returns_confidence"] is True
    assert "reference_date" in output["extra"]["typed_extraction"]["request_fields"]
    assert output["extra"]["endpoints"][0]["path"] == ("/ai/run/@cf/cloudflare/clairic")
    assert Capability.from_dict(output).supports("text_output") is False


def test_clairic_bundle_has_typed_extraction_metadata():
    import json

    catalog = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "llmcapa"
        / "data"
        / "cloudflare-workers-ai.json"
    )
    models = json.loads(catalog.read_text(encoding="utf-8"))["models"]
    clairic = next(m for m in models if m["model_id"] == "@cf/cloudflare/clairic")
    assert clairic["output_modalities"] == ["extraction"]
    assert isinstance(clairic["pricing"], dict)
    endpoint = clairic["extra"]["endpoints"][0]
    if isinstance(endpoint, int):
        from llmcapa._masters import ENDPOINTS

        endpoint = ENDPOINTS[endpoint]
    assert endpoint["protocol"] == "workers-ai-rest"
    assert "reference_date" in clairic["extra"]["typed_extraction"]["request_fields"]
    assert "openai_compatible_base_url_template" not in clairic["extra"]


def test_official_markdown_copy_badges_and_linked_feature_table():
    """Model ID Copy and linked labels must preserve documented capabilities."""
    bt = chr(96)
    model_id = "@cf/google/gemma-4-26b-a4b-it"
    ref = {
        "model_id": model_id,
        "url": "https://developers.cloudflare.com/workers-ai/models/gemma-4-26b-a4b-it/index.md",
        "summary": "Model",
    }
    for suffix in (" Copy", ""):
        text = (
            "# gemma-4-26b-a4b-it\n\n"
            "Text Generation • Google\n\n"
            "Model ID\n\n"
            f"{bt}{model_id}{bt}{suffix}\n\n"
            "- Cloudflare-hosted\n- Batch\n- Function calling\n"
            "- Reasoning\n- Vision\n- Zero data retention\n\n"
            "| Model Info | |\n| --- | --- |\n"
            "| Function calling [↗](https://example.test) | Yes |\n"
            "| Vision | Yes |\n"
            "| Context Window [↗](https://example.test) | 256,000 tokens |\n"
            "The OpenAI compatible endpoint is /v1/chat/completions.\n"
        )
        row = _UPDATER.parse_model_page(
            ref, text, responses_model_slugs=set(), checked_at="2026-11-07"
        )
        assert row["supports_function_calling"] is True
        assert row["supports_vision"] is True
        assert row["supports_reasoning"] is True
        assert row["input_modalities"] == ["text", "image"]
        assert row["context_window"] == 256_000
        assert row["extra"]["cloudflare_tags"] == [
            "Cloudflare-hosted",
            "Batch",
            "Function calling",
            "Reasoning",
            "Vision",
            "Zero data retention",
        ]


def test_missing_model_id_fails_instead_of_silently_dropping_capabilities():
    import pytest

    with pytest.raises(ValueError, match="Model ID not found"):
        _UPDATER.parse_model_page(
            {
                "model_id": "@cf/example/model",
                "url": "https://developers.cloudflare.com/workers-ai/models/model/index.md",
            },
            "# model\n\nText Generation • Example\n\n- Function calling\n- Vision\n",
            responses_model_slugs=set(),
            checked_at="2026-11-07",
        )


def test_bundled_cloudflare_preserves_documented_capability_badges():
    import json

    path = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "llmcapa"
        / "data"
        / "cloudflare-workers-ai.json"
    )
    records = json.loads(path.read_text(encoding="utf-8"))["models"]
    by_id = {model["model_id"]: model for model in records}
    assert all(model["extra"]["cloudflare_tags"] for model in records)
    for model_id in (
        "@cf/zai-org/glm-5.3",
        "@cf/deepseek-ai/deepseek-v4.1-flash-1017",
        "@cf/google/gemma-4-26b-a4b-it",
    ):
        assert by_id[model_id]["supports_function_calling"] is True
        assert "Function calling" in by_id[model_id]["extra"]["cloudflare_tags"]
    for model_id in (
        "@cf/cloudflare/clairic",
        "@cf/deepseek-ai/deepseek-v4.1-flash-1017",
        "@cf/google/gemma-4-26b-a4b-it",
    ):
        assert by_id[model_id]["supports_vision"] is True
        assert "Vision" in by_id[model_id]["extra"]["cloudflare_tags"]
        assert "image" in by_id[model_id]["input_modalities"]
    # The refreshed official listing retired several previously listed models;
    # surviving models must retain their source-documented badges.
    assert sum(bool(row["supports_function_calling"]) for row in records) >= 16
    assert sum(bool(row["supports_vision"]) for row in records) >= 16
