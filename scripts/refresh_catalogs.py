"""Safely refresh official provider catalogs and report every model-level change.

Each provider updater runs independently. Successful updates are staged and
failures are rolled back without losing earlier successful updates.
"""

from __future__ import annotations

import argparse
import ast
import copy
import json
import os
import signal
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from _update_all_providers import PROVIDER_SCRIPTS, sync_catalog_db
from provider_updates._catalog_io import serialize_json

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "src" / "llmcapa" / "data"
# A Hugging Face refresh may append newly seen tags to the master table;
# that file is refreshed (validated, staged, rolled back) together with
# the Hugging Face catalog and with no other provider.
MASTERS_RELATIVE_PATH = "src/llmcapa/_masters.py"
# Models dropped as deprecated are remembered here, keyed by the catalog
# that retired them, so gateway catalogs can drop the same models too.
RETIRED_MODELS_PATH = Path(__file__).with_name("retired_models.json")
# Gateway catalogs do not always prefix models with the maker's catalog
# name (OpenRouter uses "mistralai", "x-ai", ...). Resolve those
# prefixes to catalog names before consulting the retirement records;
# this mirrors the provider aliases in llmcapa.registry.
GATEWAY_MAKER_ALIASES = {
    "alibaba": "qwen",
    "bedrock": "amazon",
    "claude": "anthropic",
    "dashscope": "qwen",
    "deepseek-ai": "deepseek",
    "gemini": "google",
    "google-ai": "google",
    "grok": "xai",
    "kimi": "moonshot",
    "meta-llama": "meta",
    "mistralai": "mistral",
    "moonshotai": "moonshot",
    "open-ai": "openai",
    "x-ai": "xai",
}
RETIRED_RELATIVE_PATH = "scripts/retired_models.json"
DEFAULT_OUTPUT = ROOT / "outputs" / "catalog_refresh"
CATALOG_FILENAME_OVERRIDES = {
    "azure-foundry": "azure_foundry.json",
    "foundry-local": "foundry_local.json",
    "llama-cpp": "llama_cpp.json",
}
sys.path.insert(0, str(ROOT / "src"))
from llmcapa.hf_overlay import (
    expand_hf_overlay,
    is_hf_overlay,
    pack_hf_overlay,
)

# Historical HF rows were populated with this generic placeholder, not source data.
HF_LEGACY_MAX_OUTPUT_DEFAULT = 2048

PROVIDER_TIMEOUT_OVERRIDES = {
    "azure-foundry": 600,
    "huggingface": 600,
}


def catalog_filename(provider: str) -> str:
    return CATALOG_FILENAME_OVERRIDES.get(provider, f"{provider}.json")


