"""Build/refresh xai.json from ListModels + docs.x.ai pricing.

Sources:
- _scratch_xai_listmodels_parsed.json (console ListModels dehydrated payload)
- https://docs.x.ai/developers/models (+ #pricing, model detail pages)
Shape: Capability JSON with pricing + extra (long-ctx / cache / specialty units)
"""

from __future__ import annotations

import json
from pathlib import Path

WORKDIR = Path(__file__).resolve().parents[1]
LISTMODELS = WORKDIR / "_scratch_xai_listmodels_parsed.json"
OUT = WORKDIR / "src" / "llmcapa" / "data" / "xai.json"
INSTALLED = (
    Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data" / "xai.json"
)
SOURCE = "https://docs.x.ai/developers/models"
IMAGE_GENERATION_SOURCE = (
    "https://docs.x.ai/developers/model-capabilities/images/generation.md"
)
IMAGE_OVERVIEW_SOURCE = "https://docs.x.ai/developers/model-capabilities/imagine.md"

# Long-context threshold used by xAI text models (docs + ListModels)
LONG_CTX_THRESHOLD = 200_000

# Official docs pricing for Imagine / Voice (not fully in ListModels LanguageModel)
IMAGINE_MODELS = json.loads(
    (WORKDIR / "scripts" / "metadata" / "imagine_models.json").read_text(
        encoding="utf-8"
    )
)

# Voice API (optional specialty entries — not chat LLMs)
VOICE_MODELS = json.loads(
    (WORKDIR / "scripts" / "metadata" / "voice_models.json").read_text(encoding="utf-8")
)

# Legacy models retained as deprecated (no longer on primary docs table)
LEGACY = json.loads(
    (WORKDIR / "scripts" / "metadata" / "xai_legacy.json").read_text(encoding="utf-8")
)
# Display / capability overrides keyed by model_id
DISPLAY = json.loads(
    (WORKDIR / "scripts" / "metadata" / "xai_display.json").read_text(encoding="utf-8")
)

KNOWLEDGE_CUTOFF = json.loads(
    (WORKDIR / "scripts" / "metadata" / "xai_knowledge_cutoff.json").read_text(
        encoding="utf-8"
    )
)

REASONING_EFFORT = json.loads(
    (WORKDIR / "scripts" / "metadata" / "xai_reasoning_effort.json").read_text(
        encoding="utf-8"
    )
)


# Only explicit xAI statements qualify as an unbounded model output limit.
# The Responses API default (128K) is not a model-specific hard limit.
DOCUMENTED_UNBOUNDED_OUTPUT = {
    "grok-4.7": "https://docs.x.ai/developers/grok-4-7",
    "grok-4.6": "https://docs.x.ai/developers/release-notes",
}


