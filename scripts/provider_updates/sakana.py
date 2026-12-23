"""Refresh Sakana model IDs and pricing from its public official docs."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "src" / "llmcapa" / "data" / "sakana.json"
BASE_URL = "https://api.sakana.ai/v1"
SOURCE_GET_STARTED = "https://console.sakana.ai/get-started"
SOURCE_MODELS = "https://console.sakana.ai/models"
SOURCE_PRICING = "https://console.sakana.ai/pricing"
MODEL_REFERENCE = re.compile(
    r"(?:\bmodel\s*[:=]\s*[\"'`]?|[\"']slug[\"']\s*:\s*[\"'`]?)([a-z][a-z0-9.-]*)",
    re.IGNORECASE,
)
VALID_MODEL_ID = re.compile(
    r"^(?:fugu(?:-[a-z0-9.]+)*|sakana-namazu(?:-[a-z0-9.]+)*)$", re.IGNORECASE
)


class _VisibleText(HTMLParser):
    """Extract visible SSR text, excluding scripts and styles."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.casefold() in {"script", "style", "svg"}:
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() in {"script", "style", "svg"} and self._skip:
            self._skip -= 1
        elif not self._skip and tag.casefold() in {
            "p",
            "li",
            "tr",
            "h1",
            "h2",
            "h3",
            "h4",
            "pre",
            "code",
        }:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip and data.strip():
            self.parts.append(data.strip() + " ")


def _fetch_page(url: str) -> str:
    request = Request(
        url,
        headers={
            "Accept": "text/html",
            "User-Agent": "Mozilla/5.0 (compatible; llmcapa-provider-updater/1.0)",
        },
    )
    try:
        with urlopen(request, timeout=30) as response:
            raw = response.read(4_000_000).decode("utf-8", "replace")
    except (HTTPError, URLError) as exc:
        raise RuntimeError(
            f"Sakana public model documentation fetch failed ({url}): {exc}"
        ) from exc
    parser = _VisibleText()
    parser.feed(raw)
    return "\n".join(parser.parts)


def fetch_inventory() -> dict[str, str]:
    pages = {
        "get_started": _fetch_page(SOURCE_GET_STARTED),
        "models": _fetch_page(SOURCE_MODELS),
        "pricing": _fetch_page(SOURCE_PRICING),
    }
    if "Fugu" not in pages["models"] or "Sakana Namazu" not in pages["get_started"]:
        raise RuntimeError(
            "Sakana public model docs did not contain expected model families"
        )
    return pages


def parse_model_inventory(docs: dict[str, str]) -> list[dict]:
    """Extract model parameter values and versioned API IDs shown in public docs."""
    if not isinstance(docs, dict) or not all(
        isinstance(docs.get(key), str) for key in ("get_started", "models", "pricing")
    ):
        raise ValueError(
            "Sakana scraper expects get-started, models, and pricing documentation"
        )
    combined = "\n".join(docs.values())
    ids: dict[str, str] = {}
    for match in MODEL_REFERENCE.finditer(combined):
        model_id = match.group(1).strip().rstrip(".,;:")
        if VALID_MODEL_ID.fullmatch(model_id):
            ids[model_id.casefold()] = model_id
    for match in re.finditer(
        r"`((?:fugu|sakana-namazu)(?:-[a-z0-9.]+)*)`", combined, re.IGNORECASE
    ):
        model_id = match.group(1)
        if VALID_MODEL_ID.fullmatch(model_id):
            ids[model_id.casefold()] = model_id
    # The models page's supported-models table lists each ID as a bare
    # line of visible text (no backticks, no model:/slug: marker).
    for model_id in parse_model_rows(docs["models"]):
        ids[model_id.casefold()] = model_id
    for match in re.finditer(
        r"Fixed pricing for\s+(fugu-[a-z0-9.-]+)", combined, re.IGNORECASE
    ):
        model_id = match.group(1).rstrip(".,;:")
        if VALID_MODEL_ID.fullmatch(model_id):
            ids[model_id.casefold()] = model_id
    # The docs identify Sakana Namazu by name and give its exact versioned SKU
    # in the public pricing section; both are documented model spellings.
    for model_id in (
        "fugu",
        "fugu-ultra",
        "fugu-max",
        "fugu-cyber",
        "sakana-namazu",
        "sakana-namazu-v1.0",
    ):
        if re.search(r"\b" + re.escape(model_id) + r"\b", combined, re.IGNORECASE):
            ids.setdefault(model_id.casefold(), model_id)
    if not ids:
        raise ValueError("Sakana public docs contained no API model IDs")
    return [
        {
            "model_id": model_id,
            "display_name": model_id.replace("-", " ").title(),
            "created": None,
            "owned_by": "sakana",
        }
        for model_id in sorted(ids.values(), key=str.casefold)
    ]


