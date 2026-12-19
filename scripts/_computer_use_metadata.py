"""Source-backed Computer Use metadata shared by provider catalog updaters.

Keep provider/platform compatibility separate: a model's ability to perform
computer-use tasks does not imply that every API gateway exposes its tool
protocol.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.request import Request, urlopen

ANTHROPIC_COMPUTER_USE_SOURCE = (
    "https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool"
)
GOOGLE_COMPUTER_USE_SOURCE = (
    "https://ai.google.dev/gemini-api/docs/generate-content/computer-use"
)
VERTEX_COMPUTER_USE_SOURCE = (
    "https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/computer-use"
)
META_COMPUTER_USE_SOURCE = "https://dev.meta.ai/docs/computer-use"
META_MUSE_SPARK_11_SOURCE = (
    "https://ai.meta.com/blog/introducing-muse-spark-meta-model-api/"
)
META_COMPUTER_USE_MODELS = frozenset({"muse-spark-1.1", "muse-spark-1.3"})

# Standing defaults for callers that do not fetch the guide (today
# only the Vertex updater, which does not refresh its Computer Use
# data). The Google updater registers the lists parsed from the
# current guide and deprecations page instead (see
# register_computer_use_models).
GOOGLE_COMPUTER_USE_MODELS = frozenset(
    {
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.7-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3-flash-preview",
    }
)
GOOGLE_COMPUTER_USE_SHUTDOWNS = {
    "gemini-2.5-computer-use-preview-10-2025": "2026-07-28",
}

AMAZON_COMPUTER_USE_SOURCE = (
    "https://docs.aws.amazon.com/bedrock/latest/userguide/computer-use.md"
)


def parse_amazon_computer_use_models(markdown: str) -> dict[str, frozenset]:
    """Derive Bedrock's Computer Use model sets from the support table.

    The Bedrock Computer Use page's "Supported models and tool types"
    table lists, per model group, the accepted Anthropic-defined tool
    types and whether the client toolsets are supported. Models whose
    row offers the toolset form the toolset set; the beta tool versions
    form their own sets (a model can appear in both beta sets, in which
    case the newer one wins at lookup time, as before).
    """
    toolset: set[str] = set()
    models_20251124: set[str] = set()
    models_20250124: set[str] = set()
    for line in markdown.splitlines():
        line = line.strip()
        if not line.startswith("| Claude"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) < 4:
            raise ValueError("amazon computer use table row is malformed")
        model_ids = {
            _display_model_id(name) for name in _parse_display_name_list(cells[0])
        }
        tool_types = cells[1].replace("\\_", "_")
        if "computer_20251124" in tool_types:
            models_20251124 |= model_ids
        if "computer_20250124" in tool_types:
            models_20250124 |= model_ids
        if "computer_toolset_20260801" in cells[3].replace("\\_", "_"):
            toolset |= model_ids
        if not model_ids or (
            not (model_ids & models_20251124)
            and not (model_ids & models_20250124)
            and not (model_ids & toolset)
        ):
            raise ValueError("amazon computer use table row lists no tool type")
    if not toolset or not models_20251124 or not models_20250124:
        raise ValueError("amazon computer use page lists no supported models")
    return {
        "toolset": frozenset(toolset),
        "20251124": frozenset(models_20251124),
        "20250124": frozenset(models_20250124),
    }


def fetch_amazon_computer_use_models(fetcher=None) -> dict[str, frozenset]:
    """Fetch and parse the Bedrock Computer Use model sets."""
    fetch = fetcher or _fetch_text
    return parse_amazon_computer_use_models(fetch(AMAZON_COMPUTER_USE_SOURCE))


def _display_model_id(display_name: str) -> str:
    """Map a documented display name ("Claude Opus 4.8") to its model ID."""
    name = display_name.strip().removeprefix("Claude ")
    return "claude-" + name.lower().replace(" ", "-").replace(".", "-")


def _parse_display_name_list(cell: str) -> list[str]:
    names = []
    for part in re.split(r",|\band\b", cell):
        part = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", part).strip()
        if part:
            names.append(part if part.startswith("Claude") else "Claude " + part)
    return names


def parse_anthropic_computer_use_models(markdown: str) -> dict[str, frozenset]:
    """Derive the per-tool-version Claude model lists from the official page.

    Sources on the page: the Availability table's Claude API row (the
    computer_toolset_20260801 models), the Earlier tool versions table
    (computer_20251124 / computer_20250124), and the retirement note
    under that table (the 20250124 models still current on
    Anthropic-operated platforms).
    """
    availability = re.search(
        r"\| Available \| Claude API,.*?\|([^|]+)\|", markdown, re.DOTALL
    )
    if availability:
        toolset = frozenset(
            _display_model_id(name)
            for name in re.findall(r"\[Claude ([^\]]+)\]\(", availability.group(1))
        )
    else:
        # Current docs publish API-specific Available/Beta rows instead of a
        # single feature row. Only the Claude API's Messages API Available row
        # describes the current toolset; Beta entries use earlier versions.
        section = re.search(
            r"^## Availability\b(.*?)(?=^### Required beta headers\b|\Z)",
            markdown,
            re.MULTILINE | re.DOTALL,
        )
        api_section = (
            re.search(
                r"^#### Claude API\b(.*?)(?=^#### |^### |\Z)",
                section.group(1),
                re.MULTILINE | re.DOTALL,
            )
            if section is not None
            else None
        )
        available_row = (
            re.search(
                r"^\|\s*\[?Messages API[^|]*\|\s*Available\s*\|\s*(.*?)\s*\|$",
                api_section.group(1),
                re.MULTILINE,
            )
            if api_section is not None
            else None
        )
        if available_row is None:
            raise ValueError("computer use page lacks the Claude API availability row")
        toolset = frozenset(
            _display_model_id(name)
            for name in _parse_display_name_list(available_row.group(1))
        )
    versions: dict[str, frozenset] = {}
    for version in ("20251124", "20250124"):
        row = re.search(rf"\| `computer_{version}` \|[^|]*\|([^|]+)\|", markdown)
        if not row:
            raise ValueError(f"computer use page lacks the computer_{version} row")
        versions[version] = frozenset(
            _display_model_id(name) for name in _parse_display_name_list(row.group(1))
        )
    retired_note = re.search(
        r"(?m)^(Claude [^\n]+) are retired on \[?Anthropic-operated platforms",
        markdown,
    )
    if not retired_note:
        raise ValueError("computer use page lacks the retirement note")
    retired = frozenset(
        _display_model_id(name)
        for name in _parse_display_name_list(retired_note.group(1))
    )
    current = versions["20250124"] - retired
    if not toolset or not all(versions.values()) or not current:
        raise ValueError("computer use page yielded an empty model list")
    return {
        "toolset": toolset,
        "20251124": versions["20251124"],
        "20250124": versions["20250124"],
        "20250124_current": current,
    }


def _fetch_text(url: str) -> str:
    request = Request(url, headers={"User-Agent": "llmcapa-catalog-updater"})
    with urlopen(request, timeout=60) as response:
        return response.read().decode("utf-8", "replace")


def fetch_anthropic_computer_use_models(fetcher=None) -> dict[str, frozenset]:
    fetch = fetcher or _fetch_text
    return parse_anthropic_computer_use_models(
        fetch(ANTHROPIC_COMPUTER_USE_SOURCE + ".md")
    )


def parse_google_computer_use_models(markdown: str) -> frozenset:
    """Model IDs listed under the guide's "Model versions" heading."""
    section = re.search(
        r"## Model versions.*?You can use Computer Use with the following "
        r"models:(.*?)(?=\n## )",
        markdown,
        re.DOTALL,
    )
    if not section:
        raise ValueError("computer use guide lacks the Model versions list")
    models = frozenset(re.findall(r"\(`(gemini-[^`]+)`\)", section.group(1)))
    if not models:
        raise ValueError("computer use guide lists no models")
    return models


