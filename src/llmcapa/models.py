"""Capability data model for llmcapa."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from .specialized_capabilities import (
    DecisionCapability,
    DocumentCapability,
    EmbeddingCapability,
    RerankCapability,
    SpatialCapability,
)


class Feature(str, Enum):
    """Standard feature flags supported by LLM models."""

    LLMC_FEAT_VISION = "vision"
    LLMC_FEAT_FUNCTION_CALLING = "function_calling"
    LLMC_FEAT_JSON_MODE = "json_mode"
    LLMC_FEAT_STREAMING = "streaming"
    LLMC_FEAT_REASONING = "reasoning"
    LLMC_FEAT_CHAT_COMPLETION = "chat_completion"
    LLMC_FEAT_RESPONSES_API = "responses_api"
    LLMC_FEAT_INTERACTIONS_API = "interactions_api"
    LLMC_FEAT_REASONING_EFFORT = "reasoning_effort"
    LLMC_FEAT_REASONING_MODE = "reasoning_mode"
    LLMC_FEAT_TOOL_SEARCH = "tool_search"
    LLMC_FEAT_PROMPT_CACHE = "prompt_cache"
    LLMC_FEAT_SERVER_COMPACTION = "server_compaction"
    LLMC_FEAT_THINKING_BUDGET = "thinking_budget"
    LLMC_FEAT_THINKING_LEVEL = "thinking_level"
    LLMC_FEAT_MULTIMODAL = "multimodal"
    LLMC_FEAT_FIM = "fim"

    # Modalities (Input)
    LLMC_FEAT_TEXT_INPUT = "text_input"
    LLMC_FEAT_IMAGE_INPUT = "image_input"
    LLMC_FEAT_AUDIO_INPUT = "audio_input"
    LLMC_FEAT_VIDEO_INPUT = "video_input"

    # Modalities (Output)
    LLMC_FEAT_TEXT_OUTPUT = "text_output"
    LLMC_FEAT_IMAGE_OUTPUT = "image_output"
    LLMC_FEAT_AUDIO_OUTPUT = "audio_output"
    LLMC_FEAT_VIDEO_OUTPUT = "video_output"
    # Transport / API modes
    LLMC_FEAT_REALTIME = "realtime"
    LLMC_FEAT_FILE_INPUT = "file_input"
    LLMC_FEAT_SPEECH_INPUT = "speech_input"
    LLMC_FEAT_SPEECH_OUTPUT = "speech_output"
    LLMC_FEAT_SPEECH_GENERATION = "speech_generation"
    LLMC_FEAT_EMBEDDING_OUTPUT = "embedding_output"
    LLMC_FEAT_RERANK = "rerank"
    LLMC_FEAT_RERANK_OUTPUT = "rerank_output"
    LLMC_FEAT_DECISION_OUTPUT = "decision_output"


class ReasoningEffort(str, Enum):
    """Standard reasoning effort levels for models supporting reasoning_effort."""

    LLMC_EFFORT_NONE = "none"
    LLMC_EFFORT_MINIMAL = "minimal"
    LLMC_EFFORT_LOW = "low"
    LLMC_EFFORT_MEDIUM = "medium"
    LLMC_EFFORT_HIGH = "high"
    LLMC_EFFORT_XHIGH = "xhigh"
    LLMC_EFFORT_MAX = "max"


class ReasoningMode(str, Enum):
    """Reasoning execution modes exposed by supported Responses API models."""

    LLMC_MODE_STANDARD = "standard"
    LLMC_MODE_PRO = "pro"


@dataclass(frozen=True)
class RegionCapability:
    """Regional availability metadata for a model/API.

    ``locations`` contains direct endpoint locations (for example ``us-east-1``
    or ``us-central1``); ``scope`` identifies whether those identifiers are
    cloud regions, countries/territories, or another namespace. ``multi_regions``
    records multi-region endpoints such as Google ``us`` and ``eu``. Bedrock
    cross-Region profile source locations are kept separately from direct
    availability in ``geographic_inference_regions`` and
    ``global_inference_regions``.
    """

    locations: tuple[str, ...] = ()
    scope: str = "cloud_region"
    multi_regions: tuple[str, ...] = ()
    global_endpoint: bool | None = None
    geographic_inference_regions: tuple[str, ...] = ()
    global_inference_regions: tuple[str, ...] = ()
    inference_profiles: tuple[str, ...] = ()
    source_url: str | None = None
    checked_at: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RegionCapability:
        """Create regional metadata while retaining provider extensions."""
        values: dict[str, Any] = {}
        known = {f for f in cls.__dataclass_fields__ if f != "extra"}  # type: ignore[attr-defined]
        extra: dict[str, Any] = dict(data.get("extra") or {})
        for key, value in data.items():
            if key == "extra":
                continue
            if key in known:
                values[key] = value
            else:
                extra[key] = value
        locations = values.get("locations") or ()
        multi_regions = values.get("multi_regions") or ()
        geographic_regions = values.get("geographic_inference_regions") or ()
        global_regions = values.get("global_inference_regions") or ()
        profiles = values.get("inference_profiles") or ()
        for key, value in (
            ("locations", locations),
            ("multi_regions", multi_regions),
            ("geographic_inference_regions", geographic_regions),
            ("global_inference_regions", global_regions),
            ("inference_profiles", profiles),
        ):
            values[key] = (value,) if isinstance(value, str) else tuple(value)
        values["scope"] = values.get("scope") or "cloud_region"
        values["extra"] = extra
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return regional metadata as JSON-compatible data."""
        result = asdict(self)
        for key in (
            "locations",
            "multi_regions",
            "geographic_inference_regions",
            "global_inference_regions",
            "inference_profiles",
        ):
            result[key] = list(getattr(self, key))
        extra = result.pop("extra", {})
        result.update(extra)
        for key in (
            "locations",
            "multi_regions",
            "geographic_inference_regions",
            "global_inference_regions",
            "inference_profiles",
        ):
            if not getattr(self, key):
                result.pop(key, None)
        if self.global_endpoint is None:
            result.pop("global_endpoint", None)
        if self.scope == "cloud_region":
            result.pop("scope", None)
        if self.source_url is None:
            result.pop("source_url", None)
        if self.checked_at is None:
            result.pop("checked_at", None)
        return result


