"""Refresh bundled provider catalogs from a captured OpenRouter model snapshot."""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "src" / "llmcapa" / "data"
SNAPSHOT = ROOT / "_scratch_openrouter_models.json"

# Known client-facing names used by uag and compatibility tests.
ALIASES = {
    ("meta-llama", "llama-4-scout"): ["Llama-4-Scout-17B-16E"],
    ("meta-llama", "llama-4-maverick"): ["Llama-4-Maverick-17B-128E"],
    ("cohere", "command-a"): ["cohere-command-a", "command-a"],
    ("mistralai", "mistral-large-2512"): ["Mistral-Large-3"],
    ("mistralai", "ministral-3b-2512"): ["Ministral-3B"],
    ("google", "gemini-2.5-flash"): ["gemini-2.5-flash"],
    ("x-ai", "grok-4.7"): ["grok-4.7"],
}


def map_record(
    r: dict,
    *,
    chat_ids: set[str] | None = None,
    response_ids: set[str] | None = None,
) -> dict:
    model_id = r["id"]
    prefix, native_id = model_id.split("/", 1)
    arch = r.get("architecture") or {}
    params = set(r.get("supported_parameters") or [])
    top = r.get("top_provider") or {}
    pricing = r.get("pricing") or {}
    prompt = float(pricing.get("prompt") or 0)
    completion = float(pricing.get("completion") or 0)
    aliases = [model_id.lower()]
    aliases.extend(ALIASES.get((prefix, native_id), []))
    out_modalities = arch.get("output_modalities") or ["text"]
    # Same rule as _update_openrouter.map_model: the chat transports
    # need text output. Image-only models are decided by the models
    # API's endpoints membership when it was fetched; without it the
    # flags stay unverified here, and the preserve step keeps the
    # previous record's verified values instead.
    chat = "text" in out_modalities
    responses = chat
    if "image" in out_modalities and "text" not in out_modalities:
        chat = True
        responses = True
        if chat_ids is not None:
            chat = model_id in chat_ids
        if response_ids is not None:
            responses = model_id in response_ids
        else:
            responses = chat
    return {
        "provider": "openrouter",
        "model_id": model_id,
        "display_name": r.get("name", model_id),
        "context_window": int(r.get("context_length") or 0),
        "max_output_tokens": int(top.get("max_completion_tokens") or 0),
        "input_modalities": arch.get("input_modalities") or ["text"],
        "output_modalities": out_modalities,
        "supports_function_calling": bool({"tools", "function_calling"} & params)
        and chat,
        "supports_json_mode": bool(
            {"response_format", "structured_outputs", "json_mode"} & params
        )
        and chat,
        "supports_json_schema": True if "structured_outputs" in params else None,
        "supports_streaming": chat,
        "supports_vision": "image" in (arch.get("input_modalities") or []),
        "supports_reasoning": bool({"reasoning", "include_reasoning"} & params),
        "supports_chat_completion": chat,
        "supports_responses_api": responses,
        "supports_reasoning_effort": "reasoning_effort" in params,
        "supports_thinking_budget": "thinking" in params or "thinking_budget" in params,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": arch.get("tokenizer") or "",
        "knowledge_cutoff": r.get("knowledge_cutoff"),
        "deprecated": False,
        "aliases": aliases,
        "license_type": "unknown",
        "pricing": {
            "input_per_1m": prompt * 1_000_000,
            "output_per_1m": completion * 1_000_000,
            "currency": "USD",
        },
    }


def fetch_endpoint_model_ids(endpoint: str) -> set[str] | None:
    """IDs served through one API surface, per the endpoints filter.

    Returns None when the fetch fails; image-only models then keep
    their flags unverified, as in _update_openrouter.map_model.
    """
    url = "https://openrouter.ai/api/v1/models?endpoints=" + quote(endpoint, safe="")
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "llmcapa-catalog-updater/0.5"}
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = json.loads(response.read().decode("utf-8"))
        models = raw.get("data", raw)
        if not isinstance(models, list) or not models:
            return None
        return {str(m.get("id")) for m in models if m.get("id")}
    except Exception:  # noqa: BLE001
        return None