def parse_model_rows(models_text: str) -> dict[str, str]:
    """Read the supported-models table: model ID -> description text.

    In the visible text each table row is the ID on its own line followed
    by its description. A row starts after the previous row's description
    sentence (or the "Description" header); an ID mentioned inside a
    description follows a sentence fragment instead, so it is not a row.
    """
    lines = models_text.splitlines()
    start = None
    for idx, line in enumerate(lines):
        if line.strip() == "Model ID":
            following = [ln.strip() for ln in lines[idx + 1 : idx + 4] if ln.strip()]
            if following and following[0] == "Description":
                start = idx
                break
    if start is None:
        return {}
    rows: dict[str, list[str]] = {}
    current: str | None = None
    previous = ""
    for line in lines[start:]:
        stripped = line.strip()
        if stripped == "Built-in tools":
            break
        if VALID_MODEL_ID.fullmatch(stripped) and (
            previous == "Description" or previous.endswith(".")
        ):
            current = stripped
            rows.setdefault(current, [])
        elif stripped and current is not None:
            rows[current].append(stripped)
        if stripped:
            previous = stripped
    return {model_id: " ".join(parts) for model_id, parts in rows.items()}


def parse_alias_targets(docs: dict[str, str]) -> dict[str, str]:
    """Map alias IDs to the versioned ID the docs say they point to."""
    targets: dict[str, str] = {}
    for model_id, description in parse_model_rows(docs["models"]).items():
        match = re.search(
            r"defaults to\s+([a-z][a-z0-9.-]*)", description, re.IGNORECASE
        )
        if match is None and "points to" in description:
            match = re.search(
                r"currently\s+([a-z][a-z0-9.-]*)", description, re.IGNORECASE
            )
        if match and VALID_MODEL_ID.fullmatch(match.group(1)):
            targets[model_id.casefold()] = match.group(1)
    return targets


def _money(line: str) -> float | None:
    match = re.fullmatch(r"\$([\d,]+(?:\.\d+)?)", line)
    return float(match.group(1).replace(",", "")) if match else None


def _read_pricing_table(
    lines: list[str], header_idx: int, columns: int
) -> dict[str, list[float]] | None:
    """Read Input/Output/Cached input rows after a "Token type" header.

    Each row label is followed by exactly `columns` money lines. Returns
    None when the table does not have that shape (fail closed).
    """
    rows: dict[str, list[float]] = {}
    idx = header_idx + 1
    limit = min(len(lines), header_idx + 24)
    while idx < limit and len(rows) < 3:
        label = lines[idx]
        if label in ("Input", "Output", "Cached input"):
            values = []
            for offset in range(1, columns + 1):
                if idx + offset >= len(lines):
                    return None
                value = _money(lines[idx + offset])
                if value is None:
                    return None
                values.append(value)
            rows[label] = values
            idx += columns + 1
        elif not rows and idx > header_idx + 6:
            return None
        elif rows:
            break
        else:
            idx += 1
    if "Input" not in rows or "Output" not in rows:
        return None
    return rows


def _table_threshold(lines: list[str], header_idx: int) -> int | None:
    for line in lines[header_idx + 1 : header_idx + 4]:
        match = re.search(r"(\d+(?:\.\d+)?)\s*K\b", line)
        if match:
            return int(float(match.group(1)) * 1000)
    return None