def model_index(catalog: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Index models using the same case-insensitive identity as the registry."""
    models = catalog.get("models")
    if not isinstance(models, list) or not models:
        raise ValueError("catalog has no models")
    result: dict[str, dict[str, Any]] = {}
    for model in models:
        if not isinstance(model, dict):
            raise TypeError("model record is not an object")
        model_id = model.get("model_id")
        if not isinstance(model_id, str) or not model_id.strip():
            raise ValueError("model_id is missing or empty")
        key = model_id.lower()
        if key in result:
            raise ValueError(f"duplicate model_id: {model_id}")
        result[key] = model
    return result


def load_catalog(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise TypeError("catalog root is not an object")
    if is_hf_overlay(data):
        source = json.loads(
            (path.parent / "huggingface.json").read_text(encoding="utf-8")
        )
        data = expand_hf_overlay(source, data)
    model_index(data)
    return data


def preserve_line_endings(path: Path, original: bytes) -> None:
    """Preserve the existing final-newline convention after compact writes.

    Catalog JSON is emitted as one compact line. Normalize only its structural
    line ending so provider refreshes behave consistently on Windows and POSIX.
    JSON string newlines are escaped, so normalization is safe.
    """
    crlf_count = original.count(b"\r\n")
    lf_count = original.count(b"\n") - crlf_count
    cr_count = original.count(b"\r") - crlf_count
    if crlf_count and crlf_count >= lf_count and crlf_count >= cr_count:
        newline = b"\r\n"
    elif cr_count and cr_count > lf_count:
        newline = b"\r"
    else:
        newline = b"\n"

    current = path.read_bytes()
    normalized = current.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    if newline != b"\n":
        normalized = normalized.replace(b"\n", newline)
    if normalized != current:
        path.write_bytes(normalized)


def unlisted_model_ids(previous: dict[str, Any], updated: dict[str, Any]) -> list[str]:
    """Original-case ids a catalog had before a refresh but no longer lists."""
    old = model_index(previous)
    new = model_index(updated)
    return [old[key]["model_id"] for key in old if key not in new]


# Retirement by absence is the one removal route with no affirmative
# statement behind it: a deprecated flag is the provider saying so, but
# an id missing from a fetched listing can also mean the listing itself
# came back partial (a docs page restructured to show one family, an API
# answering a subset). Cap how much of a catalog one refresh may retire
# this way; compare_catalogs keeps its own total-removal brake on top.
ABSENCE_RETIREMENT_LIMIT_FLOOR = 2
ABSENCE_RETIREMENT_LIMIT_DIVISOR = 5


def absence_retirement_limit(previous: dict[str, Any]) -> int:
    """How many models one refresh may retire merely for being absent.

    One fifth of the catalog, the fraction compare_catalogs already
    treats as a suspicious deletion, with a small absolute floor so a
    tiny catalog can still retire a couple of models in one run.
    """
    return max(
        ABSENCE_RETIREMENT_LIMIT_FLOOR,
        len(model_index(previous)) // ABSENCE_RETIREMENT_LIMIT_DIVISOR,
    )


def check_absence_retirement_brake(
    provider: str,
    previous: dict[str, Any],
    absent_ids: list[str],
    *,
    dropped_ids: list[str],
    swept_ids: list[str],
) -> None:
    """Stop a refresh whose listing looks partial instead of retiring en masse.

    The error names every removal route so a reviewer can tell a broken
    listing (a flood of absence retirements) apart from reviewed removals
    (deprecated flags, gateway sweeps) before rerunning.
    """
    limit = absence_retirement_limit(previous)
    if len(absent_ids) <= limit:
        return
    shown = ", ".join(absent_ids[:10])
    if len(absent_ids) > 10:
        shown += ", ..."
    raise ValueError(
        f"{provider}: {len(absent_ids)} of {len(model_index(previous))} "
        f"models are absent from the refreshed catalog, over the "
        f"absence-retirement limit of {limit}; the source listing looks "
        f"incomplete, so no absence retirements were applied "
        f"(absent: {shown}; deprecated drops: {len(dropped_ids)}; "
        f"gateway sweep drops: {len(swept_ids)})"
    )


def drop_deprecated_models(catalog: dict[str, Any]) -> list[str]:
    """Remove rows marked deprecated; retired models leave the catalog.

    Catalogs keep only models their provider still offers. A row whose
    own record says it is deprecated is dropped on refresh instead of
    being carried forward (or retained) forever. Returns the dropped
    model ids so the caller can record them as retired.
    """
    rows = catalog.get("models")
    if not isinstance(rows, list):
        return []
    kept = [row for row in rows if row.get("deprecated") is not True]
    dropped = [row["model_id"] for row in rows if row.get("deprecated") is True]
    if dropped:
        catalog["models"] = kept
    return dropped


def load_retired_models(path: Path = RETIRED_MODELS_PATH) -> dict[str, list[str]]:
    """Read the retired-model tombstones, keyed by retiring catalog."""
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {
        provider: sorted(model_ids)
        for provider, model_ids in payload.items()
        if isinstance(model_ids, list)
    }


def save_retired_models(
    retired: dict[str, list[str]], path: Path = RETIRED_MODELS_PATH
) -> None:
    payload = {
        provider: sorted(set(model_ids))
        for provider, model_ids in sorted(retired.items())
        if model_ids
    }
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _prefixed_gateway_row_retired(
    row: dict[str, Any], retired: dict[str, list[str]]
) -> bool:
    """Whether a "maker/model" gateway row serves a retired model."""
    maker, sep, model_id = str(row.get("model_id", "")).partition("/")
    if not sep:
        return False
    maker = GATEWAY_MAKER_ALIASES.get(maker, maker)
    retired_ids = retired.get(maker, [])
    if model_id in retired_ids:
        return True
    # Variant rows (e.g. OpenRouter's ":batch") carry the model they
    # actually serve in extra.canonical_slug; a variant of a retired
    # model is retired too. The reverse does not hold: a variant whose
    # canonical model is a live dated snapshot stays, even when a bare
    # alias id was retired.
    extra = row.get("extra")
    slug = extra.get("canonical_slug") if isinstance(extra, dict) else None
    if isinstance(slug, str):
        slug_maker, slug_sep, slug_id = slug.partition("/")
        if (
            slug_sep
            and GATEWAY_MAKER_ALIASES.get(slug_maker, slug_maker) == maker
            and slug_id in retired_ids
        ):
            return True
    return False


def drop_retired_gateway_models(
    catalog: dict[str, Any],
    provider: str,
    retired: dict[str, list[str]],
) -> list[str]:
    """Drop gateway rows whose maker retired the underlying model.

    Vercel rows name their maker model in ``extra.native_model_id``;
    resale catalogs (OpenRouter, Novita, Together, Modellix media) use
    ``maker/model`` ids; Bedrock's ``anthropic.*`` rows map to Anthropic
    catalog ids. A row is dropped only when its maker model is recorded
    as retired, never merely because it is absent from the maker's
    catalog.
    """
    rows = catalog.get("models")
    if not isinstance(rows, list) or not retired:
        return []
    if provider == "vercel":
        retired_ids = {model_id for ids in retired.values() for model_id in ids}

        def is_retired(row: dict[str, Any]) -> bool:
            extra = row.get("extra")
            native = extra.get("native_model_id") if isinstance(extra, dict) else None
            if native in retired_ids:
                return True
            # Only a few rows carry native_model_id (the vercel updater
            # sets it just for thinking-control rows); the rest identify
            # their maker in the "maker/model" id itself.
            return _prefixed_gateway_row_retired(row, retired)

    elif provider in ("openrouter", "novita", "together", "modellix_media"):

        def is_retired(row: dict[str, Any]) -> bool:
            return _prefixed_gateway_row_retired(row, retired)

    elif provider == "amazon":
        anthropic_retired = set(retired.get("anthropic", []))
        if not anthropic_retired:
            return []
        try:
            from _update_amazon import _anthropic_catalog_id
        except ImportError:  # pragma: no cover - package-style import
            from scripts._update_amazon import _anthropic_catalog_id

        def is_retired(row: dict[str, Any]) -> bool:
            model_id = row["model_id"]
            return model_id.startswith("anthropic.") and (
                _anthropic_catalog_id(model_id) in anthropic_retired
            )

    else:
        return []
    dropped = [row["model_id"] for row in rows if is_retired(row)]
    if dropped:
        catalog["models"] = [row for row in rows if not is_retired(row)]
    return dropped


def _has_authoritative_hf_pipeline_change(
    previous: dict[str, Any], refreshed: dict[str, Any]
) -> bool:
    """Whether current HF task metadata supersedes previously inferred modalities."""
    return (
        previous.get("provider") == "huggingface"
        and refreshed.get("provider") == "huggingface"
        and bool(refreshed.get("pipeline_tag"))
        and previous.get("pipeline_tag") != refreshed.get("pipeline_tag")
    )


def _authoritative_capability_fields(row: dict[str, Any]) -> set[str]:
    """Return fields explicitly enumerated by the provider's current source."""
    extra = row.get("extra")
    fields = (
        extra.get("officially_enumerated_capability_fields")
        if isinstance(extra, dict)
        else None
    )
    if not isinstance(fields, list):
        return set()
    return {field for field in fields if isinstance(field, str)}


def _capability_present(value: Any) -> bool:
    """Whether a capability value counts as present.

    Master profile references are integers, and reference 0 is valid but
    falsy, so presence cannot be decided by truthiness alone.
    """
    return bool(value) or type(value) is int


def preserve_known_capabilities(
    previous: dict[str, Any], updated: dict[str, Any], *, checked_at: str | None = None
) -> int:
    """Backfill capability facts omitted by a refreshed source, with provenance.

    Missing fields in provider catalogs are usually scraper/schema omissions, not
    evidence that a documented capability was removed. Keep known values and
    mark the affected row so callers can distinguish carried-forward metadata.
    """
    old = model_index(previous)
    new = model_index(updated)
    checked_at = checked_at or datetime.now(timezone.utc).date().isoformat()
    specialized = (
        "image",
        "audio",
        "video",
        "decision",
        "document",
        "embedding",
        "rerank",
        "computer_use",
        "spatial",
    )
    changed_rows = 0
    for model_id, previous_row in old.items():
        refreshed = new.get(model_id)
        if refreshed is None:
            continue
        authoritative = _authoritative_capability_fields(refreshed)
        fallbacks: set[str] = set()
        for field in specialized:
            if (
                field not in authoritative
                and _capability_present(previous_row.get(field))
                and not _capability_present(refreshed.get(field))
            ):
                refreshed[field] = copy.deepcopy(previous_row[field])
                fallbacks.add(field)
        for field in ("context_window", "max_output_tokens"):
            old_value = previous_row.get(field, 0)
            if (
                field == "max_output_tokens"
                and previous_row.get("provider") == "huggingface"
                and old_value == HF_LEGACY_MAX_OUTPUT_DEFAULT
                and not refreshed.get(field)
            ):
                continue
            if (
                isinstance(old_value, int)
                and old_value > 0
                and not refreshed.get(field)
            ):
                refreshed[field] = old_value
                fallbacks.add(field)
        for field in ("input_modalities", "output_modalities"):
            if field in authoritative:
                continue
            old_values = previous_row.get(field)
            new_values = refreshed.get(field)
            if not isinstance(old_values, list) or not old_values:
                continue
            if (
                _has_authoritative_hf_pipeline_change(previous_row, refreshed)
                and isinstance(new_values, list)
                and new_values
            ):
                continue
            if not isinstance(new_values, list):
                new_values = []
            missing = [value for value in old_values if value not in new_values]
            if missing:
                refreshed[field] = list(dict.fromkeys([*new_values, *missing]))
                fallbacks.add(field)
        if fallbacks:
            extra = refreshed.get("extra")
            extra = dict(extra) if isinstance(extra, dict) else {}
            old_fallbacks = extra.get("refresh_metadata_fallbacks")
            if not isinstance(old_fallbacks, list):
                old_fallbacks = []
            extra["refresh_metadata_fallbacks"] = sorted(set(old_fallbacks) | fallbacks)
            extra["refresh_metadata_fallback_checked_at"] = checked_at
            refreshed["extra"] = extra
            changed_rows += 1
    return changed_rows


def _pricing_tier_identity(item: Any) -> tuple[tuple[str, Any], ...]:
    """Identify a published rate tier by its documented applicability."""
    if not isinstance(item, dict):
        return ()
    identifiers = (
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
    return tuple((key, item[key]) for key in identifiers if item.get(key) is not None)


def _protect_known_pricing(
    previous: Any, current: Any, model_id: str, path: str
) -> None:
    """Reject lost known prices inside nested dictionaries and tier lists."""
    if previous is None:
        return
    if current is None:
        raise ValueError(f"{model_id}: known {path} was lost")
    if isinstance(previous, dict):
        if not isinstance(current, dict):
            raise TypeError(f"{model_id}: invalid {path} pricing container")
        for key, value in previous.items():
            _protect_known_pricing(value, current.get(key), model_id, f"{path}.{key}")
    elif isinstance(previous, list):
        if not isinstance(current, list) or len(current) < len(previous):
            raise ValueError(f"{model_id}: known {path} was lost")
        used_indices: set[int] = set()
        for index, value in enumerate(previous):
            identity = _pricing_tier_identity(value)
            if identity:
                matches = [
                    position
                    for position, candidate in enumerate(current)
                    if position not in used_indices
                    and isinstance(candidate, dict)
                    and all(
                        candidate.get(key) == expected for key, expected in identity
                    )
                ]
                if not matches:
                    raise ValueError(f"{model_id}: known {path}[{index}] tier was lost")
                matched_index = matches[0]
            else:
                matched_index = index
                if matched_index in used_indices:
                    raise ValueError(f"{model_id}: known {path}[{index}] was lost")
            used_indices.add(matched_index)
            _protect_known_pricing(
                value, current[matched_index], model_id, f"{path}[{index}]"
            )


def validate_refreshed_catalog(
    previous: dict[str, Any],
    updated: dict[str, Any],
    allowed_removals: set[str] | frozenset[str] = frozenset(),
) -> None:
    """Reject incomplete records or loss of previously documented capabilities.

    Official pages often omit previously published fields; omission is not
    evidence that a capability or a known price has been withdrawn. In those
    cases, preserve the entire previous catalog until the updater is fixed.
    """
    old = model_index(previous)
    new = model_index(updated)
    # model_index keys are lowercased; the dropped ids keep their
    # original case (e.g. "Phi-4"), so compare case-insensitively.
    allowed = {model_id.lower() for model_id in allowed_removals}
    for model_id, row in new.items():
        for field in ("pricing", "extra"):
            if row.get(field) is not None and not isinstance(row[field], dict):
                raise TypeError(f"{model_id}: invalid {field}")
        for key in ("context_window", "max_output_tokens"):
            value = row.get(key)
            if type(value) is not int or value < 0:
                raise ValueError(f"{model_id}: missing or invalid {key}")

    for model_id, previous_row in old.items():
        refreshed = new.get(model_id)
        if refreshed is None:
            if previous_row.get("deprecated") is True or model_id in allowed:
                # Every legitimate removal arrives accounted for: the
                # row was already deprecated, or the caller passes the
                # ids this refresh itself retired (newly deprecated
                # rows, gateway rows swept because their maker retired
                # them, and rows absent from the refreshed listing,
                # which policy treats as retired).
                continue
            # A disappearance nobody accounted for is still an error:
            # it bypassed every refresh route above, and silently
            # accepting it could lose a live model.
            raise ValueError(f"{model_id}: model disappeared from provider catalog")

        authoritative = _authoritative_capability_fields(refreshed)

        for key in (
            "image",
            "audio",
            "video",
            "decision",
            "document",
            "embedding",
            "rerank",
            "computer_use",
            "spatial",
        ):
            if (
                key not in authoritative
                and _capability_present(previous_row.get(key))
                and not _capability_present(refreshed.get(key))
            ):
                raise ValueError(f"{model_id}: documented {key} was lost")
        for key in ("context_window", "max_output_tokens"):
            if previous_row.get(key, 0) > 0 and refreshed[key] == 0:
                if (
                    key == "max_output_tokens"
                    and previous_row.get("provider") == "huggingface"
                    and previous_row.get(key) == HF_LEGACY_MAX_OUTPUT_DEFAULT
                ):
                    continue
                raise ValueError(f"{model_id}: known {key} became zero")

        for key in ("input_modalities", "output_modalities"):
            if key in authoritative:
                continue
            documented = previous_row.get(key)
            if not isinstance(documented, list) or not documented:
                continue
            current = refreshed.get(key)
            if (
                _has_authoritative_hf_pipeline_change(previous_row, refreshed)
                and isinstance(current, list)
                and current
            ):
                continue
            if not isinstance(current, list) or any(
                modality not in current for modality in documented
            ):
                raise ValueError(f"{model_id}: documented {key} was lost")

        previous_pricing = previous_row.get("pricing") or {}
        refreshed_pricing = refreshed.get("pricing") or {}
        if not isinstance(refreshed_pricing, dict):
            raise TypeError(f"{model_id}: invalid pricing")
        # Protect all nested token-pricing details, including known zeroes.
        for key, known_value in previous_pricing.items():
            _protect_known_pricing(
                known_value, refreshed_pricing.get(key), model_id, key
            )

        previous_extra = previous_row.get("extra")
        refreshed_extra = refreshed.get("extra")
        if previous_extra is not None and not isinstance(previous_extra, dict):
            raise TypeError(f"{model_id}: invalid previous extra")
        if refreshed_extra is not None and not isinstance(refreshed_extra, dict):
            raise TypeError(f"{model_id}: invalid extra")
        previous_extra = previous_extra or {}
        refreshed_extra = refreshed_extra or {}
        enumerated_billing_fields = refreshed_extra.get(
            "officially_enumerated_billing_fields"
        )
        if not isinstance(enumerated_billing_fields, list):
            enumerated_billing_fields = []
        # Non-token prices are usually kept in extra. Do not enumerate only
        # today's Mistral keys: images, speech, video, and new APIs may
        # introduce other published units. Preserve 0.0 as a known rate.
        for key, known_value in previous_extra.items():
            is_billing_field = "_per_" in key.casefold() or any(
                word in key.casefold()
                for word in ("price", "pricing", "cost", "rate", "billing")
            )
            if (
                is_billing_field
                and key != "officially_enumerated_billing_fields"
                and key not in enumerated_billing_fields
            ):
                _protect_known_pricing(
                    known_value, refreshed_extra.get(key), model_id, key
                )

        previous_cached = previous_extra.get("cached_input_per_1m")
        previous_output = previous_pricing.get("output_per_1m")
        refreshed_cached = refreshed_extra.get("cached_input_per_1m")
        if (
            previous_cached is not None
            and previous_output is not None
            and previous_cached != previous_output
            and refreshed_pricing.get("output_per_1m") == previous_cached
            and refreshed_cached == previous_output
        ):
            raise ValueError(f"{model_id}: cached and output prices swapped")


def changed_fields(before: Any, after: Any, prefix: str = "") -> list[str]:
    """Report nested object changes without expanding individual list elements."""
    if before == after:
        return []
    if isinstance(before, dict) and isinstance(after, dict):
        paths: list[str] = []
        for key in sorted(before.keys() | after.keys()):
            path = f"{prefix}.{key}" if prefix else str(key)
            if key not in before or key not in after:
                paths.append(path)
            else:
                paths.extend(changed_fields(before[key], after[key], path))
        return paths
    return [prefix] if prefix else ["(value)"]


def compare_catalogs(
    previous: dict[str, Any],
    updated: dict[str, Any],
    *,
    allow_mass_removal: bool = False,
    allowed_removals: set[str] | frozenset[str] = frozenset(),
) -> dict[str, Any]:
    old = model_index(previous)
    new = model_index(updated)
    added = sorted(new[key]["model_id"] for key in new.keys() - old.keys())
    removed = sorted(old[key]["model_id"] for key in old.keys() - new.keys())
    modified: dict[str, list[str]] = {}
    for model_id in sorted(old.keys() & new.keys()):
        fields = changed_fields(old[model_id], new[model_id])
        if fields:
            modified[new[model_id]["model_id"]] = fields

    # An upstream HTTP error or parser regression must not empty a catalog.
    # The Hugging Face selection is exempt: its cutoffs are the inclusion
    # rule, so a large removal is the rule working, not an upstream failure.
    explicitly_allowed = {model_id.lower() for model_id in allowed_removals}
    actual_removals = {model_id.lower() for model_id in removed}
    if (
        not allow_mass_removal
        and len(removed) > max(1, len(old) // 5)
        and not actual_removals <= explicitly_allowed
    ):
        raise ValueError(
            f"suspicious deletion: {len(removed)} of {len(old)} old models"
        )
    return {"added": added, "removed": removed, "modified": modified}


def parse_huggingface_tags(source: str) -> tuple[str, ...]:
    """Extract the HUGGINGFACE_TAGS tuple from _masters.py source."""
    for node in ast.parse(source).body:
        target = None
        value = None
        if isinstance(node, ast.AnnAssign):
            target, value = node.target, node.value
        elif isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        if isinstance(target, ast.Name) and target.id == "HUGGINGFACE_TAGS":
            if value is None:
                break
            tags = ast.literal_eval(value)
            if not isinstance(tags, tuple) or not all(
                isinstance(tag, str) for tag in tags
            ):
                break
            return tags
    raise ValueError("HUGGINGFACE_TAGS not found in _masters.py")


def validate_master_tags_append_only(new_source: str, old_source: str) -> None:
    """Reject a master-table change that is not a pure append.

    Existing tag indexes are stored in catalogs, so reordering, editing,
    or removing an entry would silently corrupt those references.
    """
    old_tags = parse_huggingface_tags(old_source)
    new_tags = parse_huggingface_tags(new_source)
    if new_tags[: len(old_tags)] != old_tags:
        raise ValueError(
            "HUGGINGFACE_TAGS must be append-only: existing entries changed"
        )


def staged_masters_source() -> str:
    """Return _masters.py as staged in the index (the pre-refresh state)."""
    try:
        result = subprocess.run(
            ["git", "show", f":{MASTERS_RELATIVE_PATH}"],
            cwd=ROOT,
            check=True,
            stdout=subprocess.PIPE,
        )
    except subprocess.CalledProcessError as exc:
        raise ValueError("cannot read staged _masters.py") from exc
    return result.stdout.decode("utf-8")


def unstaged_files() -> set[str]:
    result = subprocess.run(
        ["git", "diff", "--name-only", "-z", "--"],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE,
    )
    return {name for name in result.stdout.decode("utf-8").split("\0") if name}


def restore_unstaged() -> None:
    # The index contains all earlier successful providers. Restore from the
    # index, not HEAD, so a later failed updater cannot erase their changes.
    subprocess.run(["git", "restore", "--worktree", "--", "."], cwd=ROOT, check=True)


def validate_staged_catalogs(
    staged_paths: set[str], *, allow_staged_catalogs: bool
) -> None:
    """Reject staged changes unless explicitly resuming a catalog refresh.

    A refresh stages each successful provider immediately. If an all-provider
    run is interrupted, this lets the operator rerun it without discarding
    those verified catalog updates. Only catalog files and the refresh runner,
    its provider-specific fixes, and their tests are permitted on resume.
    """
    if not staged_paths:
        return
    if not allow_staged_catalogs:
        raise ValueError(
            "catalog refresh requires a clean Git index; use "
            "--resume-staged-catalogs only to continue a previous refresh"
        )
    catalog_paths = {
        f"src/llmcapa/data/{catalog_filename(provider)}"
        for provider in PROVIDER_SCRIPTS
    }
    # The refresh runner and its regression tests may also be staged when the
    # resume guard itself was just fixed to support this retry.
    resumable_paths = catalog_paths | {
        "scripts/refresh_catalogs.py",
        MASTERS_RELATIVE_PATH,
        RETIRED_RELATIVE_PATH,
        "src/llmcapa/registry.py",
        "src/llmcapa/_catalog_index.py",
        "src/llmcapa/_temporary_cache.py",
        "src/llmcapa/_user_catalog_cache.py",
        "src/llmcapa/data/catalog.sqlite3",
        "scripts/_image_capability_postprocess.py",
        "scripts/_update_amazon.py",
        "scripts/_update_azure_foundry.py",
        "scripts/_update_google.py",
        "scripts/_update_bytedance.py",
        "scripts/_update_vertex_ai.py",
        "scripts/_update_cloudflare_workers_ai.py",
        "scripts/_scrape_huggingface.py",
        "scripts/provider_updates/bytedance-seed.py",
        "scripts/provider_updates/particle-ai.py",
        "scripts/_update_meta.py",
        "scripts/_update_openrouter.py",
        "scripts/_update_xai.py",
        "scripts/_update_sarashina.py",
        "tests/test_sarashina.py",
        "tests/test_refresh_catalogs.py",
        "tests/test_catalog_index.py",
        "tests/test_hf_overlay.py",
        "tests/test_registry.py",
        "tests/test_temporary_cache.py",
        "tests/test_catalog_db.py",
        "tests/test_anthropic_haiku_55.py",
        "tests/test_computer_use_updaters.py",
        "tests/test_image_capability_postprocess.py",
        "tests/test_azure_provider_alias.py",
        "tests/test_cloudflare_updater.py",
        "tests/test_amazon_catalog_updater.py",
        "tests/test_catalog_refresh_regressions.py",
        "tests/test_provider_inventory_refresh.py",
        "tests/test_provider_http.py",
        "scripts/_update_modellix.py",
        "scripts/_update_modellix_media.py",
        "scripts/_update_perplexity_router.py",
        "scripts/provider_updates/sambanova.py",
        "tests/test_new_provider_updaters.py",
        "tests/test_google_decision_discovery.py",
        "tests/test_google_tool_search_derivation.py",
        "tests/test_anthropic_pdf_support.py",
        "tests/test_perplexity_router.py",
        "tests/test_regions.py",
        "tests/test_liquid_provider.py",
    }
    unexpected = staged_paths - resumable_paths
    if unexpected:
        raise ValueError(
            "cannot resume with unrelated staged changes: " f"{sorted(unexpected)}"
        )


def hf_overlay_paths() -> set[str]:
    """Repo-relative paths of the catalogs overlaid on huggingface.json."""
    paths: set[str] = set()
    for path in DATA_DIR.glob("*.json"):
        if path.name == "huggingface.json":
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if is_hf_overlay(raw):
            paths.add(path.relative_to(ROOT).as_posix())
    return paths


def run_provider(
    provider: str, *, timeout_seconds: int, log_directory: Path
) -> dict[str, Any]:
    filename = catalog_filename(provider)
    path = DATA_DIR / filename
    relative_path = path.relative_to(ROOT).as_posix()
    status: dict[str, Any] = {"provider": provider, "status": "failed"}
    if not path.is_file():
        status["reason"] = f"catalog file missing: {filename}"
        return status

    log_directory.mkdir(parents=True, exist_ok=True)
    log_path = log_directory / f"{provider}.log"
    try:
        original_bytes = path.read_bytes()
        previous = load_catalog(path)
        with log_path.open("w", encoding="utf-8") as log:
            command = [
                sys.executable,
                str(ROOT / "scripts" / "_update_all_providers.py"),
                "--provider",
                provider,
                "--skip-sqlite",
            ]
            child_env = os.environ.copy()
            # Preserve page-level progress from nested updater subprocesses.
            child_env["PYTHONUNBUFFERED"] = "1"
            proc = subprocess.Popen(
                command,
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=child_env,
                start_new_session=os.name != "nt",
                creationflags=(
                    subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
                ),
            )
            try:
                returncode = proc.wait(timeout=timeout_seconds)
            except subprocess.TimeoutExpired:
                # Stop the whole group, including provider-update descendants,
                # before the finally block restores tracked files.
                if os.name != "nt":
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                else:
                    # Windows has no os.killpg; taskkill /T includes descendants.
                    subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                    )
                proc.wait()
                raise
        if returncode:
            # Surface the provider-specific failure rather than forcing users to
            # inspect a separate log file for the root cause.
            log_lines = log_path.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()
            diagnostic = next(
                (line.strip() for line in reversed(log_lines) if line.strip()), ""
            )
            detail = f": {diagnostic}" if diagnostic else ""
            raise RuntimeError(f"updater exited with code {returncode}{detail}")

        touched = unstaged_files()
        allowed = {relative_path}
        overlay_paths: set[str] = set()
        if provider == "huggingface":
            allowed.add(MASTERS_RELATIVE_PATH)
            # The HF updater rebases the overlay catalogs that
            # reference this source; those rewrites belong to the
            # update, they are not unexpected files.
            overlay_paths = hf_overlay_paths()
            allowed |= overlay_paths
        unexpected = touched - allowed
        if unexpected:
            raise ValueError(f"unexpected files modified: {sorted(unexpected)}")
        masters_touched = MASTERS_RELATIVE_PATH in touched
        if masters_touched:
            # The catalog stores tag indexes into this table, so it may
            # only grow by appending; anything else corrupts references.
            validate_master_tags_append_only(
                (ROOT / MASTERS_RELATIVE_PATH).read_text(encoding="utf-8"),
                staged_masters_source(),
            )

        updated = load_catalog(path)
        fallbacks = preserve_known_capabilities(previous, updated)
        retired = load_retired_models(RETIRED_MODELS_PATH)
        dropped_ids = drop_deprecated_models(updated)
        retired_key = Path(catalog_filename(provider)).stem
        retired_dirty = False
        if dropped_ids:
            retired[retired_key] = sorted(
                set(retired.get(retired_key, [])) | set(dropped_ids)
            )
            retired_dirty = True
        swept_ids = drop_retired_gateway_models(updated, provider, retired)
        # Policy (2026-12-20): the updater exited successfully, so its
        # listing was fetched and parsed; a model it no longer lists is
        # retired, not retained, and is tombstoned exactly like the
        # deprecated route above. The brake caps absence retirements
        # in case the listing came back partial. The HuggingFace scrape
        # is exempt: it is a complete selection by explicit cutoffs
        # (downloads and likes), so a row missing from it was deselected
        # by that gate, not retired, and records no tombstone.
        absent_ids: list[str] = []
        if provider != "huggingface":
            accounted = {model_id.lower() for model_id in (*dropped_ids, *swept_ids)}
            absent_ids = [
                model_id
                for model_id in unlisted_model_ids(previous, updated)
                if model_id.lower() not in accounted
            ]
            check_absence_retirement_brake(
                provider,
                previous,
                absent_ids,
                dropped_ids=dropped_ids,
                swept_ids=swept_ids,
            )
            if absent_ids:
                retired[retired_key] = sorted(
                    set(retired.get(retired_key, [])) | set(absent_ids)
                )
                retired_dirty = True
        dropped = len(dropped_ids) + len(swept_ids)
        raw_updated = json.loads(path.read_text(encoding="utf-8"))
        saved = raw_updated
        if fallbacks or dropped:
            if is_hf_overlay(raw_updated):
                source = json.loads(
                    (path.parent / "huggingface.json").read_text(encoding="utf-8")
                )
                saved = pack_hf_overlay(
                    source, updated, provider=raw_updated["provider"]
                )
            else:
                saved = updated
        if relative_path in touched or fallbacks or dropped:
            path.write_bytes(serialize_json(saved).encode("utf-8"))
        if fallbacks or dropped or absent_ids:
            with log_path.open("a", encoding="utf-8") as log:
                log.write("\nRefresh safety fallbacks applied:")
                log.write(
                    f" retired_unlisted_rows={len(absent_ids)};"
                    f" capability_rows={fallbacks};"
                    f" dropped_deprecated_rows={dropped}.\n"
                )
        preserve_line_endings(path, original_bytes)
        updated = load_catalog(path)
        allowed_removals = set(dropped_ids) | set(swept_ids) | set(absent_ids)
        if provider == "huggingface":
            # The scrape is a complete selection from the live API by
            # the reviewed downloads/likes cutoffs, so a prior row
            # missing from it was deselected, renamed, or deleted on
            # Hugging Face: all are the provider's current offering
            # changing, which this catalog mirrors. The disappearance
            # guard stays in force for the curated providers, whose
            # docs pages only ever show a partial listing.
            allowed_removals |= set(model_index(previous))
        validate_refreshed_catalog(previous, updated, allowed_removals)
        diff = compare_catalogs(
            previous,
            updated,
            allow_mass_removal=provider == "huggingface",
            allowed_removals=allowed_removals,
        )
        if any(diff.values()):
            # Stage on the final validated diff, not on the updater's
            # touched set: refresh's own processing (retention, the
            # retirement sweep) can change a catalog the updater left
            # byte-identical, and an unstaged write would be rolled
            # back by the finally block.
            subprocess.run(["git", "add", "--", relative_path], cwd=ROOT, check=True)
        if masters_touched:
            # Stage the master table together with the catalog: the
            # finally block restores unstaged files, so leaving it
            # unstaged would discard the tags the new catalog references.
            subprocess.run(
                ["git", "add", "--", MASTERS_RELATIVE_PATH], cwd=ROOT, check=True
            )
        if provider == "huggingface":
            # Stage any overlays the updater rebased onto the new
            # source; left unstaged, the finally block would roll
            # them back and strand the staged catalog with dangling
            # overrides.
            for overlay_relative_path in sorted(touched & overlay_paths):
                subprocess.run(
                    ["git", "add", "--", overlay_relative_path],
                    cwd=ROOT,
                    check=True,
                )
        if retired_dirty:
            # Same staging rule as the master table: an unstaged
            # tombstone file would be rolled back by the finally block.
            save_retired_models(retired, RETIRED_MODELS_PATH)
            subprocess.run(
                ["git", "add", "--", RETIRED_RELATIVE_PATH], cwd=ROOT, check=True
            )
        status["status"] = (
            "updated" if any(diff.values()) or masters_touched else "unchanged"
        )
        status["changes"] = diff
    except subprocess.TimeoutExpired:
        status["reason"] = f"updater timed out after {timeout_seconds}s"
    except (OSError, RuntimeError, ValueError, TypeError, json.JSONDecodeError) as exc:
        status["reason"] = str(exc)[:300]
    finally:
        restore_unstaged()
    return status


def _safe_markdown(value: str) -> str:
    return value.replace("\r", " ").replace("\n", " ").replace("`", "'")


def write_reports(
    results: list[dict[str, Any]], output_directory: Path
) -> dict[str, int]:
    output_directory.mkdir(parents=True, exist_ok=True)
    counts = {
        "updated": sum(r["status"] == "updated" for r in results),
        "unchanged": sum(r["status"] == "unchanged" for r in results),
        "failed": sum(r["status"] == "failed" for r in results),
        "unsupported": sum(r["status"] == "unsupported" for r in results),
    }
    added = sum(len(r.get("changes", {}).get("added", [])) for r in results)
    modified = sum(len(r.get("changes", {}).get("modified", {})) for r in results)
    removed = sum(len(r.get("changes", {}).get("removed", [])) for r in results)
    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "providers": results,
        "totals": {**counts, "added": added, "modified": modified, "removed": removed},
    }
    (output_directory / "report.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# llmcapa catalog refresh report",
        "",
        f"- Updated providers: {counts['updated']}",
        f"- Unchanged providers: {counts['unchanged']}",
        f"- Failed providers: {counts['failed']}",
        f"- Without updater: {counts['unsupported']}",
        f"- Added models: {added}",
        f"- Modified models: {modified}",
        f"- Removed models: {removed}",
        "",
        "The report covers official, provider-specific updaters only. Failed",
        "updaters retain their existing catalog data. Full model changes appear below.",
        "",
    ]
    for result in results:
        provider = result["provider"]
        state = result["status"]
        lines.extend([f"## {_safe_markdown(provider)} — {state}", ""])
        if "reason" in result:
            lines.extend([f"Reason: {_safe_markdown(result['reason'])}", ""])
        changes = result.get("changes", {})
        for model_id in changes.get("added", []):
            lines.append(f"- Added: `{_safe_markdown(model_id)}`")
        for model_id, fields in changes.get("modified", {}).items():
            formatted = ", ".join(f"`{_safe_markdown(field)}`" for field in fields)
            lines.append(f"- Modified: `{_safe_markdown(model_id)}` ({formatted})")
        for model_id in changes.get("removed", []):
            lines.append(f"- Removed: `{_safe_markdown(model_id)}`")
        lines.append("")
    (output_directory / "report.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    return summary["totals"]


# Providers whose catalogs resell other makers' models. In an
# all-provider refresh they run last, so the retirement sweep sees
# every tombstone recorded during the same run (Amazon runs first
# among them because the other gateways also consume its records).
GATEWAY_PROVIDER_ORDER = (
    "amazon",
    "modellix_media",
    "novita",
    "openrouter",
    "together",
    "vercel",
)


def provider_refresh_order(providers: list[str]) -> list[str]:
    gateways = [p for p in GATEWAY_PROVIDER_ORDER if p in providers]
    makers = sorted(p for p in providers if p not in GATEWAY_PROVIDER_ORDER)
    return makers + gateways


def refresh(
    selected_provider: str,
    timeout_seconds: int,
    output_directory: Path,
    *,
    allow_staged_catalogs: bool = False,
) -> dict[str, int]:
    # Per-provider rollback restores the worktree from the index. Keep the
    # default strict, but allow an explicit resume after earlier providers have
    # already been staged by this script. Never permit unstaged tracked edits.
    if subprocess.run(
        ["git", "diff", "--quiet", "--"], cwd=ROOT, check=False
    ).returncode:
        raise ValueError("catalog refresh requires no unstaged tracked changes")
    staged = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "-z", "--"],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE,
    )
    staged_paths = {name for name in staged.stdout.decode("utf-8").split("\0") if name}
    validate_staged_catalogs(staged_paths, allow_staged_catalogs=allow_staged_catalogs)

    if selected_provider != "all" and selected_provider not in PROVIDER_SCRIPTS:
        raise ValueError(f"unknown provider: {selected_provider}")

    providers = (
        provider_refresh_order(sorted(PROVIDER_SCRIPTS))
        if selected_provider == "all"
        else [selected_provider]
    )
    statuses = []
    for index, provider in enumerate(providers, 1):
        provider_timeout = max(
            timeout_seconds, PROVIDER_TIMEOUT_OVERRIDES.get(provider, timeout_seconds)
        )
        print(
            f"[{index}/{len(providers)}] {provider} (timeout={provider_timeout}s)",
            flush=True,
        )
        result = run_provider(
            provider,
            timeout_seconds=provider_timeout,
            log_directory=output_directory / "logs",
        )
        statuses.append(result)
        print(f"  -> {result['status']}: {result.get('reason', '')}", flush=True)

    if selected_provider == "all":
        handled = {catalog_filename(provider) for provider in PROVIDER_SCRIPTS}
        for path in sorted(DATA_DIR.glob("*.json")):
            if path.name not in handled:
                statuses.append(
                    {
                        "provider": path.stem,
                        "status": "unsupported",
                        "reason": "no provider-specific updater",
                    }
                )

    totals = write_reports(statuses, output_directory)
    print(json.dumps(totals, ensure_ascii=False), flush=True)
    # Provider updates have now been validated, staged, or rolled back.
    # Generate once for the final JSON snapshot on the developer PC.
    if os.environ.get("GITHUB_ACTIONS") != "true":
        if sync_catalog_db(ROOT):
            raise RuntimeError("SQLite synchronization failed; JSON updates are staged")
        subprocess.run(
            ["git", "add", "--", "src/llmcapa/data/catalog.sqlite3"],
            cwd=ROOT,
            check=True,
        )
    return totals


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", default="all")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--resume-staged-catalogs",
        action="store_true",
        help="resume after this script staged successful catalog updates",
    )
    args = parser.parse_args()
    if args.timeout_seconds < 1:
        parser.error("--timeout-seconds must be positive")
    try:
        totals = refresh(
            args.provider,
            args.timeout_seconds,
            args.output,
            allow_staged_catalogs=args.resume_staged_catalogs,
        )
    except (RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    # Partial failure is shown explicitly in the report and PR.
    return 1 if not totals["updated"] and not totals["unchanged"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
