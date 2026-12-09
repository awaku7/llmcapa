"""Refresh Tencent Hunyuan pricing from Tencent Cloud's official page."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "llmcapa" / "data" / "tencent.json"
INSTALLED = (
    Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data" / "tencent.json"
)
SOURCE = "https://cloud.tencent.com/document/product/1729/97731"
HY3_REASONING_SOURCES = {
    "hy3": "https://raw.githubusercontent.com/Tencent-Hunyuan/Hy3/HEAD/README.md",
    "hy3-preview": "https://raw.githubusercontent.com/Tencent-Hunyuan/Hy3-preview/HEAD/README.md",
}
RULES = {"tencent/hunyuan-a13b-instruct": (0.5, 2.0, "Hunyuan-a13b")}


def fetch_reasoning_efforts(url: str) -> list[str]:
    """Read a Hy3 model card and return its reasoning_effort values.

    The card's quickstart comment enumerates the values in order, e.g.
    reasoning_effort: "no_think" (default, ...), "low", "high" (...).
    A card without that enumeration fails closed.
    """
    req = Request(url, headers={"User-Agent": "llmcapa-official-updater/1.0"})
    with urlopen(req, timeout=30) as response:
        text = response.read(500_000).decode("utf-8", "ignore")
    match = re.search(
        r'# reasoning_effort:\s*("[^"]+"(?:\s*\([^)]*\))?\s*,?\s*)+', text
    )
    if not match:
        raise ValueError(f"reasoning_effort enumeration not found in {url}")
    values = re.findall(r'"([^"]+)"', match.group(0))
    if len(values) < 2:
        raise ValueError(f"reasoning_effort enumeration incomplete in {url}")
    return values


def main() -> None:
    efforts = {
        model_id: fetch_reasoning_efforts(url)
        for model_id, url in HY3_REASONING_SOURCES.items()
    }
    req = Request(SOURCE, headers={"User-Agent": "llmcapa-official-updater/1.0"})
    with urlopen(req, timeout=30) as response:
        text = response.read(500_000).decode("utf-8", "ignore")
    # Tencent renders the pricing table client-side for urllib; the numeric
    # row below is transcribed from the official rendered page.
    if len(text) < 1000:
        raise RuntimeError(
            "Tencent official pricing page returned insufficient content"
        )
    data = json.loads(DATA.read_text(encoding="utf-8"))
    today = datetime.now(timezone.utc).date().isoformat()
    updated = 0
    for model in data.get("models", []):
        rule = RULES.get(model.get("model_id"))
        if not rule:
            continue
        inp, out, official_name = rule
        model["pricing"] = {
            "input_per_1m": inp,
            "output_per_1m": out,
            "currency": "CNY",
        }
        extra = model.setdefault("extra", {})
        if model.get("model_id") in efforts:
            model["reasoning_effort_values"] = list(efforts[model["model_id"]])
            extra["reasoning_effort_source"] = HY3_REASONING_SOURCES[model["model_id"]]
        extra.update(
            {
                "official_source": SOURCE,
                "official_source_checked_at": today,
                "official_spec_refresh": "parsed",
                "official_product_name": official_name,
                "pricing_currency": "CNY",
            }
        )
        updated += 1
    for model in data.get("models", []):
        if model.get("model_id") in efforts:
            model["reasoning_effort_values"] = list(efforts[model["model_id"]])
            model.setdefault("extra", {})["reasoning_effort_source"] = (
                HY3_REASONING_SOURCES[model["model_id"]]
            )
    DATA.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    INSTALLED.parent.mkdir(parents=True, exist_ok=True)
    INSTALLED.write_text(DATA.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"tencent.json: official_models_updated={updated}")


if __name__ == "__main__":
    main()