@dataclass(frozen=True)
class ResponsesApiCapability:
    """Feature-level support for a provider's Responses API implementation.

    ``None`` means that support for a feature has not been verified. This
    object supplements the legacy :attr:`Capability.supports_responses_api`
    endpoint flag; it does not imply support for the Responses API by itself.
    """

    previous_response_id: bool | None = None
    conversation_state: bool | None = None
    streaming: bool | None = None
    function_calling: bool | None = None
    structured_outputs: bool | None = None
    built_in_tools: tuple[str, ...] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ResponsesApiCapability:
        """Create feature-level Responses API metadata from JSON data."""
        values = dict(data)
        known = {field for field in cls.__dataclass_fields__ if field != "extra"}  # type: ignore[attr-defined]
        extra = dict(values.get("extra") or {})
        for key in tuple(values):
            if key != "extra" and key not in known:
                extra[key] = values.pop(key)
        values["extra"] = extra
        tools = values.get("built_in_tools")
        if tools is not None:
            values["built_in_tools"] = tuple(tools)
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return Responses API metadata in JSON-compatible form."""
        result = asdict(self)
        if self.built_in_tools is not None:
            result["built_in_tools"] = list(self.built_in_tools)
        return result


@dataclass(frozen=True)
class ToolSearchCapability:
    """How a provider's deferred tool loading ("tool search") works.

    The flat :attr:`Capability.supports_tool_search` flag records whether
    the model supports deferred tool loading at all. This object records
    how the provider's mechanism works, because the implementations
    differ: what is kept out of the model's context (``deferred_scope``:
    the whole tool ``"definition"``, or only its parameter ``"schema"``
    while the name and description stay visible), where the search runs
    (``execution``: ``"server"`` and/or ``"client"``), which API surface
    offers the feature (``api_surfaces``, for example ``"responses"``,
    ``"messages"`` or ``"interactions"``), and any named search
    ``variants`` the provider offers. ``None`` means that detail has not
    been verified. This object supplements the flat flag; it does not
    imply support by itself.
    """

    execution: tuple[str, ...] | None = None
    deferred_scope: str | None = None
    api_surfaces: tuple[str, ...] | None = None
    variants: tuple[str, ...] | None = None
    status: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ToolSearchCapability:
        """Create tool search metadata from JSON data."""
        values = dict(data)
        known = {field for field in cls.__dataclass_fields__ if field != "extra"}  # type: ignore[attr-defined]
        extra = dict(values.get("extra") or {})
        for key in tuple(values):
            if key != "extra" and key not in known:
                extra[key] = values.pop(key)
        values["extra"] = extra
        for key in ("execution", "api_surfaces", "variants"):
            items = values.get(key)
            if items is not None:
                values[key] = tuple(items)
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return tool search metadata in JSON-compatible form."""
        result = asdict(self)
        for key in ("execution", "api_surfaces", "variants"):
            if result.get(key) is not None:
                result[key] = list(result[key])
        return result


@dataclass(frozen=True)
class PromptCacheCapability:
    """Prompt caching support and limits for a model.

    ``explicit`` records whether the caller can place cache checkpoints
    itself; ``implicit`` whether the platform reuses prompt prefixes
    automatically without any control in the request. ``None`` means
    that point has not been verified. The remaining fields describe the
    explicit form: the minimum prompt size per checkpoint
    (``min_tokens``), how many checkpoints one request may write
    (``max_checkpoints``), the supported ``ttls`` (for example ``"5m"``,
    ``"1h"`` or ``"30m"``), and the request ``fields`` that accept a
    checkpoint. ``explicit_apis`` / ``implicit_apis`` are set when
    support is stated per API rather than per endpoint, and
    ``endpoints`` carries the same detail per serving endpoint (for
    example ``"bedrock-runtime"``) when the source states it per
    endpoint. This object supplements the flat
    :attr:`Capability.supports_prompt_cache` flag; it does not imply
    support by itself.
    """

    explicit: bool | None = None
    implicit: bool | None = None
    min_tokens: int | None = None
    max_checkpoints: int | None = None
    ttls: tuple[str, ...] | None = None
    fields: tuple[str, ...] | None = None
    explicit_apis: tuple[str, ...] | None = None
    implicit_apis: tuple[str, ...] | None = None
    endpoints: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PromptCacheCapability:
        """Create prompt cache metadata from JSON data."""
        values = dict(data)
        known = {field for field in cls.__dataclass_fields__ if field != "extra"}  # type: ignore[attr-defined]
        extra = dict(values.get("extra") or {})
        for key in tuple(values):
            if key != "extra" and key not in known:
                extra[key] = values.pop(key)
        values["extra"] = extra
        for key in ("ttls", "fields", "explicit_apis", "implicit_apis"):
            items = values.get(key)
            if items is not None:
                values[key] = tuple(items)
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return prompt cache metadata in JSON-compatible form."""
        result = asdict(self)
        for key in ("ttls", "fields", "explicit_apis", "implicit_apis"):
            if result.get(key) is not None:
                result[key] = list(result[key])
        return result


@dataclass(frozen=True)
class InvokeFormatCapability:
    """The native request/response body format of a model's Invoke API.

    Multi-surface providers expose one model through several APIs whose
    bodies differ. ``format`` names the body format the Invoke-style API
    expects (for example ``"anthropic_messages"``, ``"nova_messages"``
    or ``"llama_prompt"``). ``system`` says how a system prompt is
    passed: ``"field"`` for a dedicated top-level field, ``"role"`` for
    a system-role message, ``"prompt"`` when it can only be embedded in
    the prompt text, or ``None`` when unverified. ``tools`` records
    whether the format has a dedicated tools field; ``None`` means
    unverified. This describes the Invoke body only; it says nothing
    about which API surfaces a model offers (see
    :attr:`Capability.api_surfaces`).
    """

    format: str | None = None
    system: str | None = None
    tools: bool | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> InvokeFormatCapability:
        """Create invoke format metadata from JSON data."""
        values = dict(data)
        known = {field for field in cls.__dataclass_fields__ if field != "extra"}  # type: ignore[attr-defined]
        extra = dict(values.get("extra") or {})
        for key in tuple(values):
            if key != "extra" and key not in known:
                extra[key] = values.pop(key)
        values["extra"] = extra
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return invoke format metadata in JSON-compatible form."""
        return asdict(self)


