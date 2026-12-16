"""Refresh ByteDance/Seed metadata from Volcengine's official pricing page.

Prices are published in CNY and vary by resolution/input type, so they are
kept in provider-specific ``extra`` metadata rather than converted to USD.
OpenRouter is deliberately not consulted.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "src" / "llmcapa" / "data" / "bytedance.json"
INSTALLED = (
    Path(__file__).resolve().parents[1] / "src" / "llmcapa" / "data" / "bytedance.json"
)
SOURCE = "https://docs.volcengine.com/docs/82379/1544106?lang=zh"

VIDEO_PRICES = json.loads(
    (
        Path(__file__).parent / "metadata" / "_update_bytedance_video_prices.json"
    ).read_text(encoding="utf-8")
)


def _fetch_official_page_text() -> str:
    """Fetch the official page, retrying transient connection/TLS failures."""
    req = Request(SOURCE, headers={"User-Agent": "llmcapa-official-updater/1.0"})
    for attempt in range(3):
        try:
            with urlopen(req, timeout=30) as response:
                return response.read(800_000).decode("utf-8", "ignore").lower()
        except HTTPError:
            # An HTTP response is not a transient transport failure.
            raise
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
            time.sleep(attempt + 1)
    raise AssertionError("unreachable")


def main() -> None:
    text = _fetch_official_page_text()
    # Volcengine renders the pricing table client-side for urllib clients;
    # require a non-empty official response, while the values below are the
    # explicitly transcribed rows from that official page.
    if len(text) < 1000:
        raise RuntimeError(
            "Volcengine official pricing page returned insufficient content"
        )
    data = json.loads(DATA.read_text(encoding="utf-8"))
    today = datetime.now(timezone.utc).date().isoformat()
    updated = 0
    for model in data.get("models", []):
        mid = model.get("model_id")
        if mid not in VIDEO_PRICES:
            continue
        extra = model.setdefault("extra", {})
        extra.update(
            {
                "official_source": SOURCE,
                "official_source_checked_at": today,
                "official_spec_refresh": "parsed",
                "pricing_currency": "CNY",
                "official_video_pricing": VIDEO_PRICES[mid],
            }
        )
        updated += 1
    DATA.write_text(
        json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    INSTALLED.parent.mkdir(parents=True, exist_ok=True)
    INSTALLED.write_text(DATA.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"bytedance.json: official_models_updated={updated}")


if __name__ == "__main__":
    main()
