"""Build/refresh openrouter.json from OpenRouter public Models API.

Sources:
- GET https://openrouter.ai/api/v1/models  (live; scratch _scratch_openrouter_models.json)
- Decisions roster: GET https://openrouter.ai/api/v1/models?output_modalities=decisions
  (the unfiltered list omits decision models; see the Decisions guide)
- Docs: https://openrouter.ai/docs
- Pricing page: https://openrouter.ai/models

OpenRouter prices are USD **per token** in the API (`prompt`/`completion`).
Catalog stores USD **per 1M tokens** (× 1_000_000).

Special routers with prompt=-1 keep the catalog convention
input_per_1m = -1_000_000 (dynamic / routed pricing).
"""

from __future__ import annotations

import copy
import json
import shutil
import ssl
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WORKDIR = Path(__file__).resolve().parents[1]
OUT = WORKDIR / "src" / "llmcapa" / "data" / "openrouter.json"
INSTALLED = (
    Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data" / "openrouter.json"
)
SCRATCH = WORKDIR / "_scratch_openrouter_models.json"
API_URL = "https://openrouter.ai/api/v1/models"
SOURCE_DOCS = "https://openrouter.ai/docs"
SOURCE_MODELS = "https://openrouter.ai/models"
BASE_URL = "https://openrouter.ai/api/v1"
DECISIONS_URL = "https://openrouter.ai/api/alpha/decisions"
DECISIONS_DOCS = (
    "https://openrouter.ai/docs/api/api-reference/alphadecisions/"
    "submit-a-decisions-questions-and-answers-request"
)
DECISIONS_API_URL = f"{API_URL}?output_modalities=decisions"
SYSTEMONE_URL = "https://openrouter.ai/api/v1/systemone"
FRONTEND_API_URL = (
    "https://openrouter.ai/api/frontend/v1/models/find?active=true&fmt=cards"
)

# Catalog convention for dynamic/router pricing (matches prior openrouter.json)
DYNAMIC_PRICE = -1_000_000.0

# Effort values commonly accepted via OpenRouter reasoning_effort
DEFAULT_EFFORT = ["none", "minimal", "low", "medium", "high", "xhigh"]


def apply_openrouter_tool_search(models: list[dict]) -> None:
    """Record OpenRouter's provider-side Tool Search on every catalog route.

    Only the flag is written; the detail profile is master data in
    llmcapa._masters and is attached at load time.
    """
    for model in models:
        model["supports_tool_search"] = True
        model.pop("tool_search", None)


# Synthetic "~latest" convenience aliases (not in API; keep for clients)
# Prices are approximate shells from prior catalog / flagship rates.
LATEST_ALIASES: list[dict[str, Any]] = [
    {
        "model_id": "~anthropic/claude-opus-latest",
        "display_name": "OpenRouter ~ Claude Opus (latest)",
        "resolves_hint": "anthropic/claude-opus-*",
        "ctx": 200_000,
        "max_out": 32_000,
        "input": 5.0,
        "output": 25.0,
        "vision": True,
        "reasoning": True,
    },
    {
        "model_id": "~anthropic/claude-sonnet-latest",
        "display_name": "OpenRouter ~ Claude Sonnet (latest)",
        "resolves_hint": "anthropic/claude-sonnet-*",
        "ctx": 1_000_000,
        "max_out": 64_000,
        "input": 3.0,
        "output": 15.0,
        "vision": True,
        "reasoning": True,
    },
    {
        "model_id": "~anthropic/claude-haiku-latest",
        "display_name": "OpenRouter ~ Claude Haiku (latest)",
        "resolves_hint": "anthropic/claude-haiku-*",
        "ctx": 200_000,
        "max_out": 64_000,
        "input": 1.0,
        "output": 5.0,
        "vision": True,
        "reasoning": True,
    },
    {
        "model_id": "~anthropic/claude-fable-latest",
        "display_name": "OpenRouter ~ Claude Fable (latest)",
        "resolves_hint": "anthropic/claude-fable-*",
        "ctx": 200_000,
        "max_out": 32_000,
        "input": 10.0,
        "output": 50.0,
        "vision": True,
        "reasoning": True,
    },
    {
        "model_id": "~google/gemini-flash-latest",
        "display_name": "OpenRouter ~ Gemini Flash (latest)",
        "resolves_hint": "google/gemini-*-flash*",
        "ctx": 1_048_576,
        "max_out": 65_536,
        "input": 0.3,
        "output": 2.5,
        "vision": True,
        "reasoning": True,
    },
    {
        "model_id": "~google/gemini-pro-latest",
        "display_name": "OpenRouter ~ Gemini Pro (latest)",
        "resolves_hint": "google/gemini-*-pro*",
        "ctx": 1_048_576,
        "max_out": 65_536,
        "input": 1.25,
        "output": 10.0,
        "vision": True,
        "reasoning": True,
    },
    {
        "model_id": "~openai/gpt-latest",
        "display_name": "OpenRouter ~ OpenAI GPT (latest flagship)",
        "resolves_hint": "openai/gpt-*",
        "ctx": 400_000,
        "max_out": 100_000,
        "input": 5.0,
        "output": 15.0,
        "vision": True,
        "reasoning": True,
    },
    {
        "model_id": "~openai/gpt-mini-latest",
        "display_name": "OpenRouter ~ OpenAI GPT mini (latest)",
        "resolves_hint": "openai/gpt-*-mini*",
        "ctx": 400_000,
        "max_out": 100_000,
        "input": 0.4,
        "output": 1.6,
        "vision": True,
        "reasoning": True,
    },
    {
        "model_id": "~x-ai/grok-latest",
        "display_name": "OpenRouter ~ xAI Grok (latest)",
        "resolves_hint": "x-ai/grok-*",
        "ctx": 256_000,
        "max_out": 64_000,
        "input": 2.0,
        "output": 6.0,
        "vision": True,
        "reasoning": True,
    },
]


