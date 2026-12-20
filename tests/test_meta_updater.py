from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import _update_meta


def test_retired_muse_spark_contributor_variants_are_marked_deprecated() -> None:
    reasoning = {"values": [], "max_models": set(), "max_excluded": set()}
    for model_id in (
        "muse-spark-1.2-contributor",
        "muse-spark-1.3-contributor",
    ):
        row = _update_meta.spark_row(
            model_id=model_id,
            display=model_id,
            tier="contributor",
            table={},
            reasoning=reasoning,
        )
        assert row["deprecated"] is True

    active = _update_meta.spark_row(
        model_id="muse-spark-1.3",
        display="Muse Spark 1.3",
        tier="standard",
        table={},
        reasoning=reasoning,
    )
    assert active["deprecated"] is False


def test_meta_parser_handles_current_models_page_prose() -> None:
    text = (
        "Muse Wonder takes text, image, video, audio, and PDF input, returns text, "
        "has a 1,048,576-token context window. Model: muse-wonder-1.0. "
        "Muse Spark comes in versions. All take text, image, video, audio, and PDF "
        "input, return text, and have a 1,048,576-token context window. "
        "Muse Spark 1.3 (muse-spark-1.3) muse-spark-1.3-contributor "
        "muse-spark-1.2 muse-spark-1.2-contributor muse-spark-1.1"
    )

    models = _update_meta.parse_models_page(text)

    assert models["muse-wonder-1.0"]["context"] == 1_048_576
    assert models["muse-wonder-1.0"]["input"] == "Text, image, video, audio, and PDF"
    assert models["muse-spark-1.3"]["context"] == 1_048_576
    assert models["muse-spark-1.3-contributor"]["context"] == 1_048_576


def test_meta_pricing_parser_handles_current_per_mode_tables() -> None:
    text = (
        "Model pricing Muse Wonder Model: muse-wonder-1.0. "
        "Usage Standard mode (per 1M tokens) Contributor mode (per 1M tokens) "
        "Cached input $0.20 Not available Input $4.00 Not available "
        "Output $20.00 Not available Muse Spark Models: muse-spark-1.3 "
        "Usage Standard mode (per 1M tokens) Contributor mode (per 1M tokens) "
        "Cached input $0.15 $0.002 Input $1.25 $0.10 Output $4.25 $0.20 "
        "Token pricing notes"
    )

    prices = _update_meta.parse_pricing(text)

    assert prices["wonder"] == {
        "cached_input": 0.20,
        "input": 4.0,
        "output": 20.0,
    }
    assert prices["standard"] == {
        "cached_input": 0.15,
        "input": 1.25,
        "output": 4.25,
    }
    assert prices["contributor"] == {
        "cached_input": 0.002,
        "input": 0.10,
        "output": 0.20,
    }


REASONING_PAGE = """
Muse Wonder, Muse Spark, and Muse Ember are reasoning models: they
generate internal reasoning tokens before visible output, and you control
how much with reasoning_effort.
Set reasoning_effort to choose depth:
Value Behavior
"none" Disables reasoning. Not supported by Muse Wonder, Muse Spark, or
Muse Ember: returns HTTP 400.
"minimal" Shortest reasoning pass.
"low" Light reasoning.
"medium" Moderate depth.
"high" Deep reasoning.
"xhigh" Deeper reasoning.
"max" Extended reasoning beyond "xhigh". Supported by muse-wonder-1.0,
muse-spark-1.3, and muse-ember-1.0; not available with
muse-spark-1.3-contributor.
Higher effort means more reasoning — and more reasoning tokens, latency,
and cost.
"""


