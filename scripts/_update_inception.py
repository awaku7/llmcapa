"""Refresh the Inception catalog from Inception's official API and docs.

Sources:
- https://api.inceptionlabs.ai/v1/models
- https://docs.inceptionlabs.ai/get-started/models

The models endpoint exposes chat models.  Mercury Edit 2 is documented on the
official models page but is not returned by the chat-model endpoint, so it is
kept as a documented FIM/edit record with its own endpoint metadata.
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
        list_pricing = {
            "input_per_1m": 0.20,
            "cached_input_per_1m": 0.02,
            "output_per_1m": 0.75,
            "currency": "USD",
        }
        extra["list_pricing"] = list_pricing
        rate_fields = (
            "input_per_1m",
            "cached_input_per_1m",
            "output_per_1m",
        )
        extra["pricing_status"] = (
            "promotional"
            if any(pricing.get(key) != list_pricing[key] for key in rate_fields)
            else "standard"
        )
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


def _edit_entry(today: str) -> dict[str, object]:
    return {
        "provider": "inception",
        "model_id": "mercury-edit-2",
        "display_name": "Inception: Mercury Edit 2",
        "context_window": 0,
        "max_output_tokens": 8192,
        "input_modalities": ["text"],
        "output_modalities": ["text"],
        "supports_function_calling": False,
        "supports_json_mode": False,
        "supports_json_schema": False,
        "supports_streaming": False,
        "supports_vision": False,
        "supports_reasoning": False,
        "supports_chat_completion": False,
        "supports_responses_api": False,
        "supports_reasoning_effort": False,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": True,
        "tokenizer_name": "Other",
        "knowledge_cutoff": None,
        "deprecated": False,
        "aliases": [],
        "license_type": "unknown",
        "pricing": {
            "input_per_1m": 0.25,
            "cached_input_per_1m": 0.025,
            "output_per_1m": 0.75,
            "currency": "USD",
        },
        "extra": {
            "official_source": MODELS_SOURCE,
            "official_source_checked_at": today,
            "official_spec_refresh": "documented_official_page",
            "supported_endpoints": [
                "v1/fim/completions",
                "v1/edit/completions",
            ],
        },
    }


def retain_unlisted_models(
    rows: list[dict[str, object]],
    old_by_id: dict[str, dict[str, object]],
    *,
    checked_at: str,
) -> list[dict[str, object]]:
    """Keep API-omitted records without treating omission as retirement.

    The models API is a current listing, not a deprecation feed. Preserve the
    last known record and flag it as unlisted; only explicit provider metadata
    should change its deprecated status.
    """
    official_ids = {str(row["model_id"]) for row in rows}
    for model_id, previous in old_by_id.items():
        if model_id in official_ids:
            continue
        retained = dict(previous)
        extra = dict(retained.get("extra") or {})
        extra["not_listed_in_current_provider_api"] = True
        extra["provider_api_checked_at"] = checked_at
        retained["extra"] = extra
        rows.append(retained)
    return rows


def update_catalog(*, dry_run: bool = False) -> dict[str, int]:
    today = datetime.now(timezone.utc).date().isoformat()
    docs = str(_fetch(MODELS_SOURCE))
    for required in ("Mercury 2.5", "Mercury 2", "Mercury Edit 2"):
        if required.lower() not in docs.lower():
            raise RuntimeError(f"official models page missing {required}")

    efforts_page = str(_fetch(REASONING_EFFORTS_SOURCE + ".md"))
    reasoning_efforts = parse_reasoning_efforts(efforts_page)

    payload = _fetch(API_SOURCE, json_response=True)
    records = payload.get("data", []) if isinstance(payload, dict) else []
    if not records:
        raise RuntimeError("Inception models API returned no models")

    old = json.loads(DATA.read_text(encoding="utf-8"))
    old_by_id = {str(row.get("model_id")): row for row in old.get("models", [])}
    rows = [
        _chat_entry(record, today, reasoning_efforts)
        for record in records
        if record.get("id")
    ]
    edit_entry = _edit_entry(today)
    apply_context_window_overrides([edit_entry])
    edit_context = int(edit_entry.get("context_window") or 0)
    if edit_context:
        edit_entry.setdefault("extra", {})["context_windows"] = {
            "fim": edit_context,
            "next_edit": edit_context,
        }
    rows.append(edit_entry)
    # Omission from a current-listing endpoint is not proof of retirement.
    retain_unlisted_models(rows, old_by_id, checked_at=today)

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
