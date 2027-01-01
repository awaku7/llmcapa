"""Google Decisions API metadata is derived from official documentation text."""

import sys
from html import escape
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import _update_google as updater


def test_parse_decision_model_metadata_from_official_docs():
    model_index = """## Specialized task models

{% table variant="model" %}
  * [Gemini Decision](/docs/models/gemini-decision-1)
  * Fast, calibrated multimodal decisions using the [Decisions API](/docs/decisions-api).
  * `gemini-decision-1`

  ---
{% /table %}
"""
    model_page = """## Gemini Decision

* Model code
* `gemini-decision-1`

* **Inputs** Text, Image, Video, Audio, and PDF
* **Output** Calibrated probabilities (yes/no, choice, and score, with 0 output tokens)
* **Input token limit** 262,144
* **Output token limit** 0 (up to 1,000 questions per request)

* **Single-select:** Evaluates 2 to 255 options
* **Rubric rating:** Evaluates 2 to 255 ordered rubric levels

{% section %}
**Function calling**
{% badge type="not-supported" /%}
{% /section %}
{% section %}
**Structured outputs**
{% badge type="not-supported" /%}
{% /section %}
{% section %}
**Text generation**
{% badge type="not-supported" /%}
{% /section %}
{% section %}
**Thinking**
{% badge type="not-supported" /%}
{% /section %}

[Decisions API](/docs/decisions-api)
"""
    api_page = """## Question types

| Question type | Goal | Returns |
| :--- | :--- | :--- |
| [Yes/no (`noul`)](/docs/decisions-api#noul) | Check a predicate | `noul`, `confidence` |
| [Choice (`choice`)](/docs/decisions-api#choice) | Select an option | `choice`, `probabilities`, `confidence` |
| [Score (`score`)](/docs/decisions-api#score) | Score against a rubric | `score`, `probabilities`, `legend`, `confidence` |

Every question runs against shared input in one forward pass.

```python
input="some state"
input=[{"type": "text", "text": "some state"}]
```

```json
{"answers": {"q": {"type": "noul", "noul": 0.7}}}
```

POST https://generativelanguage.googleapis.com/v1beta/decisions
"""
    pricing_page = """## Gemini Decision  {% id="gemini-decision" %}

[`gemini-decision-1`](/docs/models/gemini-decision-1)

* Input price (text, image, video, audio, PDF)
* Free of charge
* $0.10

---

* Output price
* Not applicable (0 output tokens)
* Not applicable (0 output tokens)
"""

    record = updater.parse_decision_model_docs(
        model_index,
        model_page,
        api_page,
        pricing_page,
    )

    assert record["model_id"] == "gemini-decision-1"
    assert record["context_window"] == 262144
    assert record["max_output_tokens"] == 0
    assert record["input_modalities"] == ["text", "image", "audio", "video", "file"]
    assert record["output_modalities"] == ["decision"]
    assert record["pricing"]["input_per_1m"] == 0.1
    assert record["pricing"]["output_per_1m"] == 0.0
    assert record["decision"]["question_kinds"] == ["noul", "choice", "score"]
    assert record["decision"]["max_questions"] == 1000
    assert record["decision"]["max_total_tokens"] == 262144
    assert record["decision"]["max_questions"] == 1000
    assert record["decision"]["endpoints"] == [
        "https://generativelanguage.googleapis.com/v1beta/decisions"
    ]
    assert record["document"]["input_formats"] == ["pdf"]
    assert record["document"]["max_input_bytes"] == updater.DOCUMENT_MAX_INPUT_BYTES
    assert record["document"]["max_pages"] == updater.DOCUMENT_MAX_PAGES
    assert record["document"]["extra"] == {
        "limits_source": updater.DOCUMENT_PROCESSING_SOURCE
    }

    current_model_page = """## Gemini Decision 1

* Model code
* `gemini-decision-1`

**Inputs**
Text, Image, Video, Audio, and PDF

**Output**
Calibrated probabilities (yes/no, choice, and score, with 0 output tokens)

**Input token limit**
262,144

**Output token limit**
0 (up to 1,000 questions per request)
"""
    current_pricing_page = """## Gemini Decision 1 {#gemini-decision}

[`gemini-decision-1`](/docs/models/gemini-decision-1)

<table>
<tr><th>Input price</th><th>Free of charge</th><th>$0.10</th></tr>
</table>
"""
    current_record = updater.parse_decision_model_docs(
        model_index,
        current_model_page,
        api_page,
        current_pricing_page,
    )
    assert current_record["context_window"] == 262144
    assert current_record["max_output_tokens"] == 0
    assert current_record["input_modalities"] == [
        "text",
        "image",
        "audio",
        "video",
        "file",
    ]
    assert current_record["pricing"]["input_per_1m"] == 0.1


