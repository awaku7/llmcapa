"""Tests for the 2026 Mistral docs card format and the pricing page route.

The model cards on docs.mistral.ai were redesigned: badges after the H1
carry license/status, copyable id chips carry the API ids and aliases,
labelled spec rows carry modalities / context / prices, and a Features
tab lists the supported features. Token prices for cards without price
rows (e.g. Mistral 5) come from the official pricing page instead.
"""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCRAPER_SPEC = importlib.util.spec_from_file_location(
    "mistral_card_scraper", ROOT / "scripts" / "_scrape_mistral.py"
)
assert SCRAPER_SPEC is not None and SCRAPER_SPEC.loader is not None
SCRAPER = importlib.util.module_from_spec(SCRAPER_SPEC)
SCRAPER_SPEC.loader.exec_module(SCRAPER)

UPDATER_SPEC = importlib.util.spec_from_file_location(
    "mistral_catalog_updater_new", ROOT / "scripts" / "_update_mistral.py"
)
assert UPDATER_SPEC is not None and UPDATER_SPEC.loader is not None
UPDATER = importlib.util.module_from_spec(UPDATER_SPEC)
UPDATER_SPEC.loader.exec_module(UPDATER)


def _icon(title, active):
    cls = "text-text-brand-7" if active else "text-icon-disable"
    return (
        f'<span><svg viewBox="0 0 30 30" class="relative inline-block '
        f'size-4 {cls}"><title>{title}</title></svg></span>'
    )


def _row(label, inner):
    return (
        '<li class="flex mb-3 gap-4 items-center justify-between">'
        f'<p class="text-h6 font-mistral shrink-0 min-w-0">'
        f'<span class="truncate w-full">{label}</span></p>'
        f'<div class="text-right">{inner}</div></li>'
    )


def _modality_row(label, states):
    icons = "".join(_icon(name, on) for name, on in states)
    return _row(label, f'<div class="flex gap-1 items-center">{icons}</div>')


FLASH_CARD = """<html><head><title>Mistral 5 Flash | Mistral documentation</title></head>
<body>
<h1 class="text-h2 font-mistral">Mistral 5 Flash</h1>
<div class="flex gap-1"><span class="text-eyebrow-small font-mono text-text-primary"><p>Mistral Ecosystem Open-Weight</p></span><span class="text-eyebrow-small font-mono text-text-primary">Public Preview</span></div>
<div class="text-body-large text-text-muted">Mistral 5 Flash is an open-weight
Mixture-of-Experts model built for agentic and coding workloads, combining
frontier reasoning with high serving efficiency and a 1M-token context
window for long-running tasks across large codebases and documents.</div>
<span data-code-inline="true">v<!-- -->5.0</span>
<button data-code-inline="true" copy="mistral-5-flash">mistral-5-flash</button>
<button data-code-inline="true" copy="mistral-5-0-flash">mistral-5-0-flash</button>
<ul>
{input_row}
{output_row}
{ctx_row}
{out_row}
</ul>
<div data-title="Features"><div class="grid">
<div class="flex gap-3 text-text-primary"><p class="text-h5 font-mistral truncate w-full">Chat Completions</p></div>
<div class="flex gap-3 text-text-primary"><p class="text-h5 font-mistral truncate w-full">Function Calling</p></div>
<div class="flex gap-3 text-text-primary"><p class="text-h5 font-mistral truncate w-full">Structured Outputs</p></div>
<div class="flex gap-3 text-text-primary"><p class="text-h5 font-mistral truncate w-full">Agents &amp; Conversations</p></div>
<div class="flex gap-3 text-text-primary"><p class="text-h5 font-mistral truncate w-full">Built-In Tools (Connectors)</p></div>
</div></div>
<div data-title="Weights"><p>weights table placeholder</p></div>
</body></html>""".format(
    input_row=_modality_row(
        "Input",
        [("chat", True), ("image", True), ("microphone", False), ("file", False)],
    ),
    output_row=_modality_row(
        "Output",
        [
            ("chat", True),
            ("image", False),
            ("microphone", False),
            ("file", False),
            ("lightbulb", True),
            ("calculator", False),
            ("squareDashed", False),
            ("clock", False),
            ("computer", False),
        ],
    ),
    ctx_row=_row("Context window", "1M"),
    out_row=_row("Max output", "256K"),
)