def _pricing_from_rows(
    rows: dict[str, list[float]], *, long_columns: bool, threshold: int | None
) -> dict:
    pricing: dict = {
        "input_per_1m": rows["Input"][0],
        "output_per_1m": rows["Output"][0],
        "currency": "USD",
    }
    if "Cached input" in rows:
        pricing["cached_input_per_1m"] = rows["Cached input"][0]
    if long_columns:
        pricing["long_input_per_1m"] = rows["Input"][1]
        pricing["long_output_per_1m"] = rows["Output"][1]
        if "Cached input" in rows:
            pricing["long_cached_input_per_1m"] = rows["Cached input"][1]
        if threshold is not None:
            pricing["prompt_length_threshold_tokens"] = threshold
    return pricing


def parse_pricing(docs: dict[str, str], today: date) -> dict[str, dict]:
    """Derive per-model pricing from the pricing page's rate tables.

    Only tables that parse completely are used; anything else leaves the
    existing pricing untouched. Rates announced with a future effective
    date are skipped until that date is reached.
    """
    lines = [ln.strip() for ln in docs["pricing"].splitlines() if ln.strip()]
    pricing: dict[str, dict] = {}

    def table_after(marker_idx: int, columns: int):
        for idx in range(marker_idx, min(len(lines), marker_idx + 12)):
            if lines[idx] == "Token type":
                return idx, _read_pricing_table(lines, idx, columns)
        return None, None

    # Fugu Ultra: "Fixed pricing for <id>", standard and long-context columns.
    for idx, line in enumerate(lines):
        if (
            line == "Fixed pricing for"
            and idx + 1 < len(lines)
            and VALID_MODEL_ID.fullmatch(lines[idx + 1])
        ):
            header_idx, rows = table_after(idx, 2)
            if rows is not None:
                pricing[lines[idx + 1].casefold()] = _pricing_from_rows(
                    rows,
                    long_columns=True,
                    threshold=_table_threshold(lines, header_idx),
                )
            break

    # Fugu Max: the "Token type" table whose column headers are model IDs.
    for idx, line in enumerate(lines):
        if (
            line == "Token type"
            and idx + 2 < len(lines)
            and VALID_MODEL_ID.fullmatch(lines[idx + 1])
            and VALID_MODEL_ID.fullmatch(lines[idx + 2])
        ):
            rows = _read_pricing_table(lines, idx, 2)
            if rows is not None:
                for column, model_id in enumerate((lines[idx + 1], lines[idx + 2])):
                    single = {label: [values[column]] for label, values in rows.items()}
                    pricing[model_id.casefold()] = _pricing_from_rows(
                        single, long_columns=False, threshold=None
                    )
            break

    # Sakana Namazu: "Token pricing for <id>", a single price column.
    for idx, line in enumerate(lines):
        if (
            line == "Token pricing for"
            and idx + 1 < len(lines)
            and VALID_MODEL_ID.fullmatch(lines[idx + 1])
        ):
            _, rows = table_after(idx, 1)
            if rows is not None:
                pricing[lines[idx + 1].casefold()] = _pricing_from_rows(
                    rows, long_columns=False, threshold=None
                )
            break

    # Fugu: a dated rate table applies only from its effective date.
    for idx, line in enumerate(lines):
        match = re.match(r"From ([A-Z][a-z]+ \d{1,2}, \d{4})", line)
        if not match:
            continue
        effective = None
        for fmt in ("%B %d, %Y", "%b %d, %Y"):
            try:
                effective = datetime.strptime(match.group(1), fmt).date()
                break
            except ValueError:
                continue
        if effective is None or today < effective:
            break
        target = re.search(
            r"pricing change applies to\s+(fugu(?:-[a-z0-9.]+)?)\s+only",
            docs["pricing"],
            re.IGNORECASE,
        )
        header_idx, rows = table_after(idx, 2)
        if rows is not None and target and VALID_MODEL_ID.fullmatch(target.group(1)):
            pricing[target.group(1).casefold()] = _pricing_from_rows(
                rows,
                long_columns=True,
                threshold=_table_threshold(lines, header_idx),
            )
        break

    return pricing