def test_meta_reasoning_efforts_are_derived_from_docs() -> None:
    reasoning = _update_meta.parse_reasoning_efforts(REASONING_PAGE)
    assert reasoning["values"] == ["minimal", "low", "medium", "high", "xhigh"]
    assert reasoning["max_models"] == {
        "muse-wonder-1.0",
        "muse-spark-1.3",
        "muse-ember-1.0",
    }
    assert reasoning["max_excluded"] == {"muse-spark-1.3-contributor"}

    base = ["minimal", "low", "medium", "high", "xhigh"]
    assert _update_meta.reasoning_effort_values(reasoning, "muse-spark-1.3") == (
        base + ["max"]
    )
    assert _update_meta.reasoning_effort_values(reasoning, "muse-wonder-1.0") == (
        base + ["max"]
    )
    assert (
        _update_meta.reasoning_effort_values(reasoning, "muse-spark-1.3-contributor")
        == base
    )
    assert _update_meta.reasoning_effort_values(reasoning, "muse-spark-1.1") == base


def test_meta_reasoning_parser_fails_closed_without_the_table() -> None:
    import pytest

    with pytest.raises(ValueError, match="reasoning_effort"):
        _update_meta.parse_reasoning_efforts("no effort documentation here")


PRODUCT_PAGE = """Models and pricing
Model
Context window
Input (Mtok)
Cached input (Mtok)
Output (Mtok)
muse-wonder-1.0
Available in Model API and Muse Code.
1M
$4.00
$0.20
$20.00
muse-wonder-full-1.0
Available by subscription in Muse Code. Sign up now.
1M
-
-
-
muse-spark-1.3
Not used to improve our products.
1M
$1.25
$0.15
$4.25
muse-ember-1.1
1M
$0.07
$0.002
$0.35
muse-ember-1.0
<200k context
1M
$0.10
$0.004
$0.50
muse-ember-1.0
>200k context
1M
$0.30
$0.012
$1.50
"""


def test_meta_product_page_roster_and_pricing_are_derived() -> None:
    entries = _update_meta.parse_product_page(PRODUCT_PAGE)

    assert set(entries) == {
        "muse-wonder-1.0",
        "muse-wonder-full-1.0",
        "muse-spark-1.3",
        "muse-ember-1.1",
        "muse-ember-1.0",
    }
    wonder = entries["muse-wonder-1.0"]
    assert (wonder["input"], wonder["cached_input"], wonder["output"]) == (
        4.0,
        0.2,
        20.0,
    )
    assert wonder["context"] == 1_000_000
    full = entries["muse-wonder-full-1.0"]
    assert full["input"] is None and full["output"] is None
    ember = entries["muse-ember-1.0"]
    assert ember["input"] == 0.10
    assert ember["long_context"]["input"] == 0.30
    assert ember["long_context"]["output"] == 1.50


def test_meta_product_page_parser_splits_playwright_tab_cells() -> None:
    text = (
        "Models and pricing\n"
        "Model\tContext window\tInput (Mtok)\tCached input (Mtok)\tOutput (Mtok)\n"
        "muse-wonder-1.0\n"
        "Available in Model API and Muse Code.\n"
        "\t1M\t$4.00\t$0.20\t$20.00\n"
        "muse-spark-1.3\n"
        "Not used to improve our products.\n"
        "\t1M\t$1.25\t$0.15\t$4.25\n"
    )

    entries = _update_meta.parse_product_page(text)

    assert set(entries) == {"muse-wonder-1.0", "muse-spark-1.3"}
    assert entries["muse-wonder-1.0"]["input"] == 4.0
    assert entries["muse-spark-1.3"]["output"] == 4.25


def test_meta_product_page_parser_fails_closed() -> None:
    import pytest

    with pytest.raises(ValueError):
        _update_meta.parse_product_page("no table here")
    with pytest.raises(ValueError):
        _update_meta.parse_product_page(
            "Models and pricing\nmuse-spark-1.3\n1M\n$1.25\n"
        )


def test_meta_product_page_ignores_non_token_hourly_price_rows() -> None:
    text = """Models and pricing
muse-spark-1.3
1M
$1.25
$0.15
$4.25
muse-voice-transcribe-1.0
$3.00
$0.18
"""
    entries = _update_meta.parse_product_page(text)
    assert set(entries) == {"muse-spark-1.3"}