def parse_google_computer_use_shutdowns(markdown: str) -> dict[str, str]:
    """Computer Use shutdown dates from the official deprecations page."""
    shutdowns: dict[str, str] = {}
    for model_id, date_text in re.findall(
        r"\*\s*`(gemini-[^`]*computer-use[^`]*)`\s*\*\s*[^*]+\*\s*"
        r"([A-Z][a-z]+ \d{1,2}, \d{4})\s*\*",
        markdown,
    ):
        parsed_date = datetime.strptime(date_text, "%B %d, %Y").replace(
            tzinfo=timezone.utc
        )
        shutdowns[model_id] = parsed_date.strftime("%Y-%m-%d")
    if not shutdowns:
        raise ValueError("deprecations page lists no computer use shutdowns")
    return shutdowns


# Derived model lists registered by the updater that fetched them.
# Anthropic-platform lookups require registration (no standing copy is
# kept); Google lookups fall back to the standing defaults above for
# callers that do not fetch the guide.
_REGISTERED_ANTHROPIC_MODELS: dict[str, frozenset] | None = None
_REGISTERED_AMAZON_MODELS: dict[str, frozenset] | None = None
_REGISTERED_GOOGLE_MODELS: frozenset | None = None
_REGISTERED_GOOGLE_SHUTDOWNS: dict[str, str] | None = None


