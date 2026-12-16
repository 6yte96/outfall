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
    #: Opt-in pass-through for a thinking model served over an OpenAI-compatible
    #: endpoint (Ollama maps "none" to think=false). Unset sends nothing.
    reasoning_effort: str | None = Field(default=None, alias="reasoningEffort")
    #: Sampling temperature for this provider. Unset keeps the router's 0.1
    #: default; a host that accepts only one value (SubQ requires 1) is set here
    #: rather than special-cased in code.
    temperature: float | None = Field(default=None)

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
    #: After a specialist answers, give the worker one short turn to say what
    #: the answer means for the task. Off by default: the remote's answer is
    #: the deliverable, and a second local pass costs latency. On, a delegated
    #: turn reads as brief → remote result → what the worker understood.
    handback: bool = False

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


# ---------------------------------------------------------------------------
# Local worker config
# ---------------------------------------------------------------------------


# The port outfall starts its own llama-server on, and the URL that implies.
# One constant, because three places used to guess it independently: the config
# defaults, the setup wizard's config sync, and the llama.cpp runner. A launch
# still overwrites `baseUrl` with the port it actually bound.
DEFAULT_WORKER_PORT = 8899
DEFAULT_WORKER_BASE_URL = f"http://127.0.0.1:{DEFAULT_WORKER_PORT}/v1"


class LocalModelConfig(BaseModel):
    provider: Literal["node-llama-cpp", "ollama", "openai", "completions"]
    model_path: str = Field(alias="modelPath")
    n_ctx: int = Field(alias="nCtx")
    n_gpu_layers: int = Field(default=-1, alias="nGpuLayers")
    base_url: str | None = Field(default=None, alias="baseUrl")
    api_key: str | None = Field(default=None, alias="apiKey")
    #: Constrain a tools turn with a GBNF grammar so a malformed call cannot be
    #: sampled (docs/history/ROADMAP.md §2). On by default. The off switch exists for
    #: two real reasons: the release bar is measured both ways, and a completion
    #: host that rejects an unknown `grammar` field must be usable without
    #: editing the product.
    grammar: bool = Field(default=True, alias="grammar")
    #: Ask a thinking-capable hosted worker (Ollama's OpenAI endpoint, for one)
    #: not to spend its output budget on hidden reasoning. The worker takes one
    #: turn; reasoning that never reaches `content` can make a clean answer look
    #: like an empty one. Unset by default — sending the field to a host that
    #: does not know it is a request the caller opted into.
    reasoning_effort: str | None = Field(default=None, alias="reasoningEffort")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}

    @model_validator(mode="after")
    def _check_provider_and_model_agree(self) -> LocalModelConfig:
        """Reject a worker config the router cannot actually serve.

        Two classes of failure, both of which used to be accepted silently — the
        router printed a warning, built nothing, and carried on as if remote-only
        were fine, so a machine could sit non-functional with no visible cause:

        * a host that templates (`ollama`, `node-llama-cpp`), which cannot serve
          the worker contract at all;
        * a completion host with nowhere to connect to.
        """
        base = (self.base_url or "").strip()

        if self.provider in ("ollama", "node-llama-cpp"):
            # Worker hosts are `openai` (vLLM / Ollama — OpenAI-compatible chat
            # with native tool calls) and `completions` (llama.cpp — bare
            # completion, Outfall renders the prompt).
            #
            # Both of these hosts template. Ollama's `/api/chat` and
            # llama-cpp-python's `create_chat_completion` wrap the tools block in
            # OpenAI's `{"type":"function","function":{…}}` shape, which the worker
            # then mimics back as prose, and both hide generated special tokens so
            # a parser on our side has nothing to read (WORKER-CONTRACT.md §3).
            # `node-llama-cpp` is worse still: it passes no `tools` at all, so a
            # tool turn cannot even reach the model. Neither can serve the worker
            # contract, so neither is accepted as a worker host.
            #
            # The value stays in the Literal above on purpose: an existing config
            # file should fail with this sentence, not with a pydantic enum dump.
            raise ValueError(
                f'local.provider {self.provider!r} is not a worker host. '
                "A host Outfall cannot drive end to end stops the worker relaying tool "
                "calls, which is the point of the router\n"
                "(docs/WORKER-CONTRACT.md §3, docs/ARCHITECTURE-LENS.md D5).\n"
                '  Use vLLM or Ollama (openai host): {"provider": "openai", "baseUrl": '
                '"http://127.0.0.1:11434/v1", "modelPath": "<model>"}\n'
                '  Or llama.cpp:            {"provider": "completions", "baseUrl": '
                f'"{DEFAULT_WORKER_BASE_URL}", "modelPath": "<your-model>.gguf", "nCtx": 4096}}\n'
                "  `outfall init` detects Ollama and pulls a model for you."
            )
        elif self.provider == "completions" and not base:
            # A completion host is a URL. Outfall renders the prompt and parses
            # the reply for this provider (contracts/worker_protocol.py), so the
            # host does not template anything — which is exactly why it must be
            # somewhere else than "the runtime will figure it out".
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
    # Every crossing is recorded before it happens (privacy/crossing.py). The
    # ledger is separate from the audit log on purpose: the audit keeps
    # fingerprints, while the ledger keeps the exact sanitized payload that
    # left, because "what left?" is a question a fingerprint cannot answer.
    # Defaults beside the config, like the audit and request logs. There is no
    # off switch: a crossing that cannot be recorded is a crossing that does
    # not happen.
    crossing_log_path: str | None = Field(default=None, alias="crossingLogPath")
    # Mark every task private when the caller does not say otherwise. The
    # per-request marker (`x-outfall-private: true` or `outfall.private`) is
    # what the product uses; this is the install-wide default.
    default_private: bool = Field(default=False, alias="defaultPrivate")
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