def test_meta_product_display_names() -> None:
    assert (
        _update_meta._product_display_name("muse-wonder-full-1.0")
        == "Meta: Muse Wonder Full 1.0"
    )
    assert (
        _update_meta._product_display_name("muse-spark-1.3-contributor")
        == "Meta: Muse Spark 1.3 Contributor"
    )
    assert (
        _update_meta._product_display_name("muse-ember-1.1") == "Meta: Muse Ember 1.1"
    )


def test_meta_catalog_carries_the_product_page_roster() -> None:
    import json

    payload = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "meta.json").read_text(encoding="utf-8")
    )
    by_id = {model["model_id"]: model for model in payload["models"]}
    for model_id in (
        "muse-wonder-full-1.0",
        "muse-ember-1.1",
        "muse-ember-1.0",
    ):
        assert model_id in by_id
    assert "pricing" not in by_id["muse-wonder-full-1.0"]
    assert by_id["muse-ember-1.1"]["pricing"]["input_per_1m"] == 0.07
    assert (
        by_id["muse-ember-1.0"]["extra"]["pricing_over_200k_context"]["input_per_1m"]
        == 0.30
    )
    assert by_id["muse-spark-1.1"]["pricing"]["input_per_1m"] == 1.25
    assert "muse-spark-1.2-contributor" not in by_id
    assert "muse-spark-1.3-contributor" not in by_id


TOOL_CALLING_PAGE = """
Tool calling
This page covers developer-defined tools: functions you describe in
tools and execute in your own code. The API also offers two built-in
tools that run server-side: web_search (see search grounding) and
tool_search, which loads your tools on demand.
Turn it on with two changes:
1. Add {"type": "tool_search"} to your tools array.
2. Mark each tool you want to defer with defer_loading: true.
"""


def test_meta_tool_search_parser_requires_both_markers() -> None:
    assert _update_meta.parse_tool_search(TOOL_CALLING_PAGE) is True
    assert _update_meta.parse_tool_search("tool_search only") is False
    assert _update_meta.parse_tool_search("defer_loading only") is False
    assert _update_meta.parse_tool_search("no mention at all") is False


def test_meta_tool_search_support_follows_the_documented_rule() -> None:
    def row(**overrides):
        base = {
            "provider": "meta",
            "supports_function_calling": True,
            "extra": {"endpoints": [{"base_url": _update_meta.BASE_URL}]},
        }
        base.update(overrides)
        return base

    # Model API model that supports tool calling: supported.
    assert _update_meta.meta_tool_search_support(row(), True) is True
    # Nothing is derived when the docs page does not document the tool.
    assert _update_meta.meta_tool_search_support(row(), False) is None
    # No Model API endpoint (open-weight Muse Glimmer, subscription-only
    # Muse Wonder Full): unknown.
    assert _update_meta.meta_tool_search_support(row(extra={}), True) is None
    assert (
        _update_meta.meta_tool_search_support(row(extra={"endpoints": []}), True)
        is None
    )
    # Endpoint but no function calling (Muse Image, Muse Voice
    # Transcribe): unknown.
    assert (
        _update_meta.meta_tool_search_support(
            row(supports_function_calling=False), True
        )
        is None
    )


def test_meta_tool_search_profile_is_master_data() -> None:
    from llmcapa._masters import tool_search_profile

    profile = tool_search_profile("meta")
    assert profile is not None
    assert profile.execution == ("server", "client")
    assert profile.deferred_scope == "schema"
    assert profile.api_surfaces == ("responses", "messages")


def test_meta_catalog_tool_search_matches_the_updater_rule() -> None:
    import json

    payload = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "meta.json").read_text(encoding="utf-8")
    )
    for model in payload["models"]:
        # Records carry only the flag; the detail profile is master data.
        assert "tool_search" not in model
        expected = _update_meta.meta_tool_search_support(model, True)
        assert model.get("supports_tool_search") == expected, model["model_id"]