def test_discover_decision_model_from_current_standalone_model_table():
    model_index = """## Specialized task models

Model

Description

Endpoint

[Gemini Decision 1](/docs/models/gemini-decision-1)

Fast, calibrated multimodal yes/no, choice, and score decisions with zero
output tokens using the [Decisions API](/docs/decisions-api).

`gemini-decision-1`

[Gemini Embedding 2](/docs/models/gemini-embedding-2)

Multimodal embeddings for search.

`gemini-embedding-2`
"""

    assert updater.discover_decision_model_index(model_index) == (
        "gemini-decision-1",
        "Gemini Decision 1",
        "https://aistudio.google.com/docs/models/gemini-decision-1",
    )


def test_documented_capabilities_read_current_plain_table_statuses():
    model_page = """[**Live API**](/docs/live-api)

supported

[**Text generation**](/docs/text-generation)

not-supported
"""
    assert updater._documented_capability(model_page, "Live API") is True
    assert updater._documented_capability(model_page, "Text generation") is False


def test_document_input_omission_restores_file_modality():
    flash = {
        "model_id": "gemini-2.5-flash",
        "input_modalities": ["text", "image", "audio", "video"],
    }
    batch = {
        "model_id": "gemini-2.5-flash:batch",
        "input_modalities": ["text", "image", "audio", "video"],
    }
    other = {"model_id": "gemini-2.5-pro", "input_modalities": ["text", "image"]}

    for record in (flash, batch, other):
        updater.apply_document_input_omission(record)

    assert flash["input_modalities"] == ["text", "image", "audio", "video", "file"]
    assert batch["input_modalities"] == ["text", "image", "audio", "video", "file"]
    assert other["input_modalities"] == ["text", "image"]


def test_discover_prices_from_current_google_markdown_page():
    pricing_markdown = """## Gemini 4 Hydrogen  {% id="gemini-4-hydrogen" %}

{% tabs %}
  {% tab title="Standard" %}
  {% table %}
  * Feature
  * Free Tier
  * Paid Tier, per 1M tokens in USD

  ---

  * Input price
  * Free of charge
  * $1.50

  ---

  * Output price (including thinking tokens)
  * Free of charge
  * $7.50
  {% /table %}
  {% /tab %}
{% /tabs %}
"""
    page_html = f"<noscript><pre>{escape(pricing_markdown)}</pre></noscript>"

    assert updater.discover_prices(page_html) == {"gemini-4-hydrogen": (1.5, 7.5, 0)}


def test_discover_prices_from_single_table_without_tier_tabs():
    pricing_markdown = """## Gemini Live Alpha  {% id="gemini-99-live-alpha" %}

{% table %}
  * Feature
  * Free Tier
  * Paid Tier, per 1M tokens in USD

  ---

  * Input price
  * Free of charge
  * $0.75 (text)
    $3.00 or $0.005/min (audio)
    $1.00 or $0.002/min (image/video)

  ---

  * Output price (including thinking tokens)
  * Free of charge
  * $4.50 (text)
    $12.00 or $0.018/min (audio)
{% /table %}
"""
    page_html = f"<noscript><pre>{escape(pricing_markdown)}</pre></noscript>"

    assert updater.discover_prices(page_html) == {
        "gemini-99-live-alpha": (0.75, 4.5, 0)
    }


def test_discover_prices_from_html_table_page_with_dated_rates():
    from datetime import date

    pricing_markdown = """## Gemini 3.8 Flash {#gemini-3.8-flash}

Standard

<table>
<thead>
<tr>
<th>Feature</th>
<th>Free Tier</th>
<th>Paid Tier, per 1M tokens in USD</th>
</tr>
</thead>
<tbody>
<tr>
<th>Input price</th>
<th>Free of charge</th>
<th>$0.75 through December 31, 2026.
$1.50 starting January 1, 2027.</th>
</tr>
<tr>
<td>Output price (including thinking tokens)</td>
<td>Free of charge</td>
<td>$3.75 through December 31, 2026.
$7.50 starting January 1, 2027.</td>
</tr>
</tbody>
</table>

Batch

<table>
<tbody>
<tr>
<th>Input price</th>
<th>Not available</th>
<th>$0.375 through December 31, 2026.
$0.75 starting January 1, 2027.</th>
</tr>
<tr>
<td>Output price (including thinking tokens)</td>
<td>Not available</td>
<td>$1.875 through December 31, 2026.
$3.75 starting January 1, 2027.</td>
</tr>
</tbody>
</table>
"""
    page_html = f"<noscript><pre>{escape(pricing_markdown)}</pre></noscript>"

    # The Standard table wins over Batch, and the dated rate in effect
    # on the run date is the one recorded.
    assert updater.discover_prices(page_html, today=date(2027, 1, 1)) == {
        "gemini-3.8-flash": (1.5, 7.5, 0)
    }
    assert updater.discover_prices(page_html, today=date(2026, 12, 31)) == {
        "gemini-3.8-flash": (0.75, 3.75, 0)
    }