class DecisionLogConfig(BaseModel):
    """Shadow decision records (`contracts/decision_record.py`, lens D1–D4).

    On by default: it is local-only, owner-only, and carries no task text. It is
    the measurement the escalation policy and the lesson store are built on, so
    an install that never records also never learns.
    """

    path: str | None = None
    enabled: bool = True

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


# ---------------------------------------------------------------------------
# Teacher chain + knowledge (ASK/AID — competency aid)
# ---------------------------------------------------------------------------


class TeacherConfig(BaseModel):
    targets: list[DelegationTarget] = Field(default_factory=list)
    max_asks_per_task: int = Field(default=2, alias="maxAsksPerTask")
    #: Output budget for one instruction. Too small and a verbose or reasoning
    #: model spends it all and returns nothing — measured on a free model that
    #: burned 800 tokens and answered with an empty string.
    max_output_tokens: int = Field(default=800, alias="maxOutputTokens")
    #: When to borrow instruction automatically rather than only on request.
    #: `off` is the default: auto-ask is an outbound call, so it is opt-in.
    #: `on-tool-error` asks once when a relay turn arrives after a failed tool.
    auto_ask: Literal["off", "on-tool-error"] = Field(default="off", alias="autoAsk")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class KnowledgeConfig(BaseModel):
    dir: str = "~/.outfall/knowledge"
    top_k: int = Field(default=3, alias="topK")
    max_notes: int = Field(default=500, alias="maxNotes")
    staleness_days: int = Field(default=30, alias="stalenessDays")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


class WorkerConfig(BaseModel):
    """Opt-in variations of the worker prompt.

    Every switch defaults off, so a config that does not mention this section
    renders exactly the prompt it always did.
    """

    #: Include a compact few-shot block that demonstrates answer-versus-escalate.
    #: Off by default: few-shot is the best-measured priming lever for small
    #: models, but it can also hurt them, so it ships opt-in and measured
    #: (docs/team/research/reliable-frontier-escalation.md).
    examples: bool = False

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
    decision_log: DecisionLogConfig | None = Field(default=None, alias="decisionLog")
    teacher: TeacherConfig | None = None
    knowledge: KnowledgeConfig | None = None
    worker: WorkerConfig | None = None
    # Optional system prompt prepended to the worker prompt, defining the
    # worker's role, duty, and how Outfall should work. When set, it is placed
    # before the built-in instructions so the operator can customise the
    # worker's job description without editing code.
    system_prompt: str | None = Field(default=None, alias="systemPrompt")

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

EventType = Literal[
    # One request's lifecycle, emitted in pairs sharing a `taskId`: `phase:
    # "start"` before any work, `phase: "end"` with the path the turn actually
    # took (`worker`, `tool`, `private`, `helped`, `delegated`, `error`,
    # `cancelled`). Observability only — the dashboard's request diagram is
    # driven by this pair so it runs on real traffic rather than a timer.
    "request",
    "delegation_sent",
    "delegation_result",
    # A brief that pointed at material still on this machine: the worker was
    # given a turn to rewrite it, or the material was attached (core/brief.py).
    "brief_incomplete",
    # The crossing ledger. `crossing_recorded` is emitted only after the
    # prepared record is durable and before the provider is called;
    # `crossing_result` reports what came back; `crossing_skipped` explains a
    # turn that stayed on this machine.
    "crossing_recorded",
    "crossing_result",
    "crossing_skipped",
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
    # A harness-owned worker turn that did not fit the worker's window was
    # compacted deterministically instead of being refused: old turns dropped,
    # tool results head/tailed, schemas shortened or narrowed. The event carries
    # counts and the budget, never conversation text.
    "context_compacted",
]


class RouterEvent(BaseModel):
    type: EventType
    timestamp: str
    data: dict = Field(default_factory=dict)

    model_config = {"populate_by_name": True, "extra": "ignore", "validate_assignment": True}


__all__ = [
    "DEFAULT_WORKER_BASE_URL",
    "DEFAULT_WORKER_PORT",
    "Artifact",
    "ContextItem",
    "DecisionLogConfig",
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
    "WorkerConfig",
]