GLIMMER_DOCS_PAGE = (
    "Muse Glimmer\n"
    "Muse Glimmer is Meta's open-weight multimodal model line for agentic "
    "and coding work on your own hardware.\n"
    "Muse Glimmer comes in two versions. Both stay available to download:\n"
    "Muse Glimmer 1.5: the latest version, distilled from Muse Wonder. "
    "It adds video input, a 1,048,576-token context window, "
    "quantization-aware NVFP4 and INT4 checkpoints, and the Muse Spark "
    "Open chat format. Recommended for new work.\n"
    "Muse Glimmer 1.0: the first version, distilled from Muse Spark, "
    "with text and image input.\n"
    "\tMuse Glimmer 1.5\tMuse Glimmer 1.0\n"
    "Parameters\t30B, dense\t30B, dense\n"
    "Input\tText, images, and video\tText and images\n"
    "Output\tText\tText\n"
    "Context window\t1,048,576 tokens\t"
    "128K tokens by default; longer contexts supported\n"
    "Chat format\tThe Muse Spark Open format: named reasoning effort "
    "levels, commentary messages, and parallel tool calls\t"
    "The Muse Glimmer 1.0 template, with a reasoning strength setting\n"
    "Checkpoints\tBF16, NVFP4, GGUF, and packed INT4, with one DFlash2 "
    "draft model per checkpoint\tBF16, GGUF K-quants, and prebuilt "
    "ExecuTorch exports, with a DFlash draft model\n"
    "Hugging Face\tMuse Glimmer 1.x collection\t"
    "meta-models/Muse-Glimmer-30B and related repositories\n"
    "Muse Glimmer weights are released under the Apache License 2.0.\n"
)

GLIMMER_DOCS_PAGE_LINES = """Muse Glimmer
Muse Glimmer 1.5
Muse Glimmer 1.0
Parameters
30B, dense
30B, dense
Input
Text, images, and video
Text and images
Output
Text
Text
Context window
1,048,576 tokens
128K tokens by default; longer contexts supported
"""

GLIMMER_GET_MODEL_PAGE = """Get the model
Download Muse Glimmer 1.5 from Meta or Hugging Face.
BF16: meta-models/Muse-Glimmer-1.5-30B
NVFP4: meta-models/Muse-Glimmer-1.5-30B-NVFP4
GGUF: meta-models/Muse-Glimmer-1.5-30B-GGUF
INT4, packed: meta-models/Muse-Glimmer-1.5-30B-INT4
DFlash2 draft model for BF16: meta-models/Muse-Glimmer-1.5-30B-DFlash2
Download Muse Glimmer 1.0 from Meta or Hugging Face.
BF16: meta-models/Muse-Glimmer-30B
GGUF: meta-models/Muse-Glimmer-30B-GGUF
"""

GLIMMER_PROMPTING_PAGE = (
    "Prompting guide\n"
    "Muse Glimmer 1.5 and Muse Glimmer 1.0 use different chat formats, "
    "so prompts written for one version don't carry over to the other.\n"
    "Write requests that get the most out of Muse Glimmer 1.5: how a "
    "conversation is structured, how to write a system prompt, how to "
    "set reasoning effort, how to call tools, and how to send images "
    "and video.\n"
    "Muse Glimmer 1.5 always reasons before it answers. Set how much "
    "with reasoning_effort on the request:\n"
    "reasoning_effort\tReasoning strength\n"
    "low\t8\n"
    "medium\t32\n"
    "high\t256\n"
    "xhigh (default)\t512\n"
    "reasoning_effort takes only these four values, and a request with "
    "any other value, such as none or max, is rejected.\n"
    "The rendered system message contains, in this order: the default "
    "lines, the knowledge cutoff (2026-02-28), and the current date.\n"
    "Knowledge cutoff: 2026-02-28.\n"
    "Current date: [today's date].\n"
    "Muse Glimmer 1.0\n"
    "Control how much the model reasons with the reasoning_strength "
    "template argument (xhigh, high, medium, or low; defaults to high).\n"
)