@dataclass(frozen=True)
class ReasoningDetailCapability:
    """How a model's reasoning is controlled, beyond the flat flags.

    ``forms`` lists the documented control forms: ``"budget"`` (a token
    budget enables thinking), ``"adaptive"`` (the model decides depth,
    steered by effort), and ``"effort"`` (an effort level is the only
    control). ``surfaces`` lists the APIs on which the control is
    documented. ``can_disable`` says whether thinking can be turned off
    entirely; ``default_on`` whether it runs when the request does not
    mention thinking; ``budget_deprecated`` marks a budget form that the
    provider still accepts but has deprecated; ``effort_default`` is the
    documented default effort level. ``None`` fields are unverified.
    """

    forms: list[str] = field(default_factory=list)
    surfaces: list[str] = field(default_factory=list)
    can_disable: bool | None = None
    default_on: bool | None = None
    budget_deprecated: bool | None = None
    effort_default: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ReasoningDetailCapability:
        """Create reasoning detail metadata from JSON data."""
        values = dict(data)
        known = {field for field in cls.__dataclass_fields__ if field != "extra"}  # type: ignore[attr-defined]
        extra = dict(values.get("extra") or {})
        for key in tuple(values):
            if key != "extra" and key not in known:
                extra[key] = values.pop(key)
        values["extra"] = extra
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return reasoning detail metadata in JSON-compatible form."""
        return asdict(self)


@dataclass(frozen=True)
class ComputerUseCapability:
    """Normalized Computer Use / CUA capability information."""

    supported: bool
    native: bool
    provider: str = ""
    model: str = ""
    api_type: str | None = None
    tool_type: str | None = None
    tool_version: str | None = None
    status: str = "unknown"
    environments: frozenset[str] = field(default_factory=frozenset)
    actions: frozenset[str] = field(default_factory=frozenset)
    requires_beta: bool = False
    beta_header: str | None = None
    enable_zoom: bool = False
    source_url: str | None = None
    checked_at: str | None = None

    def is_compatible_with(self, other: ComputerUseCapability) -> bool:
        """Return whether *other* can replace this Computer Use capability.

        Computer Use is provider/API-specific. A generic ``supported`` flag is
        therefore insufficient for replacement checks; records from different
        providers are never assumed to share a request protocol.
        """
        if not self.supported or not other.supported:
            return False
        if self.native != other.native:
            return False
        source_provider = self.provider.strip().lower()
        target_provider = other.provider.strip().lower()
        if source_provider != target_provider and (source_provider or target_provider):
            return False
        if self.api_type != other.api_type:
            return False
        # ``tool_type`` identifies the action/schema family. ``tool_version``
        # is metadata and must not be used as a compatibility gate: a newer
        # version may add actions while retaining the required action subset.
        if self.tool_type != other.tool_type:
            return False
        if (
            self.requires_beta or other.requires_beta
        ) and self.beta_header != other.beta_header:
            return False
        if not self.environments.issubset(other.environments):
            return False
        return self.actions.issubset(other.actions)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ComputerUseCapability:
        """Create a capability from JSON-compatible data."""
        values = dict(data)
        for key in ("environments", "actions"):
            value = values.get(key)
            values[key] = frozenset(value or ())
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation."""
        result = asdict(self)
        result["environments"] = sorted(self.environments)
        result["actions"] = sorted(self.actions)
        return result


@dataclass(frozen=True)
class ImageAnalysisCapability:
    """Detailed image-analysis capabilities for an image-capable model."""

    embedding: bool | None = None
    classification: bool | None = None
    object_detection: bool | None = None
    segmentation: bool | None = None
    captioning: bool | None = None
    ocr: bool | None = None


@dataclass(frozen=True)
class ImageEndpointCapability:
    """Image capabilities exposed by individual API endpoints."""

    image_api_generations: bool | None = None
    image_api_edits: bool | None = None
    responses_image_tool: bool | None = None
    chat_completions: bool | None = None
    batch: bool | None = None
    # Responses image generation is a tool used by a supported mainline
    # model; the image model is not normally the top-level Responses model.
    responses_mainline_model_required: bool | None = None
    responses_action_values: tuple[str, ...] = ()
    responses_multi_turn: bool | None = None
    responses_image_context: bool | None = None
    # Provider-specific endpoint extensions are preserved without expanding
    # the common schema for every provider.
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ImageEndpointCapability:
        """Create endpoint capability metadata from JSON-compatible data."""
        known = {f for f in cls.__dataclass_fields__ if f != "extra"}  # type: ignore[attr-defined]
        values: dict[str, Any] = {}
        extra: dict[str, Any] = dict(data.get("extra") or {})
        for key, value in data.items():
            if key == "extra":
                continue
            if key in known:
                values[key] = value
            else:
                extra[key] = value
        values["responses_action_values"] = tuple(
            values.get("responses_action_values") or ()
        )
        values["extra"] = extra
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation."""
        result = asdict(self)
        result["responses_action_values"] = list(self.responses_action_values)
        extra = result.pop("extra", {})
        result.update(extra)
        return result


@dataclass(frozen=True)
class AudioEndpointCapability:
    """Audio operations exposed by individual API endpoints."""

    transcription: bool | None = None
    translation: bool | None = None
    speech_generation: bool | None = None
    speech_understanding: bool | None = None
    realtime: bool | None = None
    chat_completions: bool | None = None
    responses_api: bool | None = None
    batch: bool | None = None
    streaming: bool | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AudioEndpointCapability:
        """Create endpoint metadata while preserving provider extensions."""
        known = {f for f in cls.__dataclass_fields__ if f != "extra"}  # type: ignore[attr-defined]
        values: dict[str, Any] = {}
        extra: dict[str, Any] = dict(data.get("extra") or {})
        for key, value in data.items():
            if key == "extra":
                continue
            if key in known:
                values[key] = value
            else:
                extra[key] = value
        values["extra"] = extra
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return endpoint metadata as JSON-compatible data."""
        result = asdict(self)
        extra = result.pop("extra", {})
        result.update(extra)
        return result


@dataclass(frozen=True)
class AudioCapability:
    """Detailed audio input, output, speech, and realtime metadata."""

    # Operations
    transcription: bool | None = None
    translation: bool | None = None
    speech_generation: bool | None = None
    speech_understanding: bool | None = None
    diarization: bool | None = None
    timestamps: bool | None = None
    word_timestamps: bool | None = None
    punctuation: bool | None = None
    voice_cloning: bool | None = None
    music_generation: bool | None = None
    sound_effect_generation: bool | None = None

    # Input
    accepts_audio_input: bool | None = None
    accepts_audio_url: bool | None = None
    accepts_file_id: bool | None = None
    accepts_data_url: bool | None = None
    input_formats: tuple[str, ...] = ()
    input_mime_types: tuple[str, ...] = ()
    max_input_bytes: int | None = None
    max_duration_seconds: float | None = None
    sample_rates_hz: tuple[int, ...] = ()
    channels: int | None = None
    language_values: tuple[str, ...] = ()
    speaker_count_max: int | None = None

    # Output / speech synthesis
    output_formats: tuple[str, ...] = ()
    output_mime_types: tuple[str, ...] = ()
    response_formats: tuple[str, ...] = ()
    output_sample_rates_hz: tuple[int, ...] = ()
    output_channels: int | None = None
    max_output_duration_seconds: float | None = None
    voice_values: tuple[str, ...] = ()
    voice_id_values: tuple[str, ...] = ()
    speed_min: float | None = None
    speed_max: float | None = None
    speed_default: float | None = None
    pitch_min: float | None = None
    pitch_max: float | None = None
    style_values: tuple[str, ...] = ()

    # Transport and provenance
    supports_streaming: bool | None = None
    supports_realtime: bool | None = None
    source_url: str | None = None
    checked_at: str | None = None
    status: str = "documented"
    endpoints: AudioEndpointCapability | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AudioCapability:
        """Create audio metadata from JSON-compatible data."""
        values = dict(data)
        for key in (
            "input_formats",
            "input_mime_types",
            "sample_rates_hz",
            "language_values",
            "output_formats",
            "output_mime_types",
            "response_formats",
            "output_sample_rates_hz",
            "voice_values",
            "voice_id_values",
            "style_values",
        ):
            values[key] = tuple(values.get(key) or ())
        endpoints = values.get("endpoints")
        if endpoints is not None and not isinstance(endpoints, AudioEndpointCapability):
            values["endpoints"] = AudioEndpointCapability.from_dict(endpoints)
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return audio metadata as JSON-compatible data."""
        result = asdict(self)
        for key in (
            "input_formats",
            "input_mime_types",
            "sample_rates_hz",
            "language_values",
            "output_formats",
            "output_mime_types",
            "response_formats",
            "output_sample_rates_hz",
            "voice_values",
            "voice_id_values",
            "style_values",
        ):
            result[key] = list(getattr(self, key))
        if self.endpoints is not None:
            result["endpoints"] = self.endpoints.to_dict()
        return result


@dataclass(frozen=True)
class VideoEndpointCapability:
    """Video operations exposed by individual API endpoints."""

    generation: bool | None = None
    understanding: bool | None = None
    editing: bool | None = None
    interpolation: bool | None = None
    extension: bool | None = None
    upscaling: bool | None = None
    lipsync: bool | None = None
    realtime: bool | None = None
    streaming: bool | None = None
    batch: bool | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> VideoEndpointCapability:
        """Create endpoint metadata while preserving provider extensions."""
        known = {f for f in cls.__dataclass_fields__ if f != "extra"}  # type: ignore[attr-defined]
        values: dict[str, Any] = {}
        extra: dict[str, Any] = dict(data.get("extra") or {})
        for key, value in data.items():
            if key == "extra":
                continue
            if key in known:
                values[key] = value
            else:
                extra[key] = value
        values["extra"] = extra
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return endpoint metadata as JSON-compatible data."""
        result = asdict(self)
        extra = result.pop("extra", {})
        result.update(extra)
        return result