def register_computer_use_models(
    *,
    anthropic: dict[str, frozenset] | None = None,
    amazon: dict[str, frozenset] | None = None,
    google: frozenset | None = None,
    google_shutdowns: dict[str, str] | None = None,
) -> None:
    global _REGISTERED_ANTHROPIC_MODELS
    global _REGISTERED_AMAZON_MODELS
    global _REGISTERED_GOOGLE_MODELS
    global _REGISTERED_GOOGLE_SHUTDOWNS
    if anthropic is not None:
        _REGISTERED_ANTHROPIC_MODELS = anthropic
    if amazon is not None:
        _REGISTERED_AMAZON_MODELS = amazon
    if google is not None:
        _REGISTERED_GOOGLE_MODELS = google
    if google_shutdowns is not None:
        _REGISTERED_GOOGLE_SHUTDOWNS = google_shutdowns


def _amazon_models() -> dict[str, frozenset]:
    if _REGISTERED_AMAZON_MODELS is None:
        raise RuntimeError(
            "amazon computer use models are not registered; the updater "
            "must call fetch_amazon_computer_use_models() and "
            "register_computer_use_models() first"
        )
    return _REGISTERED_AMAZON_MODELS


def _anthropic_models() -> dict[str, frozenset]:
    if _REGISTERED_ANTHROPIC_MODELS is None:
        raise RuntimeError(
            "anthropic computer use models are not registered; the updater "
            "must call fetch_anthropic_computer_use_models() and "
            "register_computer_use_models() first"
        )
    return _REGISTERED_ANTHROPIC_MODELS


def google_computer_use_shutdowns() -> dict[str, str]:
    if _REGISTERED_GOOGLE_SHUTDOWNS is not None:
        return _REGISTERED_GOOGLE_SHUTDOWNS
    return GOOGLE_COMPUTER_USE_SHUTDOWNS


def _claude_model_id(model_id: str) -> str:
    """Normalize Anthropic and Bedrock-qualified IDs to Claude's canonical ID."""
    value = str(model_id).strip().lower()
    value = value.removeprefix("anthropic.").replace(".", "-")
    if not value.startswith("claude-"):
        return value
    match = re.match(
        r"^(claude-(?:fable|mythos|opus|sonnet|haiku)-\d+(?:-\d+)?)(?:-|$)",
        value,
    )
    return match.group(1) if match else value


def _computer_use_record(
    *,
    provider: str,
    model_id: str,
    api_type: str,
    tool_type: str,
    tool_version: str,
    status: str,
    source_url: str,
    requires_beta: bool = False,
    beta_header: str | None = None,
    environments: tuple[str, ...] = (),
    enable_zoom: bool = False,
) -> dict:
    return {
        "supported": True,
        "native": True,
        "provider": provider,
        "model": model_id,
        "api_type": api_type,
        "tool_type": tool_type,
        "tool_version": tool_version,
        "status": status,
        "environments": list(environments),
        "requires_beta": requires_beta,
        "enable_zoom": enable_zoom,
        "source_url": source_url,
        "checked_at": datetime.now(timezone.utc).date().isoformat(),
        **({"beta_header": beta_header} if beta_header else {}),
    }


def google_computer_use_capability(
    model_id: str, provider: str = "google"
) -> dict | None:
    """Return documented Gemini Computer Use metadata for a supported model."""
    models = (
        _REGISTERED_GOOGLE_MODELS
        if _REGISTERED_GOOGLE_MODELS is not None
        else GOOGLE_COMPUTER_USE_MODELS
    )
    if model_id not in models:
        return None
    source = (
        VERTEX_COMPUTER_USE_SOURCE
        if provider == "vertex-ai"
        else GOOGLE_COMPUTER_USE_SOURCE
    )
    return _computer_use_record(
        provider=provider,
        model_id=model_id,
        api_type="generate_content",
        tool_type="computer_use",
        tool_version="",
        status="preview",
        source_url=source,
        environments=("browser", "desktop", "mobile"),
    ) | {"tool_version": None}