def fetch_models() -> list[dict]:
    """Fetch live API; fall back to scratch if network fails."""
    try:
        req = urllib.request.Request(
            API_URL,
            headers={
                "User-Agent": "llmcapa-updater/1.0",
                "Accept": "application/json",
            },
        )
        ctx = ssl._create_unverified_context()
        with urllib.request.urlopen(req, timeout=90, context=ctx) as resp:
            data = json.load(resp)
        models = data.get("data") or data
        if not isinstance(models, list) or not models:
            raise RuntimeError("empty models list from API")
        SCRATCH.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        print(f"fetched live API: {len(models)} models → {SCRATCH.name}", flush=True)
        return models
    except Exception as exc:
        print(f"live fetch failed ({exc}); using scratch if present", flush=True)
        if SCRATCH.exists():
            data = json.loads(SCRATCH.read_text(encoding="utf-8"))
            models = data.get("data") or data
            print(f"scratch: {len(models)} models", flush=True)
            return models
        raise


def fetch_endpoint_model_ids(endpoint: str) -> set[str] | None:
    """IDs of the models OpenRouter serves through one API surface.

    The models API documents an ``endpoints`` query filter that lists
    the models usable through that surface (for example
    ``/api/v1/chat/completions``). Returns None when the fetch fails;
    callers then fall back to the output-modality rule.
    """
    url = f"{API_URL}?endpoints={urllib.parse.quote(endpoint, safe='')}"
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "llmcapa-updater/1.0",
                "Accept": "application/json",
            },
        )
        ctx = ssl._create_unverified_context()
        with urllib.request.urlopen(req, timeout=90, context=ctx) as resp:
            data = json.load(resp)
        models = data.get("data") or data
        if not isinstance(models, list) or not models:
            return None
        return {str(m.get("id")) for m in models if m.get("id")}
    except Exception as exc:  # noqa: BLE001
        print(f"endpoints fetch failed for {endpoint} ({exc})", flush=True)
        return None


def fetch_frontend_models() -> list[dict]:
    """Discover active models shown in OpenRouter's public /models catalog."""
    req = urllib.request.Request(
        FRONTEND_API_URL,
        headers={
            "User-Agent": "llmcapa-updater/1.0",
            "Accept": "application/json",
        },
    )
    ctx = ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(req, timeout=60, context=ctx) as resp:
            payload = json.load(resp)
    except Exception as exc:  # noqa: BLE001
        print(f"frontend catalog fetch failed: {exc}", flush=True)
        return []

    cards = (payload.get("data") or {}).get("models") or []
    records = []
    for card in cards:
        model_id = card.get("slug") or ""
        if not model_id:
            continue
        endpoint = card.get("endpoint") or {}
        architecture = {
            "modality": card.get("modality"),
            "input_modalities": card.get("input_modalities") or ["text"],
            "output_modalities": card.get("output_modalities") or ["text"],
            "tokenizer": card.get("tokenizer") or "",
            "instruct_type": card.get("instruct_type"),
        }
        records.append(
            {
                "id": model_id,
                "canonical_slug": card.get("canonical_slug"),
                "name": card.get("name") or model_id,
                "description": card.get("description"),
                "created": card.get("created"),
                "context_length": card.get("context_length") or 0,
                "architecture": architecture,
                "pricing": endpoint.get("pricing") or card.get("pricing") or {},
                "top_provider": {
                    "context_length": endpoint.get("context_length")
                    or card.get("context_length"),
                    "max_completion_tokens": endpoint.get("max_completion_tokens"),
                    "is_moderated": endpoint.get("is_moderated"),
                },
                "supported_parameters": endpoint.get("supported_parameters") or [],
                "knowledge_cutoff": card.get("knowledge_cutoff"),
                "expiration_date": card.get("expiration_date"),
                "catalog_source": FRONTEND_API_URL,
            }
        )
    return records


def add_frontend_models(raw_models: list[dict]) -> list[dict]:
    """Add public /models entries missing from the authoritative API snapshot."""
    known = {str(m.get("id", "")).casefold() for m in raw_models}
    added = 0
    for model in fetch_frontend_models():
        model_id = str(model.get("id", ""))
        normalized_id = model_id.casefold()
        if not model_id or normalized_id in known:
            continue
        raw_models.append(model)
        known.add(normalized_id)
        added += 1
    print(f"frontend-only models added: {added}", flush=True)
    return raw_models


def fetch_decision_models() -> list[dict]:
    """Fetch the official Decisions roster from the Models API.

    The Decisions guide documents ``GET /api/v1/models?output_modalities=
    decisions`` as the way to list decision models; the unfiltered list
    omits them entirely.  The roster is a correctness input for the
    decision records, so a failed fetch stops the refresh instead of
    silently keeping stale decision data.
    """
    try:
        req = urllib.request.Request(
            DECISIONS_API_URL,
            headers={
                "User-Agent": "llmcapa-updater/1.0",
                "Accept": "application/json",
            },
        )
        ctx = ssl._create_unverified_context()
        with urllib.request.urlopen(req, timeout=90, context=ctx) as resp:
            data = json.load(resp)
    except Exception as exc:
        raise RuntimeError(f"decisions roster fetch failed: {exc}") from exc
    models = data.get("data") or data
    if not isinstance(models, list) or not models:
        raise RuntimeError("empty decisions roster from API")
    print(f"fetched decisions roster: {len(models)} models", flush=True)
    return models


