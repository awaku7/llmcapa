"""Claude PDF document input, derived from the official PDF support page."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import _update_anthropic  # noqa: E402

import llmcapa  # noqa: E402

PDF_PAGE = """---
title: PDF support
featureMetadata:
  status: stable
  supportedModels:
    - claude-opus-5-5
    - claude-haiku-4-5-20251001
  supportedPlatforms:
    Claude API: stable
---

# PDF support
"""


def test_parse_pdf_models_reads_frontmatter():
    assert _update_anthropic.parse_pdf_models(PDF_PAGE) == {
        "claude-opus-5-5",
        "claude-haiku-4-5-20251001",
    }


def test_parse_pdf_models_fails_closed():
    with pytest.raises(ValueError, match="PDF support"):
        _update_anthropic.parse_pdf_models("no frontmatter here")


def test_fetch_pdf_support_reads_the_official_page():
    pages = {_update_anthropic.PDF_SOURCE + ".md": PDF_PAGE}

    support = _update_anthropic.fetch_pdf_support(fetcher=pages.__getitem__)

    assert support == {"claude-opus-5-5", "claude-haiku-4-5-20251001"}


def test_apply_adds_file_input_by_id_or_alias_and_clears_stale():
    support = {"claude-opus-5-5", "claude-haiku-4-5-20251001"}
    by_id = {"model_id": "claude-opus-5-5", "input_modalities": ["text", "image"]}
    by_alias = {
        "model_id": "claude-haiku-4-5",
        "aliases": ["claude-haiku-4-5-20251001"],
        "input_modalities": ["text", "image"],
    }
    stale = {"model_id": "claude-3-opus", "input_modalities": ["text", "image", "file"]}

    for record in (by_id, by_alias, stale):
        _update_anthropic.apply_pdf_support(record, support)
    _update_anthropic.apply_pdf_support(by_id, support)  # idempotent

    assert by_id["input_modalities"] == ["text", "image", "file"]
    assert by_alias["input_modalities"] == ["text", "image", "file"]
    assert stale["input_modalities"] == ["text", "image"]


@pytest.mark.parametrize(
    "model_id", ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-4-5"]
)
def test_bundled_claude_models_report_file_input(model_id):
    cap = llmcapa.get(model_id, "anthropic")

    assert "file" in cap.input_modalities
    assert cap.supports("file_input") is True
