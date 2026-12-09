"""Server-side compaction capability: model fields and derivations.

Anthropic publishes per-model support in the frontmatter of its two
compaction pages (threshold and on-demand lists differ). AWS publishes
the Bedrock threshold list as a table. OpenAI, Azure OpenAI and xAI
document the mechanism without a per-model scope, so their updaters
apply the provider-level rule the owner chose on 2026-12-09.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import _update_amazon
import _update_anthropic
import _update_azure_foundry
import _update_openai
import _update_xai

from llmcapa.models import Capability, Feature

THRESHOLD_PAGE = """\
---
title: Compaction at a token threshold
featureMetadata:
  status: beta
  betaHeader: compact-2026-01-12
  supportedModels:
    - claude-opus-4-6
    - claude-haiku-4-5-20251001
  supportedPlatforms:
    Claude API: beta
---

Body.
"""

ON_DEMAND_PAGE = """\
---
title: Compaction on demand
featureMetadata:
  status: beta
  betaHeader: compact-2026-09-04
  supportedModels:
    - claude-opus-4-6
  supportedPlatforms:
    Claude API: beta
---

Body.
"""

BEDROCK_PAGE = """\
# Compaction

The `compact-2026-01-12` mechanism is supported on the following models:

| Model | Model ID |
| --- | --- |
| Claude Opus 4.6 | `anthropic.claude-opus-4-6-v1` |
| Claude Haiku 5.5 | `anthropic.claude-haiku-5-5` |

## How compaction works

Example code mentions `anthropic.claude-sonnet-4-6` inline.
"""


def test_capability_fields_default_to_unknown_and_stay_out_of_json():
    cap = Capability(provider="x", model_id="m")
    assert cap.supports_server_compaction is None
    assert cap.server_compaction_forms is None
    assert cap.supports("server_compaction") is None
    data = cap.to_dict()
    assert "supports_server_compaction" not in data
    assert "server_compaction_forms" not in data


def test_capability_fields_round_trip():
    cap = Capability(
        provider="x",
        model_id="m",
        supports_server_compaction=True,
        server_compaction_forms=["threshold", "on_demand"],
    )
    assert cap.supports("server_compaction") is True
    assert cap.supports(Feature.LLMC_FEAT_SERVER_COMPACTION) is True
    data = cap.to_dict()
    assert data["supports_server_compaction"] is True
    assert data["server_compaction_forms"] == ["threshold", "on_demand"]


def test_anthropic_parse_compaction_models_reads_frontmatter():
    assert _update_anthropic.parse_compaction_models(THRESHOLD_PAGE) == {
        "claude-opus-4-6",
        "claude-haiku-4-5-20251001",
    }


def test_anthropic_parse_compaction_models_fails_closed():
    with pytest.raises(ValueError):
        _update_anthropic.parse_compaction_models("no frontmatter here")


def test_anthropic_fetch_combines_both_pages():
    pages = {
        _update_anthropic.COMPACTION_THRESHOLD_SOURCE + ".md": THRESHOLD_PAGE,
        _update_anthropic.COMPACTION_ON_DEMAND_SOURCE + ".md": ON_DEMAND_PAGE,
    }
    support = _update_anthropic.fetch_compaction_support(fetcher=pages.__getitem__)
    assert support == {
        "claude-opus-4-6": ["threshold", "on_demand"],
        "claude-haiku-4-5-20251001": ["threshold"],
    }


def test_anthropic_apply_resolves_aliases_and_clears_stale():
    support = {"claude-haiku-4-5-20251001": ["threshold"]}
    record = {"model_id": "claude-haiku-4-5", "aliases": ["claude-haiku-4-5-20251001"]}
    _update_anthropic.apply_compaction_support(record, support)
    assert record["supports_server_compaction"] is True
    assert record["server_compaction_forms"] == ["threshold"]

    stale = {"model_id": "claude-opus-4-1", "supports_server_compaction": True}
    _update_anthropic.apply_compaction_support(stale, support)
    assert stale["supports_server_compaction"] is False
    assert "server_compaction_forms" not in stale


def test_openai_rule_marks_responses_models_with_both_forms():
    models = [
        {"model_id": "gpt-x", "supports_responses_api": True},
        {"model_id": "gpt-y", "supports_responses_api": False},
        {"model_id": "gpt-z", "supports_responses_api": None},
    ]
    _update_openai.apply_server_compaction(models)
    assert models[0]["server_compaction_forms"] == ["threshold", "on_demand"]
    assert "supports_server_compaction" not in models[1]
    assert "supports_server_compaction" not in models[2]


def test_xai_rule_marks_chat_text_models_on_demand_only():
    models = [
        {
            "model_id": "grok-x",
            "supports_chat_completion": True,
            "output_modalities": ["text"],
        },
        {
            "model_id": "grok-image",
            "supports_chat_completion": False,
            "output_modalities": ["image"],
        },
    ]
    _update_xai.apply_server_compaction(models)
    assert models[0]["server_compaction_forms"] == ["on_demand"]
    assert "supports_server_compaction" not in models[1]


def test_azure_rule_marks_only_azure_openai_responses_records():
    models = [
        {
            "model_id": "gpt-x",
            "supports_responses_api": True,
            "extra": {"upstream_provider": "azure-openai"},
        },
        {
            "model_id": "deepseek-x",
            "supports_responses_api": True,
            "extra": {"upstream_provider": "deepseek"},
        },
        {
            "model_id": "gpt-old",
            "supports_responses_api": False,
            "extra": {"upstream_provider": "azure-openai"},
        },
    ]
    _update_azure_foundry.apply_server_compaction(models)
    assert models[0]["server_compaction_forms"] == ["threshold", "on_demand"]
    assert "supports_server_compaction" not in models[1]
    assert "supports_server_compaction" not in models[2]


def test_amazon_parse_reads_only_the_threshold_table():
    assert _update_amazon.parse_bedrock_compaction_models(BEDROCK_PAGE) == {
        "anthropic.claude-opus-4-6-v1",
        "anthropic.claude-haiku-5-5",
    }


def test_amazon_parse_fails_closed_without_the_table():
    with pytest.raises(ValueError):
        _update_amazon.parse_bedrock_compaction_models("# Compaction\n\nNo table.")


def test_amazon_apply_marks_threshold_only():
    models = [
        {"model_id": "anthropic.claude-opus-4-6-v1"},
        {"model_id": "anthropic.claude-opus-4-5"},
        {"model_id": "amazon.nova-pro-v1:0"},
    ]
    changed = _update_amazon.apply_bedrock_compaction(
        models, {"anthropic.claude-opus-4-6-v1"}
    )
    assert changed == 1
    assert models[0]["server_compaction_forms"] == ["threshold"]
    assert "supports_server_compaction" not in models[1]
    assert "supports_server_compaction" not in models[2]


def test_features_lists_server_compaction_when_supported():
    cap = Capability(provider="x", model_id="m", supports_server_compaction=True)
    assert "server_compaction" in cap.features()
    plain = Capability(provider="x", model_id="m")
    assert "server_compaction" not in plain.features()


def test_can_be_replaced_by_checks_server_compaction_by_default():
    base = Capability(
        provider="x",
        model_id="a",
        context_window=1000,
        supports_server_compaction=True,
        server_compaction_forms=["threshold"],
    )
    without = Capability(provider="x", model_id="b", context_window=1000)
    with_it = Capability(
        provider="x",
        model_id="c",
        context_window=1000,
        supports_server_compaction=True,
        server_compaction_forms=["on_demand"],
    )
    assert base.can_be_replaced_by(without) is False
    assert base.can_be_replaced_by(with_it) is True