def add_decision_models(raw_models: list[dict]) -> list[dict]:
    """Merge the Decisions roster into the other sources' models.

    A roster model no other source carries is appended whole.  A
    roster model whose ID is already present (a chat model that
    also serves decisions, e.g. typesafe/jev-1.14) keeps its own
    record; only the roster's output modalities are merged in, so
    map_model() still shapes its decision block.
    """
    by_id = {str(m.get("id", "")).casefold(): m for m in raw_models}
    added = 0
    merged = 0
    for model in fetch_decision_models():
        model_id = str(model.get("id", ""))
        if not model_id:
            continue
        existing = by_id.get(model_id.casefold())
        if existing is None:
            raw_models.append(model)
            by_id[model_id.casefold()] = model
            added += 1
            continue
        arch = existing.setdefault("architecture", {})
        out = list(arch.get("output_modalities") or [])
        roster_out = (model.get("architecture") or {}).get("output_modalities") or []
        changed = False
        for modality in roster_out:
            if modality not in out:
                out.append(modality)
                changed = True
        if changed:
            arch["output_modalities"] = out
            merged += 1
    print(f"decisions-only models added: {added}", flush=True)
    print(f"decisions modality merged into existing: {merged}", flush=True)
    return raw_models


# Decision routes are not hand-listed here anymore.  The official
# Decisions guide documents the roster query
# ``GET /api/v1/models?output_modalities=decisions``; add_decision_models()
# merges that roster into the refresh and map_model() shapes every
# decisions-modality record from it.  Per-model decision detail the API
# does not state (question kinds, upstream protocol, ...) stays curated in
# OPENROUTER_DECISION_MODEL_META below.


OPENROUTER_DECISION_MODEL_META: dict[str, dict[str, Any]] = {
    "cloudflare/clef": {
        "question_kinds": ["noul", "choice", "score"],
        "upstream_protocol": "systemone-compatible",
        "upstream_endpoint": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/cloudflare/clef",
        "calibrated_confidence": True,
    },
    "cloudflare/clef-flash": {
        "question_kinds": ["noul", "choice", "score"],
        "upstream_protocol": "systemone-compatible",
        "upstream_endpoint": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/@cf/cloudflare/clef-flash",
        "calibrated_confidence": True,
    },
    "jaredpalmer/kev-4b": {
        "question_kinds": ["noul", "choice", "score"],
        "upstream_protocol": "typesafe-systemone-compatible",
        "upstream_endpoint_path": "/v1/systemone",
        "calibrated_confidence": True,
    },
    "openai/gpt-6-luna-decisions": {
        "question_kinds": ["predicate", "choice", "score"],
        "answer_fields": [
            "type",
            "probability",
            "choice",
            "score",
            "probabilities",
            "confidence",
        ],
        "upstream_protocol": "openai-decisions-v1",
        "upstream_endpoint": "https://api.openai.com/v1/decisions",
    },
    "respan/span-01": {
        "question_kinds": ["noul"],
        "answer_fields": ["noul", "probabilities"],
        "returns_confidence": False,
        "upstream_protocol": "not-documented",
    },
    "respan/span-01-lite": {
        "question_kinds": ["noul"],
        "answer_fields": ["noul", "probabilities"],
        "returns_confidence": False,
        "upstream_protocol": "not-documented",
    },
    "togethercomputer/tev1-4b-experimental": {
        "question_kinds": ["choice"],
        "answer_fields": ["choice"],
        "returns_probabilities": False,
        "returns_confidence": None,
        "parallel_questions": False,
        "free_form_text": True,
        "type_errors_possible": True,
        "upstream_protocol": "openai-compatible-chat-completions",
        "upstream_endpoint_path": "/v1/chat/completions",
        "systemone_schema_compatible": False,
        "chat_completion": True,
    },
    "typesafe/jev-1.13": {
        "question_kinds": ["choice", "score", "noul"],
        "answer_fields": [
            "choice",
            "score",
            "noul",
            "probabilities",
            "confidence",
        ],
        "calibrated_confidence": True,
        "endpoints": [DECISIONS_URL, SYSTEMONE_URL],
        "typesafe_sdk_compatibility": True,
    },
    "~typesafe/jev-latest": {
        "question_kinds": ["choice", "score", "noul"],
        "answer_fields": [
            "choice",
            "score",
            "noul",
            "probabilities",
            "confidence",
        ],
        "calibrated_confidence": True,
        "endpoints": [DECISIONS_URL, SYSTEMONE_URL],
        "typesafe_sdk_compatibility": True,
    },
    "upstage/solar-decide": {
        "question_kinds": ["noul", "choice", "score"],
        "upstream_protocol": "systemone-compatible",
        "upstream_endpoint_path": "/v1/systemone",
        "calibrated_confidence": True,
    },
    "upstage/solar-decide-flash": {
        "question_kinds": ["noul", "choice", "score"],
        "upstream_protocol": "systemone-compatible",
        "upstream_endpoint_path": "/v1/systemone",
        "calibrated_confidence": True,
    },
}


def per_token_to_1m(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f < 0:
        return DYNAMIC_PRICE
    # API is USD per token
    return round(f * 1_000_000.0, 6)


def parse_cutoff(raw: Any) -> str | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        # unix seconds
        try:
            return datetime.fromtimestamp(int(raw), tz=timezone.utc).strftime("%Y-%m")
        except (OSError, ValueError, OverflowError):
            return None
    s = str(raw).strip()
    if not s:
        return None
    # already YYYY-MM or YYYY-MM-DD
    if len(s) >= 7 and s[4] == "-":
        return s[:7]
    return s


def ts_to_iso(ts: Any) -> str | None:
    if ts is None:
        return None
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError, OverflowError):
        return None


