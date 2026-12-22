"""Build/refresh amazon.json from AWS Bedrock model cards and Nova pricing.

The model inventory is read from AWS's Models at a glance page and its linked
model cards, so all officially listed Bedrock publishers are included.

Nova pricing sources (official AWS pages and metered unit map):
- https://aws.amazon.com/bedrock/pricing/ (Amazon → Amazon Nova)
- https://aws.amazon.com/nova/pricing/
- https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/bedrock/USD/current/bedrock.json
- _scratch_amazon_nova_pricing_live.html

Primary pricing: US East (N. Virginia) On-Demand Standard.
Nova 2 text models: Global Cross-Region Inference (CRI) as primary;
geo/in-region rates stored in extra.
Cache read = 75% less than on-demand input (official).
"""

from __future__ import annotations

import json
import re
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.request import Request, urlopen

from _computer_use_metadata import (
    anthropic_computer_use_capability,
    fetch_amazon_computer_use_models,
    register_computer_use_models,
)

try:
    from _update_anthropic import anthropic_tool_search_support
except ImportError:  # package-style imports
    from scripts._update_anthropic import anthropic_tool_search_support

try:
    from scripts._scrape_amazon import fetch_nova_prices as _fetch_nova_prices
except ModuleNotFoundError:
    try:
        from _scrape_amazon import fetch_nova_prices as _fetch_nova_prices
    except ModuleNotFoundError:
        _fetch_nova_prices = None

WORKDIR = Path(__file__).resolve().parents[1]
OUT = WORKDIR / "src" / "llmcapa" / "data" / "amazon.json"
INSTALLED = (
    Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data" / "amazon.json"
)
SOURCE_BEDROCK = "https://aws.amazon.com/bedrock/pricing/"
SOURCE_NOVA = "https://aws.amazon.com/nova/pricing/"
MODEL_CARDS_URL = "https://docs.aws.amazon.com/bedrock/latest/userguide/model-cards.md"
PROMPT_CACHING_URL = (
    "https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.md"
)
COMPACTION_SOURCE = (
    "https://docs.aws.amazon.com/bedrock/latest/userguide/claude-messages-compaction.md"
)
BEDROCK_DOCS_BASE = "https://docs.aws.amazon.com/bedrock/latest/userguide/"
BEDROCK_RUNTIME_URL = "https://bedrock-runtime.{region}.amazonaws.com"
BEDROCK_MANTLE_URL = "https://bedrock-mantle.{region}.api.aws"
ANTHROPIC_DATA = WORKDIR / "src" / "llmcapa" / "data" / "anthropic.json"
SOURCE_API = (
    "https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/"
    "bedrock/USD/current/bedrock.json"
)
REGION_NOTE = "US East (N. Virginia) on-demand standard"
NOVA_PRICING_MODE = "live"


def fetch_text(url: str) -> str:
    """Fetch a bounded UTF-8 document from an official AWS source."""
    request = Request(url, headers={"User-Agent": "llmcapa-bedrock-updater/1.0"})
    with urlopen(request, timeout=30) as response:
        content = response.read(8 * 1024 * 1024 + 1)
    if len(content) > 8 * 1024 * 1024:
        raise RuntimeError(f"AWS documentation response is too large: {url}")
    return content.decode("utf-8")


def discover_model_card_urls(index_markdown: str) -> list[str]:
    """Return every model-card link in AWS's official models-at-a-glance page."""
    links = re.findall(
        r"\[[^\]]+\]\((model-card-[^)#]+\.md)(?:#[^)]*)?\)",
        index_markdown,
        flags=re.IGNORECASE,
    )
    return list(dict.fromkeys(BEDROCK_DOCS_BASE + link for link in links))


def _clean_markdown(value: str) -> str:
    value = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", value)
    value = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", value)
    return re.sub(r"[*`_]", "", value).strip()


def _section(markdown: str, title: str) -> str:
    match = re.search(
        rf"^##\s+{re.escape(title)}\s*$\n(.*?)(?=^##\s+|\Z)",
        markdown,
        flags=re.IGNORECASE | re.MULTILINE | re.DOTALL,
    )
    return match.group(1) if match else ""


def _markdown_tables(section: str) -> list[tuple[list[str], list[list[str]]]]:
    """Extract simple pipe tables as normalized headers and raw cell values."""
    lines = section.splitlines()
    result = []
    index = 0
    while index < len(lines) - 1:
        if not lines[index].lstrip().startswith("|") or not re.search(
            r"\|\s*:?-{2,}", lines[index + 1]
        ):
            index += 1
            continue
        headers = [
            _clean_markdown(cell) for cell in lines[index].strip().strip("|").split("|")
        ]
        rows: list[list[str]] = []
        index += 2
        while index < len(lines) and lines[index].lstrip().startswith("|"):
            row = [cell.strip() for cell in lines[index].strip().strip("|").split("|")]
            if len(row) == len(headers):
                rows.append(row)
            index += 1
        result.append((headers, rows))
    return result


def _supported(value: str) -> bool | None:
    """Interpret AWS's yes/no icon markup without treating 'not-supported' as yes."""
    lowered = value.lower()
    if "icon-no" in lowered or "not-supported" in lowered or "not supported" in lowered:
        return False
    if "icon-yes" in lowered or re.search(r"\bsupported\b", lowered):
        return True
    return None


def _model_ids(cell: str) -> list[str]:
    """Read model identifiers from code-formatted AWS documentation cells."""
    values = re.findall(r"`([^`]+)`", cell)
    if not values:
        values = re.findall(
            r"\b(?:[a-z][a-z0-9-]*\.)+[a-z0-9][a-z0-9.:-]*\b", cell, re.IGNORECASE
        )
    return [
        value.strip()
        for value in values
        if value.strip().lower() not in {"n/a", "not supported", "none"}
    ]


def _parse_programmatic_access(markdown: str) -> tuple[str, list[str], dict[str, str]]:
    section = _section(markdown, "Programmatic Access") or _section(
        markdown, "Call the model"
    )
    aliases: list[str] = []
    endpoint_urls: dict[str, str] = {}
    canonical = ""
    for headers, rows in _markdown_tables(section):
        normalized = [header.lower() for header in headers]
        if not any("model id" in header for header in normalized):
            continue
        id_column = next(
            i for i, header in enumerate(normalized) if "model id" in header
        )
        endpoint_column = next(
            (i for i, header in enumerate(normalized) if header == "endpoint"), None
        )
        url_column = next(
            (i for i, header in enumerate(normalized) if "endpoint url" in header), None
        )
        alias_columns = [
            i
            for i, header in enumerate(normalized)
            if "inference id" in header or "profile id" in header
        ]
        for row in rows:
            if id_column >= len(row):
                continue
            ids = _model_ids(row[id_column])
            endpoint = (
                _clean_markdown(row[endpoint_column]).lower()
                if endpoint_column is not None
                else ""
            )
            if ids and (not canonical or endpoint == "bedrock-runtime"):
                canonical = ids[0]
            for value in ids[1:]:
                if value not in aliases:
                    aliases.append(value)
            for column in alias_columns:
                for value in _model_ids(row[column]):
                    if value not in aliases:
                        aliases.append(value)
            if endpoint and url_column is not None and url_column < len(row):
                urls = re.findall(r"https?://[^\s|<>]+", row[url_column])
                if urls:
                    endpoint_urls[endpoint] = urls[0].rstrip(".,`")
    return canonical, aliases, endpoint_urls


def _parse_modalities(markdown: str) -> tuple[list[str], list[str]]:
    for headers, rows in _markdown_tables(markdown):
        normalized = [header.lower() for header in headers]
        if not any("input modalities" in item for item in normalized) or not any(
            "output modalities" in item for item in normalized
        ):
            continue
        input_index = next(
            i for i, value in enumerate(normalized) if "input modalities" in value
        )
        output_index = next(
            i for i, value in enumerate(normalized) if "output modalities" in value
        )
        inputs: list[str] = []
        outputs: list[str] = []
        for row in rows:
            cells = ((row[input_index], inputs), (row[output_index], outputs))
            for cell, target in cells:
                if _supported(cell) is not True:
                    continue
                label = _clean_markdown(cell).lower()
                match = re.search(
                    r"\b(audio|embedding|image|speech|text|video)\b", label
                )
                if match and match.group(1) not in target:
                    target.append(match.group(1))
        return inputs, outputs
    return [], []