@dataclass(frozen=True)
class VideoCapability:
    """Detailed video input, output, generation, and editing metadata."""

    # Operations
    generation: bool | None = None
    understanding: bool | None = None
    editing: bool | None = None
    interpolation: bool | None = None
    extension: bool | None = None
    upscaling: bool | None = None
    lipsync: bool | None = None
    avatar: bool | None = None
    text_to_video: bool | None = None
    image_to_video: bool | None = None
    video_to_video: bool | None = None

    # Input
    accepts_video_input: bool | None = None
    accepts_video_url: bool | None = None
    accepts_file_id: bool | None = None
    accepts_image_reference: bool | None = None
    input_formats: tuple[str, ...] = ()
    input_mime_types: tuple[str, ...] = ()
    max_input_bytes: int | None = None
    max_input_duration_seconds: float | None = None
    max_input_width: int | None = None
    max_input_height: int | None = None
    max_input_fps: float | None = None
    max_input_frames: int | None = None
    max_reference_images: int | None = None
    max_reference_videos: int | None = None
    input_has_audio: bool | None = None

    # Output and generation
    output_formats: tuple[str, ...] = ()
    output_mime_types: tuple[str, ...] = ()
    codecs: tuple[str, ...] = ()
    response_formats: tuple[str, ...] = ()
    max_output_duration_seconds: float | None = None
    duration_values_seconds: tuple[float, ...] = ()
    resolution_values: tuple[str, ...] = ()
    aspect_ratio_values: tuple[str, ...] = ()
    fps_values: tuple[float, ...] = ()
    output_has_audio: bool | None = None
    audio_languages: tuple[str, ...] = ()

    # Controls and transport
    prompt_max_chars: int | None = None
    negative_prompt: bool | None = None
    supports_streaming: bool | None = None
    supports_realtime: bool | None = None
    source_url: str | None = None
    checked_at: str | None = None
    status: str = "documented"
    endpoints: VideoEndpointCapability | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> VideoCapability:
        """Create video metadata from JSON-compatible data."""
        values = dict(data)
        for key in (
            "input_formats",
            "input_mime_types",
            "output_formats",
            "output_mime_types",
            "codecs",
            "response_formats",
            "duration_values_seconds",
            "resolution_values",
            "aspect_ratio_values",
            "fps_values",
            "audio_languages",
        ):
            values[key] = tuple(values.get(key) or ())
        endpoints = values.get("endpoints")
        if endpoints is not None and not isinstance(endpoints, VideoEndpointCapability):
            values["endpoints"] = VideoEndpointCapability.from_dict(endpoints)
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return video metadata as JSON-compatible data."""
        result = asdict(self)
        for key in (
            "input_formats",
            "input_mime_types",
            "output_formats",
            "output_mime_types",
            "codecs",
            "response_formats",
            "duration_values_seconds",
            "resolution_values",
            "aspect_ratio_values",
            "fps_values",
            "audio_languages",
        ):
            result[key] = list(getattr(self, key))
        if self.endpoints is not None:
            result["endpoints"] = self.endpoints.to_dict()
        return result


@dataclass(frozen=True)
class ImageCapability:
    """Provider-specific image generation, editing, and analysis metadata."""

    analysis: ImageAnalysisCapability | None = None

    # Basic image operations
    generation: bool | None = None
    editing: bool | None = None
    inpainting: bool | None = None
    outpainting: bool | None = None
    image_variation: bool | None = None

    # Inputs
    accepts_text_prompt: bool | None = None
    accepts_image_input: bool | None = None
    accepts_file_id: bool | None = None
    accepts_image_url: bool | None = None
    accepts_data_url: bool | None = None
    max_input_images: int | None = None
    input_formats: tuple[str, ...] = ()
    input_mime_types: tuple[str, ...] = ()
    max_input_bytes: int | None = None
    max_input_payload_bytes: int | None = None
    max_input_file_bytes: int | None = None
    max_input_width: int | None = None
    max_input_height: int | None = None
    max_input_pixels: int | None = None
    input_fidelity_values: tuple[str, ...] = ()

    # Outputs and generation count
    output_formats: tuple[str, ...] = ()
    response_formats: tuple[str, ...] = ()
    max_outputs: int | None = None
    supports_transparent_background: bool | None = None
    background_values: tuple[str, ...] = ()

    # Quality and provider-specific generation controls
    quality_values: tuple[str, ...] = ()
    reasoning_strength_values: tuple[str, ...] = ()

    # Size
    supports_arbitrary_size: bool | None = None
    supported_sizes: tuple[str, ...] = ()
    supported_aspect_ratios: tuple[str, ...] = ()
    size_divisible_by: int | None = None
    min_width: int | None = None
    max_width: int | None = None
    min_height: int | None = None
    max_height: int | None = None
    min_aspect_ratio: float | None = None
    max_aspect_ratio: float | None = None

    # Streaming and prompt limits
    supports_streaming: bool | None = None
    partial_images_min: int | None = None
    partial_images_max: int | None = None
    prompt_max_chars: int | None = None

    # Provenance and lifecycle
    source_url: str | None = None
    checked_at: str | None = None
    status: str = "documented"
    endpoints: ImageEndpointCapability | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ImageCapability:
        """Create an image capability from JSON-compatible data."""
        values = dict(data)
        for key in (
            "input_formats",
            "input_mime_types",
            "input_fidelity_values",
            "output_formats",
            "response_formats",
            "background_values",
            "quality_values",
            "reasoning_strength_values",
            "supported_sizes",
            "supported_aspect_ratios",
        ):
            values[key] = tuple(values.get(key) or ())

        analysis = values.get("analysis")
        if analysis is not None and not isinstance(analysis, ImageAnalysisCapability):
            values["analysis"] = ImageAnalysisCapability(**analysis)

        endpoints = values.get("endpoints")
        if endpoints is not None and not isinstance(endpoints, ImageEndpointCapability):
            values["endpoints"] = ImageEndpointCapability.from_dict(endpoints)

        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation."""
        result = asdict(self)
        for key in (
            "input_formats",
            "input_mime_types",
            "input_fidelity_values",
            "output_formats",
            "response_formats",
            "background_values",
            "quality_values",
            "reasoning_strength_values",
            "supported_sizes",
            "supported_aspect_ratios",
        ):
            result[key] = list(getattr(self, key))
        if self.endpoints is not None:
            result["endpoints"] = self.endpoints.to_dict()
        return result


