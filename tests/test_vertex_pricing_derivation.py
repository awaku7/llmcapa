"""Vertex AI pricing is derived from the official Vertex pricing page."""

import sys
from datetime import date
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import _update_vertex_ai as updater

# A trimmed stand-in for https://cloud.google.com/vertex-ai/generative-ai/pricing
# with the same table shapes: Standard vs Priority tabs, dated model rows,
# Global / Non-global regions, cache columns and a tiered long-context table.
PRICING_PAGE = """
<html><body>
<h2>Gemini 4</h2>
<table>
<tr><th>Model</th><th>Type</th><th>Region</th>
<th>Price (/1M tokens) Input tokens</th>
<th>Price (/1M tokens) Cached input tokens</th>
<th>Price (/1M tokens) Cache write tokens</th>
<th>Price (/1M tokens) Output tokens</th></tr>
<tr><td>Gemini 4 Carbon* through November 30, 2026</td><td>Input</td>
<td>Global</td><td>$2.00</td><td>$0.10</td><td>N/A</td><td></td></tr>
<tr><td></td><td>Output</td><td>Global</td>
<td></td><td></td><td></td><td>$10.00</td></tr>
<tr><td>Gemini 4 Carbon (Starting December 1, 2026),
Gemini 4 Carbon Cyber Permissive</td><td>Input</td>
<td>Global</td><td>$4.00</td><td>$0.20</td><td>N/A</td><td></td></tr>
<tr><td></td><td>Output</td><td>Global</td>
<td></td><td></td><td></td><td>$20.00</td></tr>
<tr><td>Gemini 4 Neon</td><td>Input</td>
<td>Global</td><td>$3.00</td><td>$0.15</td><td>$3.75</td><td></td></tr>
<tr><td></td><td>Output</td><td>Global</td>
<td></td><td></td><td></td><td>$15.00</td></tr>
<tr><td>Gemini 4 Regional</td><td>Input</td>
<td>Non-global</td><td>$9.00</td><td></td><td></td><td></td></tr>
<tr><td></td><td>Output</td><td>Non-global</td>
<td></td><td></td><td></td><td>$9.00</td></tr>
</table>
<table>
<tr><th>Model</th><th>Type</th><th>Region</th>
<th>Price (/1M tokens) with Priority</th></tr>
<tr><td>Gemini 4 Neon</td><td>Input</td><td>Global</td><td>$6.00</td></tr>
<tr><td></td><td>Output</td><td>Global</td><td>$30.00</td></tr>
</table>
<h2>Gemini 3</h2>
<table>
<tr><th>Model</th><th>Type</th><th>Region</th>
<th>Price (/1M tokens) &lt;= 200K tokens</th>
<th>Price (/1M tokens) &gt; 200K tokens</th>
<th>Price (/1M tokens) &lt;= 200K cached input tokens</th>
<th>Price (/1M tokens) &gt; 200K cached input tokens</th></tr>
<tr><td>Gemini 3.1 Pro Preview</td><td>Input</td>
<td>Global</td><td>$2.00</td><td>$4.00</td><td>$0.20</td><td>$0.40</td></tr>
<tr><td></td><td>Output</td><td>Global</td>
<td>$12.00</td><td>$18.00</td><td></td><td></td></tr>
</table>
<h2>MultiModal Embeddings</h2>
<table>
<tr><th>Model</th><th>Type</th><th>Region</th>
<th>Price /1M tokens (USD)</th></tr>
<tr><td>Gemini Embedding 2</td><td>Input</td><td>Global</td><td>$0.20</td></tr>
</table>
</body></html>
"""


def _parse(today=date(2026, 12, 22)):
    return updater.parse_vertex_pricing_page(PRICING_PAGE, today=today)


def test_parse_standard_global_prices_with_cache_columns():
    derived = _parse()
    # The Priority table must not override the Standard prices.
    assert derived["gemini-4-neon"]["pricing"] == {
        "input_per_1m": 3.0,
        "output_per_1m": 15.0,
        "currency": "USD",
        "cache_read_per_1m": 0.15,
        "cache_write_per_1m": 3.75,
    }


def test_dated_rows_follow_the_run_date():
    before = _parse(today=date(2026, 11, 15))
    assert before["gemini-4-carbon"]["pricing"]["input_per_1m"] == 2.0
    assert before["gemini-4-carbon"]["pricing"]["output_per_1m"] == 10.0
    after = _parse(today=date(2026, 12, 22))
    assert after["gemini-4-carbon"]["pricing"] == {
        "input_per_1m": 4.0,
        "output_per_1m": 20.0,
        "currency": "USD",
        "cache_read_per_1m": 0.2,
    }
    # "N/A" cache write is omitted, not zeroed.
    assert "cache_write_per_1m" not in after["gemini-4-carbon"]["pricing"]


def test_non_global_only_model_is_not_derived():
    assert "gemini-4-regional" not in _parse()


def test_long_context_tier_is_extracted():
    entry = _parse()["gemini-3.1-pro-preview"]
    assert entry["pricing"]["input_per_1m"] == 2.0
    assert entry["pricing"]["cache_read_per_1m"] == 0.2
    assert entry["long_context"] == {
        "threshold": 200000,
        "input_per_1m": 4.0,
        "output_per_1m": 18.0,
    }