_MODALITY_CANONICAL = {"embeddings": "embedding", "decisions": "decision"}


def _normalize_modalities(values: list) -> list:
    """Canonicalize modality spellings and drop duplicates.

    The Models API, the frontend cards and the Decisions roster do not
    share one vocabulary ("embeddings"/"decisions" vs the catalog's
    "embedding"/"decision").  Every source funnels through map_model(),
    so normalize here once.
    """
    out: list = []
    for value in values:
        canonical = _MODALITY_CANONICAL.get(value, value)
        if canonical not in out:
            out.append(canonical)
    return out


def map_model(
    raw: dict,
    *,
    chat_ids: set[str] | None = None,
    response_ids: set[str] | None = None,
) -> dict:
    mid = raw.get("id") or ""
    arch = raw.get("architecture") or {}
    pricing_raw = raw.get("pricing") or {}
    top = raw.get("top_provider") or {}
    params = list(raw.get("supported_parameters") or [])
    params_set = set(params)

    in_mod = list(arch.get("input_modalities") or ["text"])
    out_mod = list(arch.get("output_modalities") or ["text"])
    # normalize empty
    if not in_mod:
        in_mod = ["text"]
    if not out_mod:
        out_mod = ["text"]
    in_mod = _normalize_modalities(in_mod)
    out_mod = _normalize_modalities(out_mod)

    vision = any(x in in_mod for x in ("image", "video"))
    has_audio_in = "audio" in in_mod
    has_file = "file" in in_mod
    has_image_out = "image" in out_mod
    has_audio_out = "audio" in out_mod
    has_embedding_out = "embedding" in out_mod

    tools = "tools" in params_set or "tool_choice" in params_set
    json_mode = "response_format" in params_set or "structured_outputs" in params_set
    reasoning = (
        "reasoning" in params_set
        or "include_reasoning" in params_set
        or "reasoning_effort" in params_set
        or bool(raw.get("reasoning"))
    )
    effort = "reasoning_effort" in params_set
    decision_spec = OPENROUTER_DECISION_MODEL_META.get(mid)
    # Chat Completions and the Responses transport answer with text, so
    # only text-output models are chat models. Models that output no
    # text are served by dedicated endpoints instead (speech,
    # transcription, video, rerank, embeddings, 3D generation). A
    # decision model curated as chat-reachable also keeps the flags.
    chat = "text" in out_mod or bool((decision_spec or {}).get("chat_completion"))
    responses = chat
    if has_image_out and "text" not in out_mod:
        # Image-only models are the exception to the output rule: some
        # are served only by the Images API, others also answer Chat
        # Completions, and the output list alone cannot tell which.
        # The models API can, through its endpoints filter, so use the
        # fetched membership when available. Without it the flags
        # stay unverified: they start at True here, and the preserve
        # step keeps the previous record's verified values instead.
        # Membership is only applied to image-only models: absence
        # from a roster snapshot must not clear the flags of a text
        # model, because delisting is handled by the retirement flow.
        chat = True
        responses = True
        if chat_ids is not None:
            chat = mid in chat_ids
        if response_ids is not None:
            responses = mid in response_ids
        else:
            responses = chat
    # In this mapping the top-level streaming flag belongs to the
    # chat-route flag set (streaming over the chat/responses
    # transports). The audio/video capability blocks keep their own
    # surface-specific streaming values and are not derived from it
    # here; the generic postprocess derivation is Issue #104's topic.
    streaming = chat

    pin = per_token_to_1m(pricing_raw.get("prompt"))
    pout = per_token_to_1m(pricing_raw.get("completion"))
    is_dynamic = pin == DYNAMIC_PRICE or pout == DYNAMIC_PRICE
    is_free = (
        pin == 0.0
        and pout == 0.0
        and not is_dynamic
        and (":free" in mid or mid.endswith("/free") or mid == "openrouter/free")
    ) or (
        pin == 0.0
        and pout == 0.0
        and float(pricing_raw.get("prompt") or 1) == 0
        and float(pricing_raw.get("completion") or 1) == 0
    )

    ctx = int(raw.get("context_length") or top.get("context_length") or 0)
    max_out = top.get("max_completion_tokens")
    if max_out is None:
        max_out = 0
    else:
        try:
            max_out = int(max_out)
        except (TypeError, ValueError):
            max_out = 0

    # license
    if is_dynamic or mid.startswith("openrouter/"):
        license_type = "special"
    elif is_free or (pin == 0.0 and pout == 0.0):
        license_type = "free"
    else:
        license_type = "api"

    # deprecated via expiration_date in the past
    deprecated = False
    exp = raw.get("expiration_date")
    exp_iso = None
    if exp:
        exp_iso = str(exp)[:10] if not isinstance(exp, (int, float)) else ts_to_iso(exp)
        try:
            if exp_iso and exp_iso < datetime.now(timezone.utc).strftime("%Y-%m-%d"):
                deprecated = True
        except Exception:  # noqa: BLE001, S110
            pass

    aliases: list[str] = []
    # short id without org if unique-looking
    if "/" in mid:
        short = mid.split("/", 1)[1]
        aliases.append(short)
    # openrouter/ prefix form
    if not mid.startswith("openrouter/"):
        aliases.append(f"openrouter/{mid}")
    canonical = raw.get("canonical_slug")
    if canonical and canonical != mid and canonical not in aliases:
        aliases.append(canonical)

    # pricing block
    if pin is None and pout is None:
        pricing = None
    else:
        pricing = {
            "input_per_1m": pin if pin is not None else 0.0,
            "output_per_1m": pout if pout is not None else 0.0,
            "currency": "USD",
        }

    # cache / extra pricing from API (per-token → per 1M)
    cache_read = per_token_to_1m(pricing_raw.get("input_cache_read"))
    cache_write = per_token_to_1m(pricing_raw.get("input_cache_write"))
    cache_write_1h = per_token_to_1m(pricing_raw.get("input_cache_write_1h"))
    web_search = None
    if pricing_raw.get("web_search") is not None:
        try:
            # web_search is typically USD per request, not per token
            web_search = float(pricing_raw["web_search"])
        except (TypeError, ValueError):
            web_search = None
    image_price = per_token_to_1m(pricing_raw.get("image"))
    image_out_price = per_token_to_1m(pricing_raw.get("image_output"))
    audio_price = per_token_to_1m(pricing_raw.get("audio"))
    audio_out_price = per_token_to_1m(pricing_raw.get("audio_output"))
    internal_reasoning = per_token_to_1m(pricing_raw.get("internal_reasoning"))

    native_provider = mid.split("/", 1)[0] if "/" in mid else "openrouter"

    extra: dict[str, Any] = {
        "source": raw.get("catalog_source") or API_URL,
        "docs": SOURCE_DOCS,
        "models_page": SOURCE_MODELS,
        "base_url": BASE_URL,
        "native_provider": native_provider,
        "canonical_slug": canonical,
        "hugging_face_id": raw.get("hugging_face_id") or None,
        "modality": arch.get("modality"),
        "tokenizer": arch.get("tokenizer"),
        "instruct_type": arch.get("instruct_type"),
        "top_provider": {
            "context_length": top.get("context_length"),
            "max_completion_tokens": top.get("max_completion_tokens"),
            "is_moderated": top.get("is_moderated"),
        },
        "supported_parameters": params,
        "created": ts_to_iso(raw.get("created")),
        "description": (raw.get("description") or "")[:400] or None,
    }
    if exp_iso:
        extra["expiration_date"] = exp_iso
    if is_dynamic:
        extra["pricing_note"] = (
            "dynamic/router pricing (API prompt=-1); billed at routed model rate"
        )
        extra["dynamic_pricing"] = True
    if is_free or (pin == 0.0 and pout == 0.0 and not is_dynamic):
        extra["free_tier"] = True
    if cache_read is not None:
        extra["cache_read_per_1m"] = cache_read
    if cache_write is not None:
        extra["cache_write_per_1m"] = cache_write
    if cache_write_1h is not None:
        extra["cache_write_1h_per_1m"] = cache_write_1h
    if web_search is not None:
        extra["web_search_per_request_usd"] = web_search
    if image_price is not None:
        extra["image_input_per_1m"] = image_price
    if image_out_price is not None:
        extra["image_output_per_1m"] = image_out_price
    if audio_price is not None:
        extra["audio_input_per_1m"] = audio_price
    if audio_out_price is not None:
        extra["audio_output_per_1m"] = audio_out_price
    if internal_reasoning is not None:
        extra["internal_reasoning_per_1m"] = internal_reasoning
    if pricing_raw.get("overrides"):
        extra["pricing_overrides"] = pricing_raw.get("overrides")
    if raw.get("default_parameters"):
        # strip nulls
        dp = {
            k: v for k, v in (raw["default_parameters"] or {}).items() if v is not None
        }
        if dp:
            extra["default_parameters"] = dp
    if raw.get("per_request_limits"):
        extra["per_request_limits"] = raw["per_request_limits"]
    if raw.get("reasoning"):
        extra["reasoning_meta"] = raw["reasoning"]
    if raw.get("links"):
        extra["links"] = raw["links"]
    # keep benchmarks compact (counts only) to avoid huge JSON
    benches = raw.get("benchmarks")
    if isinstance(benches, dict) and benches:
        extra["benchmarks_present"] = {
            k: (len(v) if isinstance(v, list) else 1) for k, v in benches.items()
        }

    features: list[str] = []
    if tools:
        features.append("tools")
    if json_mode:
        features.append("structured_outputs")
    if reasoning:
        features.append("reasoning")
    if effort:
        features.append("reasoning_effort")
    if vision:
        features.append("vision")
    if has_audio_in:
        features.append("audio_input")
    if has_audio_out:
        features.append("audio_output")
    if has_file:
        features.append("file_input")
    if has_image_out:
        features.append("image_output")
    if has_embedding_out:
        features.append("embeddings")
    if "web_search_options" in params_set:
        features.append("web_search")
    if is_dynamic:
        features.append("router")
    if features:
        extra["features"] = features

    # drop None values from extra one level
    extra = {k: v for k, v in extra.items() if v is not None}

    row: dict[str, Any] = {
        "provider": "openrouter",
        "model_id": mid,
        "display_name": raw.get("name") or mid,
        "context_window": ctx,
        "max_output_tokens": max_out,
        "input_modalities": in_mod,
        "output_modalities": out_mod,
        "supports_function_calling": tools and chat,
        "supports_json_mode": json_mode and chat,
        "supports_streaming": streaming,
        "supports_vision": vision,
        "supports_reasoning": reasoning,
        "supports_chat_completion": chat,
        # The Responses transport answers with text like Chat
        # Completions, so it follows the same output rule. (The flag
        # records the gateway transport, not a model-native API.)
        "supports_responses_api": responses,
        "supports_reasoning_effort": effort,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": arch.get("tokenizer") or "",
        "knowledge_cutoff": parse_cutoff(raw.get("knowledge_cutoff")),
        "deprecated": deprecated,
        "aliases": aliases,
        "license_type": license_type,
        "pricing": pricing,
        "extra": extra,
    }
    if effort:
        row["reasoning_effort_values"] = list(DEFAULT_EFFORT)

    if decision_spec is not None or "decision" in out_mod:
        chat_decision = bool((decision_spec or {}).get("chat_completion"))
        if not chat_decision and "text" not in out_mod:
            # Decision-only model: it serves the Decisions endpoint,
            # which is not the OpenAI-compatible chat API, so none of
            # the chat-route flags apply.  Models curated as
            # chat-completion decisions (chat_decision) and dual
            # chat+decision models keep their chat flags.
            row["supports_responses_api"] = False
            row["supports_chat_completion"] = False
            row["supports_streaming"] = False
            row["supports_function_calling"] = False
            row["supports_json_mode"] = False
        endpoint = f"{BASE_URL}/chat/completions" if chat_decision else DECISIONS_URL
        checked_today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if decision_spec is None:
            # Roster-derived decision model without curated detail: record
            # only what the API itself states.  Question kinds and the
            # upstream protocol stay unknown until the model is curated in
            # OPENROUTER_DECISION_MODEL_META.
            row["decision"] = {
                "decision": True,
                "question_kinds": [],
                "answer_fields": [
                    "type",
                    "noul",
                    "choice",
                    "score",
                    "probabilities",
                    "confidence",
                    "legend",
                ],
                "returns_probabilities": None,
                "returns_confidence": None,
                "calibrated_confidence": None,
                "parallel_questions": None,
                "free_form_text": False,
                "type_errors_possible": False,
                "deterministic": None,
                "state_shapes": ["string", "json_object", "array"],
                "max_state_tokens": None,
                "max_total_tokens": ctx or None,
                "output_token_billing": False if pout == 0.0 else None,
                "endpoints": [endpoint],
                "source_url": f"https://openrouter.ai/{mid}",
                "checked_at": checked_today,
                "status": "documented",
                "extra": {
                    "endpoint_protocol": "openrouter-alpha-decisions",
                    "upstream_provider": native_provider,
                    "endpoint_docs": DECISIONS_DOCS,
                },
            }
        else:
            decision_extra = {
                "endpoint_protocol": (
                    "openai-compatible-chat-completions"
                    if chat_decision
                    else "openrouter-alpha-decisions"
                ),
                "systemone_schema_compatible": decision_spec.get(
                    "systemone_schema_compatible", not chat_decision
                ),
                "upstream_provider": native_provider,
            }
            if decision_spec.get("upstream_protocol") is not None:
                decision_extra["upstream_protocol"] = decision_spec["upstream_protocol"]
            decision_extra["endpoint_docs"] = (
                DECISIONS_DOCS if not chat_decision else SOURCE_DOCS
            )
            for key in (
                "upstream_endpoint",
                "upstream_endpoint_path",
                "typesafe_sdk_compatibility",
            ):
                if key in decision_spec:
                    decision_extra[key] = decision_spec[key]
            row["decision"] = {
                "decision": True,
                "question_kinds": decision_spec["question_kinds"],
                "answer_fields": decision_spec.get(
                    "answer_fields",
                    [
                        "type",
                        "noul",
                        "choice",
                        "score",
                        "probabilities",
                        "confidence",
                        "legend",
                    ],
                ),
                "returns_probabilities": decision_spec.get(
                    "returns_probabilities", True
                ),
                "returns_confidence": decision_spec.get("returns_confidence", True),
                "calibrated_confidence": decision_spec.get("calibrated_confidence"),
                "parallel_questions": decision_spec.get("parallel_questions", True),
                "free_form_text": decision_spec.get("free_form_text", False),
                "type_errors_possible": decision_spec.get(
                    "type_errors_possible", False
                ),
                "deterministic": None,
                "state_shapes": ["string", "json_object", "array"],
                "max_state_tokens": None,
                "max_total_tokens": ctx or None,
                "output_token_billing": False if pout == 0.0 else None,
                "endpoints": list(decision_spec.get("endpoints") or [endpoint]),
                "source_url": f"https://openrouter.ai/{mid}",
                "checked_at": checked_today,
                "status": "documented",
                "extra": decision_extra,
            }
    return row