def _parse_api_support(markdown: str) -> dict[str, bool]:
    section = _section(markdown, "Endpoints and APIs supported")
    result: dict[str, bool] = {}
    lines = section.splitlines()
    for index, line in enumerate(lines):
        heading = re.search(
            r"APIs supported on.*?`(bedrock-[a-z-]+)`", line, re.IGNORECASE
        )
        if not heading:
            continue
        endpoint_tables = _markdown_tables("\n".join(lines[index + 1 :]))
        if not endpoint_tables:
            continue
        headers, rows = endpoint_tables[0]
        for row in rows[:1]:
            for header, value in zip(headers, row):
                key = _clean_markdown(header).lower()
                if key in {
                    "messages",
                    "responses",
                    "chat completions",
                    "converse",
                    "invoke",
                }:
                    result[f"{heading.group(1).lower()}:{key}"] = (
                        _supported(value) is True
                    )
    if not result:
        # Current AWS model cards also expose an overview table with an
        # "APIs supported" column alongside input/output modalities. Parse
        # that authoritative matrix when an endpoint-specific API section is
        # absent, instead of silently recording every API as unsupported.
        api_names = ("messages", "responses", "chat completions", "converse", "invoke")
        for headers, rows in _markdown_tables(markdown):
            api_index = next(
                (
                    i
                    for i, header in enumerate(headers)
                    if "apis supported" in header.lower()
                ),
                None,
            )
            if api_index is None:
                continue
            for row in rows:
                if api_index >= len(row):
                    continue
                label = _clean_markdown(row[api_index]).lower()
                for api_name in api_names:
                    if re.search(rf"\b{re.escape(api_name)}\b", label):
                        status = _supported(row[api_index])
                        if status is not None:
                            result[f"overview:{api_name}"] = status
                        break
    return result


def _parse_endpoint_support(markdown: str) -> set[str]:
    section = _section(markdown, "Endpoints and APIs supported")
    for headers, rows in _markdown_tables(section):
        normalized = [header.lower() for header in headers]
        if "endpoint" not in normalized or "supported" not in normalized:
            continue
        endpoint_index = normalized.index("endpoint")
        supported_index = normalized.index("supported")
        return {
            _clean_markdown(row[endpoint_index]).lower()
            for row in rows
            if _supported(row[supported_index]) is True
        }
    return set()


_CACHE_API_LABELS = (
    ("chat completions", "chat_completions"),
    ("responses", "responses"),
    ("invokemodel", "invoke"),
    ("invoke", "invoke"),
    ("converse", "converse"),
    ("messages", "messages"),
)


def _cache_ttl_values(cell: str) -> list[str]:
    """Normalize a TTL cell such as '5 minutes, 1 hour' to ['5m', '1h']."""
    values: list[str] = []
    for amount, unit in re.findall(r"(\d+)\s*(minutes?|hours?)", cell, re.IGNORECASE):
        values.append(f"{amount}h" if unit.lower().startswith("hour") else f"{amount}m")
    return values


def _cache_min_tokens(cell: str) -> int | None:
    cleaned = _clean_markdown(cell).replace(",", "").strip()
    scaled = re.match(r"(\d+)\s*K\b", cleaned, re.IGNORECASE)
    if scaled:
        return int(scaled.group(1)) * 1000
    plain = re.match(r"(\d+)", cleaned)
    return int(plain.group(1)) if plain else None


def _cache_max_count(cell: str) -> int | None:
    cleaned = _clean_markdown(cell).replace(",", "").strip()
    match = re.match(r"(\d+)", cleaned)
    return int(match.group(1)) if match else None


def _cache_field_names(cell: str) -> list[str]:
    cleaned = _clean_markdown(cell).lower()
    return [
        name
        for name in ("system", "messages", "tools")
        if re.search(rf"\b{name}\b", cleaned)
    ]


def _cache_api_names(segment: str) -> list[str]:
    """API names from a trailing '(... APIs)' note in a feature entry."""
    match = re.search(r"\(([^)]*)\bAPIs?\b\)", segment, re.IGNORECASE)
    if not match:
        return []
    label = match.group(1).lower()
    return [
        api
        for text, api in _CACHE_API_LABELS
        if re.search(rf"\b{re.escape(text)}\b", label)
    ]


def _caching_feature(text: str, kind: str) -> tuple[bool | None, list[str]]:
    """Tri-state support and API scope for one prompt-caching feature kind.

    ``kind`` is "Explicit" or "Implicit". Scans the <br/>/| separated
    segments of one card section for the feature entry and reads its
    icon status; returns (None, []) when the section says nothing
    affirmative or negative about it.
    """
    status: bool | None = None
    apis: list[str] = []
    for segment in re.split(r"<br\s*/?>|\|", text, flags=re.IGNORECASE):
        if not re.search(rf"\b{kind} Prompt Caching\b", segment, re.IGNORECASE):
            continue
        value = _supported(segment)
        if value is True:
            status = True
            for api in _cache_api_names(segment):
                if api not in apis:
                    apis.append(api)
        elif value is False and status is not True:
            status = False
    return status, apis


def _caching_sections(markdown: str) -> list[tuple[tuple[str, ...], str]]:
    """Split a card at its 'using `bedrock-x` endpoint(s)' section headings.

    A heading may name several endpoints at once ("using `bedrock-runtime`
    and `bedrock-mantle` endpoints"); the section then applies to each.
    Sections before the first heading carry an empty endpoint tuple.
    """
    matches = list(
        re.finditer(
            r"using\s+((?:`bedrock-[a-z-]+`)(?:\s*(?:,|and)\s*`bedrock-[a-z-]+`)*)"
            r"\s+endpoints?",
            markdown,
            re.IGNORECASE,
        )
    )
    if not matches:
        return [((), markdown)]
    sections: list[tuple[tuple[str, ...], str]] = [((), markdown[: matches[0].start()])]
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(markdown)
        heading = re.search(r"\n## ", markdown[match.end() : end])
        if heading:
            end = match.end() + heading.start()
        endpoints = tuple(
            name.lower() for name in re.findall(r"`(bedrock-[a-z-]+)`", match.group(1))
        )
        sections.append((endpoints, markdown[match.start() : end]))
    return sections


def _parse_prompt_caching(markdown: str) -> dict | None:
    """Prompt caching detail from one model card, or None when unstated.

    Cards state explicit-caching limits in a per-endpoint table and
    explicit/implicit support in the per-endpoint feature lists. A card
    that says nothing about prompt caching yields None (unknown), never
    a fabricated negative.
    """
    if markdown.lstrip().lower().startswith(("<!doctype", "<html")):
        return None
    endpoints: dict[str, dict] = {}
    loose: dict = {}
    for section_endpoints, text in _caching_sections(markdown):
        entry: dict = {}
        for headers, rows in _markdown_tables(text):
            normalized = [_clean_markdown(header).lower() for header in headers]
            if not rows or not any(
                "prompt caching supported" in header for header in normalized
            ):
                continue

            def cell(name: str, _headers=normalized, _row=rows[0]) -> str:
                index = next(
                    (i for i, header in enumerate(_headers) if name in header), None
                )
                return _row[index] if index is not None and index < len(_row) else ""

            value = _supported(cell("prompt caching supported"))
            if value is None:
                # Some cards state a plain Yes/No here instead of icon markup.
                plain = _clean_markdown(cell("prompt caching supported")).lower()
                if plain in {"yes", "no"}:
                    value = plain == "yes"
            if value is not None:
                entry["explicit"] = value
            minimum = _cache_min_tokens(cell("min"))
            if minimum is not None:
                entry["min_tokens"] = minimum
            maximum = _cache_max_count(cell("max"))
            if maximum is not None:
                entry["max_checkpoints"] = maximum
            ttls = _cache_ttl_values(cell("ttl"))
            if ttls:
                entry["ttls"] = ttls
            fields = _cache_field_names(cell("fields"))
            if fields:
                entry["fields"] = fields
        for kind, key in (("Explicit", "explicit"), ("Implicit", "implicit")):
            status, apis = _caching_feature(text, kind)
            if status is not None and key not in entry:
                entry[key] = status
            if apis:
                entry.setdefault(f"{key}_apis", apis)
        if not entry:
            continue
        if not section_endpoints:
            for key, value in entry.items():
                loose.setdefault(key, value)
        else:
            for endpoint in section_endpoints:
                merged = endpoints.setdefault(endpoint, {})
                for key, value in entry.items():
                    merged.setdefault(key, value)
    if not endpoints and not loose:
        return None
    sources = [
        endpoints[key]
        for key in ("bedrock-runtime", "bedrock-mantle")
        if key in endpoints
    ]
    if loose:
        sources.append(loose)
    result: dict = {}
    for key in ("explicit", "implicit"):
        values = [source[key] for source in sources if key in source]
        if any(value is True for value in values):
            result[key] = True
        elif values:
            result[key] = False
    for key in (
        "min_tokens",
        "max_checkpoints",
        "ttls",
        "fields",
        "explicit_apis",
        "implicit_apis",
    ):
        for source in sources:
            if key in source:
                result[key] = source[key]
                break
    if endpoints:
        result["endpoints"] = endpoints
    return result or None