_INHERITABLE_CAPABILITY_FIELDS = (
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
    "supports_google_api",
    "supports_fim",
    "supports_realtime",
    "supports_json_schema",
    "supports_thinking_level",
    "supports_tool_search",
    "supports_reasoning_mode",
    "supports_interactions_api",
    "supports_server_compaction",
    "server_compaction_forms",
    "supports_prompt_cache",
    "prompt_cache",
    "supports_invoke",
    "api_surfaces",
    "invoke_format",
    "reasoning_detail",
    "reasoning_effort_values",
    "thinking_budget_values",
    "thinking_level_values",
    "thinking_control",
    "reasoning_mode_values",
    "computer_use",
    "image",
    "audio",
    "video",
    "document",
    "embedding",
    "rerank",
    "spatial",
    "decision",
    "responses_api",
    "tool_search",
)


@dataclass(frozen=True)
class Capability:
    """Capability information of a single LLM model."""

    provider: str
    model_id: str
    display_name: str = ""
    context_window: int = 0
    max_output_tokens: int = 0
    input_modalities: list[str] = field(default_factory=lambda: ["text"])
    output_modalities: list[str] = field(default_factory=lambda: ["text"])
    supports_function_calling: bool = False
    # ``None`` means that the capability is unknown. JSON object mode and
    # JSON Schema support are intentionally tracked independently.
    supports_json_mode: bool | None = None
    supports_streaming: bool = True
    supports_vision: bool = False
    supports_reasoning: bool = False
    supports_chat_completion: bool = True
    supports_responses_api: bool = False
    supports_reasoning_effort: bool = False
    supports_thinking_budget: bool = False
    supports_anthropic_api: bool = False
    supports_google_api: bool = False
    supports_fim: bool = False
    license_type: str = "unknown"
    tokenizer_name: str = ""
    knowledge_cutoff: str | None = None
    pricing: dict[str, Any] | None = None
    deprecated: bool = False
    aliases: list[str] = field(default_factory=list)
    reasoning_effort_values: list[str] | None = None
    thinking_budget_values: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    # Kept at the end to preserve positional-constructor compatibility.
    supports_realtime: bool = False
    # Appended after all existing fields for positional compatibility.
    computer_use: ComputerUseCapability | None = None
    # Appended after all existing fields for positional compatibility.
    supports_json_schema: bool | None = None
    # Appended fields preserve positional-constructor compatibility.
    supports_thinking_level: bool = False
    thinking_level_values: list[str] | None = None
    thinking_control: dict[str, Any] | None = None
    # Appended after all existing fields for positional-constructor compatibility.
    image: ImageCapability | None = None
    # Appended after all existing fields for positional-constructor compatibility.
    audio: AudioCapability | None = None
    # Appended after all existing fields for positional-constructor compatibility.
    video: VideoCapability | None = None
    # Appended after all existing fields for positional-constructor compatibility.
    document: DocumentCapability | None = None
    embedding: EmbeddingCapability | None = None
    rerank: RerankCapability | None = None
    spatial: SpatialCapability | None = None
    # Appended after all existing fields for positional compatibility.
    decision: DecisionCapability | None = None
    # Appended after all existing fields for positional compatibility.
    supports_tool_search: bool | None = None
    supports_reasoning_mode: bool | None = None
    reasoning_mode_values: list[str] | None = None
    # Appended after all existing fields for positional compatibility.
    responses_api: ResponsesApiCapability | None = None
    # Appended after all existing fields for positional compatibility.
    regions: RegionCapability | None = None
    # Appended after all existing fields for positional compatibility.
    tool_search: ToolSearchCapability | None = None
    # Appended after all existing fields for positional compatibility.
    supports_interactions_api: bool | None = None
    # Appended after all existing fields for positional compatibility.
    # Server-side conversation compaction (the provider summarizes the
    # history on its side). ``None`` means unknown. The forms list names
    # the invocation forms: "threshold" (fires automatically inside a
    # normal request at a configured token threshold) and "on_demand"
    # (the application calls it explicitly).
    supports_server_compaction: bool | None = None
    server_compaction_forms: list[str] | None = None
    # Appended after all existing fields for positional compatibility.
    supports_prompt_cache: bool | None = None
    prompt_cache: PromptCacheCapability | None = None
    # Appended after all existing fields for positional compatibility.
    # Per-endpoint API availability, keyed by endpoint name (for
    # example "bedrock-runtime"), each value mapping an API name
    # ("invoke", "converse", "messages", "responses",
    # "chat_completions") to whether that endpoint offers it.
    supports_invoke: bool | None = None
    api_surfaces: dict[str, Any] | None = None
    invoke_format: InvokeFormatCapability | None = None
    reasoning_detail: ReasoningDetailCapability | None = None
    # Tracks fields omitted or explicitly unknown in source data. It is used
    # only by same-provider derived-model inheritance and is not public data.
    _missing_capability_fields: frozenset[str] = field(
        default_factory=frozenset, repr=False, compare=False
    )

    def supports(self, feature: Feature | str) -> bool | None:
        """Return True if the model supports the given feature.

        Accepts short names such as "vision", "json_mode",
        "function_calling", "json_schema", "streaming", "reasoning",
        "chat_completion", "responses_api", "interactions_api", "multimodal",
        "reasoning_effort", "reasoning_mode", "tool_search", "server_compaction",
        "prompt_cache",
        "thinking_budget", "fim",
        or a modality such as "image", "audio", "video", "embedding",
        "rerank", or "decision".

        Also accepts `Feature` enum members (e.g., `Feature.LLMC_FEATURE_VISION`).
        """
        feature_str = feature.value if isinstance(feature, Feature) else feature

        # Use a private cache dictionary to avoid re-evaluating the same feature check.
        # Since Capability is frozen, its state does not change.
        if not hasattr(self, "_supports_cache"):
            # Use object.__setattr__ because the dataclass is frozen=True
            object.__setattr__(self, "_supports_cache", {})

        cache = self._supports_cache
        if feature_str in cache:
            return cache[feature_str]

        res = self._eval_supports(feature_str)
        cache[feature_str] = res
        return res

    def _eval_supports(self, feature: str) -> bool | None:
        if feature == "computer_use":
            return bool(self.computer_use and self.computer_use.supported)
        attr = f"supports_{feature}"
        if hasattr(self, attr):
            value = getattr(self, attr)
            return value if value is None or isinstance(value, bool) else bool(value)
        if feature == "speech_generation":
            # Speech synthesis is recorded two ways across catalogs:
            # a dedicated "speech" output modality, or the generic
            # "audio" output modality with the detail in cap.audio.
            # Accept both so speech models are findable either way;
            # the meaning of "audio_output" itself is unchanged.
            if "speech" in self.output_modalities:
                return True
            # The audio block only counts for models that actually
            # output audio: a text-output model can carry an
            # inherited block (a transcription variant of a realtime
            # model, say) without being able to speak.
            if "audio" not in self.output_modalities:
                return False
            if self.audio is not None and self.audio.speech_generation is not None:
                return self.audio.speech_generation
            return None
        if feature == "file_input":
            # PDF and other document subtypes are file inputs.
            return "file" in self.input_modalities or "pdf" in self.input_modalities
        if feature == "embedding_output":
            return (
                "embedding" in self.output_modalities
                or "embeddings" in self.output_modalities
            )
        if feature.endswith("_input"):
            return feature[:-6] in self.input_modalities
        if feature.endswith("_output"):
            return feature[:-7] in self.output_modalities
        if feature == "multimodal":
            return len(self.input_modalities) > 1 or len(self.output_modalities) > 1
        if feature in self.input_modalities:
            return True
        if feature in self.output_modalities:
            return True
        return bool(self.extra.get(attr) or self.extra.get(feature))

    def features(self) -> list[str]:
        """Return a sorted list of all standard and custom features supported by this model."""
        standard_features = [
            "vision",
            "function_calling",
            "json_mode",
            "json_schema",
            "streaming",
            "reasoning",
            "chat_completion",
            "responses_api",
            "interactions_api",
            "reasoning_effort",
            "reasoning_mode",
            "tool_search",
            "server_compaction",
            "prompt_cache",
            "thinking_budget",
            "thinking_level",
            "fim",
            "realtime",
            "file_input",
            "speech_input",
            "speech_output",
            "speech_generation",
            "embedding_output",
            "computer_use",
        ]
        # Gather input/output modalities
        for mod in self.input_modalities:
            standard_features.append(f"{mod}_input")
            standard_features.append(mod)
        for mod in self.output_modalities:
            standard_features.append(f"{mod}_output")
            standard_features.append(mod)
        if self.supports("multimodal"):
            standard_features.append("multimodal")

        # Gather custom features from extra
        for key in self.extra:
            if key.startswith("supports_"):
                standard_features.append(key[9:])
            else:
                standard_features.append(key)

        # Filter unique and supported features
        supported = set()
        for f in standard_features:
            if self.supports(f) is True:
                supported.add(f)
        return sorted(supported)

    def estimate_tokens(self, text: str) -> int:
        """Estimate the number of tokens for the given text.

        If `tiktoken` is installed and the model uses an OpenAI tokenizer (e.g., `o200k_base`,
        `cl100k_base`), it will dynamically import `tiktoken` and return the exact token count.
        Otherwise, it falls back to a highly-optimized, standard-library-only estimation
        supporting 30+ major languages.
        """
        if not text:
            return 0

        t_name = self.tokenizer_name.lower()

        # Try to use tiktoken if installed and applicable
        if t_name and any(k in t_name for k in ["o200k", "cl100k", "p50k", "r50k"]):
            try:
                import tiktoken

                # Get encoding by name or fallback to model_id
                try:
                    enc = tiktoken.get_encoding(self.tokenizer_name)
                except Exception:  # noqa: BLE001
                    enc = tiktoken.encoding_for_model(self.model_id)
                return len(enc.encode(text))
            except Exception:  # noqa: BLE001, S110
                pass

        # Determine if the model uses a modern, highly-optimized tokenizer
        # Modern tokenizers have much larger vocabularies (100k-250k+) and are
        # highly efficient for non-Latin scripts.
        is_modern = any(
            k in t_name
            for k in ["o200k", "llama3", "gemini", "claude3", "gemma", "r1", "deepseek"]
        ) or self.provider.lower() in ["google", "anthropic", "deepseek"]

        # Multipliers for different character classes: (modern_tokenizer, older_tokenizer)
        # CJK (Chinese, Japanese, Korean)
        cjk_mult = 0.75 if is_modern else 1.3
        # Cyrillic (Russian, Ukrainian, Bulgarian, etc.)
        cyrillic_mult = 0.45 if is_modern else 1.5
        # Arabic / Persian / Urdu
        arabic_mult = 0.55 if is_modern else 2.5
        # Devanagari (Hindi, Marathi, Nepali)
        devanagari_mult = 0.6 if is_modern else 3.0
        # Thai
        thai_mult = 0.7 if is_modern else 3.5
        # Greek
        greek_mult = 0.45 if is_modern else 1.8
        # Hebrew
        hebrew_mult = 0.55 if is_modern else 2.5
        # Other Indic scripts (Bengali, Tamil, Telugu, Kannada, Malayalam, Gujarati, Gurmukhi)
        indic_mult = 0.65 if is_modern else 3.2
        # Other non-Latin scripts (Georgian, Armenian, Burmese, Lao, Tibetan, etc.)
        other_non_latin_mult = 0.8 if is_modern else 2.2

        tokens = 0.0

        for char in text:
            cp = ord(char)
            if cp <= 0x024F or (0x1E00 <= cp <= 0x1EFF):
                # Latin / ASCII / Common punctuation / Latin Extended (Turkish, Vietnamese, etc.)
                # 1 Latin char is roughly 0.25 to 0.3 tokens (4 chars = 1 token)
                tokens += 0.28
            elif (
                (0x4E00 <= cp <= 0x9FFF)
                or (0x3000 <= cp <= 0x30FF)
                or (0xAC00 <= cp <= 0xD7AF)
                or (0xF900 <= cp <= 0xFAFF)
                or (0xFF00 <= cp <= 0xFFEF)
            ):
                # CJK Unified Ideographs, Hiragana/Katakana, Hangul, Fullwidth
                tokens += cjk_mult
            elif 0x0400 <= cp <= 0x052F:
                # Cyrillic
                tokens += cyrillic_mult
            elif 0x0600 <= cp <= 0x077F:
                # Arabic / Persian / Urdu
                tokens += arabic_mult
            elif 0x0900 <= cp <= 0x097F:
                # Devanagari (Hindi)
                tokens += devanagari_mult
            elif 0x0E00 <= cp <= 0x0E7F:
                # Thai
                tokens += thai_mult
            elif 0x0370 <= cp <= 0x03FF:
                # Greek
                tokens += greek_mult
            elif 0x0590 <= cp <= 0x05FF:
                # Hebrew
                tokens += hebrew_mult
            elif 0x0980 <= cp <= 0x0DFF:
                # Other Indic scripts (Bengali, Gurmukhi, Gujarati, Tamil, Telugu, Kannada, Malayalam, Sinhala)
                tokens += indic_mult
            else:
                # Other non-Latin scripts
                tokens += other_non_latin_mult

        # Round up to nearest integer, minimum 1 token if text is not empty
        return max(1, round(tokens))

    def count_tokens(self, text: str) -> int:
        """Count tokens for the given text using the best available tokenizer.

        Uses provider-specific tokenizers when available (tiktoken for OpenAI/DeepSeek,
        LocalTokenizer for Gemini, etc.). Falls back to estimate_tokens otherwise.

        See ``llmcapa.count_tokens(text, model_id)`` for the standalone version.
        """
        if not text:
            return 0
        from .tokenizer import _count_for_cap

        return _count_for_cap(text, self)

    def estimate_cost(
        self, input_tokens: int = 0, output_tokens: int = 0
    ) -> dict[str, Any]:
        """Estimate the cost for the given number of input and output tokens.

        Returns a dict with 'cost' (float) and 'currency' (str).
        If pricing is not available, returns cost=0.0 and currency='USD'.
        """
        if not self.pricing:
            return {"cost": 0.0, "currency": "USD"}

        # Catalogs may include a pricing object even when one or both rates
        # are unknown (represented as None). Treat unknown rates as zero,
        # just like a missing pricing field, instead of raising TypeError.
        in_rate = float(self.pricing.get("input_per_1m") or 0.0)
        out_rate = float(self.pricing.get("output_per_1m") or 0.0)
        currency = self.pricing.get("currency", "USD")

        # Price the entire request at higher rates when the input prompt
        # crosses a provider-defined threshold, not just the excess tokens.
        threshold = self.pricing.get("prompt_length_threshold_tokens")
        if threshold is not None and input_tokens > int(threshold):
            in_rate = float(self.pricing.get("long_input_per_1m") or in_rate)
            out_rate = float(self.pricing.get("long_output_per_1m") or out_rate)

        cost = ((input_tokens * in_rate) + (output_tokens * out_rate)) / 1000000.0
        return {"cost": cost, "currency": currency}

    def can_be_replaced_by(
        self,
        other: Capability,
        required_features: list[str] | None = None,
        required_actions: list[str] | None = None,
        required_environment: str | None = None,
    ) -> bool:
        """Check if this model can be replaced by another model.

        The other model must have a context window at least as large as this model,
        and must support all specified required_features (or all features this model supports
        if required_features is None). ``required_actions`` explicitly requires
        Computer Use actions on the replacement model and is evaluated against
        the provider/API-specific Computer Use capability. ``required_actions``
        is currently applicable to Computer Use only. ``required_environment``
        additionally requires the replacement capability to support that
        execution environment.
        """
        if other.context_window < self.context_window:
            return False

        if required_features is None:
            # Check all standard features supported by this model
            features_to_check = [
                "vision",
                "function_calling",
                "json_mode",
                "json_schema",
                "streaming",
                "reasoning",
                "chat_completion",
                "responses_api",
                "interactions_api",
                "reasoning_effort",
                "reasoning_mode",
                "server_compaction",
                "tool_search",
                "prompt_cache",
                "thinking_budget",
                "fim",
                "realtime",
                "image_output",
                "audio_output",
                "speech_generation",
                "video_output",
                # Decision output is a distinct modality: a text model cannot
                # stand in for a model that only returns typed decisions.
                "decision_output",
            ]
            required_features = [f for f in features_to_check if self.supports(f)]

        for feature in required_features:
            if feature == "computer_use":
                if self.computer_use is None or other.computer_use is None:
                    return False
                if not self.computer_use.is_compatible_with(other.computer_use):
                    return False
                continue
            if not other.supports(feature):
                return False

        if (required_actions is not None or required_environment is not None) and (
            other.computer_use is None or not other.computer_use.supported
        ):
            return False

        if required_actions is not None and not set(required_actions).issubset(
            other.computer_use.actions
        ):
            return False

        return not (
            required_environment is not None
            and required_environment not in other.computer_use.environments
        )

    def get_reasoning_effort_values(self) -> list[str]:
        """Return the list of valid reasoning_effort values for this model.

        If not explicitly set, returns a sensible default based on the provider.
        Returns an empty list if the model does not support reasoning_effort.
        """
        if not self.supports_reasoning_effort:
            return []
        if self.reasoning_effort_values is not None:
            return list(self.reasoning_effort_values)
        # Provider-specific defaults
        prov = self.provider.lower()
        if prov in (
            "openai",
            "azure-openai",
            "azure_openai",
            "azure-foundry",
            "azure_foundry",
        ):
            return ["none", "low", "medium", "high"]
        if prov in ("google",):
            return ["none", "low", "medium", "high"]
        if prov in ("xai", "x-ai"):
            return ["none", "low", "medium", "high"]
        if prov in ("mistral", "mistralai"):
            return ["none", "low", "medium", "high"]
        if prov in ("minimax", "minimaxai"):
            return ["none", "low", "medium", "high"]
        if prov in ("moonshot", "moonshotai"):
            return ["none", "low", "medium", "high"]
        if prov in ("openrouter",):
            # OpenRouter normalizes reasoning_effort across all providers
            return ["none", "minimal", "low", "medium", "high", "xhigh"]
        return ["low", "medium", "high"]

    def get_reasoning_mode_values(self) -> list[str]:
        """Return documented reasoning.mode values, or an empty list if unknown/unsupported."""
        if self.supports_reasoning_mode is not True or not self.reasoning_mode_values:
            return []
        return list(self.reasoning_mode_values)

    def get_thinking_budget_values(self) -> dict[str, Any]:
        """Return information about valid thinking_budget values for this model.

        If not explicitly set, returns a sensible default based on the provider.
        Returns an empty dict if the model does not support thinking_budget.
        """
        if not self.supports_thinking_budget:
            return {}
        if self.thinking_budget_values is not None:
            return dict(self.thinking_budget_values)
        # Provider-specific defaults
        prov = self.provider.lower()
        if prov in ("anthropic",):
            return {
                "type": "token_range",
                "min": 1024,
                "max": self.max_output_tokens or 128000,
            }
        if prov in ("deepseek", "deepseek-ai"):
            return {
                "type": "token_range",
                "min": 1024,
                "max": self.max_output_tokens or 8192,
            }
        if prov in ("microsoft",):
            return {
                "type": "token_range",
                "min": 1024,
                "max": self.max_output_tokens or 16384,
            }
        return {
            "type": "token_range",
            "min": 1024,
            "max": self.max_output_tokens or 4096,
        }

    def get_thinking_level_values(self) -> list[str]:
        """Return valid discrete thinking_level values for this model."""
        if not self.thinking_level_values:
            return []
        return list(self.thinking_level_values)

    def get_thinking_control(self) -> dict[str, Any]:
        """Return normalized metadata for constructing the provider request.

        Older catalog snapshots often contain the capability flags and value
        ranges but no explicit ``thinking_control`` object. Derive the
        provider-neutral control in that case instead of returning an empty
        dict. Native level/budget controls take precedence over the generic
        reasoning-effort control.
        """
        if self.thinking_control:
            return dict(self.thinking_control)
        if self.supports_thinking_level:
            return {
                "kind": "level",
                "parameter": "thinking_level",
                "values": self.get_thinking_level_values(),
            }
        if self.supports_thinking_budget:
            return {
                "kind": "budget",
                "parameter": "thinking_budget",
                **self.get_thinking_budget_values(),
            }
        if self.supports_reasoning_effort:
            return {
                "kind": "effort",
                "parameter": "reasoning_effort",
                "values": self.get_reasoning_effort_values(),
            }
        return {}

    def to_dict(self) -> dict[str, Any]:
        """Return a plain dict representation."""
        d = asdict(self)
        if not d.get("extra"):
            d.pop("extra", None)
        if d.get("pricing") is None:
            d.pop("pricing", None)
        if d.get("reasoning_effort_values") is None:
            d.pop("reasoning_effort_values", None)
        if d.get("reasoning_mode_values") is None:
            d.pop("reasoning_mode_values", None)
        if self.supports_tool_search is None:
            d.pop("supports_tool_search", None)
        if self.supports_prompt_cache is None:
            d.pop("supports_prompt_cache", None)
        if self.supports_invoke is None:
            d.pop("supports_invoke", None)
        if self.api_surfaces is None:
            d.pop("api_surfaces", None)
        if self.supports_interactions_api is None:
            d.pop("supports_interactions_api", None)
        if self.supports_server_compaction is None:
            d.pop("supports_server_compaction", None)
        if d.get("server_compaction_forms") is None:
            d.pop("server_compaction_forms", None)
        if self.supports_reasoning_mode is None:
            d.pop("supports_reasoning_mode", None)
        if d.get("thinking_budget_values") is None:
            d.pop("thinking_budget_values", None)
        if d.get("thinking_level_values") is None:
            d.pop("thinking_level_values", None)
        if d.get("thinking_control") is None:
            d.pop("thinking_control", None)
        if self.supports_json_schema is None:
            d.pop("supports_json_schema", None)
        if self.computer_use is None:
            d.pop("computer_use", None)
        else:
            d["computer_use"] = self.computer_use.to_dict()
        if self.responses_api is None:
            d.pop("responses_api", None)
        else:
            d["responses_api"] = self.responses_api.to_dict()
        if self.regions is None:
            d.pop("regions", None)
        else:
            d["regions"] = self.regions.to_dict()
        if self.tool_search is None:
            d.pop("tool_search", None)
        else:
            d["tool_search"] = self.tool_search.to_dict()
        if self.prompt_cache is None:
            d.pop("prompt_cache", None)
        else:
            d["prompt_cache"] = self.prompt_cache.to_dict()
        if self.invoke_format is None:
            d.pop("invoke_format", None)
        else:
            d["invoke_format"] = self.invoke_format.to_dict()
        if self.reasoning_detail is None:
            d.pop("reasoning_detail", None)
        else:
            d["reasoning_detail"] = self.reasoning_detail.to_dict()
        if self.image is None:
            d.pop("image", None)
        else:
            d["image"] = self.image.to_dict()
        if self.audio is None:
            d.pop("audio", None)
        else:
            d["audio"] = self.audio.to_dict()
        if self.video is None:
            d.pop("video", None)
        else:
            d["video"] = self.video.to_dict()
        for key, value in (
            ("document", self.document),
            ("embedding", self.embedding),
            ("rerank", self.rerank),
            ("spatial", self.spatial),
            ("decision", self.decision),
        ):
            if value is None:
                d.pop(key, None)
            else:
                d[key] = value.to_dict()
        # Exclude internal cache from dict representation
        d.pop("_supports_cache", None)
        d.pop("_missing_capability_fields", None)
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Capability:
        """Create a Capability from a dict, keeping unknown keys in `extra`."""
        # Catalog records may carry master profile indexes for the
        # sub-object fields and Hugging Face tag indexes in extra
        # (see llmcapa._masters); expand them first.
        # The import is lazy: _masters imports this module.
        from ._masters import (
            expand_extra_string_refs,
            expand_huggingface_tags,
            expand_profile_refs,
        )

        data = expand_extra_string_refs(
            expand_huggingface_tags(expand_profile_refs(data))
        )
        missing_capability_fields = frozenset(
            name
            for name in _INHERITABLE_CAPABILITY_FIELDS
            if name not in data or data.get(name) is None
        )
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        kwargs: dict[str, Any] = {}
        extra: dict[str, Any] = dict(data.get("extra") or {})
        _list_fields = {"aliases", "input_modalities", "output_modalities"}
        for key, value in data.items():
            if key == "extra":
                continue
            if key in known:
                # Normalize None to empty list for list-typed fields
                if key in _list_fields and value is None:
                    kwargs[key] = []
                elif key == "computer_use" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, ComputerUseCapability)
                        else ComputerUseCapability.from_dict(value)
                    )
                elif key == "responses_api" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, ResponsesApiCapability)
                        else ResponsesApiCapability.from_dict(value)
                    )
                elif key == "tool_search" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, ToolSearchCapability)
                        else ToolSearchCapability.from_dict(value)
                    )
                elif key == "prompt_cache" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, PromptCacheCapability)
                        else PromptCacheCapability.from_dict(value)
                    )
                elif key == "invoke_format" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, InvokeFormatCapability)
                        else InvokeFormatCapability.from_dict(value)
                    )
                elif key == "reasoning_detail" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, ReasoningDetailCapability)
                        else ReasoningDetailCapability.from_dict(value)
                    )
                elif key == "image" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, ImageCapability)
                        else ImageCapability.from_dict(value)
                    )
                elif key == "audio" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, AudioCapability)
                        else AudioCapability.from_dict(value)
                    )
                elif key == "video" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, VideoCapability)
                        else VideoCapability.from_dict(value)
                    )
                elif key == "document" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, DocumentCapability)
                        else DocumentCapability.from_dict(value)
                    )
                elif key == "embedding" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, EmbeddingCapability)
                        else EmbeddingCapability.from_dict(value)
                    )
                elif key == "rerank" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, RerankCapability)
                        else RerankCapability.from_dict(value)
                    )
                elif key == "spatial" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, SpatialCapability)
                        else SpatialCapability.from_dict(value)
                    )
                elif key == "decision" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, DecisionCapability)
                        else DecisionCapability.from_dict(value)
                    )
                elif key == "regions" and value is not None:
                    kwargs[key] = (
                        value
                        if isinstance(value, RegionCapability)
                        else RegionCapability.from_dict(value)
                    )
                else:
                    kwargs[key] = value
            else:
                extra[key] = value
        kwargs["extra"] = extra
        kwargs["_missing_capability_fields"] = missing_capability_fields
        return cls(**kwargs)