def build_latest_aliases() -> list[dict]:
    rows: list[dict] = []
    for a in LATEST_ALIASES:
        mid = a["model_id"]
        rows.append(
            {
                "provider": "openrouter",
                "model_id": mid,
                "display_name": a["display_name"],
                "context_window": a["ctx"],
                "max_output_tokens": a["max_out"],
                "input_modalities": ["text", "image"] if a.get("vision") else ["text"],
                "output_modalities": ["text"],
                "supports_function_calling": True,
                "supports_json_mode": True,
                "supports_streaming": True,
                "supports_vision": bool(a.get("vision")),
                "supports_reasoning": bool(a.get("reasoning")),
                "supports_chat_completion": True,
                # Gateway-wide transport capability: OpenRouter exposes
                # POST /api/v1/responses (stateless) for every route.
                "supports_responses_api": True,
                "supports_reasoning_effort": True,
                "supports_thinking_budget": False,
                "supports_anthropic_api": False,
                "supports_google_api": False,
                "supports_fim": False,
                "tokenizer_name": "",
                "knowledge_cutoff": None,
                "deprecated": False,
                "aliases": [mid.lstrip("~"), f"openrouter/{mid}"],
                "license_type": "special",
                "pricing": {
                    "input_per_1m": a["input"],
                    "output_per_1m": a["output"],
                    "currency": "USD",
                },
                "reasoning_effort_values": list(DEFAULT_EFFORT),
                "extra": {
                    "source": API_URL,
                    "docs": SOURCE_DOCS,
                    "base_url": BASE_URL,
                    "tier": "latest_alias",
                    "synthetic": True,
                    "resolves_hint": a["resolves_hint"],
                    "pricing_note": (
                        "approximate shell for ~latest convenience id; "
                        "actual billed rate is the resolved model on OpenRouter"
                    ),
                    "features": ["latest_alias", "router"],
                },
            }
        )
    return rows