def _prompt_cache_flag(cache: dict) -> bool | None:
    """Headline prompt-cache support from a parsed detail object."""
    if cache.get("explicit") is True or cache.get("implicit") is True:
        return True
    if cache.get("explicit") is False and cache.get("implicit") is False:
        return False
    return None


def _parse_prompt_caching_page(markdown: str) -> dict[str, dict]:
    """Explicit-caching limits from the prompt caching guide's model table."""
    rows_by_id: dict[str, dict] = {}
    for headers, rows in _markdown_tables(markdown):
        normalized = [_clean_markdown(header).lower() for header in headers]
        if not any("model id" in header for header in normalized):
            continue
        if not any("ttl" in header for header in normalized):
            continue

        def column(name: str, _headers=normalized) -> int | None:
            return next(
                (i for i, header in enumerate(_headers) if name in header), None
            )

        id_index = column("model id")
        min_index = column("min")
        max_index = column("max")
        ttl_index = column("ttl")
        for row in rows:
            if id_index is None or id_index >= len(row):
                continue
            entry: dict = {}
            if min_index is not None and min_index < len(row):
                minimum = _cache_min_tokens(row[min_index])
                if minimum is not None:
                    entry["min_tokens"] = minimum
            if max_index is not None and max_index < len(row):
                maximum = _cache_max_count(row[max_index])
                if maximum is not None:
                    entry["max_checkpoints"] = maximum
            if ttl_index is not None and ttl_index < len(row):
                ttls = _cache_ttl_values(row[ttl_index])
                if ttls:
                    entry["ttls"] = ttls
            if not entry:
                continue
            for model_id in _model_ids(row[id_index]):
                rows_by_id[model_id] = entry
    return rows_by_id


def enrich_prompt_cache_from_page(
    models: list[dict], page_rows: dict[str, dict]
) -> int:
    """Fill prompt-cache limits the cards state only in the guide table.

    Presence in the guide table is itself an affirmative statement that
    the model supports explicit prompt caching, so a listed model with
    no card-derived detail gains a minimal entry. Returns the number of
    records changed.
    """
    if not page_rows:
        return 0
    changed = 0
    for model in models:
        candidates = [str(model.get("model_id", ""))]
        candidates.extend(str(alias) for alias in model.get("aliases") or [])
        row = next((page_rows[c] for c in candidates if c in page_rows), None)
        if row is None:
            for candidate in candidates:
                stripped = re.sub(r"^(?:[a-z]{2}|global)\.", "", candidate)
                if stripped in page_rows:
                    row = page_rows[stripped]
                    break
        if row is None:
            continue
        cache = model.get("prompt_cache")
        if cache is None:
            model["prompt_cache"] = {"explicit": True, **row}
            model["supports_prompt_cache"] = True
            changed += 1
            continue
        filled = False
        for key, value in row.items():
            if cache.get(key) is None:
                cache[key] = value
                filled = True
        if cache.get("explicit") is None:
            cache["explicit"] = True
            filled = True
        flag = _prompt_cache_flag(cache)
        if flag is not None and model.get("supports_prompt_cache") != flag:
            model["supports_prompt_cache"] = flag
            filled = True
        if filled:
            changed += 1
    return changed


def _token_count(markdown: str, label: str) -> int:
    match = re.search(
        rf"\*\*{re.escape(label)}:\*\*\s*([\d,.]+)\s*([KMB])?\s*(?:tokens?)?",
        markdown,
        flags=re.IGNORECASE,
    )
    if not match:
        return 0
    value = float(match.group(1).replace(",", ""))
    multiplier = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get(
        (match.group(2) or "").lower(), 1
    )
    return int(value * multiplier)


def _explicit_feature(markdown: str, pattern: str) -> bool:
    for line in markdown.splitlines():
        for segment in re.split(r"<br\s*/?>|\|", line, flags=re.IGNORECASE):
            if not re.search(pattern, segment, re.IGNORECASE):
                continue
            status = _supported(segment)
            if status is True:
                return True
            if status is False:
                continue
            positive = re.search(
                r"\b(supports?|supported|enabled|available|yes)\b",
                segment,
                re.IGNORECASE,
            )
            negative = re.search(
                r"\b(does not|not supported|unsupported|no longer)\b",
                segment,
                re.IGNORECASE,
            )
            if positive and not negative:
                return True
    return False


def _parse_token_pricing(markdown: str) -> tuple[dict | None, dict]:
    """Extract explicitly published USD rates from a token-pricing table.

    Keep every named inference/region tier in ``extra``. The scalar pricing
    fields use a Global CRIS tier when present, or the sole tier when there is
    only one; we never select an arbitrary regional rate.
    """
    section = _section(markdown, "Pricing")
    if not re.search(r"per\s+1\s+million\s+tokens", section, re.IGNORECASE):
        return None, {}

    for headers, rows in _markdown_tables(section):
        normalized = [_clean_markdown(header).strip().lower() for header in headers]
        input_index = next(
            (i for i, header in enumerate(normalized) if header == "input"), None
        )
        output_index = next(
            (i for i, header in enumerate(normalized) if header == "output"), None
        )
        if input_index is None or output_index is None:
            continue
        tier_index = next(
            (
                i
                for i, header in enumerate(normalized)
                if "inference option" in header
                or "region" in header
                or header == "tier"
            ),
            None,
        )
        tiers = []
        for row in rows:
            if max(input_index, output_index) >= len(row):
                continue
            rates = {}
            for index, header in enumerate(headers):
                if index == tier_index or index >= len(row):
                    continue
                amount = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", row[index])
                if amount:
                    rates[_clean_markdown(header).strip().lower()] = float(
                        amount.group(1).replace(",", "")
                    )
            if "input" not in rates and "output" not in rates:
                continue
            tier_name = (
                _clean_markdown(row[tier_index]).strip()
                if tier_index is not None and tier_index < len(row)
                else "Standard"
            )
            tiers.append({"tier": tier_name, "rates_usd_per_1m_tokens": rates})
        if not tiers:
            continue

        primary = next(
            (item for item in tiers if "global cris" in item["tier"].lower()),
            tiers[0] if len(tiers) == 1 else None,
        )
        pricing = None
        if primary is not None:
            rates = primary["rates_usd_per_1m_tokens"]
            pricing = {"input": rates.get("input"), "output": rates.get("output")}
        return pricing, {
            "published_token_pricing_tiers": tiers,
            "bedrock_token_pricing_basis": "USD per 1 million tokens; Standard tier",
        }
    return None, {}


