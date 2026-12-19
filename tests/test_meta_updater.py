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