def dedupe(models: list[dict]) -> list[dict]:
    by_id: dict[str, dict] = {}
    order: list[str] = []
    for m in models:
        mid = m["model_id"]
        if mid not in by_id:
            by_id[mid] = m
            order.append(mid)
            continue
        # merge aliases
        seen = set(by_id[mid].get("aliases") or [])
        for a in m.get("aliases") or []:
            if a not in seen and a != mid:
                by_id[mid].setdefault("aliases", []).append(a)
                seen.add(a)
    for mid, m in by_id.items():
        aliases: list[str] = []
        seen: set[str] = set()
        for a in m.get("aliases") or []:
            if a == mid or a in seen:
                continue
            aliases.append(a)
            seen.add(a)
        m["aliases"] = aliases
    return [by_id[i] for i in order]


def preserve_openrouter_metadata(
    record: dict,
    previous: dict | None,
    *,
    chat_ids: set[str] | None = None,
    response_ids: set[str] | None = None,
) -> dict:
    """Carry forward useful provider-specific metadata omitted by the live API.

    The API response remains authoritative for fields it supplies. Separately
    curated nested capability records and unknown extension fields survive a
    refresh when the response has no replacement for them.
    """
    if not previous:
        return record
    merged = {**previous, **record}
    # Image-only flags are verified through endpoint membership.
    # When a surface's membership fetch was unavailable, keep the
    # previous record's verified flags instead of the mapper's
    # unverified defaults.
    out_modalities = record.get("output_modalities") or []
    if "image" in out_modalities and "text" not in out_modalities:
        if chat_ids is None:
            for field in (
                "supports_chat_completion",
                "supports_streaming",
                "supports_function_calling",
                "supports_json_mode",
            ):
                if field in previous:
                    merged[field] = previous[field]
        if response_ids is None and "supports_responses_api" in previous:
            merged["supports_responses_api"] = previous["supports_responses_api"]
    old_extra = previous.get("extra") or {}
    new_extra = record.get("extra") or {}
    api_extra_fields = {
        "source",
        "docs",
        "models_page",
        "base_url",
        "native_provider",
        "canonical_slug",
        "hugging_face_id",
        "modality",
        "tokenizer",
        "instruct_type",
        "top_provider",
        "supported_parameters",
        "created",
        "description",
        "expiration_date",
        "default_parameters",
        "per_request_limits",
        "reasoning_meta",
        "links",
        "benchmarks_present",
        "features",
    }
    # Pricing/rate fields are intentionally excluded above so API omission
    # retains the last known rate; a newly supplied API value still wins below.
    curated_extra = {
        key: value for key, value in old_extra.items() if key not in api_extra_fields
    }
    merged_extra = {**curated_extra, **new_extra}
    old_overrides = old_extra.get("pricing_overrides")
    live_overrides = new_extra.get("pricing_overrides")
    fallback_paths: list[str] = []
    if isinstance(old_overrides, list) and isinstance(live_overrides, list):
        live_overrides = copy.deepcopy(live_overrides)
        identity_fields = (
            "input_context",
            "min_prompt_tokens",
            "max_prompt_tokens",
            "min_input_tokens",
            "max_input_tokens",
            "region",
            "region_id",
            "tier",
            "utc_start",
            "utc_end",
            "utc_days",
        )
        used_old: set[int] = set()
        for live_index, live_tier in enumerate(live_overrides):
            if not isinstance(live_tier, dict):
                continue
            identity = {
                key: live_tier[key]
                for key in identity_fields
                if live_tier.get(key) is not None
            }
            matches = [
                old_index
                for old_index, old_tier in enumerate(old_overrides)
                if old_index not in used_old
                and isinstance(old_tier, dict)
                and identity
                and all(old_tier.get(key) == value for key, value in identity.items())
            ]
            if (
                not matches
                and not identity
                and len(old_overrides) == len(live_overrides)
            ):
                matches = [live_index] if live_index not in used_old else []
            if not matches:
                continue
            old_index = matches[0]
            used_old.add(old_index)
            old_tier = old_overrides[old_index]
            for key, value in old_tier.items():
                if key not in live_tier:
                    live_tier[key] = copy.deepcopy(value)
                    fallback_paths.append(f"pricing_overrides[{live_index}].{key}")
        merged_extra["pricing_overrides"] = live_overrides
    if fallback_paths:
        fallbacks = merged_extra.get("refresh_metadata_fallbacks")
        if not isinstance(fallbacks, list):
            fallbacks = []
        merged_extra["refresh_metadata_fallbacks"] = sorted(
            set(fallbacks) | set(fallback_paths)
        )
        merged_extra["refresh_metadata_fallback_checked_at"] = (
            datetime.now(timezone.utc).date().isoformat()
        )
    merged["extra"] = merged_extra
    for key in (
        "audio",
        "computer_use",
        "document",
        "embedding",
        "image",
        "rerank",
        "spatial",
        "video",
        "decision",
    ):
        if key not in record and key in previous:
            merged[key] = previous[key]
    aliases = list(record.get("aliases") or [])
    seen = set(aliases)
    aliases.extend(a for a in previous.get("aliases") or [] if a not in seen)
    merged["aliases"] = aliases
    return merged