def test_meta_glimmer_version_table_is_the_roster() -> None:
    versions = _update_meta.parse_glimmer_versions(GLIMMER_DOCS_PAGE)

    assert list(versions) == ["1.5", "1.0"]
    assert versions["1.5"]["Input"] == "Text, images, and video"
    assert versions["1.5"]["Context window"] == "1,048,576 tokens"
    assert versions["1.0"]["Input"] == "Text and images"
    assert versions["1.0"]["Context window"] == (
        "128K tokens by default; longer contexts supported"
    )


def test_meta_glimmer_version_table_accepts_one_cell_per_line() -> None:
    tabbed = _update_meta.parse_glimmer_versions(GLIMMER_DOCS_PAGE)
    lined = _update_meta.parse_glimmer_versions(GLIMMER_DOCS_PAGE_LINES)

    assert lined == {
        version: {label: tabbed[version][label] for label in lined[version]}
        for version in tabbed
    }


def test_meta_glimmer_version_table_fails_closed() -> None:
    import pytest

    with pytest.raises(ValueError, match="version table"):
        _update_meta.parse_glimmer_versions("no table here")


def test_meta_glimmer_prompting_attributes_facts_per_version() -> None:
    prompting = _update_meta.parse_glimmer_prompting(GLIMMER_PROMPTING_PAGE)

    # Only 1.5 documents a reasoning_effort parameter table and an ISO
    # knowledge cutoff; 1.0 controls reasoning through the chat template
    # (reasoning_strength) and gets neither.
    assert prompting == {
        "1.5": {
            "reasoning_effort_values": ["low", "medium", "high", "xhigh"],
            "knowledge_cutoff": "2026-02-28",
        }
    }


def test_meta_glimmer_retirement_requires_an_explicit_statement() -> None:
    assert _update_meta.parse_glimmer_retired(GLIMMER_DOCS_PAGE) == set()

    retired_text = (
        GLIMMER_DOCS_PAGE + "\nMuse Glimmer 1.0 is deprecated and will be removed from "
        "the download page.\n"
    )
    assert _update_meta.parse_glimmer_retired(retired_text) == {"1.0"}

    rows = _update_meta.build_glimmer_rows(
        _update_meta.parse_glimmer_versions(GLIMMER_DOCS_PAGE),
        _update_meta.parse_glimmer_repos(GLIMMER_GET_MODEL_PAGE),
        {"1.0"},
        {},
    )
    by_id = {row["model_id"]: row for row in rows}
    assert by_id["muse-glimmer-30b"]["deprecated"] is True
    assert by_id["muse-glimmer-1.5-30b"]["deprecated"] is False


def test_meta_glimmer_base_repo_ambiguity_fails_closed() -> None:
    import pytest

    with pytest.raises(ValueError, match="repository"):
        _update_meta.glimmer_base_repos({"1.0": {}, "2.0": {}}, ["Muse-Glimmer-30B"])


def test_meta_glimmer_rows_built_from_docs() -> None:
    import _metadata_loader

    rows = _update_meta.build_glimmer_rows(
        _update_meta.parse_glimmer_versions(GLIMMER_DOCS_PAGE),
        _update_meta.parse_glimmer_repos(GLIMMER_GET_MODEL_PAGE),
        _update_meta.parse_glimmer_retired(GLIMMER_DOCS_PAGE),
        _update_meta.parse_glimmer_prompting(GLIMMER_PROMPTING_PAGE),
    )
    by_id = {row["model_id"]: row for row in rows}
    assert set(by_id) == {"muse-glimmer-30b", "muse-glimmer-1.5-30b"}

    new = by_id["muse-glimmer-1.5-30b"]
    assert new["display_name"] == "Meta: Muse Glimmer 1.5 30B"
    assert new["context_window"] == 1_048_576
    assert new["input_modalities"] == ["text", "image", "video"]
    assert new["output_modalities"] == ["text"]
    assert new["supports_reasoning_effort"] is True
    assert new["reasoning_effort_values"] == ["low", "medium", "high", "xhigh"]
    assert new["knowledge_cutoff"] == "2026-02-28"
    assert new["deprecated"] is False
    assert new["extra"]["source"] == _update_meta.OFFICIAL_GLIMMER_DOCS
    assert new["extra"]["params"] == "30B"

    # The 1.0 row the new builder produces is the record already in the
    # catalog, once the cited context-window override is applied.
    legacy = by_id["muse-glimmer-30b"]
    _metadata_loader.apply_context_window_overrides([legacy])
    import json

    payload = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "meta.json").read_text(encoding="utf-8")
    )
    current = {m["model_id"]: m for m in payload["models"]}["muse-glimmer-30b"]
    assert legacy == current