PRICED_CARD = """<html><head><title>Ministral 3 (14B) | Mistral documentation</title></head>
<body>
<h1 class="text-h2 font-mistral">Ministral 3 (14B)</h1>
<div class="flex gap-1"><span class="text-eyebrow-small font-mono"><p>Open</p></span><span class="text-eyebrow-small font-mono">GA</span></div>
<div class="text-body-large">Ministral 3 (14B) is a compact open model for
edge and local deployments with image understanding, multilingual coverage
and a long context window for its size class and price point overall.</div>
<span data-code-inline="true">v<!-- -->25.12</span>
<button data-code-inline="true" copy="ministral-3-14b-25-12">ministral-3-14b-25-12</button>
<button data-code-inline="true" copy="ministral-14b-2512">ministral-14b-2512</button>
<ul>
{input_row}
{ctx_row}
{in_price}
{cache_price}
{out_price}
</ul>
<div data-title="Features"><div class="grid">
<div class="flex gap-3 text-text-primary"><p class="text-h5 font-mistral truncate w-full">Chat Completions</p></div>
<div class="flex gap-3 text-text-primary"><p class="text-h5 font-mistral truncate w-full">Function Calling</p></div>
</div></div>
</body></html>""".format(
    input_row=_modality_row(
        "Input",
        [("chat", True), ("image", True), ("microphone", False), ("file", False)],
    ),
    ctx_row=_row("Context window", "256K"),
    in_price=_row("Input (/M Tokens)", "$ 0.2"),
    cache_price=_row("Cached input (/M Tokens)", "$ 0.02"),
    out_price=_row("Output (/M Tokens)", "$ 0.2"),
)

DISABLED_ICON_CARD = """<html><head><title>Magistral Medium | Mistral documentation</title></head>
<body>
<h1 class="text-h2 font-mistral">Magistral Medium</h1>
<div class="flex gap-1"><span class="text-eyebrow-small font-mono"><p>Premier</p></span><span class="text-eyebrow-small font-mono">GA</span></div>
<div class="text-body-large">Thinking model excelling in domain-specific,
transparent, and multilingual reasoning for research and enterprise use
cases that need auditable traces of the model reasoning process.</div>
<ul>
{input_row}
{output_row}
{in_price}
{out_price}
</ul>
</body></html>""".format(
    input_row=_modality_row(
        "Input",
        [("chat", False), ("image", False), ("microphone", False), ("file", False)],
    ),
    output_row=_modality_row(
        "Output",
        [("chat", False), ("image", False), ("microphone", False), ("file", False)],
    ),
    in_price=_row("Input (/M Tokens)", "$ 2"),
    out_price=_row("Output (/M Tokens)", "$ 5"),
)

PRICING_PAGE = """<html><body>
<table>
<tr><th>Model</th><th>Input</th><th>Cached input</th><th>Output</th></tr>
<tr><td>Mistral 5 Nano</td><td>$ 0.105</td><td>$ 0.0125</td><td>$ 0.3</td></tr>
<tr><td>Mistral 5 Flash</td><td>$ 0.21</td><td>$ 0.025</td><td>$ 0.6</td></tr>
<tr><td>Ministral 3 (14B)</td><td>$ 0.2</td><td>-</td><td>$ 0.2</td></tr>
</table>
<table>
<tr><th>Model</th><th>Input</th><th>Cached input</th><th>Output</th></tr>
<tr><td>Voxtral Mini Transcribe 3</td><td>$ 0.0035 /Min</td><td>-</td><td>-</td></tr>
<tr><td>Voxtral Small</td><td>$ 0.004 /Min</td><td>-</td><td>$ 0.3</td></tr>
</table>
<table>
<tr><th>Model</th><th>price</th></tr>
<tr><td>Mistral Moderation 2</td><td>Free</td></tr>
</table>
</body></html>"""


def test_new_card_badges_chips_and_version():
    card = SCRAPER.extract_card("mistral-5-flash", FLASH_CARD)
    assert card["license"] == "open"
    assert card["status"] == "Public Preview"
    assert card["ver"] == "5.0"
    assert card["primaryCode"] == "mistral-5-flash"
    assert card["idChips"] == ["mistral-5-flash", "mistral-5-0-flash"]
    assert card["is404"] is False


def test_new_card_spec_rows_and_modalities():
    card = SCRAPER.extract_card("mistral-5-flash", FLASH_CARD)
    assert card["ctx_k"] == 1000.0
    assert card["max_out_k"] == 256.0
    assert card["card_in_mods"] == ["text", "image"]
    assert card["card_out_mods"] == ["text"]
    assert card["card_reasoning"] is True
    # Mistral 5 cards carry no price rows: prices stay unset here and are
    # filled from the pricing page in _update_mistral instead.
    assert card["input_price"] is None
    assert card["output_price"] is None


def test_new_card_features_tab():
    card = SCRAPER.extract_card("mistral-5-flash", FLASH_CARD)
    feats = card["features"]
    assert feats["Chat Completions"] is True
    assert feats["Function Calling"] is True
    assert feats["Structured Outputs"] is True
    assert feats["Agents & Conversations"] is True
    assert feats["Built-In Tools"] is True
    assert feats["FIM"] is False
    assert feats["Embeddings"] is False