def test_price_as_of_allows_a_modality_note_before_the_date():
    from datetime import date

    cell = (
        "$1.00 (text / image / video / audio) through December 31, 2026. "
        "$2.00 (text / image / video / audio) starting January 1, 2027."
    )
    assert updater._price_as_of(cell, date(2026, 12, 31)) == 1.0
    assert updater._price_as_of(cell, date(2027, 1, 1)) == 2.0
    assert updater._price_as_of("$4.00", date(2027, 1, 1)) == 4.0


def test_price_as_of_same_date_rates_keep_the_first_modality():
    from datetime import date

    cell = (
        "$0.50 (text) through December 31, 2026. "
        "$9.00 (audio) through December 31, 2026. "
        "$1.00 (text) starting January 1, 2027. "
        "$18.00 (audio) starting January 1, 2027."
    )
    assert updater._price_as_of(cell, date(2027, 1, 1)) == 1.0
    assert updater._price_as_of(cell, date(2026, 12, 31)) == 0.5


def test_discover_prices_fails_closed_when_sections_yield_no_prices():
    import pytest

    sections = "\n\n".join(
        f"## Model {n} {{#gemini-x-{n}}}\n\nNo pricing table here." for n in range(10)
    )
    page_html = f"<noscript><pre>{escape(sections)}</pre></noscript>"

    with pytest.raises(ValueError, match="derived prices for only 0"):
        updater.discover_prices(page_html)


def test_discover_modality_pricing_from_official_table():
    pricing_markdown = """## Gemini Live Alpha  {% id="gemini-99-live-alpha" %}

{% table %}
  * Feature
  * Free Tier
  * Paid Tier, per 1M tokens in USD

  ---

  * Input price
  * Free of charge
  * $0.75 (text)
    $3.00 or $0.005/min (audio)
    $1.00 or $0.002/min (image/video)

  ---

  * Output price (including thinking tokens)
  * Free of charge
  * $4.50 (text)
    $12.00 or $0.018/min (audio)
{% /table %}
"""
    page_html = f"<noscript><pre>{escape(pricing_markdown)}</pre></noscript>"

    assert updater.discover_modality_pricing(page_html) == {
        "gemini-99-live-alpha": {
            "input": {
                "text": {"per_1m_tokens": 0.75},
                "audio": {"per_1m_tokens": 3.0, "per_minute": 0.005},
                "image": {"per_1m_tokens": 1.0, "per_minute": 0.002},
                "video": {"per_1m_tokens": 1.0, "per_minute": 0.002},
            },
            "output": {
                "text": {"per_1m_tokens": 4.5},
                "audio": {"per_1m_tokens": 12.0, "per_minute": 0.018},
            },
        }
    }


def test_live_api_badge_populates_realtime_support_for_discovered_model():
    model_id = "gemini-99-live-alpha"
    model_markdown = f"""* Model code
* `{model_id}`

* **Input token limit** 131,072
* **Output token limit** 65,536
* **Inputs** Text, images, audio, video
* **Output** Text and audio
* Fast mode (omit `thinking_level` or set `MINIMAL`). Deeper mode uses (`thinking_level` set to `LOW`, `MEDIUM`, or `HIGH`). `XHIGH` is not supported.

* [**Function calling**](/docs/function-calling) {{% badge type="supported" /%}} {{% /section %}}
* [**Structured outputs**](/docs/structured-output) {{% badge type="not-supported" /%}} {{% /section %}}
* [**Thinking**](/docs/live-api/thinking) {{% badge label=Supported (configurable) type="supported" /%}} {{% /section %}}
* [**Live API**](/docs/live-api) {{% badge type="supported" /%}} {{% /section %}}
"""

    metadata = updater.parse_model_metadata(model_markdown, model_id)
    assert metadata is not None
    assert metadata["input_modalities"] == ["text", "image", "audio", "video"]
    assert metadata["output_modalities"] == ["text", "audio"]
    assert metadata["supports_realtime"] is True
    assert metadata["supports_streaming"] is True
    assert metadata["supports_reasoning"] is True
    assert metadata["supports_thinking_level"] is True
    assert metadata["thinking_level_values"] == ["minimal", "low", "medium", "high"]

    model = updater.base_model(model_id, updater.template_for(model_id), (0.75, 4.5, 0))
    metadata["source_url"] = "https://ai.google.dev/gemini-api/docs/models/example"
    updater.apply_model_metadata(model, metadata)
    assert model["supports_realtime"] is True
    assert model["supports_streaming"] is True
    assert model["supports_audio_input"] is True
    assert model["supports_audio_output"] is True
    assert model["supports_vision"] is True
    assert model["supports_thinking_level"] is True
    assert model["thinking_level_values"] == ["minimal", "low", "medium", "high"]
    assert model["extra"]["realtime_api"] is True