def test_meta_glimmer_unlisted_version_is_retired_not_dropped() -> None:
    existing = [
        {"model_id": "muse-glimmer-30b", "deprecated": False},
        {"model_id": "muse-glimmer-1.5-30b", "deprecated": False},
        {"model_id": "muse-spark-1.3", "deprecated": False},
    ]
    complete = [
        {"model_id": "muse-glimmer-30b"},
        {"model_id": "muse-glimmer-1.5-30b"},
    ]
    # Every roster version regenerated: nothing is retired, and the
    # record outside the roster-derived families is out of scope.
    models = [dict(row) for row in complete]
    assert _update_meta.retire_unlisted_records(models, existing) == []
    assert models == complete

    # A version the roster stops listing is carried forward marked
    # deprecated (the catalog's retirement record), not dropped, and
    # the refresh pipeline drops exactly that carried row.
    import refresh_catalogs as refresh

    models = [dict(row) for row in complete[:1]]
    assert _update_meta.retire_unlisted_records(models, existing) == [
        "muse-glimmer-1.5-30b"
    ]
    carried = {row["model_id"]: row for row in models}
    assert carried["muse-glimmer-1.5-30b"]["deprecated"] is True
    assert "muse-spark-1.3" not in carried
    catalog = {"models": models}
    assert refresh.drop_deprecated_models(catalog) == ["muse-glimmer-1.5-30b"]
    assert [row["model_id"] for row in catalog["models"]] == ["muse-glimmer-30b"]


def test_meta_unlisted_voice_and_image_records_are_retired() -> None:
    existing = [
        {"model_id": "muse-voice-transcribe-1.0", "deprecated": False},
        {"model_id": "muse-image-1.0", "deprecated": False},
        {"model_id": "muse-image-2.0", "deprecated": False},
    ]
    models = [dict(row) for row in existing]
    assert _update_meta.retire_unlisted_records(models, existing) == []
    assert all(row["deprecated"] is False for row in models)

    models = [dict(row) for row in existing[1:]]
    assert _update_meta.retire_unlisted_records(models, existing) == [
        "muse-voice-transcribe-1.0"
    ]
    models = [dict(row) for row in existing[:2]]
    assert _update_meta.retire_unlisted_records(models, existing) == ["muse-image-2.0"]


def test_meta_unlisted_record_already_deprecated_is_carried_not_re_reported() -> None:
    # A record a standalone run already marked deprecated stays in the
    # output so the refresh can drop and tombstone it; it is not
    # reported as newly retired a second time.
    existing = [{"model_id": "muse-image-1.0", "deprecated": True}]
    models: list[dict] = []
    assert _update_meta.retire_unlisted_records(models, existing) == []
    assert models == [{"model_id": "muse-image-1.0", "deprecated": True}]


def test_meta_catalog_carries_glimmer_versions() -> None:
    import json

    payload = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "meta.json").read_text(encoding="utf-8")
    )
    by_id = {model["model_id"]: model for model in payload["models"]}
    glimmer = by_id["muse-glimmer-1.5-30b"]
    assert glimmer["provider"] == "meta"
    assert glimmer["display_name"] == "Meta: Muse Glimmer 1.5 30B"
    assert glimmer["context_window"] == 1_048_576
    assert glimmer["input_modalities"] == ["text", "image", "video"]
    assert glimmer["supports_reasoning_effort"] is True
    assert glimmer["reasoning_effort_values"] == [
        "low",
        "medium",
        "high",
        "xhigh",
    ]
    assert glimmer["knowledge_cutoff"] == "2026-02-28"
    assert glimmer["deprecated"] is False