def parse_bedrock_model_card(markdown: str, source_url: str) -> dict | None:
    """Normalize one AWS model card into an Amazon/Bedrock catalog record."""
    model_id, aliases, endpoint_urls = _parse_programmatic_access(markdown)
    if not model_id:
        return None
    title_match = re.search(r"^#\s+(.+?)\s*$", markdown, re.MULTILINE)
    display = _clean_markdown(title_match.group(1)) if title_match else model_id
    publisher_match = re.search(
        r"^##\s+.*?\s([\w .&/+()-]+?)\s+[—–-]\s+.+$",
        markdown,
        re.MULTILINE,
    )
    publisher = _clean_markdown(publisher_match.group(1)) if publisher_match else ""
    input_modalities, output_modalities = _parse_modalities(markdown)
    api_support = _parse_api_support(markdown)
    pricing, pricing_metadata = _parse_token_pricing(markdown)
    if pricing_metadata:
        pricing_metadata["bedrock_token_pricing_source"] = source_url
    endpoint_support = _parse_endpoint_support(markdown) or {"bedrock-runtime"}

    endpoints = []
    if "bedrock-runtime" in endpoint_support:
        endpoints.append(
            {
                "base_url": BEDROCK_RUNTIME_URL,
                "protocol": "aws-bedrock",
                "auth": "sigv4",
                "source": source_url,
            }
        )
    if "bedrock-mantle" in endpoint_support:
        endpoints.append(
            {
                "base_url": endpoint_urls.get("bedrock-mantle", BEDROCK_MANTLE_URL),
                "protocol": "aws-bedrock-mantle",
                "auth": "bearer",
                "source": source_url,
            }
        )

    modalities = input_modalities or ["text"]
    output_modalities = output_modalities or ["text"]
    knowledge = re.search(
        r"\*\*Knowledge cutoff:\*\*\s*([^\n]+)", markdown, re.IGNORECASE
    )
    lifecycle = re.search(
        r"\*\*Model lifecycle:\*\*\s*([^\n]+)", markdown, re.IGNORECASE
    )
    reasoning_line = re.search(
        r"\*\*Reasoning:\*\*\s*([^\n]+)", markdown, re.IGNORECASE
    )
    reasoning_effort = bool(
        re.search(
            r"^\s*\*\*Reasoning effort\*\*",
            markdown,
            re.IGNORECASE | re.MULTILINE,
        )
        or _explicit_feature(markdown, r"Reasoning effort|effort level configurable")
    )
    reasoning = bool(
        (reasoning_line and _supported(reasoning_line.group(1)) is True)
        or reasoning_effort
    )
    record = base(
        model_id=model_id,
        display=display,
        ctx=_token_count(markdown, "Context window"),
        max_out=_token_count(markdown, "Max output tokens"),
        pricing=pricing,
        aliases=aliases,
        knowledge_cutoff=_clean_markdown(knowledge.group(1)) if knowledge else None,
        input_modalities=modalities,
        output_modalities=output_modalities,
        vision="image" in modalities,
        reasoning=reasoning,
        function_calling=_explicit_feature(
            markdown, r"tool use|tool calling|function calling|client-side tools?"
        ),
        streaming=_explicit_feature(markdown, r"Response streaming"),
        json_mode=_explicit_feature(
            markdown, r"Structured outputs?|JSON Schema output|JSON mode"
        ),
        chat=any(
            value
            for key, value in api_support.items()
            if key.endswith((":messages", ":chat completions", ":converse"))
        ),
        include_nova_pricing_sources=False,
        extra={
            "source": source_url,
            "bedrock_model_provider": publisher or None,
            "endpoints": endpoints,
            "supported_bedrock_endpoints": sorted(endpoint_support),
            **pricing_metadata,
        },
    )
    # Keep only model/profile IDs explicitly listed by AWS, not synthetic IDs
    # from another provider's routing convention.
    record["aliases"] = aliases
    record["deprecated"] = bool(
        lifecycle
        and _clean_markdown(lifecycle.group(1)).lower()
        in {"legacy", "deprecated", "end of life"}
    )
    record["supports_reasoning_effort"] = reasoning_effort
    record["supports_responses_api"] = any(
        value for key, value in api_support.items() if key.endswith(":responses")
    )
    record["supports_anthropic_api"] = any(
        value for key, value in api_support.items() if key.endswith(":messages")
    )
    invoke_values = [v for k, v in api_support.items() if k.endswith(":invoke")]
    if invoke_values:
        record["supports_invoke"] = any(invoke_values)
    surfaces: dict[str, dict[str, bool]] = {}
    for key, value in api_support.items():
        endpoint, _, api = key.partition(":")
        if endpoint not in ("bedrock-runtime", "bedrock-mantle"):
            continue
        surfaces.setdefault(endpoint, {})[api.replace(" ", "_")] = value
    if not surfaces:
        # Overview-only cards state their APIs without an endpoint split;
        # attribute them only when the card supports exactly one endpoint,
        # so the matrix never claims a split the source does not state.
        overview_apis, overview_endpoints = _parse_overview_matrix(markdown)
        supported = [name for name, ok in overview_endpoints.items() if ok]
        if overview_apis and len(supported) == 1:
            surfaces = {supported[0]: overview_apis}
    if surfaces:
        api_order = ("messages", "responses", "chat_completions", "converse", "invoke")
        record["api_surfaces"] = {
            endpoint: {
                api: values[api]
                for api in (*api_order, *sorted(set(values) - set(api_order)))
                if api in values
            }
            for endpoint, values in surfaces.items()
        }
    if model_id.startswith("openai."):
        effort_values, effort_default = _parse_reasoning_effort_section(markdown)
        if effort_values:
            record["reasoning_effort_values"] = effort_values
            detail: dict = {"forms": ["effort"]}
            detail["surfaces"] = [
                api
                for api in ("responses", "chat_completions")
                if any(
                    endpoint.get(api)
                    for endpoint in (record.get("api_surfaces") or {}).values()
                )
            ]
            if effort_default:
                detail["effort_default"] = effort_default
            record["reasoning_detail"] = detail
    prompt_cache = _parse_prompt_caching(markdown)
    if prompt_cache is not None:
        record["prompt_cache"] = prompt_cache
        flag = _prompt_cache_flag(prompt_cache)
        if flag is not None:
            record["supports_prompt_cache"] = flag
    return record


def fetch_bedrock_models() -> list[dict]:
    """Fetch all model cards linked from AWS's official model inventory."""
    index = fetch_text(MODEL_CARDS_URL)
    urls = discover_model_card_urls(index)
    if not urls:
        raise RuntimeError("AWS Bedrock model inventory contained no model cards")
    models: list[dict] = []
    errors: list[str] = []
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(fetch_text, url): url for url in urls}
        for future in as_completed(futures):
            url = futures[future]
            try:
                record = parse_bedrock_model_card(future.result(), url)
            except (OSError, ValueError, RuntimeError) as exc:
                errors.append(f"{url}: {exc}")
                continue
            if record is not None:
                models.append(record)
    if not models:
        detail = "; ".join(errors[:3])
        raise RuntimeError(f"Could not parse any AWS Bedrock model cards. {detail}")
    if errors:
        print(
            "AWS Bedrock model cards skipped after fetch/parse errors: "
            f"{len(errors)}"
        )
    try:
        page_rows = _parse_prompt_caching_page(fetch_text(PROMPT_CACHING_URL))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Prompt caching guide unavailable, skipping enrichment: {exc}")
        page_rows = {}
    enrich_prompt_cache_from_page(models, page_rows)
    return sorted(models, key=lambda item: item["model_id"].lower())


def fetch_nova_prices() -> dict[str, dict[str, float]]:
    """Use the official Nova scraper, or reuse bundled pricing if absent.

    The repository snapshot may not include the optional legacy pricing
    scraper. In that case, reuse the last bundled Nova prices so catalog
    reconciliation remains runnable without claiming a live price refresh.
    """
    global NOVA_PRICING_MODE
    if _fetch_nova_prices is not None:
        NOVA_PRICING_MODE = "live"
        return _fetch_nova_prices()
    data = json.loads(OUT.read_text(encoding="utf-8"))
    cached = {}
    for model in data.get("models", []):
        model_id = str(model.get("model_id", ""))
        pricing = model.get("pricing") or {}
        if not model_id.startswith("nova-"):
            continue
        if pricing.get("input_per_1m") is None or pricing.get("output_per_1m") is None:
            continue
        cached[model_id] = {
            "input": pricing["input_per_1m"],
            "output": pricing["output_per_1m"],
        }
    if not cached:
        raise RuntimeError(
            "Nova price scraper unavailable and no bundled prices to reuse"
        )
    NOVA_PRICING_MODE = "bundled-cache"
    return cached