def test_discover_returns_none_when_fetch_fails(capsys):
    def failing_fetcher():
        raise OSError("network down")

    assert updater.discover_vertex_pricing(fetcher=failing_fetcher) is None
    assert "WARNING" in capsys.readouterr().out


def test_discover_returns_none_when_page_yields_too_few_models():
    assert updater.discover_vertex_pricing(fetcher=lambda: PRICING_PAGE) is None


def test_discover_returns_pricing_for_a_full_page(monkeypatch):
    monkeypatch.setattr(updater, "_VERTEX_PRICING_MIN_MODELS", 3)
    derived = updater.discover_vertex_pricing(fetcher=lambda: PRICING_PAGE)
    assert derived is not None
    assert derived["gemini-4-carbon"]["pricing"]["input_per_1m"] == 4.0


def _row(model_id, pricing, **extra_fields):
    row = {"model_id": model_id, "pricing": pricing, "extra": {}}
    row.update(extra_fields)
    return row


def test_apply_keeps_pricing_for_model_missing_from_page():
    derived = _parse()
    pricing = {"input_per_1m": 9.0, "output_per_1m": 9.0, "currency": "USD"}
    row = _row("gemini-not-on-page", dict(pricing), output_modalities=["text"])
    assert updater.apply_vertex_pricing(row, derived) is False
    assert row["pricing"] == pricing


def test_apply_refuses_input_only_price_for_text_model():
    derived = _parse()
    row = _row("gemini-embedding-2", None, output_modalities=["text"])
    assert updater.apply_vertex_pricing(row, derived) is False
    assert row["pricing"] is None


def test_apply_accepts_input_only_price_for_embedding_model():
    derived = _parse()
    row = _row("gemini-embedding-2", None, output_modalities=["embedding"])
    assert updater.apply_vertex_pricing(row, derived) is True
    assert row["pricing"] == {"input_per_1m": 0.2, "currency": "USD"}


def test_apply_updates_long_context_only_when_already_tracked():
    derived = _parse()
    tracked = _row(
        "gemini-3.1-pro-preview",
        {"input_per_1m": 2.0, "output_per_1m": 12.0, "currency": "USD"},
        output_modalities=["text"],
    )
    tracked["extra"] = {
        "long_context_threshold": 200000,
        "long_context_input_per_1m": 9.9,
        "long_context_output_per_1m": 9.9,
    }
    assert updater.apply_vertex_pricing(tracked, derived) is True
    assert tracked["extra"]["long_context_input_per_1m"] == 4.0
    assert tracked["extra"]["long_context_output_per_1m"] == 18.0

    untracked = _row(
        "gemini-3.1-pro-preview",
        {"input_per_1m": 2.0, "output_per_1m": 12.0, "currency": "USD"},
        output_modalities=["text"],
    )
    assert updater.apply_vertex_pricing(untracked, derived) is True
    assert "long_context_input_per_1m" not in untracked["extra"]


def _footnote_page(marker):
    # The shape of the real Gemini 4 table: the cache write cells carry an
    # asterisk marker and a footnote after the table dates those rates.
    return f"""
<html><body>
<h2>Gemini 4</h2>
<table>
<tr><th>Model</th><th>Type</th><th>Region</th>
<th>Price (/1M tokens)</th>
<th>Price (/1M tokens) * Cache read</th>
<th>Price (/1M tokens) Cache write</th></tr>
<tr><td>Gemini 4 Neon</td><td>Input (text, image, video, audio)</td>
<td>Global</td><td>$3.00</td><td>$0.15</td><td>$3.75 {marker}</td></tr>
<tr><td></td><td>Text output (response and reasoning)</td>
<td>Global</td><td>$15.00</td><td>$15.00</td><td>$15.00</td></tr>
<tr><td>Gemini 4 Hydrogen</td><td>Input (text, image, video, audio)</td>
<td>Global</td><td>$1.50</td><td>$0.075</td><td>$1.875 {marker}</td></tr>
<tr><td></td><td>Text output (response and reasoning)</td>
<td>Global</td><td>$7.50</td><td>$7.50</td><td>$7.50</td></tr>
</table>
<p>{marker} Pricing for cache write effective January 12, 2027</p>
</body></html>
"""


def test_cache_write_footnote_in_future_drops_cache_write():
    # "***" footnote: the cache write rates take effect January 12, 2027,
    # so a run before that date must not record them as current pricing.
    derived = updater.parse_vertex_pricing_page(
        _footnote_page("***"), today=date(2026, 12, 22)
    )
    assert derived["gemini-4-neon"]["pricing"] == {
        "input_per_1m": 3.0,
        "output_per_1m": 15.0,
        "currency": "USD",
        "cache_read_per_1m": 0.15,
    }
    assert "cache_write_per_1m" not in derived["gemini-4-hydrogen"]["pricing"]


def test_cache_write_footnote_applies_from_its_effective_date():
    # "**" footnote variant: the day before the effective date the rates
    # are still future rates; on the date itself they are in effect.
    page = _footnote_page("**")
    before = updater.parse_vertex_pricing_page(page, today=date(2027, 1, 11))
    assert "cache_write_per_1m" not in before["gemini-4-neon"]["pricing"]
    on = updater.parse_vertex_pricing_page(page, today=date(2027, 1, 12))
    assert on["gemini-4-neon"]["pricing"]["cache_write_per_1m"] == 3.75
    assert on["gemini-4-hydrogen"]["pricing"]["cache_write_per_1m"] == 1.875