SPECIALTY_PRICING_PAGE = """Pricing and rate limits
This page covers pay-as-you-go: Model API bills the reasoning models
per token, image generation per image, Muse Voice Transcribe by the
hour of audio processed, with no minimums or upfront commitment.
Muse Voice Transcribe
Muse Voice Transcribe is billed by audio processed, metered in whole
seconds.
Usage Price
Audio processed $0.18 per hour
Streaming and non-streaming transcription are priced the same.
Muse Image
Model Usage Price
muse-image-2.0 Generated image $0.01 per image
muse-image-1.0 Generated image $0.01 per image
Muse Image 2 is billed per image returned, at the same rate as
Muse Image 1.
Rate limits
Model Requests per minute (RPM) Tokens per minute (TPM) Other limits
muse-voice-transcribe-1.0 None None 256 concurrent streams; 16,000
streams per hour
muse-image-1.0 150 None
"""

IMAGE_GENERATION_PAGE = """Image generation with Muse Image
Muse Image generates and edits images from a conversation. Send text
and reference images to muse-image-1.0 and get an image back.
"""

MUSE_IMAGE_PAGE = """Image generation with Muse Image
Muse Image 2 is Meta's most capable image generation model. It
generates and edits images from text and up to 10 input images.
Model ID: muse-image-2.0.
Everything on this page is about Muse Image 2 (muse-image-2.0),
except the Muse Image 1 section at the end, which covers the earlier
model, muse-image-1.0.
"""


def test_meta_voice_transcribe_is_derived_from_the_pricing_page() -> None:
    entries = _update_meta.parse_voice_transcribe(SPECIALTY_PRICING_PAGE)

    assert entries == [
        {"model_id": "muse-voice-transcribe-1.0", "price_per_hour": 0.18}
    ]
    row = _update_meta.voice_transcribe_row(
        entries[0], retired=False, aliases=["muse-voice-transcribe"]
    )
    assert row["display_name"] == "Meta: Muse Voice Transcribe 1.0"
    assert row["extra"]["price_per_hour"] == 0.18
    assert row["extra"]["unit"] == "hour"
    assert row["aliases"] == ["muse-voice-transcribe"]
    assert row["deprecated"] is False


def test_meta_voice_transcribe_never_defaults_the_price() -> None:
    # The model is listed but the rate statement is gone: the record is
    # still derived, with the price left unset instead of defaulted.
    text = SPECIALTY_PRICING_PAGE.replace("Audio processed $0.18 per hour\n", "")
    entries = _update_meta.parse_voice_transcribe(text)
    assert entries == [
        {"model_id": "muse-voice-transcribe-1.0", "price_per_hour": None}
    ]
    row = _update_meta.voice_transcribe_row(entries[0], retired=False, aliases=[])
    assert "price_per_hour" not in row["extra"]

    # The model is not listed at all: no record is derived, and an
    # empty roster is a parse failure in build(), so the refresh fails
    # instead of retiring the whole family on an unreadable page.
    assert _update_meta.parse_voice_transcribe("no models here") == []


def test_meta_image_roster_and_prices_are_derived() -> None:
    ids = _update_meta.parse_image_model_ids(IMAGE_GENERATION_PAGE, MUSE_IMAGE_PAGE)
    assert ids == ["muse-image-1.0", "muse-image-2.0"]

    prices = _update_meta.parse_image_prices(SPECIALTY_PRICING_PAGE)
    assert prices == {"muse-image-2.0": 0.01, "muse-image-1.0": 0.01}

    capability = {"supports_streaming": True, "max_outputs": 3}
    subject = _update_meta.image_row(
        "muse-image-1.0", capability, prices["muse-image-1.0"], retired=False
    )
    assert subject["image"]["max_outputs"] == 3
    assert subject["supports_streaming"] is True
    assert subject["supports_reasoning"] is True
    assert subject["extra"]["price_per_image"] == 0.01

    other = _update_meta.image_row(
        "muse-image-2.0", None, prices["muse-image-2.0"], retired=False
    )
    assert other["display_name"] == "Meta: Muse Image 2.0"
    assert other["image"] == {
        "generation": True,
        "editing": True,
        "accepts_text_prompt": True,
        "accepts_image_input": True,
    }
    assert other["supports_streaming"] is False
    assert other["supports_reasoning"] is False
    assert other["extra"]["price_per_image"] == 0.01

    # A model the pricing table does not price keeps the price unset.
    unpriced = _update_meta.image_row("muse-image-2.0", None, None, retired=False)
    assert "price_per_image" not in unpriced["extra"]