def retire_missing_curated_decision_routes(
    models: list[dict],
    previous_by_id: dict[str, dict],
    *,
    checked_at: str | None = None,
) -> list[dict]:
    """Retire curated decision routes the refresh no longer lists.

    Policy (2026-12-20): a model absent from a successfully fetched
    official listing is retired, not retained. This runs only after the
    Decisions roster was fetched -- add_decision_models() raises when
    that fetch fails -- so absence here is the provider's current
    offering, not a fetch gap. The previous record is carried one last
    time marked deprecated, so the refresh pipeline drops it and
    records the tombstone in scripts/retired_models.json; a route
    already marked deprecated is not carried again.
    """
    checked_at = checked_at or datetime.now(timezone.utc).date().isoformat()
    current_ids = {str(model.get("model_id", "")) for model in models}
    for model_id in OPENROUTER_DECISION_MODEL_META:
        if model_id in current_ids:
            continue
        previous = previous_by_id.get(model_id)
        if not previous or not isinstance(previous.get("decision"), dict):
            continue
        if previous.get("deprecated") is True:
            continue
        retired = dict(previous)
        retired["deprecated"] = True
        extra = dict(retired.get("extra") or {})
        extra["not_listed_in_current_provider_refresh"] = True
        extra["provider_refresh_checked_at"] = checked_at
        retired["extra"] = extra
        models.append(retired)
        current_ids.add(model_id)
    return models


