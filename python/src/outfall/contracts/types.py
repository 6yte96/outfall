"""Pydantic contracts mirroring the TS `src/shared/types.ts` 1:1.

Field aliases are camelCase so existing `outfall.config.json` files and
wire payloads stay byte-compatible with the JS implementation.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

# ---------------------------------------------------------------------------
# Delegation contract
# ---------------------------------------------------------------------------


class ContextItem(BaseModel):
    type: Literal["file", "snippet", "result", "error"] = "snippet"
    path: str | None = None
    content: str
    metadata: dict = Field(default_factory=dict)

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class TaskConstraints(BaseModel):
    max_iterations: int = Field(alias="maxIterations")
    max_cost: float = Field(alias="maxCost")
    timeout_sec: int = Field(alias="timeoutSec")
    max_output_tokens: int = Field(alias="maxOutputTokens")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class Artifact(BaseModel):
    path: str
    action: Literal["created", "modified", "deleted"]
    diff: str | None = None

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class ResponseFormat(BaseModel):
    required_sections: list[str] = Field(alias="requiredSections")
    include_code_blocks: bool = Field(alias="includeCodeBlocks")
    include_explanation: bool = Field(alias="includeExplanation")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class Delegation(BaseModel):
    task_id: str = Field(alias="taskId")
    task: str
    context: list[ContextItem]
    allowed_tools: list[str] = Field(alias="allowedTools")
    constraints: TaskConstraints
    response_format: ResponseFormat = Field(alias="responseFormat")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class DelegationResult(BaseModel):
    task_id: str = Field(alias="taskId")
    success: bool
    summary: str
    details: str
    artifacts: list[Artifact] = Field(default_factory=list)
    cost: float = 0.0
    tokens_in: int = Field(default=0, alias="tokensIn")
    tokens_out: int = Field(default=0, alias="tokensOut")
    error: str | None = None
    latency_ms: int | None = Field(default=None, alias="latencyMs")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


# ---------------------------------------------------------------------------
# Provider config
# ---------------------------------------------------------------------------


class ProviderAccount(BaseModel):
    name: str | None = None
    api_key: str = Field(alias="apiKey")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class ProviderQuota(BaseModel):
    window: Literal["5h", "daily", "monthly"]
    token_limit: int = Field(alias="tokenLimit")
    reset_time: str | None = Field(default=None, alias="resetTime")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class ProviderPricing(BaseModel):
    input_per_mtok: float = Field(alias="inputPerMtok")
    output_per_mtok: float = Field(alias="outputPerMtok")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class ProviderConfig(BaseModel):
    type: Literal["anthropic", "openai-compat"]
    name: str
    api_key: str = Field(alias="apiKey")
    base_url: str | None = Field(default=None, alias="baseUrl")
    models: list[str] = Field(default_factory=list)
    default_model: str | None = Field(default=None, alias="defaultModel")
    pricing: ProviderPricing | None = None
    accounts: list[ProviderAccount] = Field(default_factory=list)
    quota: ProviderQuota | None = None
    enabled: bool = False

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class FallbackRef(BaseModel):
    provider: str
    model: str

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class DelegationTarget(BaseModel):
    task_pattern: str | None = Field(default=None, alias="taskPattern")
    provider: str
    model: str
    max_cost: float | None = Field(default=None, alias="maxCost")
    max_iterations: int | None = Field(default=None, alias="maxIterations")
    fallback: list[FallbackRef] = Field(default_factory=list)

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class DelegationDefaults(BaseModel):
    """Bounds applied to a delegated call.

    `max_cost` is enforced by conversion, not estimation: when the target
    provider has pricing configured, the dollar bound becomes a hard output
    token cap (`core/policy.py`), and a target whose input alone already
    spends the budget is skipped before anything leaves. The cap passed to
    the provider is the minimum of that conversion and the caller's own
    `max_tokens`. Without pricing in config the plain token ceiling applies
    and `max_cost` has nothing to convert — configure `pricing` per provider
    to make the dollar bound bite, and watch `budget_skip` events for what it
    turns away.
    """

    max_cost: float = Field(alias="maxCost")
    max_iterations: int = Field(alias="maxIterations")
    timeout_sec: int = Field(alias="timeoutSec")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class DelegationConfig(BaseModel):
    targets: list[DelegationTarget] = Field(default_factory=list)
    fallback: list[FallbackRef] = Field(default_factory=list)
    defaults: DelegationDefaults

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


# ---------------------------------------------------------------------------
# Local worker config
# ---------------------------------------------------------------------------


class LocalModelConfig(BaseModel):
    provider: Literal["node-llama-cpp", "ollama", "openai", "completions"]
    model_path: str = Field(alias="modelPath")
    n_ctx: int = Field(alias="nCtx")
    n_gpu_layers: int = Field(default=-1, alias="nGpuLayers")
    base_url: str | None = Field(default=None, alias="baseUrl")
    api_key: str | None = Field(default=None, alias="apiKey")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}

    @model_validator(mode="after")
    def _check_provider_and_model_agree(self) -> LocalModelConfig:
        """Reject a worker config whose provider and model contradict each other.

        These used to be accepted silently: the router printed a warning, built
        nothing, and carried on as if remote-only were fine — so a machine could
        sit completely non-functional with no visible cause.
        """
        model = self.model_path.strip()
        looks_like_path = "/" in model or model.lower().endswith((".gguf", ".bin", ".safetensors"))
        # An ollama tag is "name:tag" / "name" / "name:tag-latest", never a path.
        looks_like_ollama_tag = ":" in model and not looks_like_path
        base = (self.base_url or "").strip()
        base_is_ollama = ":11434" in base or "ollama" in base.lower()

        if self.provider == "node-llama-cpp":
            if looks_like_ollama_tag:
                raise ValueError(
                    f'local.provider is "node-llama-cpp" but modelPath {model!r} looks like an Ollama model '
                    f'tag, not a GGUF file on disk. Use provider "ollama", or point modelPath at a file '
                    f"(e.g. /models/qwen2.5-3b-instruct-q4_k_m.gguf)."
                )
            if base_is_ollama:
                raise ValueError(
                    f'local.provider is "node-llama-cpp" but baseUrl {base!r} points at Ollama. '
                    'llama.cpp is launched and managed by outfall itself, so baseUrl should be '
                    'omitted. Use provider "ollama" if you meant to talk to Ollama.'
                )
        elif self.provider == "ollama":
            if looks_like_path:
                raise ValueError(
                    f'local.provider is "ollama" but modelPath {model!r} looks like a file path. '
                    'Ollama wants a model tag such as "qwen2.5:3b". Use provider "node-llama-cpp" '
                    "to load a GGUF file."
                )
        elif self.provider == "completions":
            # A completion host is a URL. Outfall renders the prompt and parses
            # the reply for this provider (contracts/worker_protocol.py), so the
            # host does not template anything — which is exactly why it must be
            # somewhere else than "the runtime will figure it out".
            if not base:
                raise ValueError(
                    'local.provider is "completions" but baseUrl is empty. A completion host '
                    "lives at a URL — e.g. a llama.cpp server at http://127.0.0.1:8080/v1, or a "
                    "remote worker host forwarded to a local port. Set local.baseUrl."
                )
        return self


# ---------------------------------------------------------------------------
# Privacy gate config
# ---------------------------------------------------------------------------


class PrivacyPatternConfig(BaseModel):
    label: str
    regex: str
    severity: Literal["critical", "high", "low"]

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class PrivacyConfig(BaseModel):
    """Privacy gate settings.

    `mode` is retained for config compatibility only — the gate is always
    deterministic redaction. The old `"rewrite"` mode asked the local model to
    paraphrase *already-redacted* text, which could not improve privacy but did
    cost a generation on every delegation and exposed untrusted content to a
    model whose output was then forwarded. `"rewrite"` is still accepted and
    behaves exactly like `"redact"`.
    """

    enabled: bool = True
    mode: Literal["redact", "rewrite"] = "redact"
    patterns: list[PrivacyPatternConfig] | None = None
    # Exact identifiers to remove in addition to the ones Outfall discovers
    # (OS user, home, hostname, git org/repo). Useful for a customer or project
    # name the shape rules cannot know.
    deny_list: list[str] = Field(default_factory=list, alias="denyList")
    block_on_critical: bool | None = Field(default=None, alias="blockOnCritical")
    audit_log_path: str | None = Field(default=None, alias="auditLogPath")
    # Off by default: the audit log keeps fingerprints, not the secrets. Set
    # this only when full values are needed as evidence; they are written
    # owner-only and `/api/audit` still masks them on read.
    audit_raw_matches: bool = Field(default=False, alias="auditRawMatches")
    # What to do with placeholders the remote put into tool-call arguments.
    # `always` (the historical behaviour) restores them before the harness
    # executes the call; `never` leaves the placeholder in place; `safe-tools`
    # restores only calls whose function name is in `rehydrateSafeTools`.
    rehydrate_tool_args: Literal["always", "never", "safe-tools"] = Field(
        default="always", alias="rehydrateToolArgs"
    )
    rehydrate_safe_tools: list[str] = Field(default_factory=list, alias="rehydrateSafeTools")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


# ---------------------------------------------------------------------------
# Style / logging
# ---------------------------------------------------------------------------

StyleMode = Literal["none", "caveman", "terse"]


class ResponseStyleConfig(BaseModel):
    worker: StyleMode | None = None
    remote: StyleMode | None = None

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class RequestLogConfig(BaseModel):
    path: str | None = None
    enabled: bool = False

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


# ---------------------------------------------------------------------------
# Teacher chain + knowledge (ASK/AID — competency aid)
# ---------------------------------------------------------------------------


class TeacherConfig(BaseModel):
    targets: list[DelegationTarget] = Field(default_factory=list)
    max_asks_per_task: int = Field(default=2, alias="maxAsksPerTask")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class KnowledgeConfig(BaseModel):
    dir: str = "~/.outfall/knowledge"
    top_k: int = Field(default=3, alias="topK")
    max_notes: int = Field(default=500, alias="maxNotes")
    staleness_days: int = Field(default=30, alias="stalenessDays")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


# ---------------------------------------------------------------------------
# Top-level router config
# ---------------------------------------------------------------------------


class RouterConfig(BaseModel):
    local: LocalModelConfig
    providers: list[ProviderConfig] = Field(default_factory=list)
    delegation: DelegationConfig
    privacy: PrivacyConfig | None = None
    legacy_delegation: bool | None = Field(default=None, alias="legacyDelegation")
    style: ResponseStyleConfig | None = None
    request_log: RequestLogConfig | None = Field(default=None, alias="requestLog")
    teacher: TeacherConfig | None = None
    knowledge: KnowledgeConfig | None = None

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

EventType = Literal[
    "delegation_sent",
    "delegation_result",
    "text",
    "error",
    "cost_update",
    "privacy_sanitized",
    "fallback",
    "quota_skip",
    "budget_skip",
    "ask_sent",
    "ask_result",
    "ask_rejected",
    "knowledge_hit",
    "tool_args_rehydrated",
]


class RouterEvent(BaseModel):
    type: EventType
    timestamp: str
    data: dict = Field(default_factory=dict)

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


__all__ = [
    "Artifact",
    "ContextItem",
    "Delegation",
    "DelegationConfig",
    "DelegationDefaults",
    "DelegationResult",
    "DelegationTarget",
    "EventType",
    "FallbackRef",
    "KnowledgeConfig",
    "LocalModelConfig",
    "PrivacyConfig",
    "PrivacyPatternConfig",
    "ProviderAccount",
    "ProviderConfig",
    "ProviderPricing",
    "ProviderQuota",
    "RequestLogConfig",
    "ResponseFormat",
    "ResponseStyleConfig",
    "RouterConfig",
    "RouterEvent",
    "StyleMode",
    "TaskConstraints",
    "TeacherConfig",
]