def merge_inventory(
    snapshots: list[dict],
    previous: list[dict],
    checked_at: str,
    pricing_by_id: dict[str, dict] | None = None,
    alias_targets: dict[str, str] | None = None,
) -> list[dict]:
    old_by_id = {
        str(row.get("model_id", "")).casefold(): row
        for row in previous
        if isinstance(row, dict) and row.get("model_id")
    }
    merged = []
    seen: set[str] = set()
    for snapshot in snapshots:
        key = snapshot["model_id"].casefold()
        row = dict(old_by_id.get(key) or {})
        row.update(
            {
                "provider": "sakana",
                "model_id": snapshot["model_id"],
                "display_name": snapshot["display_name"],
                "deprecated": False,
            }
        )
        row.setdefault("context_window", 0)
        row.setdefault("max_output_tokens", 0)
        extra = dict(row.get("extra") or {})
        extra.update(
            {
                "official_source": SOURCE_MODELS,
                "official_source_checked_at": checked_at,
                "official_spec_refresh": "official_sakana_public_docs",
                "base_url": BASE_URL,
                "api_model_owner": snapshot.get("owned_by"),
                "not_listed_in_current_docs": False,
            }
        )
        row["extra"] = extra
        merged.append(row)
        seen.add(key)
    for old in previous:
        if not isinstance(old, dict):
            continue
        key = str(old.get("model_id", "")).casefold()
        if key and key not in seen:
            row = dict(old)
            extra = dict(row.get("extra") or {})
            extra.update(
                {
                    "official_source_checked_at": checked_at,
                    "not_listed_in_current_docs": True,
                }
            )
            row["extra"] = extra
            merged.append(row)
    if alias_targets:
        by_id = {str(row.get("model_id", "")).casefold(): row for row in merged}
        for alias, target in alias_targets.items():
            source = by_id.get(alias)
            dest = by_id.get(target.casefold())
            if source is None or dest is None or source is dest:
                continue
            bare = (
                "pricing" not in dest
                and not dest.get("supports_function_calling")
                and not dest.get("context_window")
            )
            populated = bool(
                source.get("supports_function_calling") or source.get("pricing")
            )
            if bare and populated:
                for key, value in source.items():
                    if key not in ("model_id", "display_name", "extra"):
                        dest[key] = value
    if pricing_by_id:
        for row in merged:
            key = str(row.get("model_id", "")).casefold()
            if key in pricing_by_id:
                row["pricing"] = dict(pricing_by_id[key])
            elif alias_targets and key in alias_targets:
                target = alias_targets[key].casefold()
                if target in pricing_by_id:
                    row["pricing"] = dict(pricing_by_id[target])
    return merged


def update_catalog(
    snapshots: list[dict],
    *,
    checked_at: str | None = None,
    pricing_by_id: dict[str, dict] | None = None,
    alias_targets: dict[str, str] | None = None,
) -> int:
    data = json.loads(DATA.read_text(encoding="utf-8"))
    checked_at = checked_at or datetime.now(timezone.utc).date().isoformat()
    models = merge_inventory(
        snapshots,
        data.get("models") or [],
        checked_at,
        pricing_by_id=pricing_by_id,
        alias_targets=alias_targets,
    )
    DATA.write_text(
        json.dumps(
            {**data, "models": models}, ensure_ascii=False, separators=(",", ":")
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"sakana.json: refreshed {len(snapshots)} public-doc model IDs; total={len(models)}"
    )
    return len(snapshots)


def main() -> None:
    docs = fetch_inventory()
    today = datetime.now(timezone.utc).date()
    update_catalog(
        parse_model_inventory(docs),
        checked_at=today.isoformat(),
        pricing_by_id=parse_pricing(docs, today),
        alias_targets=parse_alias_targets(docs),
    )


if __name__ == "__main__":
    main()
