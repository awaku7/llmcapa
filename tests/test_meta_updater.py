from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import _update_meta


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