def test_google_model_token_limits_are_read_from_matching_model_pages():
    model_markdown = """## Gemini 3.8 Flash TTS

* Model code
* `gemini-3.8-flash-tts`

* **Input token limit** 8,192
* **Output token limit** 16,384 (Gemini API serving limit)
"""
    page_html = f"<noscript><pre>{escape(model_markdown)}</pre></noscript>"
    requested = ["gemini-3.8-flash-tts", "gemini-3.8-flash-tts:batch"]
    fetched_urls = []

    limits = updater.discover_model_token_limits(
        requested, fetcher=lambda url: fetched_urls.append(url) or page_html
    )

    expected = {
        "context_window": 8192,
        "max_output_tokens": 16384,
        "source_url": (
            "https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash-tts"
        ),
    }
    assert limits == {model_id: expected for model_id in requested}
    assert fetched_urls == [expected["source_url"]]

    stale = {
        "context_window": 1_048_576,
        "max_output_tokens": 65_536,
        "extra": {"existing": "retained"},
    }
    assert updater.apply_model_token_limits(stale, limits[requested[0]]) is True
    assert stale["context_window"] == 8192
    assert stale["max_output_tokens"] == 16384
    assert stale["extra"]["existing"] == "retained"
    assert stale["extra"]["model_specs_source"] == expected["source_url"]


def test_google_model_token_limit_parser_rejects_mismatched_model_and_unknown_limits():
    page = """* Model code
* `gemini-3.8-flash`
* **Input token limit** 1,048,576
* **Output token limit** 65,536
"""
    assert updater.parse_model_token_limits(page, "gemini-3.7-flash") is None
    assert (
        updater.parse_model_token_limits(
            "* Model code\n* `gemini-3.8-flash`\nNo token limits listed.",
            "gemini-3.8-flash",
        )
        is None
    )
    assert updater.template_for("gemini-undocumented-preview")["max_output_tokens"] == 0


def test_google_model_metadata_parser_extracts_modalities_and_explicit_badges():
    page = """* Model code
* `gemini-2.5-flash-native-audio-preview-12-2025`
* **Inputs** Audio, video, text
* **Output** Audio and text
**Function calling**
{% badge type="not-supported" /%}
{% /section %}
**Structured outputs**
{% badge type="not-supported" /%}
{% /section %}
**Thinking**
{% badge type="not-supported" /%}
{% /section %}
"""
    metadata = updater.parse_model_metadata(
        page, "gemini-2.5-flash-native-audio-preview-12-2025"
    )

    assert metadata is not None
    assert metadata["input_modalities"] == ["text", "audio", "video"]
    assert metadata["output_modalities"] == ["text", "audio"]
    assert metadata["supports_audio_input"] is True
    assert metadata["supports_audio_output"] is True
    assert metadata["supports_function_calling"] is False
    assert metadata["supports_json_mode"] is False
    assert metadata["supports_reasoning"] is False


def test_gemini_4_hydrogen_metadata_matches_official_model_page():
    template = updater.template_for("gemini-4-hydrogen")
    page = """* Model code
* `gemini-4-hydrogen`
* **Inputs** Text, Image, Video, Audio, and PDF
* **Output** Text
"""
    metadata = updater.parse_model_metadata(page, "gemini-4-hydrogen")

    assert metadata is not None
    assert metadata["input_modalities"] == [
        "text",
        "image",
        "audio",
        "video",
        "file",
    ]
    assert template["supports_vision"] is True
    assert template["supports_reasoning"] is True
    # Level values come from the page's Thinking badge, not the template.
    assert template["thinking_level_values"] is None
    assert template["max_output_tokens"] == 65_536
    assert template["extra"]["long_decode_max_output_tokens"] == 1_048_576