def load_models(path: Path) -> list[dict]:
    if path.exists():
        raw = json.loads(path.read_text(encoding="utf-8"))
    else:
        request = urllib.request.Request(
            "https://openrouter.ai/api/v1/models",
            headers={"User-Agent": "llmcapa-catalog-updater/0.5"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = json.loads(response.read().decode("utf-8"))
    return raw.get("data", raw)


def load_web_models(prefix: str = "") -> list[dict]:
    """Discover models from OpenRouter's frontend catalog.

    The public models page uses this JSON endpoint. It is used as a
    supplementary discovery source; the regular API snapshot remains the
    authoritative source when both sources contain the same model ID.
    """
    query = f"&q={quote(prefix)}" if prefix else ""
    url = (
        "https://openrouter.ai/api/frontend/v1/models/find?active=true&fmt=cards"
        + query
    )
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "llmcapa-catalog-updater/0.5",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        print(
            f"warning: failed to read OpenRouter web catalog for {prefix}: {exc}",
            file=sys.stderr,
        )
        return []

    models = (payload.get("data") or {}).get("models") or []
    records = []
    for model in models:
        model_id = model.get("slug") or ""
        endpoint = model.get("endpoint") or {}
        if prefix and not model_id.startswith(prefix + "/"):
            continue
        pricing = endpoint.get("pricing") or {}
        records.append(
            {
                "id": model_id,
                "name": model.get("name") or model_id,
                "context_length": model.get("context_length") or 0,
                "top_provider": {
                    "max_completion_tokens": endpoint.get("max_completion_tokens") or 0
                },
                "architecture": {
                    "input_modalities": model.get("input_modalities") or ["text"],
                    "output_modalities": model.get("output_modalities") or ["text"],
                    "tokenizer": "",
                },
                "pricing": {
                    "prompt": pricing.get("prompt") or "0",
                    "completion": pricing.get("completion") or "0",
                },
                "supported_parameters": endpoint.get("supported_parameters") or [],
                "knowledge_cutoff": model.get("knowledge_cutoff"),
            }
        )
    return records


def preserve_curated_computer_use(
    entry: dict,
    previous: dict | None,
    *,
    chat_ids: set[str] | None = None,
    response_ids: set[str] | None = None,
) -> dict:
    """Retain separately curated capabilities omitted by the route API."""
    previous = previous or {}
    for field in (
        "computer_use",
        "decision",
        "image",
        "audio",
        "video",
        "document",
        "embedding",
        "rerank",
        "spatial",
    ):
        capability = previous.get(field)
        if isinstance(capability, dict) and field not in entry:
            entry[field] = capability
    previous_extra = previous.get("extra")
    if isinstance(previous_extra, dict):
        entry["extra"] = {**previous_extra, **(entry.get("extra") or {})}
    if isinstance(previous.get("decision"), dict):
        # Decision routes use OpenRouter's Alpha Decisions endpoint, not
        # its generic Responses API. Preserve route-specific flags.
        for field in (
            "input_modalities",
            "output_modalities",
            "supports_chat_completion",
            "supports_responses_api",
        ):
            if field in previous:
                entry[field] = previous[field]
    # Same retention as _update_openrouter.preserve_openrouter_metadata:
    # image-only flags are verified through endpoint membership, so
    # when a surface's membership fetch was unavailable, keep the
    # previous record's flags instead of the mapper's defaults.
    out_modalities = entry.get("output_modalities") or []
    if "image" in out_modalities and "text" not in out_modalities:
        if chat_ids is None:
            for field in (
                "supports_chat_completion",
                "supports_streaming",
                "supports_function_calling",
                "supports_json_mode",
            ):
                if field in previous:
                    entry[field] = previous[field]
        if response_ids is None and "supports_responses_api" in previous:
            entry["supports_responses_api"] = previous["supports_responses_api"]
    return entry


def main() -> None:
    records = load_models(SNAPSHOT)
    chat_ids = fetch_endpoint_model_ids("/api/v1/chat/completions")
    response_ids = fetch_endpoint_model_ids("/api/v1/responses")
    grouped: dict[str, list[dict]] = {}
    for r in records:
        model_id = r.get("id", "")
        if "/" not in model_id or model_id.startswith("~"):
            continue
        prefix = model_id.split("/", 1)[0]
        grouped.setdefault(prefix, []).append(
            map_record(r, chat_ids=chat_ids, response_ids=response_ids)
        )

    # Supplement API discovery with public model pages. API records remain
    # authoritative; web-only records are added only when their IDs are absent.
    for prefix in sorted(grouped):
        api_ids = {entry["model_id"] for entry in grouped[prefix]}
        for web_record in load_web_models(prefix):
            if web_record["id"] not in api_ids:
                grouped[prefix].append(
                    map_record(web_record, chat_ids=chat_ids, response_ids=response_ids)
                )

    # Keep provider catalogs isolated; only the OpenRouter aggregate is refreshed.
    updates: dict[str, int] = {}

    # Keep the aggregate OpenRouter catalog in sync with the public frontend
    # catalog as well. This includes models visible on /models that are not
    # present in the regular API snapshot.
    openrouter_path = DATA_DIR / "openrouter.json"
    openrouter_payload = json.loads(openrouter_path.read_text(encoding="utf-8"))
    openrouter_existing = openrouter_payload.get("models", [])
    openrouter_by_id = {
        e.get("model_id").lower(): {**e, "provider": "openrouter"}
        for e in openrouter_existing
        if e.get("model_id")
    }
    # The API snapshot is authoritative for exact IDs; frontend-only records
    # are then added as a fallback.
    for entries in grouped.values():
        for entry in entries:
            # Do not erase a separately curated Computer Use harness annotation
            # when rebuilding the generic OpenRouter API capability record.
            preserve_curated_computer_use(
                entry,
                openrouter_by_id.get(entry["model_id"].lower()),
                chat_ids=chat_ids,
                response_ids=response_ids,
            )
            openrouter_by_id[entry["model_id"].lower()] = entry
    for web_record in load_web_models():
        entry = map_record(web_record, chat_ids=chat_ids, response_ids=response_ids)
        openrouter_by_id.setdefault(entry["model_id"].lower(), entry)
    openrouter_merged = sorted(
        openrouter_by_id.values(), key=lambda e: e["model_id"].lower()
    )
    openrouter_path.write_text(
        json.dumps({"models": openrouter_merged}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    updates["openrouter.json"] = len(openrouter_merged)

    print(json.dumps(updates, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