def _positive_int(value: object) -> int:
    """Interpret a documented token limit, ignoring zero/invalid placeholders."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return 0
    try:
        parsed = int(value)
    except ValueError:
        return 0
    return max(0, parsed)


def _output_limit(
    model_id: str, published: object, previous: dict | None
) -> tuple[int, str, str | None]:
    """Return schema-compatible value, evidence status, and provenance URL."""
    if model_id in DOCUMENTED_UNBOUNDED_OUTPUT:
        return 0, "documented_unbounded", DOCUMENTED_UNBOUNDED_OUTPUT[model_id]
    current = _positive_int(published)
    if current:
        return current, "published", SOURCE
    previous = previous or {}
    retained = _positive_int(previous.get("max_output_tokens"))
    if retained:
        previous_extra = previous.get("extra") or {}
        source = (
            previous_extra.get("max_output_tokens_source")
            if isinstance(previous_extra, dict)
            else None
        )
        return retained, "retained_previous", source
    return 0, "not_published", None


def _mods(nums: list[int] | None) -> list[str]:
    # ListModels: 1=text, 2=image (observed)
    mapping = {1: "text", 2: "image", 3: "audio", 4: "video"}
    out: list[str] = []
    for n in nums or [1]:
        name = mapping.get(int(n))
        if name and name not in out:
            out.append(name)
    return out or ["text"]


def _is_reasoning(name: str) -> bool:
    n = name.lower()
    if "non-reasoning" in n:
        return False
    if "reasoning" in n or "multi-agent" in n:
        return True
    return n in ("grok-4.7", "grok-4.5", "grok-4.3", "grok-build-0.1")


def _supports_effort(name: str) -> bool:
    return name in REASONING_EFFORT


def text_row(entry: dict, *, previous: dict | None = None) -> dict:
    mid = entry["name"]
    in_mods = _mods(entry.get("inputModalities"))
    out_mods = _mods(entry.get("outputModalities"))
    vision = "image" in in_mods
    reasoning = _is_reasoning(mid)
    ctx = int(entry.get("maxPromptLength") or entry.get("contextWindow") or 0)
    output_limit, output_status, output_source = _output_limit(
        mid, entry.get("maxCompletionLength"), previous
    )

    inp = float(entry["promptTextTokenPrice"])
    outp = float(entry["completionTextTokenPrice"])
    cache = entry.get("cachedPromptTokenPrice")
    long_in = entry.get("promptTextTokenPriceLongContext")
    long_cache = entry.get("cachedPromptTokenPriceLongContext")
    long_out = entry.get("completionTextTokenPriceLongContext")

    # Docs: long-context output often 2x when not specified in ListModels
    if long_out is None and long_in is not None:
        long_out = outp * 2.0

    aliases = list(entry.get("aliases") or [])
    or_alias = f"x-ai/{mid}"
    if or_alias not in aliases:
        aliases.append(or_alias)
    # compact family aliases for multi-agent
    if mid == "grok-4.20-multi-agent-0309" and "grok-4.20-multi-agent" not in aliases:
        aliases.insert(0, "grok-4.20-multi-agent")

    extra: dict = {
        "source": f"{SOURCE}/{mid}" if mid.startswith("grok-4") else SOURCE,
        "max_output_tokens_status": output_status,
    }
    if output_source:
        extra["max_output_tokens_source"] = output_source
    if cache is not None:
        extra["cached_input_per_1m"] = float(cache)
    if long_in is not None:
        extra["long_context_threshold_tokens"] = LONG_CTX_THRESHOLD
        extra["long_input_per_1m"] = float(long_in)
    if long_cache is not None:
        extra["long_cached_input_per_1m"] = float(long_cache)
    if long_out is not None:
        extra["long_output_per_1m"] = float(long_out)
    # batch discount observed on 4.3 family docs
    if mid.startswith(("grok-4.3", "grok-4.20", "grok-build")):
        extra["batch_discount"] = 0.2
    extra["regions"] = ["us-east-1"]

    row = {
        "provider": "xai",
        "model_id": mid,
        "display_name": DISPLAY.get(mid, mid),
        "context_window": ctx,
        "max_output_tokens": output_limit,
        "input_modalities": in_mods,
        "output_modalities": out_mods,
        "supports_function_calling": True,
        "supports_json_mode": True,
        "supports_streaming": True,
        "supports_vision": vision,
        "supports_reasoning": reasoning,
        "supports_chat_completion": True,
        "supports_responses_api": mid == "grok-4.7",
        "supports_reasoning_effort": _supports_effort(mid),
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": "",
        "knowledge_cutoff": KNOWLEDGE_CUTOFF.get(mid),
        "deprecated": False,
        "aliases": aliases,
        "license_type": "api",
        "pricing": {
            "input_per_1m": inp,
            "output_per_1m": outp,
            "currency": "USD",
        },
        "extra": extra,
    }
    if mid in REASONING_EFFORT:
        row["reasoning_effort_values"] = REASONING_EFFORT[mid]
    return row


def specialty_row(
    spec: dict, *, deprecated: bool = False, previous: dict | None = None
) -> dict:
    deprecated = deprecated or bool(spec.get("deprecated", False))
    limit, status, source = _output_limit(
        spec["model_id"], spec.get("max_output_tokens"), previous
    )
    if status == "not_published" and "text" not in spec["output_modalities"]:
        status = "not_applicable"
    extra = dict(spec["extra"])
    extra["max_output_tokens_status"] = status
    if source:
        extra["max_output_tokens_source"] = source
    row = {
        "provider": "xai",
        "model_id": spec["model_id"],
        "display_name": spec["display_name"],
        "context_window": 0,
        "max_output_tokens": limit,
        "input_modalities": spec["input_modalities"],
        "output_modalities": spec["output_modalities"],
        "supports_function_calling": False,
        "supports_json_mode": False,
        "supports_streaming": True,
        "supports_vision": "image" in spec["input_modalities"],
        "supports_reasoning": False,
        "supports_chat_completion": False,
        "supports_responses_api": False,
        "supports_reasoning_effort": False,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "deprecated": deprecated,
        "aliases": [],
        "license_type": "api",
        "pricing": {
            "input_per_1m": None,
            "output_per_1m": None,
            "currency": "USD",
        },
        "extra": extra,
    }
    if spec.get("image") is not None:
        row["image"] = dict(spec["image"])
    return row


def legacy_row(spec: dict, *, previous: dict | None = None) -> dict:
    limit, status, source = _output_limit(
        spec["model_id"], spec.get("max_output_tokens"), previous
    )
    extra = {
        "note": "legacy; not listed on current docs.x.ai models primary table",
        "source": "retained from prior catalog",
        "max_output_tokens_status": status,
    }
    if source:
        extra["max_output_tokens_source"] = source
    return {
        "provider": "xai",
        "model_id": spec["model_id"],
        "display_name": spec["display_name"],
        "context_window": spec["context_window"],
        "max_output_tokens": limit,
        "input_modalities": spec["input_modalities"],
        "output_modalities": spec["output_modalities"],
        "supports_function_calling": True,
        "supports_json_mode": True,
        "supports_streaming": True,
        "supports_vision": spec["supports_vision"],
        "supports_reasoning": spec["supports_reasoning"],
        "supports_chat_completion": True,
        "supports_responses_api": False,
        "supports_reasoning_effort": spec["supports_reasoning_effort"],
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": "",
        "knowledge_cutoff": None,
        "deprecated": True,
        "aliases": list(spec["aliases"]),
        "license_type": "api",
        "pricing": dict(spec["pricing"]),
        "extra": extra,
    }


LISTMODELS_FALLBACK = False


def load_listmodels() -> list[dict]:
    global LISTMODELS_FALLBACK
    LISTMODELS_FALLBACK = False
    try:
        raw = json.loads(LISTMODELS.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        # Fresh checkouts lack the ignored scratch snapshot. Fetch directly
        # from the official source instead of failing before that attempt.
        raw = []
    # Refresh from the official Markdown endpoint on every run; structured
    # snapshots can still be stale and omit newly released models.
    try:
        from _scrape_xai import fetch, parse

        refreshed = parse(fetch())
        if refreshed:
            raw = refreshed
            LISTMODELS.write_text(
                json.dumps(refreshed, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    except Exception:  # noqa: BLE001, S110
        pass  # Continue with the cached snapshot if the official docs are unavailable.
    if isinstance(raw, dict):
        raw = raw.get("models") or raw.get("data") or []
    if not isinstance(raw, list):
        raw = []
    if not raw:
        LISTMODELS_FALLBACK = True
        try:
            json.loads(OUT.read_text(encoding="utf-8")).get("models", [])
            return []
        except (OSError, json.JSONDecodeError):
            return []
    # dedupe by name (payload may repeat)
    seen: set[str] = set()
    out: list[dict] = []
    for e in raw:
        if not isinstance(e, dict):
            continue
        name = e.get("name")
        if not name or name in seen:
            continue
        # skip pure image/video modality models if present without text prices
        if e.get("promptTextTokenPrice") is None:
            continue
        seen.add(name)
        out.append(e)
    return out


def apply_server_compaction(models: list[dict]) -> None:
    """Mark server-side compaction for Grok language models.

    xAI documents the on-demand compaction endpoint
    (``POST /v1/responses/compact``) for its Responses API without
    scoping it per model, and the catalog's own responses flag is a
    stale hand-kept value that only marks grok-4.7, so the
    provider-level rule covers every chat-capable text model
    (owner decision, 2026-12-09). xAI parses but does not execute
    ``context_management``, so only the on-demand form is marked.
    """
    for model in models:
        if model.get("supports_chat_completion") and "text" in (
            model.get("output_modalities") or []
        ):
            model["supports_server_compaction"] = True
            model["server_compaction_forms"] = ["on_demand"]
        elif model.get("supports_server_compaction"):
            model["supports_server_compaction"] = False
            model.pop("server_compaction_forms", None)


def build() -> list[dict]:
    models: list[dict] = []
    try:
        prior_rows = json.loads(OUT.read_text(encoding="utf-8")).get("models", [])
    except (OSError, ValueError, TypeError):
        prior_rows = []
    previous = {
        row["model_id"]: row
        for row in prior_rows
        if isinstance(row, dict) and isinstance(row.get("model_id"), str)
    }
    discovered = load_listmodels()
    if LISTMODELS_FALLBACK:
        try:
            return json.loads(OUT.read_text(encoding="utf-8")).get("models", [])
        except (OSError, json.JSONDecodeError):
            return []
    for e in discovered:
        models.append(text_row(e, previous=previous.get(e["name"])))
    for spec in IMAGINE_MODELS:
        models.append(specialty_row(spec, previous=previous.get(spec["model_id"])))
    for spec in VOICE_MODELS:
        models.append(specialty_row(spec, previous=previous.get(spec["model_id"])))
    for spec in LEGACY:
        models.append(legacy_row(spec, previous=previous.get(spec["model_id"])))
    apply_server_compaction(models)
    return models


def main() -> None:
    models = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {"models": models}
    OUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    # The portable updater writes directly to the repository catalog.

    active = sum(1 for m in models if not m.get("deprecated"))
    deprecated = sum(1 for m in models if m.get("deprecated"))
    priced = sum(
        1 for m in models if (m.get("pricing") or {}).get("input_per_1m") is not None
    )
    print(
        f"xai.json: {len(models)} models "
        f"(active={active} / deprecated={deprecated} / priced={priced})",
        flush=True,
    )


if __name__ == "__main__":
    main()
    from _image_capability_postprocess import apply

    apply(providers={"xai"})
