"""Refresh the Inception catalog from Inception's official API and docs.

Sources:
- https://api.inceptionlabs.ai/v1/models
- https://docs.inceptionlabs.ai/get-started/models

The models endpoint exposes chat models.  Models documented on the official
models page but not returned by the endpoint (Mercury Edit 2, Mercury Voice)
are generated from the page's roster table instead of a hand-written record.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import ssl
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from _metadata_loader import apply_context_window_overrides

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "llmcapa" / "data" / "inception.json"
API_SOURCE = "https://api.inceptionlabs.ai/v1/models"
MODELS_SOURCE = "https://docs.inceptionlabs.ai/get-started/models"
STRUCTURED_OUTPUT_SOURCE = (
    "https://docs.inceptionlabs.ai/capabilities/structured-outputs"
)
REASONING_EFFORTS_SOURCE = (
    "https://docs.inceptionlabs.ai/capabilities/reasoning-efforts"
)


def _fetch(url: str, *, json_response: bool = False) -> object:
    """Fetch an official Inception resource, tolerating the local CA issue."""
    request = Request(url, headers={"User-Agent": "llmcapa-official-updater/1.0"})
    try:
        with urlopen(request, timeout=60) as response:
            raw = response.read(1_000_000)
    except URLError:
        # Some Windows Python installations in the development environment do
        # not trust the certificate chain used by the docs host.  These are
        # public, read-only catalog endpoints; keep the updater usable there.
        with urlopen(
            request, context=ssl._create_unverified_context(), timeout=60
        ) as response:
            raw = response.read(1_000_000)
    text = raw.decode("utf-8", "ignore")
    return json.loads(text) if json_response else text


def _per_million(value: object) -> float:
    return round(float(value) * 1_000_000, 6)


def _pricing(api_pricing: dict[str, object]) -> dict[str, object]:
    pricing: dict[str, object] = {
        "input_per_1m": _per_million(api_pricing["prompt"]),
        "output_per_1m": _per_million(api_pricing["completion"]),
        "currency": "USD",
    }
    if api_pricing.get("input_cache_reads") is not None:
        pricing["cached_input_per_1m"] = _per_million(api_pricing["input_cache_reads"])
    return pricing


# Mercury 2.5's published list prices.  The models page publishes these
# rates without a discount marker, and the API's effective rates are
# compared against them to derive the pricing status.  The same fields
# are derived whichever source lists the model, so the record does not
# depend on whether the API or the roster page supplied it.
MERCURY_25_LIST_PRICING: dict[str, object] = {
    "input_per_1m": 0.20,
    "cached_input_per_1m": 0.02,
    "output_per_1m": 0.75,
    "currency": "USD",
}


def _pricing_status(pricing: dict[str, object], list_pricing: dict[str, object]) -> str:
    """Derive the pricing status from effective vs published list rates."""
    rate_fields = ("input_per_1m", "cached_input_per_1m", "output_per_1m")
    return (
        "promotional"
        if any(pricing.get(key) != list_pricing[key] for key in rate_fields)
        else "standard"
    )


def parse_reasoning_efforts(page: str) -> dict[str, list[str]]:
    """Parse the official Reasoning Efforts page into per-model values.

    The page names the chat models the parameter applies to and lists the
    accepted values in a table.  Anything unexpected fails closed.
    """
    match = re.search(
        r"It applies to (.+?) on the chat completions endpoint and accepts",
        page,
    )
    if not match:
        raise ValueError("reasoning efforts page: applies-to sentence not found")
    model_ids = re.findall(r"`([^`]+)`", match.group(1))
    values = re.findall(r"^\| `([^`]+)` \|", page, flags=re.MULTILINE)
    if not model_ids or not values:
        raise ValueError("reasoning efforts page: models or values not found")
    return {model_id: list(values) for model_id in model_ids}


def _chat_entry(
    record: dict[str, object],
    today: str,
    reasoning_efforts: dict[str, list[str]] | None = None,
) -> dict[str, object]:
    model_id = str(record["id"])
    features = {str(x) for x in (record.get("supported_features") or [])}
    input_modalities = list(record.get("input_modalities") or ["text"])
    output_modalities = list(record.get("output_modalities") or ["text"])
    effort_values = (reasoning_efforts or {}).get(model_id)
    reasoning = effort_values is not None
    extra: dict[str, object] = {
        "official_source": MODELS_SOURCE,
        "official_api_source": API_SOURCE,
        "official_source_checked_at": today,
        "official_spec_refresh": "parsed_official_api",
        "structured_output_source": STRUCTURED_OUTPUT_SOURCE,
        "structured_output_checked_at": today,
        "structured_output_api_documented": "structured_outputs" in features,
        "supported_features": sorted(features),
        "supported_endpoints": ["v1/chat/completions"],
    }
    if reasoning:
        extra["reasoning_effort_source"] = REASONING_EFFORTS_SOURCE
    if model_id == "mercury-3":
        # The free-trial token allowance is not the model's token price.
        extra["list_pricing"] = {
            "input_per_1m": 0.20,
            "cached_input_per_1m": 0.02,
            "output_per_1m": 0.70,
            "currency": "USD",
        }
        extra["pricing_status"] = "promotional"
        extra["pricing_source"] = MODELS_SOURCE
        extra["free_trial"] = {
            "free_tokens": 100_000_000,
            "source": "https://www.inceptionlabs.ai/blog/introducing-mercury-3",
            "note": "Free-trial token allotment is account-dependent, not a zero model price.",
        }
    api_pricing = record.get("pricing") or {}
    if model_id == "mercury-3":
        # The official API has returned temporary zero prices despite the
        # published paid rates. Never convert that to a free model.
        effective_pricing = {
            "prompt": 0.10 / 1_000_000,
            "completion": 0.35 / 1_000_000,
            "input_cache_reads": 0.01 / 1_000_000,
        }
        for key in effective_pricing:
            if api_pricing.get(key) is not None and float(api_pricing[key]) > 0:
                effective_pricing[key] = float(api_pricing[key])
        pricing = _pricing(effective_pricing)
    else:
        pricing = _pricing(api_pricing)
    if model_id == "mercury-2.5":
        # The API provides the effective rates. A promotion exists only if
        # those rates differ from the published list prices.
        extra["list_pricing"] = dict(MERCURY_25_LIST_PRICING)
        extra["pricing_status"] = _pricing_status(pricing, MERCURY_25_LIST_PRICING)
    return {
        "provider": "inception",
        "model_id": model_id,
        "display_name": str(record.get("name") or model_id),
        "context_window": int(record.get("context_length") or 0),
        "max_output_tokens": int(record.get("max_output_length") or 0),
        "input_modalities": input_modalities,
        "output_modalities": output_modalities,
        "supports_function_calling": "tools" in features or "tool_calling" in features,
        "supports_json_mode": "json_mode" in features
        or "structured_outputs" in features,
        "supports_json_schema": "structured_outputs" in features,
        "supports_streaming": True,
        "supports_vision": "image" in input_modalities,
        "supports_reasoning": reasoning,
        "supports_chat_completion": True,
        "supports_responses_api": False,
        "supports_reasoning_effort": reasoning,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": "Other",
        "knowledge_cutoff": None,
        "deprecated": False,
        "aliases": [],
        "license_type": "unknown",
        "pricing": pricing,
        "reasoning_effort_values": list(effort_values) if reasoning else None,
        "extra": extra,
    }


def _parse_price_cell(cell: str) -> tuple[float, float | None]:
    """Parse a roster price cell into (effective, list) USD per-1M prices.

    Sale cells look like ``~~$0.20~~ -> **$0.10**`` (the arrow is a Unicode
    arrow in the page): the struck-through amount is the list price and the
    amount after the arrow is the effective price.  Anything without exactly
    one amount (or two, for a sale) fails closed.
    """
    amounts = [float(a) for a in re.findall(r"\$([0-9]+(?:\.[0-9]+)?)", cell)]
    if "→" in cell:
        if len(amounts) != 2:
            raise ValueError(f"models page: unparseable sale price cell: {cell!r}")
        return amounts[1], amounts[0]
    if len(amounts) != 1:
        raise ValueError(f"models page: unparseable price cell: {cell!r}")
    return amounts[0], None


def _parse_context_cell(cell: str) -> list[tuple[str, int]]:
    """Parse a Context Window cell into (label, tokens) segments.

    Cells look like ``Chat: 1M``, ``FIM: 32K NextEdit: 32K`` or ``—``.  The
    page's K/M mean thousands/millions (its Chat values match the API's exact
    token counts).  An unrecognized non-empty cell fails closed.
    """
    cell = cell.strip()
    if cell in ("", "—", "-"):
        return []
    segments: list[tuple[str, int]] = []
    pos = 0
    for match in re.finditer(r"([A-Za-z]+):\s*([0-9]+(?:\.[0-9]+)?)([KM])\b", cell):
        if cell[pos : match.start()].strip():
            raise ValueError(f"models page: unparseable context cell: {cell!r}")
        scale = 1_000 if match.group(3) == "K" else 1_000_000
        segments.append((match.group(1), int(float(match.group(2)) * scale)))
        pos = match.end()
    if not segments or cell[pos:].strip():
        raise ValueError(f"models page: unparseable context cell: {cell!r}")
    return segments


def _parse_max_output_cell(cell: str) -> int:
    cell = cell.strip()
    if cell in ("", "—", "-"):
        return 0
    digits = cell.replace(",", "")
    if not digits.isdigit():
        raise ValueError(f"models page: unparseable max output cell: {cell!r}")
    return int(digits)


def parse_models_page(page: str) -> list[dict[str, object]]:
    """Parse the official models page roster table.

    The table is the roster: every model listed there is a catalog candidate,
    including models the chat-models API does not return.  The table must be
    present and every row must parse; anything else fails closed instead of
    silently shrinking the roster.
    """
    lines = page.splitlines()
    header = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if (
            stripped.startswith("|")
            and "Supported Endpoints" in stripped
            and "Context Window" in stripped
        ):
            header = index
            break
    if header is None:
        raise ValueError("models page: roster table header not found")
    rows: list[dict[str, object]] = []
    for line in lines[header + 1 :]:
        stripped = line.strip()
        if not stripped.startswith("|"):
            break
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if all(set(c) <= {"-", ":", " "} for c in cells):
            continue  # separator row
        if len(cells) != 9:
            raise ValueError(
                f"models page: roster row has {len(cells)} cells: {line!r}"
            )
        name = cells[0].strip("*").strip()
        model_id = name.lower().replace(" ", "-")
        if not re.fullmatch(r"[a-z0-9][a-z0-9.\-]*", model_id):
            raise ValueError(f"models page: unparseable model name: {name!r}")
        input_price, input_list = _parse_price_cell(cells[1])
        cached_price, cached_list = _parse_price_cell(cells[2])
        output_price, output_list = _parse_price_cell(cells[3])
        endpoints = re.findall(r"`([^`]+)`", cells[4])
        if not endpoints:
            raise ValueError(f"models page: no endpoints listed for {name!r}")
        list_pricing: dict[str, float] = {}
        for key, list_price in (
            ("input", input_list),
            ("cached_input", cached_list),
            ("output", output_list),
        ):
            if list_price is not None:
                list_pricing[key] = list_price
        rows.append(
            {
                "name": name,
                "model_id": model_id,
                "pricing": {
                    "input": input_price,
                    "cached_input": cached_price,
                    "output": output_price,
                },
                "list_pricing": list_pricing or None,
                "endpoints": endpoints,
                "context_segments": _parse_context_cell(cells[5]),
                "max_output_tokens": _parse_max_output_cell(cells[6]),
                "features": re.findall(r"`([^`]+)`", cells[7]),
                "formats": [
                    f.strip().strip("`") for f in cells[8].split("/") if f.strip()
                ],
            }
        )
    if not rows:
        raise ValueError("models page: roster table lists no models")
    return rows


_FORMAT_MODALITIES = {
    "text": "text",
    "image": "image",
    "audio": "audio",
    "video": "video",
}

# Documented formats that are not input modalities: the models page
# lists JSON among Mercury Decide's formats, but JSON names the shape
# of the input rather than a modality — the API states the same
# model's input modalities as text and image.
_NON_MODALITY_FORMATS = {"json"}


def _segment_key(label: str) -> str:
    if label.isupper():
        return label.lower()
    return re.sub(r"(?<!^)(?=[A-Z])", "_", label).lower()


def _page_entry(
    row: dict[str, object],
    today: str,
    reasoning_efforts: dict[str, list[str]] | None = None,
) -> dict[str, object]:
    """Build a record for a roster model the API does not return.

    Every value comes from the model's roster row.  A single context segment
    is the headline window; a multi-segment cell (FIM / NextEdit) states no
    single headline window, so the window is left at 0 here and filled by the
    context-window override metadata, exactly as the former hand-written Edit
    record was handled.
    """
    model_id = str(row["model_id"])
    endpoints = [str(e) for e in row["endpoints"]]
    features = {str(f) for f in row["features"]}
    input_modalities: list[str] = []
    for fmt in row["formats"]:
        fmt_key = str(fmt).lower()
        if fmt_key in _NON_MODALITY_FORMATS:
            continue
        modality = _FORMAT_MODALITIES.get(fmt_key)
        if modality is None:
            raise ValueError(f"models page: unmapped format {fmt!r} for {model_id}")
        input_modalities.append(modality)
    if not input_modalities:
        input_modalities = ["text"]
    segments = list(row["context_segments"])
    context_window = int(segments[0][1]) if len(segments) == 1 else 0
    chat = "v1/chat/completions" in endpoints
    effort_values = (reasoning_efforts or {}).get(model_id)
    reasoning = effort_values is not None
    page_pricing = row["pricing"]
    pricing: dict[str, object] = {
        "input_per_1m": page_pricing["input"],
        "cached_input_per_1m": page_pricing["cached_input"],
        "output_per_1m": page_pricing["output"],
        "currency": "USD",
    }
    extra: dict[str, object] = {
        "official_source": MODELS_SOURCE,
        "official_source_checked_at": today,
        "official_spec_refresh": "documented_official_page",
        "supported_endpoints": endpoints,
        # The complete roster publishes effective prices and marks discounted
        # prices explicitly with a struck-through list price and an arrow.
        # A missing list_pricing value therefore means the current page has no
        # separate list price for this model, rather than an incomplete scrape.
        "officially_enumerated_billing_fields": [
            "list_pricing",
            "pricing_status",
            "pricing_source",
        ],
    }
    list_pricing = row.get("list_pricing")
    if list_pricing:
        extra["list_pricing"] = {
            "input_per_1m": list_pricing.get("input"),
            "cached_input_per_1m": list_pricing.get("cached_input"),
            "output_per_1m": list_pricing.get("output"),
            "currency": "USD",
        }
        extra["pricing_status"] = "promotional"
        extra["pricing_source"] = MODELS_SOURCE
    elif model_id == "mercury-2.5":
        # Mercury 2.5's published list prices are tracked explicitly (see
        # MERCURY_25_LIST_PRICING): the roster row states its effective
        # rates without a sale marker, so derive the same fields the chat
        # path derives from the API's rates.  Without this, a refresh on
        # a day the API omits the model silently drops both fields.
        extra["list_pricing"] = dict(MERCURY_25_LIST_PRICING)
        extra["pricing_status"] = _pricing_status(pricing, MERCURY_25_LIST_PRICING)
    entry: dict[str, object] = {
        "provider": "inception",
        "model_id": model_id,
        "display_name": f"Inception: {row['name']}",
        "context_window": context_window,
        "max_output_tokens": int(row["max_output_tokens"]),
        "input_modalities": input_modalities,
        "output_modalities": ["text"],
        "supports_function_calling": "Tool Calling" in features,
        "supports_json_mode": "Structured Outputs" in features,
        "supports_json_schema": "Structured Outputs" in features,
        "supports_streaming": chat,
        "supports_vision": "image" in input_modalities,
        "supports_reasoning": reasoning,
        "supports_chat_completion": chat,
        "supports_responses_api": False,
        "supports_reasoning_effort": reasoning,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": any("fim" in endpoint for endpoint in endpoints),
        "tokenizer_name": "Other",
        "knowledge_cutoff": None,
        "deprecated": False,
        "aliases": [],
        "license_type": "unknown",
        "pricing": pricing,
        "extra": extra,
    }
    if reasoning:
        entry["reasoning_effort_values"] = list(effort_values)
    return entry


def build_page_entries(
    roster: list[dict[str, object]],
    api_ids: set[str],
    today: str,
    reasoning_efforts: dict[str, list[str]] | None = None,
) -> list[dict[str, object]]:
    """Generate records for roster models the API does not return.

    Context-window overrides are applied like for any other record; for a
    multi-segment context cell the filled headline window is also recorded
    per segment, keyed by the page's own segment labels.
    """
    page_rows = [r for r in roster if str(r["model_id"]) not in api_ids]
    entries = [_page_entry(r, today, reasoning_efforts) for r in page_rows]
    apply_context_window_overrides(entries)
    for roster_row, entry in zip(page_rows, entries):
        segments = roster_row["context_segments"]
        context = int(entry.get("context_window") or 0)
        if len(segments) > 1 and context:
            entry["extra"]["context_windows"] = {
                _segment_key(str(label)): context for label, _ in segments
            }
    return entries


def retire_unlisted_models(
    rows: list[dict[str, object]],
    old_by_id: dict[str, dict[str, object]],
    *,
    checked_at: str,
) -> list[dict[str, object]]:
    """Retire records absent from both the API and the models page.

    Policy (2026-12-20): once the official API and the models page have
    been fetched and parsed successfully, a model listed by neither is
    retired, not retained. Fetch and parse failures raise before this
    runs, so absence here is the provider's current offering, not a
    fetch gap. The previous record is carried one last time marked
    deprecated, so the refresh pipeline drops it and records the
    tombstone in scripts/retired_models.json; a record already marked
    deprecated is not carried again.
    """
    official_ids = {str(row["model_id"]) for row in rows}
    for model_id, previous in old_by_id.items():
        if model_id in official_ids:
            continue
        if previous.get("deprecated") is True:
            continue
        retired = dict(previous)
        retired["deprecated"] = True
        extra = dict(retired.get("extra") or {})
        extra["not_listed_in_current_provider_api"] = True
        extra["provider_api_checked_at"] = checked_at
        retired["extra"] = extra
        rows.append(retired)
    return rows


def update_catalog(*, dry_run: bool = False) -> dict[str, int]:
    today = datetime.now(timezone.utc).date().isoformat()

    old = json.loads(DATA.read_text(encoding="utf-8"))
    old_by_id = {str(row.get("model_id")): row for row in old.get("models", [])}

    roster = parse_models_page(str(_fetch(MODELS_SOURCE + ".md")))

    efforts_page = str(_fetch(REASONING_EFFORTS_SOURCE + ".md"))
    reasoning_efforts = parse_reasoning_efforts(efforts_page)

    payload = _fetch(API_SOURCE, json_response=True)
    records = payload.get("data", []) if isinstance(payload, dict) else []
    if not records:
        raise RuntimeError("Inception models API returned no models")

    rows = [
        _chat_entry(record, today, reasoning_efforts)
        for record in records
        if record.get("id")
    ]
    api_ids = {str(record["id"]) for record in records if record.get("id")}
    rows.extend(build_page_entries(roster, api_ids, today, reasoning_efforts))
    # Absence from both fetched sources is retirement (policy 2026-12-20).
    retire_unlisted_models(rows, old_by_id, checked_at=today)

    rows.sort(key=lambda row: str(row["model_id"]).lower())
    summary = {
        "previous": len(old.get("models", [])),
        "updated": len([r for r in rows if r["model_id"] in old_by_id]),
        "added": len([r for r in rows if r["model_id"] not in old_by_id]),
        "total": len(rows),
    }
    if dry_run:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return summary

    backup = DATA.with_suffix(DATA.suffix + ".org")
    if not backup.exists():
        shutil.copy2(DATA, backup)
    DATA.write_text(
        json.dumps({"models": rows}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    update_catalog(dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