def base(
    *,
    model_id: str,
    display: str,
    ctx: int,
    max_out: int,
    pricing: dict | None,
    extra: dict | None = None,
    aliases: list[str] | None = None,
    deprecated: bool = False,
    knowledge_cutoff: str | None = None,
    input_modalities: list[str] | None = None,
    output_modalities: list[str] | None = None,
    vision: bool = False,
    reasoning: bool = False,
    function_calling: bool = True,
    streaming: bool = True,
    json_mode: bool = False,
    chat: bool = True,
    include_nova_pricing_sources: bool = True,
) -> dict:
    aliases = list(aliases or [])
    # Native catalog: Bedrock harness alias amazon.<id>:0 only.
    # Route-qualified IDs such as amazon/<id> belong to the
    # openrouter catalog and must not be added as native aliases.
    bare = model_id
    bare = bare.removeprefix("amazon/")
    br_id = f"amazon.{bare}:0" if not bare.startswith("amazon.") else bare
    # also bare without version suffix variants handled by caller
    for a in (br_id,):
        if a not in aliases and a != model_id:
            aliases.append(a)

    in_mod = list(input_modalities or (["text", "image"] if vision else ["text"]))
    out_mod = list(output_modalities or ["text"])

    row: dict = {
        "provider": "amazon",
        "model_id": model_id,
        "display_name": display,
        "context_window": ctx,
        "max_output_tokens": max_out,
        "input_modalities": in_mod,
        "output_modalities": out_mod,
        "supports_function_calling": function_calling,
        "supports_json_mode": json_mode,
        "supports_streaming": streaming,
        "supports_vision": vision or ("image" in in_mod),
        "supports_reasoning": reasoning,
        "supports_chat_completion": chat,
        "supports_responses_api": False,
        "supports_reasoning_effort": False,
        "supports_thinking_budget": False,
        "supports_anthropic_api": False,
        "supports_google_api": False,
        "supports_fim": False,
        "tokenizer_name": "",
        "knowledge_cutoff": knowledge_cutoff,
        "deprecated": deprecated,
        "aliases": aliases,
        "license_type": "api",
    }
    if pricing is not None:
        row["pricing"] = {
            "input_per_1m": pricing.get("input"),
            "output_per_1m": pricing.get("output"),
            "currency": "USD",
        }
        # specialty unit prices (image/sec) may live only in extra
        if (
            pricing.get("input") is None
            and pricing.get("output") is None
            and "unit" in (extra or {})
        ):
            row["pricing"] = {"currency": "USD"}
    else:
        row["pricing"] = None

    ex = {"source": SOURCE_BEDROCK}
    if include_nova_pricing_sources:
        ex.update(
            {
                "nova_pricing": SOURCE_NOVA,
                "price_api": SOURCE_API,
                "region": REGION_NOTE,
            }
        )
    ex.update(extra or {})
    row["extra"] = ex
    return row


def text_extra(
    *,
    cache_hit: float | None = None,
    batch_in: float | None = None,
    batch_out: float | None = None,
    geo_in: float | None = None,
    geo_out: float | None = None,
    latency_opt_in: float | None = None,
    latency_opt_out: float | None = None,
    notes: dict | None = None,
) -> dict:
    e: dict = {}
    if cache_hit is not None:
        e["cache_hit_per_1m"] = cache_hit
        e["cache_hit_note"] = "75% less than on-demand input (official)"
    if batch_in is not None:
        e["batch_input_per_1m"] = batch_in
    if batch_out is not None:
        e["batch_output_per_1m"] = batch_out
    if geo_in is not None:
        e["geo_input_per_1m"] = geo_in
    if geo_out is not None:
        e["geo_output_per_1m"] = geo_out
    if latency_opt_in is not None:
        e["latency_optimized_input_per_1m"] = latency_opt_in
    if latency_opt_out is not None:
        e["latency_optimized_output_per_1m"] = latency_opt_out
    if notes:
        e.update(notes)
    return e


def _anthropic_catalog_id(bedrock_id: str) -> str:
    """Map a Bedrock model ID to the matching Anthropic catalog model ID.

    Bedrock IDs add the "anthropic." prefix plus, for some generations, a
    release-date suffix and a version suffix ("-v1" / "-v1:0"); the
    Anthropic catalog uses the bare model name.
    """
    catalog_id = bedrock_id.removeprefix("anthropic.")
    catalog_id = re.sub(r"-v\d+(:\d+)?$", "", catalog_id)
    return re.sub(r"-\d{8}$", "", catalog_id)


# Tool search (deferred tool loading) support on Bedrock has two
# documented surfaces, derived separately below. On the Messages surface,
# AWS's official Bedrock User Guide (https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-anthropic-claude-messages-tool-use.html,
# checked 2026-12-16) documents tool search as generally available for
# Claude models through InvokeModel / InvokeModelWithResponseStream and
# the bedrock-mantle endpoint -- not through Converse -- with regex and
# BM25 search variants, and the Anthropic compatibility list's
# generational cut applies (Opus 4.1 and earlier do not support it). On
# the Responses surface, OpenAI's official "OpenAI on Amazon Bedrock"
# guide (https://developers.openai.com/api/docs/guides/amazon-bedrock,
# checked 2026-12-17) lists client-side tool_search as available for
# OpenAI models on Bedrock; hosted (server-executed) tool search is not
# available there.
def bedrock_tool_search_support(model_id: str) -> bool | None:
    """Return Messages-surface tool search support for a Bedrock model ID.

    Returns None when the ID is outside the documented scope. AWS
    documents tool search for Bedrock's Claude models. Bedrock
    IDs are normalized to the Anthropic catalog ID -- a regional
    cross-Region inference prefix ("us." / "eu." / "global.") is
    stripped first -- and the generational rule in
    anthropic_tool_search_support decides. Models that rule does not
    cover stay unknown.
    """
    normalized = model_id.strip()
    if not normalized.startswith("anthropic."):
        prefix, separator, rest = normalized.partition(".anthropic.")
        if not separator or not prefix or "." in prefix:
            return None
        normalized = f"anthropic.{rest}"
    return anthropic_tool_search_support(_anthropic_catalog_id(normalized))


def bedrock_openai_tool_search_support(model: dict) -> bool | None:
    """Return Responses-surface tool search support for a Bedrock record.

    OpenAI's "OpenAI on Amazon Bedrock" guide documents client-side
    tool_search for OpenAI models served through Bedrock's Responses
    API; hosted tool search is not available on Bedrock. Only OpenAI's
    own records are in the documented scope: other providers'
    Responses-capable records stay unknown, as do OpenAI records
    without Responses support or function calling.
    """
    extra = model.get("extra") or {}
    if extra.get("bedrock_model_provider") != "OpenAI":
        return None
    if not model.get("supports_responses_api"):
        return None
    if not model.get("supports_function_calling"):
        return None
    return True


def apply_bedrock_tool_search(models: list[dict]) -> int:
    """Apply the Bedrock tool search derivations. Returns changes.

    The Messages-surface (Claude) derivation runs first; the
    Responses-surface (OpenAI) derivation only fills records it left
    unknown, so a documented value is never overwritten by a later
    derivation.
    """
    changed = 0
    for model in models:
        tool_search = bedrock_tool_search_support(str(model.get("model_id", "")))
        if tool_search is None:
            tool_search = bedrock_openai_tool_search_support(model)
        if tool_search is None:
            continue
        before = model.get("supports_tool_search")
        model["supports_tool_search"] = tool_search
        # The detail profile is master data in llmcapa._masters,
        # attached at load time; records carry only the flag.
        model.pop("tool_search", None)
        if before != tool_search:
            changed += 1
    return changed


def discover_bedrock_claude_models(
    fetcher=None,
) -> dict[str, tuple[str, str]]:
    """Derive the Bedrock Claude model map from AWS's official model cards.

    Returns {bedrock_model_id: (anthropic_catalog_id, card_slug)}. The
    Bedrock ID is the model card's global cross-Region inference profile
    ID without its "global." prefix; cards that publish no global profile
    are not on-demand Bedrock models and are skipped.
    """
    fetch = fetcher or fetch_text
    index = fetch(MODEL_CARDS_URL)
    urls = [
        url
        for url in discover_model_card_urls(index)
        if "/model-card-anthropic-" in url
    ]
    cards: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(fetch, url): url for url in urls}
        for future in as_completed(futures):
            try:
                cards[futures[future]] = future.result()
            except (OSError, ValueError, RuntimeError):
                continue
    discovered: dict[str, tuple[str, str]] = {}
    for url, markdown in cards.items():
        slug = url.rsplit("/", 1)[-1].removeprefix("model-card-").removesuffix(".md")
        canonical, aliases, _endpoints = _parse_programmatic_access(markdown)
        global_ids = [
            value
            for value in [canonical, *aliases]
            if value.startswith("global.anthropic.")
        ]
        if not global_ids:
            continue
        bedrock_id = global_ids[0].removeprefix("global.")
        discovered[bedrock_id] = (_anthropic_catalog_id(bedrock_id), slug)
    return discovered