def anthropic_computer_use_capability(
    model_id: str, platform: str = "anthropic"
) -> dict | None:
    """Return the documented Claude tool/version for a specific API platform.

    Anthropic API and Google Cloud support the current client toolset. Amazon
    Bedrock supports the current toolset for Fable/Mythos 5.2 and the earlier
    beta tool versions for its other documented model families.
    """
    canonical = _claude_model_id(model_id)
    if not canonical.startswith("claude-"):
        return None
    platform = platform.lower().replace("_", "-")
    if platform in {"anthropic", "vertex-ai", "google-cloud"}:
        if canonical in _anthropic_models()["toolset"]:
            return _computer_use_record(
                provider=platform,
                model_id=model_id,
                api_type="messages",
                tool_type="computer_toolset_20260801",
                tool_version="20260801",
                status="ga",
                source_url=ANTHROPIC_COMPUTER_USE_SOURCE,
                environments=("desktop",),
                enable_zoom=True,
            )

        if canonical in _anthropic_models()["20251124"]:
            version = "20251124"
            return _computer_use_record(
                provider=platform,
                model_id=model_id,
                api_type="messages",
                tool_type=f"computer_{version}",
                tool_version=version,
                status="beta",
                source_url=ANTHROPIC_COMPUTER_USE_SOURCE,
                requires_beta=True,
                beta_header="computer-use-2025-11-24",
                environments=("desktop",),
                enable_zoom=True,
            )
        if canonical in _anthropic_models()["20250124_current"] or (
            platform in {"vertex-ai", "google-cloud"}
            and canonical in _anthropic_models()["20250124"]
        ):
            version = "20250124"
            return _computer_use_record(
                provider=platform,
                model_id=model_id,
                api_type="messages",
                tool_type=f"computer_{version}",
                tool_version=version,
                status="beta",
                source_url=ANTHROPIC_COMPUTER_USE_SOURCE,
                requires_beta=True,
                beta_header="computer-use-2025-01-24",
                environments=("desktop",),
            )
        return None

    if platform in {"amazon", "amazon-bedrock"}:
        amazon_models = _amazon_models()
        # The Bedrock support table also lists computer_20251124 for the
        # toolset models, but the current toolset is the preferred
        # capability to advertise.
        if canonical in amazon_models["toolset"]:
            return _computer_use_record(
                provider="amazon",
                model_id=model_id,
                api_type="bedrock-runtime",
                tool_type="computer_toolset_20260801",
                tool_version="20260801",
                status="ga",
                source_url="https://docs.aws.amazon.com/bedrock/latest/userguide/computer-use.html",
                environments=("desktop",),
                enable_zoom=True,
            )
        if canonical in amazon_models["20251124"]:
            version = "20251124"
        elif canonical in amazon_models["20250124"]:
            version = "20250124"
        else:
            return None
        return _computer_use_record(
            provider="amazon",
            model_id=model_id,
            api_type="bedrock-runtime",
            tool_type=f"computer_{version}",
            tool_version=version,
            status="beta",
            source_url="https://docs.aws.amazon.com/bedrock/latest/userguide/computer-use.html",
            requires_beta=True,
            beta_header=f"computer-use-2025-{version[4:6]}-{version[6:8]}",
            environments=("desktop",),
            enable_zoom=version == "20251124",
        )

    if platform in {"azure-foundry", "microsoft-foundry"}:
        if canonical in _anthropic_models()["20251124"]:
            version = "20251124"
        elif canonical in _anthropic_models()["20250124_current"]:
            version = "20250124"
        else:
            return None
        return _computer_use_record(
            provider="azure-foundry",
            model_id=model_id,
            api_type="messages",
            tool_type=f"computer_{version}",
            tool_version=version,
            status="beta",
            source_url=ANTHROPIC_COMPUTER_USE_SOURCE,
            requires_beta=True,
            beta_header=f"computer-use-2025-{version[4:6]}-{version[6:8]}",
            environments=("desktop",),
            enable_zoom=version == "20251124",
        )
    return None


def meta_computer_use_capability(model_id: str) -> dict | None:
    """Return Meta's documented Muse Spark native Computer Use metadata."""
    if model_id not in META_COMPUTER_USE_MODELS:
        return None
    source = (
        META_MUSE_SPARK_11_SOURCE
        if model_id == "muse-spark-1.1"
        else META_COMPUTER_USE_SOURCE
    )
    return _computer_use_record(
        provider="meta",
        model_id=model_id,
        api_type="responses",
        tool_type="computer",
        tool_version="",
        status="documented",
        source_url=source,
        environments=("browser", "desktop"),
    ) | {"tool_version": None}