def test_meta_image_prices_never_cross_into_the_next_models_row() -> None:
    # Different per-model prices: each model keeps its own.
    text = "muse-image-1.0 $0.02 per image muse-image-2.0 $0.01 per image"
    assert _update_meta.parse_image_prices(text) == {
        "muse-image-1.0": 0.02,
        "muse-image-2.0": 0.01,
    }

    # A model whose row carries no price must not inherit the next
    # model's price.
    text = "muse-image-1.0 muse-image-2.0 $0.01 per image"
    assert _update_meta.parse_image_prices(text) == {"muse-image-2.0": 0.01}


def test_meta_image_roster_requires_both_docs_pages() -> None:
    import pytest

    ids = _update_meta.image_roster(200, IMAGE_GENERATION_PAGE, 200, MUSE_IMAGE_PAGE)
    assert ids == ["muse-image-1.0", "muse-image-2.0"]

    # One page failing to render must stop the refresh, not retire the
    # models that page alone names.
    with pytest.raises(RuntimeError):
        _update_meta.image_roster(200, IMAGE_GENERATION_PAGE, None, "")
    with pytest.raises(RuntimeError):
        _update_meta.image_roster(404, "", 200, MUSE_IMAGE_PAGE)
    with pytest.raises(RuntimeError):
        _update_meta.image_roster(200, "no models here", 200, MUSE_IMAGE_PAGE)


def test_meta_image_retirement_requires_an_explicit_statement() -> None:
    assert (
        _update_meta._image_retired(
            "muse-image-1.0", SPECIALTY_PRICING_PAGE, MUSE_IMAGE_PAGE
        )
        is False
    )
    assert (
        _update_meta._image_retired(
            "muse-image-1.0", "Muse Image 1 is retired and no longer offered."
        )
        is True
    )
    # One version's retirement never marks its sibling.
    assert (
        _update_meta._image_retired("muse-image-2.0", "muse-image-1.0 is deprecated.")
        is False
    )
    assert (
        _update_meta._voice_retired(
            "muse-voice-transcribe-1.0",
            "Muse Voice Transcribe 1.0 is deprecated.",
        )
        is True
    )
    assert (
        _update_meta._voice_retired("muse-voice-transcribe-1.0", SPECIALTY_PRICING_PAGE)
        is False
    )


def test_meta_catalog_carries_voice_and_image_records() -> None:
    import json

    import llmcapa

    payload = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "meta.json").read_text(encoding="utf-8")
    )
    by_id = {model["model_id"]: model for model in payload["models"]}

    voice = by_id["muse-voice-transcribe-1.0"]
    assert voice["display_name"] == "Meta: Muse Voice Transcribe 1.0"
    assert voice["extra"]["price_per_hour"] == 0.18
    assert voice["aliases"] == ["muse-voice-transcribe"]
    assert "muse-voice-transcribe" not in by_id
    # The pre-version ID keeps resolving through the alias.
    resolved = llmcapa.get("muse-voice-transcribe", provider="meta")
    assert resolved.model_id == "muse-voice-transcribe-1.0"

    image2 = by_id["muse-image-2.0"]
    assert image2["display_name"] == "Meta: Muse Image 2.0"
    assert image2["extra"]["price_per_image"] == 0.01
    assert image2["image"]["generation"] is True
    assert image2["deprecated"] is False

    image1 = by_id["muse-image-1.0"]
    assert image1["extra"]["price_per_image"] == 0.01
    assert image1["image"]["endpoints"]["responses_image_tool"] is True
