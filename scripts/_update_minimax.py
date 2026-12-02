"""Build/refresh minimax.json from the official MiniMax documentation.

Model data is derived from the docs by scripts/_scrape_minimax.py
(Mintlify serves every page as Markdown):

- the Anthropic API reference lists the supported text models with
  context windows, input content types, thinking support and reasoning
  effort values;
- the chat reference schema states the maximum output tokens;
- the pricing guide gives text and specialty prices;
- the models overview lists the audio / image / music model ids.

Models the docs no longer mention are carried over from the bundled
catalog unchanged, so their data lives in the catalog instead of in
code tables.

Sources:
- https://platform.minimax.io/docs/guides/models-intro
- https://platform.minimax.io/docs/guides/pricing-paygo
- https://platform.minimax.io/docs/api-reference/text-anthropic-api
- https://platform.minimax.io/docs/api-reference/text-chat
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

try:
    from scripts._metadata_loader import apply_context_window_overrides
except ModuleNotFoundError:  # Direct execution: python scripts/_update_minimax.py
    from _metadata_loader import apply_context_window_overrides

try:
    from scripts._scrape_minimax import (
        fetch_minimax_catalog,
        fetch_minimax_roster,
        fetch_minimax_specs,
    )
except ModuleNotFoundError:
    try:
        from _scrape_minimax import (
            fetch_minimax_catalog,
            fetch_minimax_roster,
            fetch_minimax_specs,
        )
    except ModuleNotFoundError:
        # The scraper is optional at import time; without it the updater
        # rebuilds from the bundled catalog alone.
        fetch_minimax_catalog = None
        fetch_minimax_roster = None
        fetch_minimax_specs = None

WORKDIR = Path(__file__).resolve().parents[1]
OUT = WORKDIR / "src" / "llmcapa" / "data" / "minimax.json"
INSTALLED = (
    Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data" / "minimax.json"
)
SOURCE_PRICING = "https://platform.minimax.io/docs/guides/pricing-paygo"

# Shape of a first record for a specialty model the docs list but the
# catalog does not carry yet, keyed by the roster category. The price
# extra key matches the one the existing catalog records use.
_SPECIALTY_SHAPES = {
    "audio": {
        "output_modalities": ["audio"],
        "extra": {"api": "tts", "price_per_1m_chars": None},
    },
    "image": {
        "output_modalities": ["image"],
        "extra": {"api": "image", "price_per_image": None},
    },
    "music": {
        "output_modalities": ["audio"],
        "extra": {"api": "music", "price_per_track_usd": None},
    },
}


def _load_existing() -> list[dict]:
    if not OUT.exists():
        return []
    return json.loads(OUT.read_text(encoding="utf-8")).get("models", [])


def _base_record(model_id: str) -> dict:
    return {
        "provider": "minimax",
        "model_id": model_id,
        "display_name": model_id,
        "context_window": 0,
        "max_output_tokens": 0,
        "input_modalities": ["text"],
        "output_modalities": ["text"],
        "supports_function_calling": False,
        "supports_json_mode": False,
        "supports_json_schema": False,
        "supports_streaming": True,
        "supports_vision": False,
        "supports_reasoning": False,
        "supports_chat_completion": True,
        "supports_responses_api": False,
        "supports_reasoning_effort": False,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "license_type": "api",
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "pricing": None,
        "deprecated": False,
        "aliases": [],
        "reasoning_effort_values": None,
        "thinking_budget_values": None,
        "thinking_level_values": None,
        "thinking_control": None,
        "extra": {},
    }


def _sync_supports_vision(row: dict) -> None:
    """Vision follows the input modalities, as in _apply_text_spec."""
    row["supports_vision"] = any(
        modality in row.get("input_modalities", []) for modality in ("image", "video")
    )


def _apply_text_spec(row: dict, spec: dict) -> None:
    """Apply the doc-derived fields of one text model to its record."""
    if spec.get("context_window"):
        row["context_window"] = spec["context_window"]
    if spec.get("max_output_tokens"):
        row["max_output_tokens"] = spec["max_output_tokens"]
    if spec.get("input_modalities"):
        row["input_modalities"] = list(spec["input_modalities"])
    if spec.get("supports_function_calling"):
        row["supports_function_calling"] = True
    if spec.get("supports_reasoning"):
        row["supports_reasoning"] = True
    if spec.get("reasoning_effort_values"):
        row["reasoning_effort_values"] = list(spec["reasoning_effort_values"])
        row["supports_reasoning_effort"] = True
    # The spec source is the Anthropic API reference itself.
    row["supports_anthropic_api"] = True
    row["supports_chat_completion"] = True
    row["supports_streaming"] = True
    _sync_supports_vision(row)


# Price extra key for a specialty record, inferred from its stored API
# kind when the record was created without a price (the key is dropped
# while the price is unknown, so a later fetch must be able to add it).
_API_PRICE_KEYS = {
    "tts": "price_per_1m_chars",
    "image": "price_per_image",
    "music": "price_per_track_usd",
    "video": "price_per_clip_range_usd",
}


def _apply_specialty_price(row: dict, live: dict) -> None:
    extra = row.setdefault("extra", {})
    if "price_per_1m_chars" in extra:
        extra["price_per_1m_chars"] = live["specialty_price"]
    elif "price_per_image" in extra:
        extra["price_per_image"] = live["specialty_price"]
    elif "price_per_track_usd" in extra:
        extra["price_per_track_usd"] = live["specialty_price"]
    elif "price_per_clip_range_usd" in extra:
        extra["price_per_clip_range_usd"] = [
            min(live.get("specialty_prices", [live["specialty_price"]])),
            max(live.get("specialty_prices", [live["specialty_price"]])),
        ]
    else:
        price_key = _API_PRICE_KEYS.get(extra.get("api"))
        if price_key == "price_per_clip_range_usd":
            extra[price_key] = [
                min(live.get("specialty_prices", [live["specialty_price"]])),
                max(live.get("specialty_prices", [live["specialty_price"]])),
            ]
        elif price_key is not None:
            extra[price_key] = live["specialty_price"]


def _specialty_record(
    model_id: str,
    category: str,
    live: dict | None,
    input_modalities: list[str] | None = None,
) -> dict:
    shape = _SPECIALTY_SHAPES[category]
    row = _base_record(model_id)
    if input_modalities:
        row["input_modalities"] = list(input_modalities)
    _sync_supports_vision(row)
    row["output_modalities"] = list(shape["output_modalities"])
    row["supports_chat_completion"] = False
    extra = {"source": SOURCE_PRICING, **shape["extra"]}
    price_key = next(key for key in extra if key.startswith("price_"))
    if live and "specialty_price" in live:
        extra[price_key] = live["specialty_price"]
    else:
        del extra[price_key]
    row["extra"] = extra
    return row


def _sort_key(model: dict) -> tuple:
    specialty = (
        0 if model.get("supports_chat_completion", True) and model.get("pricing") else 1
    )
    return (specialty, model["model_id"].lower())


def build_models(
    specs: dict | None = None,
    prices: dict | None = None,
    roster: dict | None = None,
    existing: list[dict] | None = None,
) -> list[dict]:
    specs = specs or {}
    prices = prices or {}
    roster = roster or {}
    if existing is None:
        existing = _load_existing()
    rows: dict[str, dict] = {}
    for row in existing:
        rows[row["model_id"]] = copy.deepcopy(row)

    # Text models documented in the API reference.
    for model_id, spec in specs.items():
        row = rows.get(model_id)
        if row is None:
            row = _base_record(model_id)
            rows[model_id] = row
        _apply_text_spec(row, spec)

    # Specialty models listed in the overview. New ones get a first
    # record; ones already catalogued get the doc-derived input
    # modalities applied, like the text specs above.
    for model_id, entry in roster.items():
        if isinstance(entry, dict):
            category = entry.get("category")
            input_modalities = entry.get("input_modalities")
        else:  # Plain category string, as older callers pass.
            category = entry
            input_modalities = None
        if model_id not in rows:
            rows[model_id] = _specialty_record(
                model_id, category, prices.get(model_id), input_modalities
            )
        elif input_modalities:
            rows[model_id]["input_modalities"] = list(input_modalities)
            _sync_supports_vision(rows[model_id])

    # Live prices: text prices replace the pricing block; specialty
    # prices refresh the matching extra field of an existing record.
    for model_id, live in prices.items():
        row = rows.get(model_id)
        if "input" in live and "output" in live:
            if row is None:
                row = _base_record(model_id)
                rows[model_id] = row
            row["pricing"] = {
                "input_per_1m": live["input"],
                "output_per_1m": live["output"],
                "currency": "USD",
            }
        elif "specialty_price" in live and row is not None:
            _apply_specialty_price(row, live)

    models = list(rows.values())
    apply_context_window_overrides(models)
    models.sort(key=_sort_key)
    return models


def _fetch_or_empty(fetcher, label: str):
    if fetcher is None:
        return {}
    try:
        return fetcher()
    except (OSError, RuntimeError, ValueError) as exc:
        # Offline or docs drift: keep the catalog values instead of failing.
        print(f"minimax: {label} fetch failed ({exc}); keeping catalog values")
        return {}


def main() -> None:
    prices = _fetch_or_empty(fetch_minimax_catalog, "pricing")
    specs = _fetch_or_empty(fetch_minimax_specs, "spec")
    roster = _fetch_or_empty(fetch_minimax_roster, "roster")
    models = build_models(specs=specs, prices=prices, roster=roster)
    payload = {"models": models}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    if INSTALLED.parent.exists() and OUT.resolve() != INSTALLED.resolve():
        shutil.copy2(OUT, INSTALLED)

    active = sum(1 for m in models if not m.get("deprecated"))
    priced = sum(1 for m in models if m.get("pricing"))
    print(
        f"minimax.json: {len(models)} models "
        f"(active={active}, deprecated={len(models)-active}, token-priced={priced})",
        flush=True,
    )


if __name__ == "__main__":
    main()