def add_bedrock_claude_models(
    models: list[dict], claude_models: dict[str, tuple[str, str]] | None = None
) -> int:
    """Add Claude models whose AWS model cards explicitly expose Computer use."""
    if claude_models is None:
        claude_models = discover_bedrock_claude_models()
    anthropic_models = {
        model.get("model_id"): model
        for model in json.loads(ANTHROPIC_DATA.read_text(encoding="utf-8")).get(
            "models", []
        )
    }
    by_id = {model.get("model_id"): model for model in models}
    inserted = 0
    for bedrock_id, (anthropic_id, card_slug) in claude_models.items():
        if bedrock_id in by_id:
            continue
        source = anthropic_models.get(anthropic_id)
        if source is None:
            continue
        card_url = (
            "https://docs.aws.amazon.com/bedrock/latest/userguide/"
            f"model-card-{card_slug}.html"
        )
        model = base(
            model_id=bedrock_id,
            display=(
                f"Anthropic {source.get('display_name', anthropic_id)} "
                "(Amazon Bedrock)"
            ),
            ctx=source.get("context_window") or 0,
            max_out=source.get("max_output_tokens") or 0,
            pricing=None,
            input_modalities=source.get("input_modalities") or ["text"],
            output_modalities=source.get("output_modalities") or ["text"],
            vision=source.get("supports_vision", False),
            reasoning=source.get("supports_reasoning", False),
            function_calling=source.get("supports_function_calling", True),
            extra={
                "bedrock_model_family": "anthropic-claude",
                "source": card_url,
                "computer_use_note": (
                    "Computer Use is documented on this " "Bedrock model card."
                ),
            },
            include_nova_pricing_sources=False,
        )
        model["display_name"] = (
            f"Anthropic {source.get('display_name', anthropic_id)} (Amazon Bedrock)"
        )
        model["supports_anthropic_api"] = False
        model["extra"]["endpoints"] = [
            {
                "base_url": "https://bedrock-runtime.{region}.amazonaws.com",
                "protocol": "aws-bedrock",
                "auth": "sigv4",
                "source": card_url,
            }
        ]
        capability = anthropic_computer_use_capability(bedrock_id, "amazon")
        if capability is None:
            continue
        capability["source_url"] = card_url
        model["computer_use"] = capability
        models.append(model)
        by_id[bedrock_id] = model
        inserted += 1
    return inserted


def parse_bedrock_compaction_models(markdown: str) -> set[str]:
    """Bedrock model ids supporting threshold compaction (compact-2026-01-12).

    AWS's compaction page states the mechanism's supported models in a
    table right after the sentence "The `compact-2026-01-12` mechanism
    is supported on the following models:". The on-demand mechanism
    (compact-2026-09-04) is scoped per model card instead, so it is not
    derived here. Raises ValueError when the table is not found.
    """
    anchor = "mechanism is supported on the following models:"
    index = markdown.find(anchor)
    if index < 0:
        raise ValueError("Bedrock compaction model table anchor not found")
    models: set[str] = set()
    for line in markdown[index:].splitlines()[1:]:
        row = re.match(r"\| [^|]+ \| `(anthropic\.[a-z0-9.\-:]+)` \|", line)
        if row:
            models.add(row.group(1))
        elif models:
            break
    if not models:
        raise ValueError("Bedrock compaction model table is empty")
    return models


def fetch_bedrock_compaction_models(fetcher=None) -> set[str]:
    """Fetch and parse the AWS Bedrock compaction page."""
    fetch_fn = fetcher or fetch_text
    return parse_bedrock_compaction_models(fetch_fn(COMPACTION_SOURCE))


def _parse_overview_matrix(markdown: str) -> tuple[dict[str, bool], dict[str, bool]]:
    """API and endpoint support from a card's overview table.

    Cards without per-endpoint API tables carry an overview table whose
    "APIs supported" column lists one API per row ("Invoke — Yes") and
    whose "Endpoints supported" column does the same for endpoints.
    Returns (apis, endpoints) with normalized names; either may be
    empty when the card has no such table.
    """
    apis: dict[str, bool] = {}
    endpoints: dict[str, bool] = {}
    for headers, rows in _markdown_tables(markdown):
        normalized = [_clean_markdown(header).lower() for header in headers]
        api_index = next(
            (i for i, header in enumerate(normalized) if "apis supported" in header),
            None,
        )
        endpoint_index = next(
            (
                i
                for i, header in enumerate(normalized)
                if "endpoints supported" in header
            ),
            None,
        )
        if api_index is None and endpoint_index is None:
            continue
        for row in rows:
            if api_index is not None and api_index < len(row):
                cell = _clean_markdown(row[api_index])
                match = re.match(
                    r"(?:not-supported|supported)?\s*(.+?)\s*[—–-]\s*(Yes|No)\s*$",
                    cell,
                    re.IGNORECASE,
                )
                if match:
                    name = re.sub(r"\s+", "_", match.group(1).strip().lower())
                    if name == "invokemodelwithbidirectionalstream":
                        name = "invoke_bidirectional_stream"
                    apis[name] = match.group(2).lower() == "yes"
            if endpoint_index is not None and endpoint_index < len(row):
                cell = _clean_markdown(row[endpoint_index])
                match = re.match(
                    r"(?:not-supported|supported)?\s*(bedrock-[a-z-]+)\s*[—–-]\s*(Yes|No)\s*$",
                    cell,
                    re.IGNORECASE,
                )
                if match:
                    endpoints[match.group(1).lower()] = match.group(2).lower() == "yes"
    return apis, endpoints


