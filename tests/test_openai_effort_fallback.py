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


def test_no_catalog_contains_deprecated_models():
    data_dir = ROOT / "src" / "llmcapa" / "data"
    for path in sorted(data_dir.glob("*.json")):
        catalog = json.loads(path.read_text(encoding="utf-8"))
        for model in catalog.get("models", []):
            assert model.get("deprecated") is not True, (
                path.name,
                model.get("model_id"),
            )


def test_gateway_catalogs_do_not_carry_retired_models():
    # Models retired by their maker (recorded in the tombstone file)
    # must not linger in the gateway catalogs either.
    retired = json.loads(
        (ROOT / "scripts" / "retired_models.json").read_text(encoding="utf-8")
    )
    data_dir = ROOT / "src" / "llmcapa" / "data"

    vercel = json.loads((data_dir / "vercel.json").read_text(encoding="utf-8"))
    retired_ids = {mid for ids in retired.values() for mid in ids}
    for model in vercel["models"]:
        native = (model.get("extra") or {}).get("native_model_id")
        assert native not in retired_ids, model["model_id"]

    for name in ("openrouter", "novita", "together", "modellix_media"):
        catalog = json.loads((data_dir / f"{name}.json").read_text(encoding="utf-8"))
        for model in catalog["models"]:
            maker, sep, model_id = model["model_id"].partition("/")
            assert not sep or model_id not in retired.get(maker, []), (
                name,
                model["model_id"],
            )