def main() -> None:
    raw_models = fetch_models()
    api_model_count = len(raw_models)
    raw_models = add_frontend_models(raw_models)
    raw_models = add_decision_models(raw_models)
    previous_by_id = {}
    if OUT.exists():
        previous_by_id = {
            model.get("model_id"): model
            for model in json.loads(OUT.read_text(encoding="utf-8")).get("models", [])
            if model.get("model_id")
        }
    chat_ids = fetch_endpoint_model_ids("/api/v1/chat/completions")
    response_ids = fetch_endpoint_model_ids("/api/v1/responses")
    models = [
        map_model(r, chat_ids=chat_ids, response_ids=response_ids)
        for r in raw_models
        if r.get("id")
    ]
    # append synthetic ~latest aliases (not in API)
    models.extend(build_latest_aliases())
    models = dedupe(models)
    models = retire_missing_curated_decision_routes(models, previous_by_id)
    models = [
        preserve_openrouter_metadata(
            model,
            previous_by_id.get(model.get("model_id")),
            chat_ids=chat_ids,
            response_ids=response_ids,
        )
        for model in models
    ]
    # This is a gateway capability, independent of the upstream model. The
    # server tool is accepted on Responses and Messages, but not Chat Completions.
    apply_openrouter_tool_search(models)

    # sort: openrouter/* specials first, then ~aliases, then alpha by id
    def sort_key(m: dict) -> tuple:
        mid = m["model_id"]
        if mid.startswith("openrouter/"):
            return (0, mid)
        if mid.startswith("~"):
            return (1, mid)
        return (2, mid)

    models.sort(key=sort_key)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {"models": models}
    OUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if INSTALLED.parent.exists() and OUT.resolve() != INSTALLED.resolve():
        shutil.copy2(OUT, INSTALLED)

    active = sum(1 for m in models if not m.get("deprecated"))
    deprecated = sum(1 for m in models if m.get("deprecated"))
    priced = sum(
        1
        for m in models
        if (m.get("pricing") or {}).get("input_per_1m") is not None
        and (m.get("pricing") or {}).get("input_per_1m") != DYNAMIC_PRICE
        and (m.get("pricing") or {}).get("input_per_1m") != 0.0
    )
    free_n = sum(
        1
        for m in models
        if (m.get("pricing") or {}).get("input_per_1m") == 0.0
        and (m.get("pricing") or {}).get("output_per_1m") == 0.0
    )
    dynamic_n = sum(
        1
        for m in models
        if (m.get("pricing") or {}).get("input_per_1m") == DYNAMIC_PRICE
    )
    extra_n = sum(1 for m in models if m.get("extra"))
    with_cache = sum(
        1 for m in models if (m.get("extra") or {}).get("cache_read_per_1m") is not None
    )
    vision_n = sum(1 for m in models if m.get("supports_vision"))
    reasoning_n = sum(1 for m in models if m.get("supports_reasoning"))
    tools_n = sum(1 for m in models if m.get("supports_function_calling"))

    from collections import Counter

    providers = Counter(
        (m.get("extra") or {}).get("native_provider") or m["model_id"].split("/")[0]
        for m in models
        if not m["model_id"].startswith("~")
    )

    print(
        f"openrouter.json: {len(models)} models "
        f"(API={api_model_count} / frontend-only={len(raw_models) - api_model_count} / "
        f"active={active} / deprecated={deprecated} / "
        f"priced={priced} / free={free_n} / dynamic={dynamic_n} / extra={extra_n})",
        flush=True,
    )
    print(
        f"  vision={vision_n} reasoning={reasoning_n} tools={tools_n} "
        f"cache={with_cache} native_providers={len(providers)}",
        flush=True,
    )
    print(f"  top providers: {providers.most_common(12)}", flush=True)
    # sample specials + a few flagships
    show = [
        "openrouter/auto",
        "openrouter/free",
        "openrouter/fusion",
        "anthropic/claude-sonnet-4.6",
        "openai/gpt-5",
        "google/gemini-2.5-pro",
        "deepseek/deepseek-v4-pro",
        "~anthropic/claude-sonnet-latest",
    ]
    by = {m["model_id"]: m for m in models}
    for sid in show:
        m = by.get(sid)
        if not m:
            # fuzzy
            hits = [x for x in models if sid in x["model_id"]]
            m = hits[0] if hits else None
        if not m:
            print(f"  (missing) {sid}", flush=True)
            continue
        p = m.get("pricing") or {}
        print(
            f"  {m['model_id'][:48]:48} "
            f"${p.get('input_per_1m')}/{p.get('output_per_1m')} "
            f"ctx={m['context_window']} max_out={m['max_output_tokens']}",
            flush=True,
        )


if __name__ == "__main__":
    main()
