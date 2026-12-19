from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _updater():
    scripts_path = str(ROOT / "scripts")
    sys.path.insert(0, scripts_path)
    try:
        import _update_openai

        return _update_openai
    finally:
        sys.path.remove(scripts_path)


O_SERIES_PAGE = """# o3

Model ID: `o3`

200,000 context window
100,000 max output tokens

- reasoning
"""

ENUM_PAGE = """# GPT-9

Model ID: `gpt-9`

200,000 context window
100,000 max output tokens

- reasoning

Reasoning.effort supports: `low`, `medium`, `high`, `xhigh`, and `max`.
"""


def test_o_series_page_without_documented_enum_gets_no_effort_values(monkeypatch):
    updater = _updater()
    monkeypatch.setattr(updater, "fetch", lambda _url: O_SERIES_PAGE)
    entry = updater.detail("/api/docs/models/o3.md")
    assert entry["model_id"] == "o3"
    assert entry["supports_reasoning"] is True
    # The o-series pages do not state the effort enum and no official
    # source lists it per model, so nothing may be guessed here.
    assert "reasoning_effort_values" not in entry
    assert entry["supports_reasoning_effort"] is False


def test_documented_enum_is_still_parsed(monkeypatch):
    updater = _updater()
    monkeypatch.setattr(updater, "fetch", lambda _url: ENUM_PAGE)
    entry = updater.detail("/api/docs/models/gpt-9.md")
    assert entry["reasoning_effort_values"] == [
        "low",
        "medium",
        "high",
        "xhigh",
        "max",
    ]
    assert entry["supports_reasoning_effort"] is True


def test_openai_catalog_has_no_o_series_records_left():
    # The o-series models are deprecated and deprecated models are
    # removed from the catalogs, so none of them remain.
    openai = json.loads(
        (ROOT / "src" / "llmcapa" / "data" / "openai.json").read_text(encoding="utf-8")
    )
    ids = {model["model_id"] for model in openai["models"]}
    for model_id in (
        "o1",
        "o1-mini",
        "o1-preview",
        "o1-pro",
        "o3",
        "o3-deep-research",
        "o3-mini",
        "o3-pro",
        "o4-mini",
        "o4-mini-deep-research",
    ):
        assert model_id not in ids


def test_catalog_deprecations_match_announced_meta_spark_retirements():
    expected = {
        "muse-spark-1.2-contributor",
        "muse-spark-1.3-contributor",
    }
    actual = set()
    data_dir = ROOT / "src" / "llmcapa" / "data"
    for path in sorted(data_dir.glob("*.json")):
        catalog = json.loads(path.read_text(encoding="utf-8"))
        for model in catalog.get("models", []):
            if model.get("deprecated") is True:
                actual.add((path.stem, model.get("model_id")))
    assert not actual

    retired = json.loads(
        (ROOT / "scripts" / "retired_models.json").read_text(encoding="utf-8")
    )
    assert expected <= set(retired["meta"])


def test_gateway_catalogs_do_not_carry_retired_models():
    # Models retired by their maker (recorded in the tombstone file)
    # must not linger in the gateway catalogs either. Run the real
    # refresh sweep over the bundled catalogs: it must find nothing.
    sys.path.insert(0, str(ROOT / "scripts"))
    import refresh_catalogs as refresh

    retired = refresh.load_retired_models(ROOT / "scripts" / "retired_models.json")
    data_dir = ROOT / "src" / "llmcapa" / "data"
    for provider in (
        "vercel",
        "openrouter",
        "novita",
        "together",
        "modellix_media",
        "amazon",
    ):
        catalog = json.loads(
            (data_dir / f"{provider}.json").read_text(encoding="utf-8")
        )
        assert (
            refresh.drop_retired_gateway_models(catalog, provider, retired) == []
        ), provider