def test_new_card_price_rows():
    card = SCRAPER.extract_card("ministral-3-14b-25-12", PRICED_CARD)
    assert card["input_price"] == 0.2
    assert card["output_price"] == 0.2
    assert card["cached_input"] == 0.02
    assert card["ctx_k"] == 256.0
    assert card["license"] == "open"
    assert card["status"] == "GA"


def test_all_disabled_icons_mean_unknown_modalities():
    card = SCRAPER.extract_card("magistral-medium", DISABLED_ICON_CARD)
    assert card["card_in_mods"] is None
    assert card["card_out_mods"] is None
    assert card["card_reasoning"] is None
    # Price rows still parse on this minimal card variant.
    assert card["input_price"] == 2.0
    assert card["output_price"] == 5.0


def test_pricing_page_token_rows_only():
    prices = SCRAPER.parse_pricing_page(PRICING_PAGE)
    assert prices["Mistral 5 Nano"] == {
        "input": 0.105,
        "cached": 0.0125,
        "output": 0.3,
    }
    assert prices["Mistral 5 Flash"]["input"] == 0.21
    assert prices["Ministral 3 (14B)"]["cached"] is None
    # Specialty per-minute rows are not token prices and stay out.
    assert "Voxtral Mini Transcribe 3" not in prices
    assert "Voxtral Small" not in prices
    # The moderation table's "Free" is a zero token price.
    assert prices["Mistral Moderation 2"]["input"] == 0.0


def _pricing_lookup():
    prices = SCRAPER.parse_pricing_page(PRICING_PAGE)
    return {UPDATER.pricing_name_key(k): v for k, v in prices.items()}


def test_mistral_5_flash_row_matches_official_facts():
    card = SCRAPER.extract_card("mistral-5-flash", FLASH_CARD)
    row = UPDATER.build_row(
        "mistral-5-flash", card, pricing_page=_pricing_lookup()
    )
    assert row["model_id"] == "mistral-5-flash"
    assert row["context_window"] == 1_000_000
    assert row["max_output_tokens"] == 256_000
    assert row["input_modalities"] == ["text", "image"]
    assert row["output_modalities"] == ["text"]
    assert row["supports_vision"] is True
    assert row["supports_function_calling"] is True
    assert row["supports_json_mode"] is True
    assert row["supports_reasoning"] is True
    assert row["supports_chat_completion"] is True
    assert row["license_type"] == "open"
    assert row["pricing"] == {
        "currency": "USD",
        "input_per_1m": 0.21,
        "output_per_1m": 0.6,
    }
    assert row["extra"]["cached_input_per_1m"] == 0.025
    assert row["aliases"] == ["mistral-5-0-flash"]
    assert row["deprecated"] is False


def test_card_prices_win_over_pricing_page():
    card = SCRAPER.extract_card("ministral-3-14b-25-12", PRICED_CARD)
    row = UPDATER.build_row(
        "ministral-3-14b-25-12", card, pricing_page=_pricing_lookup()
    )
    assert row["pricing"] == {
        "currency": "USD",
        "input_per_1m": 0.2,
        "output_per_1m": 0.2,
    }
    assert row["extra"]["cached_input_per_1m"] == 0.02


def test_mistral_5_rows_in_bundled_catalog():
    catalog = ROOT / "src" / "llmcapa" / "data" / "mistral.json"
    models = {
        m["model_id"]: m
        for m in json.loads(catalog.read_text(encoding="utf-8"))["models"]
    }
    flash = models["mistral-5-flash"]
    assert flash["context_window"] == 1_000_000
    assert flash["max_output_tokens"] == 256_000
    assert flash["input_modalities"] == ["text", "image"]
    assert flash["supports_vision"] is True
    assert flash["supports_function_calling"] is True
    assert flash["supports_json_mode"] is True
    assert flash["supports_reasoning"] is True
    assert flash["license_type"] == "open"
    assert flash["pricing"]["input_per_1m"] == 0.21
    assert flash["pricing"]["output_per_1m"] == 0.6
    assert flash["extra"]["cached_input_per_1m"] == 0.025
    assert "mistral-5-0-flash" in flash["aliases"]

    nano = models["mistral-5-nano"]
    assert nano["context_window"] == 1_000_000
    assert nano["max_output_tokens"] == 256_000
    assert nano["input_modalities"] == ["text", "image"]
    assert nano["supports_vision"] is True
    assert nano["pricing"]["input_per_1m"] == 0.105
    assert nano["pricing"]["output_per_1m"] == 0.3
    assert nano["extra"]["cached_input_per_1m"] == 0.0125
    assert "mistral-5-0-nano" in nano["aliases"]