def _parse_reasoning_effort_section(markdown: str) -> tuple[list[str], str | None]:
    """Effort values and default from a card's Reasoning effort section.

    OpenAI cards state them in prose: "Set reasoning effort to `none`,
    `low`, ... The default is `medium`." Returns ([], None) when the
    card has no such section.
    """
    match = re.search(
        r"\*\*Reasoning effort\*\*\s*\n(.*?)(?:\n\s*\n|\Z)",
        markdown,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return [], None
    text = match.group(1)
    values: list[str] = []
    sentence = re.search(r"Set reasoning effort to ([^.]+)\.", text, re.IGNORECASE)
    if sentence:
        values = re.findall(r"`([a-z]+)`", sentence.group(1))
        if not values:
            values = [
                word.strip().strip("`")
                for word in re.split(r",|\bor\b", sentence.group(1))
                if word.strip()
            ]
    default_match = re.search(r"default is `?([a-z]+)`?", text, re.IGNORECASE)
    return values, (default_match.group(1) if default_match else None)


def bedrock_reasoning_detail(model: dict) -> dict | None:
    """Reasoning control detail for a Bedrock model record.

    Derived from AWS's Claude thinking pages (extended thinking and
    adaptive thinking in the Bedrock user guide) and the Nova user
    guide's extended-thinking page. Those pages document the Messages
    request format; their worked examples are InvokeModel bodies, and
    the adaptive page documents the same objects on Converse through
    additionalModelRequestFields. Returns None for families whose
    reasoning control is not documented there.
    """
    model_id = str(model.get("model_id", "")).lower()
    surfaces = model.get("api_surfaces") or {}

    def offered(api: str) -> bool | None:
        if not surfaces:
            return None
        return any(
            isinstance(endpoint, dict) and endpoint.get(api)
            for endpoint in surfaces.values()
        )

    if model_id.startswith("anthropic."):
        detail: dict = {}
        if "fable" in model_id or "mythos" in model_id:
            # Adaptive only; thinking cannot be disabled (a disabled
            # request is a 400), and adaptive runs by default.
            detail.update(
                forms=["adaptive"],
                can_disable=False,
                default_on=True,
                effort_default="high",
            )
        elif any(part in model_id for part in ("opus-5-5", "opus-5-6", "sonnet-5-6")):
            # The 5.6 model cards state the same adaptive-only control
            # as Opus 5.5: always on, cannot be disabled, effort default
            # medium. (Sonnet 5.5 differs: it can stop thinking at
            # effort high or below, so it stays in the branch below.)
            detail.update(
                forms=["adaptive"],
                can_disable=False,
                default_on=True,
                effort_default="medium",
            )
        elif any(part in model_id for part in ("opus-5", "sonnet-5-5", "haiku-5-5")):
            # Disabling works only at effort high or below.
            detail.update(
                forms=["adaptive"],
                can_disable=True,
                default_on=True,
                effort_default="medium" if "haiku-5-5" in model_id else "high",
                extra={"disable_condition": "effort_up_to_high"},
            )
        elif "sonnet-5" in model_id:
            # The Sonnet 5 model card states thinking can be turned off
            # with the "disabled" type, and the Bedrock thinking
            # configuration table lists Sonnet 5's "disabled" as
            # "Thinking off" with no effort condition -- unlike Opus 5
            # and Haiku 5.5 above, whose disable only works at effort
            # high or below.
            detail.update(
                forms=["adaptive"],
                can_disable=True,
                default_on=True,
                effort_default="high",
            )
        elif "opus-4-7" in model_id or "opus-4-8" in model_id:
            detail.update(
                forms=["adaptive"],
                can_disable=True,
                default_on=False,
                effort_default="high",
            )
        elif "opus-4-6" in model_id or "sonnet-4-6" in model_id:
            # Both forms; the budget form is deprecated but accepted.
            detail.update(
                forms=["adaptive", "budget"],
                budget_deprecated=True,
                can_disable=True,
                default_on=False,
                effort_default="high",
            )
        elif any(
            part in model_id
            for part in (
                "haiku-4-5",
                "sonnet-4-5",
                "opus-4-5",
                "sonnet-4-v1",
                "opus-4-v1",
                "3-7-sonnet",
            )
        ):
            detail.update(forms=["budget"], can_disable=True, default_on=False)
        else:
            return None
        documented: list[str] = []
        if offered("messages") is not False:
            documented.append("messages")
        if offered("invoke") is not False:
            documented.append("invoke")
        # The adaptive page documents the same thinking objects on
        # Converse via additionalModelRequestFields.
        if "adaptive" in detail["forms"] and offered("converse") is not False:
            documented.append("converse")
        detail["surfaces"] = documented
        return detail
    if "nova-2-lite" in model_id:
        # Nova user guide: reasoningConfig with type enabled/disabled
        # and maxReasoningEffort low/medium/high, shown on Converse.
        return {
            "forms": ["effort"],
            "surfaces": ["converse"],
            "can_disable": True,
            "default_on": False,
        }
    return None


def apply_bedrock_reasoning_detail(models: list[dict]) -> int:
    """Set reasoning_detail (and aligned flags) from the derivations."""
    changed = 0
    for model in models:
        derived = bedrock_reasoning_detail(model)
        if derived is None:
            continue
        if model.get("reasoning_detail") != derived:
            model["reasoning_detail"] = derived
            changed += 1
        model_id = str(model.get("model_id", "")).lower()
        if model_id.startswith("anthropic."):
            budget = "budget" in derived["forms"]
            if model.get("supports_thinking_budget") is not budget:
                model["supports_thinking_budget"] = budget
                changed += 1
        if "nova-2-lite" in model_id:
            if model.get("reasoning_effort_values") != ["low", "medium", "high"]:
                model["reasoning_effort_values"] = ["low", "medium", "high"]
                changed += 1
            if model.get("supports_reasoning_effort") is not True:
                model["supports_reasoning_effort"] = True
                changed += 1
    return changed


def _invoke_availability(model: dict) -> bool | None:
    """Whether Invoke is offered: True, affirmatively False, or None.

    The flag wins when present; otherwise the recorded matrix decides.
    None means the catalog has no statement either way.
    """
    if model.get("supports_invoke") is not None:
        return bool(model["supports_invoke"])
    surfaces = model.get("api_surfaces") or {}
    if surfaces:
        return any(
            isinstance(endpoint, dict) and endpoint.get("invoke")
            for endpoint in surfaces.values()
        )
    return None


def bedrock_invoke_format(model: dict) -> dict | None:
    """Native InvokeModel body format for a Bedrock model record.

    Derived from AWS's InvokeModel documentation, whose request and
    response examples are per model family: each family has its own
    body format, and they differ in how a system prompt and tools are
    passed. Returns None for families whose Invoke body format has not
    been verified from official documentation, and for models whose
    recorded API surfaces do not affirmatively offer Invoke.
    """
    if _invoke_availability(model) is not True:
        return None
    model_id = str(model.get("model_id", "")).lower()
    if model_id.startswith("anthropic."):
        return {"format": "anthropic_messages", "system": "field", "tools": True}
    if model_id.startswith("amazon.nova-"):
        if any(part in model_id for part in ("sonic", "canvas", "reel", "embed")):
            return None
        return {"format": "nova_messages", "system": "field", "tools": True}
    if model_id.startswith("amazon.titan-text"):
        return {"format": "titan_text", "system": "prompt", "tools": False}
    if model_id.startswith("amazon.ergo-"):
        return {"format": "openai_chat_completions", "system": "role", "tools": None}
    if model_id.startswith("openai."):
        return {"format": "openai_chat_completions", "system": "role", "tools": True}
    if model_id.startswith("meta."):
        return {"format": "llama_prompt", "system": "prompt", "tools": False}
    if model_id.startswith("mistral."):
        if any(
            part in model_id
            for part in ("mistral-large", "mistral-medium", "magistral")
        ):
            return {"format": "mistral_chat", "system": "role", "tools": True}
        if any(part in model_id for part in ("mistral-7b", "mixtral", "mistral-small")):
            return {"format": "mistral_completion", "system": "prompt", "tools": False}
        return None
    if model_id.startswith("cohere."):
        if "command-r" in model_id:
            return {"format": "cohere_chat", "system": None, "tools": None}
        if "command" in model_id:
            return {"format": "cohere_completion", "system": None, "tools": None}
        return None
    if model_id.startswith("deepseek."):
        if "v3.2" in model_id or "v3-2" in model_id:
            # V3.2's Invoke body is a messages array (its model card's
            # Invoke example sends {"messages": [...], "max_tokens": ...}),
            # unlike the R1 / V3.1 prompt-completion format.
            return {"format": "deepseek_messages", "system": None, "tools": None}
        return {"format": "deepseek_prompt", "system": "prompt", "tools": False}
    return None


def apply_bedrock_invoke_format(models: list[dict]) -> int:
    """Set invoke_format on every record whose family format is verified.

    A previously recorded format is removed only when Invoke is
    affirmatively not offered anymore; unknown availability keeps it.
    """
    changed = 0
    for model in models:
        derived = bedrock_invoke_format(model)
        if derived is not None:
            if model.get("invoke_format") != derived:
                model["invoke_format"] = derived
                changed += 1
        elif "invoke_format" in model and _invoke_availability(model) is False:
            del model["invoke_format"]
            changed += 1
    return changed


def apply_bedrock_compaction(models: list[dict], supported: set[str]) -> int:
    """Apply the Bedrock threshold-compaction derivation. Returns changes."""
    changed = 0
    for model in models:
        model_id = str(model.get("model_id", ""))
        if not model_id.startswith("anthropic."):
            continue
        before = (
            model.get("supports_server_compaction"),
            model.get("server_compaction_forms"),
        )
        if model_id in supported:
            model["supports_server_compaction"] = True
            model["server_compaction_forms"] = ["threshold"]
        elif model.get("supports_server_compaction"):
            model["supports_server_compaction"] = False
            model.pop("server_compaction_forms", None)
        after = (
            model.get("supports_server_compaction"),
            model.get("server_compaction_forms"),
        )
        if before != after:
            changed += 1
    return changed


def mirror_claude_effort_values(
    models: list[dict], anthropic_models: dict[str, dict] | None = None
) -> int:
    """Mirror reasoning effort support for Bedrock Claude records.

    Bedrock model cards do not publish effort levels, and the card merge
    carries existing values forward, so values copied from the anthropic
    catalog went stale when Anthropic widened support (and card-built
    records never received the values at all). The native anthropic
    catalog -- itself derived from Anthropic's official Effort page -- is
    the source for both the flag and the values. Returns how many records
    changed.
    """
    if anthropic_models is None:
        anthropic_models = {
            model.get("model_id"): model
            for model in json.loads(ANTHROPIC_DATA.read_text(encoding="utf-8")).get(
                "models", []
            )
        }
    changed = 0
    for model in models:
        model_id = str(model.get("model_id", ""))
        if not model_id.startswith("anthropic."):
            continue
        source = anthropic_models.get(_anthropic_catalog_id(model_id))
        if source is None:
            continue
        before = (
            model.get("supports_reasoning_effort"),
            model.get("reasoning_effort_values"),
        )
        values = source.get("reasoning_effort_values")
        if values:
            model["supports_reasoning_effort"] = True
            model["reasoning_effort_values"] = list(values)
        else:
            model.pop("reasoning_effort_values", None)
            if source.get("supports_reasoning_effort") is False:
                model["supports_reasoning_effort"] = False
        after = (
            model.get("supports_reasoning_effort"),
            model.get("reasoning_effort_values"),
        )
        if before != after:
            changed += 1
    return changed


def _merge_official_model(existing: dict, official: dict) -> dict:
    """Refresh documented fields while retaining curated/pricing metadata."""
    merged = dict(existing)
    if merged.get("pricing") is None and official.get("pricing") is not None:
        # Backfill rates explicitly published on AWS's model card without
        # overwriting an existing curated/provider-specific price.
        merged["pricing"] = official["pricing"]
    refresh_fields = {
        "provider",
        "display_name",
        "context_window",
        "max_output_tokens",
        "input_modalities",
        "output_modalities",
        "supports_function_calling",
        "supports_json_mode",
        "supports_streaming",
        "supports_vision",
        "supports_reasoning",
        "supports_chat_completion",
        "supports_responses_api",
        "supports_reasoning_effort",
        "supports_thinking_budget",
        "supports_anthropic_api",
        "supports_prompt_cache",
        "prompt_cache",
        "supports_invoke",
        "api_surfaces",
        "invoke_format",
        "reasoning_detail",
        "reasoning_effort_values",
        "knowledge_cutoff",
        "deprecated",
        "license_type",
    }
    conservative_flags = {
        "supports_function_calling",
        "supports_json_mode",
        "supports_streaming",
        "supports_reasoning",
        "supports_chat_completion",
        "supports_responses_api",
        "supports_reasoning_effort",
        "supports_anthropic_api",
        "supports_invoke",
    }
    # When the official record carries the parsed API matrix, the three
    # surface flags are backed by that matrix and refresh normally; the
    # conservative keep below protects values whose card parse could not
    # read the API tables at all.
    matrix_backed_flags = (
        {
            "supports_anthropic_api",
            "supports_responses_api",
            "supports_chat_completion",
            "supports_invoke",
        }
        if "api_surfaces" in official
        else set()
    )
    for key in refresh_fields:
        if key not in official:
            continue
        if (
            key in conservative_flags
            and key not in matrix_backed_flags
            and official[key] is False
            and merged.get(key) is True
        ):
            continue
        merged[key] = official[key]
    aliases = list(merged.get("aliases") or [])
    for alias in official.get("aliases") or []:
        if alias not in aliases and alias != official.get("model_id"):
            aliases.append(alias)
    merged["aliases"] = aliases
    merged_extra = dict(merged.get("extra") or {})
    merged_extra.update(official.get("extra") or {})
    merged["extra"] = merged_extra
    return merged


def build(
    nova_prices: dict[str, dict[str, float]],
    bedrock_models: list[dict] | None = None,
) -> list[dict]:
    """Refresh AWS's full model-card inventory and Nova pricing.

    The previous catalog is retained as a compatibility source for legacy
    records. AWS's official Models at a glance index is the source of truth
    for the currently documented Bedrock model inventory.
    """
    if not nova_prices:
        raise RuntimeError("official AWS pricing returned no Nova models")
    register_computer_use_models(amazon=fetch_amazon_computer_use_models())
    try:
        current = json.loads(OUT.read_text(encoding="utf-8"))
        models = [dict(model) for model in current.get("models", [])]
    except (OSError, json.JSONDecodeError):
        models = []

    # AWS's current model card uses the versioned programmatic ID.
    for model in models:
        if model.get("model_id") == "anthropic.claude-opus-4-6":
            model["model_id"] = "anthropic.claude-opus-4-6-v1"
            model["computer_use"] = anthropic_computer_use_capability(
                model["model_id"], "amazon"
            )
    bedrock_claude_inserted = add_bedrock_claude_models(models)

    by_id = {str(model.get("model_id", "")): model for model in models}
    for official in bedrock_models or []:
        model_id = str(official.get("model_id", ""))
        if not model_id:
            continue
        existing = by_id.get(model_id)
        if existing is None:
            model = dict(official)
            models.append(model)
            by_id[model_id] = model
        else:
            model = _merge_official_model(existing, official)
            index = models.index(existing)
            models[index] = model
            by_id[model_id] = model

    by_id = {str(model.get("model_id", "")): model for model in models}
    for model_id, rate in nova_prices.items():
        model = by_id.get(model_id)
        if model is None:
            model = base(
                model_id=model_id,
                display=model_id.replace("-", " ").title(),
                ctx=0,
                max_out=0,
                pricing=rate,
                extra={
                    "catalog_metadata_status": "official price only; limits unknown"
                },
            )
            models.append(model)
            by_id[model_id] = model
        else:
            model["pricing"] = {
                "input_per_1m": rate.get("input"),
                "output_per_1m": rate.get("output"),
                "currency": "USD",
            }
            model.setdefault("extra", {})["pricing_source"] = SOURCE_NOVA
    # Bedrock Claude entries are carried forward from the curated model
    # catalog. Reconcile their Computer Use beta/tool versions against the
    # current Anthropic/AWS compatibility table on every refresh.
    for model in models:
        computer_use = anthropic_computer_use_capability(
            model.get("model_id", ""), "amazon"
        )
        if computer_use is not None:
            model["computer_use"] = computer_use
        elif (model.get("computer_use") or {}).get("provider") == "amazon":
            model.pop("computer_use", None)
    mirrored = mirror_claude_effort_values(models)
    tool_search_changed = apply_bedrock_tool_search(models)
    invoke_format_changed = apply_bedrock_invoke_format(models)
    reasoning_detail_changed = apply_bedrock_reasoning_detail(models)
    try:
        compaction_changed = apply_bedrock_compaction(
            models, fetch_bedrock_compaction_models()
        )
    except (OSError, ValueError) as exc:
        # One docs page must not abort the whole Bedrock refresh; keep
        # the catalog's current compaction values instead.
        compaction_changed = -1
        print(f"Bedrock compaction derivation skipped: {exc}")
    print(f"Bedrock Claude compaction records updated={compaction_changed}")
    print(f"Bedrock Claude Computer Use models inserted={bedrock_claude_inserted}")
    print(f"Bedrock Claude effort records mirrored={mirrored}")
    print(f"Bedrock tool search records updated={tool_search_changed}")
    print(f"Bedrock invoke format records updated={invoke_format_changed}")
    print(f"Bedrock reasoning detail records updated={reasoning_detail_changed}")
    return dedupe_model_ids(models)


def dedupe_model_ids(models: list[dict]) -> list[dict]:
    by_id: dict[str, dict] = {}
    order: list[str] = []
    for m in models:
        mid = m["model_id"]
        if mid not in by_id:
            by_id[mid] = m
            order.append(mid)
            continue
        existing = by_id[mid]
        seen = set(existing.get("aliases") or [])
        for a in m.get("aliases") or []:
            if a not in seen:
                existing.setdefault("aliases", []).append(a)
                seen.add(a)
    for mid, m in by_id.items():
        aliases: list[str] = []
        seen: set[str] = set()
        for a in m.get("aliases") or []:
            if a == mid or a in seen:
                continue
            if a.startswith("amazon/amazon/"):
                continue
            aliases.append(a)
            seen.add(a)
        m["aliases"] = aliases
    return [by_id[i] for i in order]


def main() -> None:
    nova_prices = fetch_nova_prices()
    bedrock_models = fetch_bedrock_models()
    models = build(nova_prices, bedrock_models)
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
        or (m.get("extra") or {}).get("price_per_image_std_le_1024") is not None
        or (m.get("extra") or {}).get("price_per_second_720p") is not None
        or (m.get("extra") or {}).get("text_input_per_1m") is not None
    )
    print(
        f"amazon.json: {len(models)} models "
        f"(active={active} / deprecated={deprecated} / priced={priced})",
        flush=True,
    )
    print(f"Nova pricing source mode: {NOVA_PRICING_MODE}", flush=True)
    for m in models:
        p = m.get("pricing") or {}
        pin = p.get("input_per_1m")
        pout = p.get("output_per_1m")
        if pin is not None:
            print(
                f"  {m['model_id']:36} ${pin}/${pout} ctx={m['context_window']}",
                flush=True,
            )
        else:
            unit = (m.get("extra") or {}).get("unit", "specialty")
            print(
                f"  {m['model_id']:36} specialty({unit}) ctx={m['context_window']}",
                flush=True,
            )


if __name__ == "__main__":
    main()
