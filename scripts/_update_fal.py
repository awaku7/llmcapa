"""Refresh fal.ai inference endpoints from its public model-search API.

The official endpoint exposes a paginated, unauthenticated inventory. This
updater copies its public IDs, task categories, and descriptive metadata only;
it does not infer token limits or prices from other hosts or model families.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

try:
    from scripts.provider_updates._catalog_io import load_json, save_json
except ModuleNotFoundError:  # Running this updater directly from scripts/.
    from provider_updates._catalog_io import load_json, save_json

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "llmcapa" / "data" / "fal.json"
API_URL = "https://api.fal.ai/v1/models"
SOURCE_URL = "https://fal.ai/docs/platform-apis/v1/models"
PAGE_SIZE = 100
MAX_PAGES = 1000
MAX_RESPONSE_BYTES = 8_000_000
REQUEST_TIMEOUT = 45
REQUEST_DELAY_SECONDS = 0.25
MAX_RETRIES = 5

_MODALITY_NAMES = {"text", "image", "audio", "video", "embedding", "rerank"}
_RETIRED_STATUSES = {"deprecated", "disabled", "inactive", "retired"}


def fetch_page(cursor: str | None = None, *, page_size: int = PAGE_SIZE) -> dict:
    """Request one public inventory page, respecting provider rate limits."""
    params = {"limit": page_size, "sort": "recent"}
    if cursor:
        params["cursor"] = cursor
    request = Request(
        f"{API_URL}?{urlencode(params)}",
        headers={
            "Accept": "application/json",
            "User-Agent": "llmcapa-provider-updater/1.0",
        },
    )
    for attempt in range(MAX_RETRIES + 1):
        try:
            with urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                payload = response.read(MAX_RESPONSE_BYTES + 1)
            if len(payload) > MAX_RESPONSE_BYTES:
                raise ValueError("fal.ai model inventory page exceeded the size limit")
            result = json.loads(payload.decode("utf-8"))
            if not isinstance(result, dict) or not isinstance(result.get("models"), list):
                raise TypeError("fal.ai model inventory returned an invalid page")
            if type(result.get("has_more")) is not bool:
                raise TypeError("fal.ai model inventory omitted its has_more flag")
            return result
        except HTTPError as exc:
            if exc.code != 429 or attempt >= MAX_RETRIES:
                raise
            retry_after = exc.headers.get("Retry-After", "").strip()
            delay: float
            try:
                delay = max(0.0, float(retry_after))
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(retry_after)
                    delay = max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
                except (TypeError, ValueError, OverflowError):
                    delay = min(2.0 ** attempt, 30.0)
            if delay > 300:
                raise RuntimeError(
                    "fal.ai requested a retry delay longer than five minutes"
                ) from exc
            exc.close()
            time.sleep(delay)
    raise RuntimeError("fal.ai model inventory request retries exhausted")


def fetch_inventory(*, page_size: int = PAGE_SIZE, max_pages: int = MAX_PAGES) -> list[dict]:
    """Read all pages and de-duplicate IDs if the live ranking shifts mid-run."""
    if not 1 <= page_size <= 100:
        raise ValueError("page_size must be between 1 and 100")
    if max_pages < 1:
        raise ValueError("max_pages must be positive")

    cursor: str | None = None
    seen_cursors: set[str] = set()
    by_id: dict[str, dict] = {}
    for page_number in range(max_pages):
        page = fetch_page(cursor, page_size=page_size)
        for item in page["models"]:
            if not isinstance(item, dict):
                continue
            endpoint_id = item.get("endpoint_id")
            metadata = item.get("metadata")
            if isinstance(endpoint_id, str) and endpoint_id.strip() and isinstance(metadata, dict):
                by_id[endpoint_id.casefold()] = item

        if page.get("has_more") is not True:
            break
        next_cursor = page.get("next_cursor")
        if not isinstance(next_cursor, str) or not next_cursor or next_cursor in seen_cursors:
            raise RuntimeError("fal.ai inventory pagination returned a missing or repeated cursor")
        seen_cursors.add(next_cursor)
        cursor = next_cursor
        if REQUEST_DELAY_SECONDS:
            time.sleep(REQUEST_DELAY_SECONDS)
    else:
        raise RuntimeError(f"fal.ai inventory exceeded the {max_pages}-page safety limit")

    if not by_id:
        raise RuntimeError("fal.ai inventory contained no usable inference endpoints")
    return sorted(by_id.values(), key=lambda item: item["endpoint_id"].casefold())


def _category_modalities(category: str) -> tuple[list[str], list[str], bool]:
    """Map explicit ``input-to-output`` categories to known modalities."""
    normalized = category.strip().casefold().replace("_", "-")
    if "-to-" in normalized:
        source, target = normalized.split("-to-", 1)
        aliases = {
            "speech": "audio",
            "transcription": "audio",
            "music": "audio",
            "sound": "audio",
        }
        source = aliases.get(source, source)
        target = aliases.get(target, target)
        inputs = [source] if source in _MODALITY_NAMES else []
        outputs = [target] if target in _MODALITY_NAMES else []
    elif normalized in {"embedding", "embeddings", "text-embedding"}:
        inputs, outputs = ["text"], ["embedding"]
    elif normalized in {"rerank", "reranking"}:
        inputs, outputs = ["text"], ["rerank"]
    else:
        inputs, outputs = [], []

    spatial = "3d" in normalized or "mesh" in normalized or "point-cloud" in normalized
    return inputs, outputs, spatial


def build_record(item: dict, *, checked_at: str) -> dict | None:
    """Build a conservative Capability record from one official API item."""
    endpoint_id = item.get("endpoint_id")
    metadata = item.get("metadata")
    if not isinstance(endpoint_id, str) or not endpoint_id.strip() or not isinstance(metadata, dict):
        return None

    kind = metadata.get("kind", item.get("kind"))
    if kind and str(kind).casefold() not in {"inference", "model"}:
        return None
    category = metadata.get("category")
    category = category.strip() if isinstance(category, str) else ""
    inputs, outputs, is_spatial = _category_modalities(category)
    status = metadata.get("status")
    status = status.strip() if isinstance(status, str) else ""
    retires_at = item.get("retires_at")
    model_url = metadata.get("model_url")
    tags = metadata.get("tags")

    extra: dict[str, object] = {
        "official_source": SOURCE_URL,
        "official_source_checked_at": checked_at,
        "fal_category": category,
        "fal_status": status or None,
        "fal_kind": kind,
    }
    description = metadata.get("description")
    if isinstance(description, str) and description.strip():
        extra["official_description"] = description.strip()
    if isinstance(model_url, str) and model_url.strip():
        extra["fal_model_url"] = model_url.strip()
    if isinstance(tags, list):
        extra["fal_tags"] = [tag for tag in tags if isinstance(tag, str)]
    for source_key, extra_key in (("date", "published_at"), ("updated_at", "upstream_updated_at"), ("license_type", "upstream_license_type")):
        value = metadata.get(source_key)
        if isinstance(value, str) and value:
            extra[extra_key] = value
    group = metadata.get("group")
    if isinstance(group, dict):
        safe_group = {key: value for key, value in group.items() if isinstance(value, str)}
        if safe_group:
            extra["fal_group"] = safe_group
    replacement = item.get("replacement")
    if isinstance(replacement, str) and replacement:
        extra["replacement_endpoint_id"] = replacement
    if isinstance(retires_at, str) and retires_at:
        extra["retires_at"] = retires_at

    record: dict[str, object] = {
        "provider": "fal",
        "model_id": endpoint_id.strip(),
        "display_name": metadata.get("display_name") if isinstance(metadata.get("display_name"), str) else endpoint_id.strip(),
        "context_window": 0,
        "max_output_tokens": 0,
        "input_modalities": inputs,
        "output_modalities": outputs,
        "supports_function_calling": None,
        "supports_json_mode": None,
        "supports_json_schema": None,
        "supports_streaming": None,
        "supports_vision": True if "image" in inputs else None,
        "supports_reasoning": None,
        "supports_chat_completion": False,
        "supports_responses_api": False,
        "pricing": None,
        # A scheduled retirement date does not mean the endpoint is already
        # deprecated; keep that date in ``extra`` and trust the official status.
        "deprecated": status.casefold() in _RETIRED_STATUSES,
        "aliases": [],
        "license_type": "api",
        "extra": extra,
    }
    if category and any(token in category.casefold() for token in ("image", "video", "audio", "speech", "3d", "mesh")):
        record["media_model_type"] = category.casefold()
    if "image" in inputs or "image" in outputs:
        record["image"] = {
            "generation": True if "image" in outputs else None,
            "editing": True if "image" in inputs and "image" in outputs else None,
            "accepts_text_prompt": True if "text" in inputs else None,
            "accepts_image_input": True if "image" in inputs else None,
            "source_url": model_url if isinstance(model_url, str) else None,
            "checked_at": checked_at,
            "status": "documented",
        }
    if "video" in inputs or "video" in outputs:
        record["video"] = {
            "generation": True if "video" in outputs else None,
            "editing": True if "video" in inputs and "video" in outputs else None,
            "text_to_video": True if "text" in inputs and "video" in outputs else None,
            "image_to_video": True if "image" in inputs and "video" in outputs else None,
            "video_to_video": True if "video" in inputs and "video" in outputs else None,
            "accepts_video_input": True if "video" in inputs else None,
            "accepts_image_reference": True if "image" in inputs else None,
            "source_url": model_url if isinstance(model_url, str) else None,
            "checked_at": checked_at,
            "status": "documented",
        }
    if "audio" in inputs or "audio" in outputs:
        audio: dict[str, object] = {
            "accepts_audio_input": True if "audio" in inputs else None,
            "source_url": model_url if isinstance(model_url, str) else None,
            "checked_at": checked_at,
            "status": "documented",
        }
        if "speech-to-text" in category.casefold() or "audio-to-text" in category.casefold():
            audio["transcription"] = True
        if "text-to-speech" in category.casefold() or "speech-generation" in category.casefold():
            audio["speech_generation"] = True
        record["audio"] = audio
    if is_spatial:
        record["spatial"] = {
            "spatial": True,
            "supports_3d": True,
            "source_url": model_url if isinstance(model_url, str) else SOURCE_URL,
            "checked_at": checked_at,
            "status": "documented",
            "extra": {"fal_category": category},
        }
    return record


def merge_records(items: list[dict], previous: list[dict], *, checked_at: str) -> list[dict]:
    """Refresh listed endpoints and retain absent prior records as deprecated."""
    old_by_id = {
        str(row.get("model_id", "")).casefold(): row
        for row in previous
        if isinstance(row, dict) and isinstance(row.get("model_id"), str)
    }
    merged: list[dict] = []
    seen: set[str] = set()
    for item in items:
        record = build_record(item, checked_at=checked_at)
        if record is None:
            continue
        key = str(record["model_id"]).casefold()
        if key in seen:
            continue
        old = old_by_id.get(key)
        if old:
            # Preserve provider-specific manual metadata not refreshed by the
            # model inventory, while updating its official identity and task.
            merged_record = dict(old)
            merged_record.update(record)
            merged_extra = dict(old.get("extra") or {})
            merged_extra.update(record.get("extra") or {})
            merged_record["extra"] = merged_extra
            record = merged_record
        merged.append(record)
        seen.add(key)

    for old in previous:
        if not isinstance(old, dict):
            continue
        model_id = old.get("model_id")
        if not isinstance(model_id, str) or not model_id or model_id.casefold() in seen:
            continue
        record = dict(old)
        record["deprecated"] = True
        extra = dict(record.get("extra") or {})
        extra.update(
            {
                "official_source": SOURCE_URL,
                "official_source_checked_at": checked_at,
                "not_in_current_official_inventory": True,
            }
        )
        record["extra"] = extra
        merged.append(record)

    return sorted(merged, key=lambda row: str(row.get("model_id", "")).casefold())


def update_catalog(items: list[dict], *, checked_at: str | None = None) -> int:
    data = load_json(DATA) if DATA.exists() else {"models": []}
    previous = data.get("models") or []
    if not isinstance(previous, list):
        raise TypeError("fal.json has an invalid models field")
    checked_at = checked_at or datetime.now(timezone.utc).date().isoformat()
    models = merge_records(items, previous, checked_at=checked_at)
    if not models:
        raise RuntimeError("fal.ai inventory produced no catalog records; refusing to write")
    save_json(DATA, {**data, "models": models})
    current = sum(not row.get("deprecated", False) for row in models)
    print(f"fal.json: refreshed inventory; current={current}, retained={len(models)}")
    return current


def main() -> None:
    items = fetch_inventory()
    if REQUEST_DELAY_SECONDS:
        time.sleep(REQUEST_DELAY_SECONDS)
    update_catalog(items)


if __name__ == "__main__":
    main()
