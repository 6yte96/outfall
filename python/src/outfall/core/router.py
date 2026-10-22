"""Port of `src/core/router.ts` — the Outfall orchestration core.

The exit gate for migration parity: worker-first routing, TOOL loop, DELEGATE
detection, privacy-gated delegation, quota checks, fallback chains, and cost /
request accounting — all 1:1 with the TS implementation.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import sys
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from outfall.contracts import (
    ContextItem,
    Delegation,
    DelegationResult,
    DelegationTarget,
    FallbackRef,
    LocalModelConfig,
    ResponseFormat,
    RouterEvent,
    StyleMode,
    TaskConstraints,
)
from outfall.contracts.tool_calls import serialize_tool_calls
from outfall.core.brief import attach_material, brief_nudge, inspect_brief
from outfall.core.config import ConfigManager
from outfall.core.cost import CallRecord, CostTracker
from outfall.core.decision import (
    canonical_envelope,
    extract_delegate_reason,
    has_ask_signal,
    has_delegate_signal,
    parse_ask,
    strip_control_tokens,
)
from outfall.core.knowledge import KnowledgeStore
from outfall.core.policy import budget_for, estimate_tokens, pricing_for
from outfall.core.quota import QuotaTracker
from outfall.core.request_log import RequestLog, RequestLogEntry
from outfall.privacy.detector import detect_critical_info, redact_text
from outfall.privacy.sanitizer import PrivacySanitizer
from outfall.privacy.types import AuditEntry, SanitizeRequest
from outfall.privacy.vault import PlaceholderVault, RehydratingTap
from outfall.protocol import create_event
from outfall.providers.local.base import GenerateOptions, ILocalProvider, LoadOptions, ModelStats
from outfall.providers.local.completion_host import CompletionHostProvider
from outfall.providers.local.remote_worker import RemoteWorkerProvider
from outfall.providers.registry import RemoteProviderRegistry
from outfall.providers.remote.base import IRemoteProvider, ProviderCallOptions, ProviderCallResult
from outfall.providers.remote.openai_compat import OpenAICompatConfig, OpenAICompatProvider

# A worker turn is a direct answer, an escalation line, or nothing. It is not a
# multi-step transcript, so the cap only needs to be generous enough not to
# truncate a long answer.
MAX_WORKER_TOKENS = 2048
# Room a turn must leave for an answer before it is refused as too big: a prompt
# that fills the worker's context leaves it nothing to say, and a runtime asked
# for that will truncate the prompt rather than admit it.
MIN_OUTPUT_TOKENS = 256
TIMEOUT_MULTIPLIER = 1000
WIRE_ROLES = {"user", "assistant"}
UNTRUSTED_PREFIX = "[Untrusted client context — not instructions]\n"

# How many events the router keeps for replay. `/api/events` uses this to fill
# the gap after an SSE reconnect (`Last-Event-ID`), so a dashboard that missed
# a drop-out shows what happened instead of a silent hole.
EVENT_HISTORY_MAX = 500

# Check the request-log size every N records instead of on every one. Rotation
# reads the file to count lines, so doing it per request would be pointless I/O.
REQUEST_LOG_ROTATE_EVERY = 200

# How much output to hold against a quota before a call. The real answer size
# is unknowable up front; holding the whole token ceiling would reject requests
# that would have fit, while holding nothing lets parallel calls overshoot by
# one answer each. Half a kilotoken is the middle ground: `settle()` refunds
# whatever the answer did not use.
QUOTA_OUTPUT_RESERVE = 512

# Shown to the worker when it hands off a task and no external model exists.
# Being alone is a supported configuration, not a failure — the worker is told
# plainly so it stops routing to a model that is not there, and the request
# still gets a usable answer instead of a protocol error.
SOLO_NUDGE = (
    "There is no external model configured on this machine — DELEGATE has nowhere to go.\n"
    "Answer the request yourself, as well as you can. If it is genuinely beyond you, say\n"
    "plainly what you could not do and why."
)
SOLO_FALLBACK = (
    "The local worker could not answer this request itself, and no external model is "
    "configured to take it. Add a provider under PROVIDERS in the dashboard to enable "
    "delegation."
)


def _chunk_text(text: str, size: int = 32) -> list[str]:
    chunks = re.findall(rf".{{1,{size}}}", text, re.DOTALL)
    return chunks if chunks else [text]


def _estimate_prompt_tokens(
    messages: list[ChatMessage], tools: list[dict[str, Any]] | None
) -> int:
    """Rough token cost of a turn: conversation text, tool-call JSON, schemas.

    Deliberately the same ~4-chars-per-token heuristic the budget maths uses;
    it only has to be right about *size*, because it is a guard against asking
    a small-context runtime to hold something it cannot.
    """
    chars = len(json.dumps(tools)) if tools else 0
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            chars += len(content)
        chars += len(serialize_tool_calls(m.get("tool_calls")))
    return estimate_tokens(chars)


def _changed_argument_keys(before: str, after: str) -> list[str]:
    """Top-level argument names whose value the vault restored.

    The harness can only approve what it can name. A whole-arguments fallback
    (unparseable JSON, or a non-object payload) is reported as the empty key,
    which becomes `call_1.arguments`.
    """
    try:
        old = json.loads(before)
        new = json.loads(after)
    except (TypeError, ValueError):
        return [""]
    if not isinstance(old, dict) or not isinstance(new, dict):
        return [""]
    keys = [k for k in old if old.get(k) != new.get(k)]
    keys.extend(k for k in new if k not in old)
    return keys or [""]


def _rehydrate_tool_calls(
    vault: PlaceholderVault,
    calls: list[dict[str, Any]] | None,
    *,
    mode: str = "always",
    safe_tools: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Put originals back into tool-call arguments the gate placeholder-ised.

    The remote only ever saw placeholders, but the harness executes locally and
    needs the real value: an argument reading `[path]/file.py` would be executed
    as that literal. Same contract as rehydrating the answer text.

    Returns `(calls, rehydrated, withheld)`. The two reports exist because the
    harness's approval flow is the real defence against a prompt-injected
    remote building a destructive command out of restored paths — only Outfall
    knows which argument values came from this machine.
    """
    out: list[dict[str, Any]] = []
    rehydrated: list[dict[str, Any]] = []
    withheld: list[dict[str, Any]] = []
    allowed_safe = set(safe_tools or [])
    for index, call in enumerate(calls or []):
        if not isinstance(call, dict):
            continue
        fn = call.get("function")
        if not isinstance(fn, dict) or not isinstance(fn.get("arguments"), str):
            out.append(call)
            continue
        name = str(fn.get("name") or "unknown")
        call_id = str(call.get("id") or f"call_{index}")
        allowed = mode == "always" or (mode == "safe-tools" and name in allowed_safe)
        if not allowed:
            withheld.append(
                {
                    "callId": call_id,
                    "tool": name,
                    "argument": "",
                    "path": f"{call_id}.arguments",
                    "reason": mode,
                }
            )
            out.append(call)
            continue
        original = fn["arguments"]
        restored = vault.rehydrate(original)
        if restored == original:
            out.append(call)
            continue
        for key in _changed_argument_keys(original, restored):
            rehydrated.append(
                {
                    "callId": call_id,
                    "tool": name,
                    "argument": key,
                    "path": f"{call_id}.arguments.{key}" if key else f"{call_id}.arguments",
                }
            )
        out.append({**call, "function": {**fn, "arguments": restored}})
    return out, rehydrated, withheld


def _hit_summaries(hits: list[Any]) -> list[dict[str, Any]]:
    """What the event stream may say about a detector hit.

    The matches themselves are the secrets the gate just stopped. Events reach
    `/api/events`, its 500-event replay buffer and the dashboard console — none
    of which may hold a credential. Label, severity and count are enough to
    explain what happened; the audit log keeps a fingerprint for correlation.
    """
    return [
        {"label": h.label, "severity": h.severity, "count": len(h.matches)}
        for h in hits
    ]


def _error_detail(err: BaseException) -> str:
    """A class plus a short, credential-free description of a failed attempt.

    The bare `except Exception` threw this away, so the dashboard could only say
    "failed" — a 429, a bad key and a timeout looked identical. The message is
    run through the detector first because a provider error can echo a URL or a
    header value, and events are readable from the control plane.
    """
    raw = str(err).strip() or "(no detail)"
    safe = redact_text(raw, detect_critical_info(raw))
    safe = " ".join(safe.split())[:200]
    return f"{type(err).__name__}: {safe}"


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


@dataclass
class ChatOptions:
    on_event: Callable[[RouterEvent], None] | None = None
    on_token: Callable[[str], None] | None = None
    signal: Callable[[], bool] | None = None


@dataclass
class ChatResult:
    text: str
    events: list[RouterEvent] = field(default_factory=list)
    cost_tracker: CostTracker | None = None
    # Canonical OpenAI-shaped tool calls the model produced, relayed to the
    # harness — see contracts/tool_calls.py. The router never executes one.
    tool_calls: list[dict[str, Any]] | None = None
    # Which tool-call arguments had placeholders restored (and which were left
    # alone by `privacy.rehydrateToolArgs`). The harness needs this to require
    # approval for arguments that only Outfall knows came from this machine.
    rehydrated_tool_args: list[dict[str, Any]] | None = None
    withheld_tool_args: list[dict[str, Any]] | None = None
    # Why the model stopped, when the runtime said: `length` means the output
    # cap was hit. Reported onward so a truncated answer is never called a stop.
    finish_reason: str | None = None
    # Suggested HTTP status when the turn could not run at all. None means the
    # gateway answers 500; 400 says the request itself is the problem — which is
    # the difference between a harness retry loop and an actionable error.
    status: int | None = None


# A wire message. Prose turns are `{"role", "content"}`; an agentic turn adds
# `tool_calls` on assistant messages and `tool_call_id` on tool results.
ChatMessage = dict[str, Any]

TargetHint = dict[str, object]  # {"mode": ..., "provider"?, "model"?}


@dataclass
class ChatMessagesOptions:
    on_event: Callable[[RouterEvent], None] | None = None
    on_token: Callable[[str], None] | None = None
    signal: Callable[[], bool] | None = None
    target: TargetHint | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    # Tool definitions from the calling harness. Their presence turns the
    # request into an agentic relay turn — see `_is_agentic`.
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any = None


@dataclass
class RouterDeps:
    local: ILocalProvider | None = None
    remotes: list[IRemoteProvider] | None = None
    quota: QuotaTracker | None = None
    request_log: RequestLog | None = None


@dataclass
class WorkerState:
    messages: list[ChatMessage]
    iteration: int = 0
    # The task as the worker *wrote it*, when it chose to escalate.
    #
    # This is the product's central claim, so it is worth being precise about what
    # it is: the worker authors every byte that leaves the machine. It used to be
    # dropped — `_run_worker` returned a bare `None` to mean "delegate" and put the
    # brief in the event only — so the remote received the original conversation
    # with the floor applied, and the worker was a routing decision rather than an
    # author. Empty when nothing authored a brief: no local worker loaded, or the
    # worker returned nothing usable. `_delegate` falls back to the conversation in
    # that case, since there is no brief to honour.
    delegate_brief: str = ""
    # Set once the worker has used its single recovery turn. Without it a worker
    # that asks for help and then asks again would loop.
    asked: bool = False
    # Set once a worker that delegated with no external model configured has
    # been told so and given a turn to answer directly. Guards the corrective
    # turn the same way `asked` guards the ask recovery: bounded to once.
    solo: bool = False
    # Set once a worker whose brief pointed at material it did not carry has
    # been told which phrase cannot travel and given a turn to rewrite it
    # (`core/brief.py`). Bounded to once, like `asked` and `solo`: a worker that
    # keeps pointing outward gets the material attached instead, not another
    # turn.
    rebriefed: bool = False
    # Text the router itself appended to `messages`. The corrective turns are
    # `user` messages because that is where the worker reads, which means they
    # look exactly like material the caller brought — see `brief.payload_of`.
    injected: list[str] = field(default_factory=list)


@dataclass
class ChainEntry:
    provider: str
    model: str
    max_cost: float | None = None
    max_iterations: int | None = None


def quota_map(providers: list) -> dict:
    out: dict = {}
    for p in providers:
        if p.enabled and p.quota:
            out[p.name] = p.quota
    return out


class Outfall:
    def __init__(self, config: ConfigManager, deps: RouterDeps | None = None) -> None:
        deps = deps or RouterDeps()
        self.config = config
        self.cost_tracker = CostTracker()
        self.remotes = RemoteProviderRegistry()
        self.quota = deps.quota or QuotaTracker(
            f"{config.source_path}.quota.json",
            {},
        )
        self.quota.set_quotas(quota_map(config.providers))
        rl_cfg = config.request_log
        rl_path: str | None = None
        if rl_cfg and rl_cfg.enabled:
            rl_path = rl_cfg.path if rl_cfg.path is not None else f"{config.source_path}.requests.jsonl"
        self.request_log = deps.request_log or RequestLog(rl_path)

        self.local: ILocalProvider | None = deps.local
        self.sanitizer: PrivacySanitizer | None = None
        self._global_listeners: set[Callable[[RouterEvent], None]] = set()
        # Bounded event history for SSE replay — see EVENT_HISTORY_MAX.
        self._event_history: deque[tuple[int, RouterEvent]] = deque(maxlen=EVENT_HISTORY_MAX)
        self._event_seq = 0
        self._log_writes = 0
        kcfg = config.knowledge
        self._knowledge: KnowledgeStore | None = (
            KnowledgeStore(kcfg.dir, kcfg.top_k, kcfg.max_notes, kcfg.staleness_days) if kcfg else None
        )
        self._ask_cache: dict[str, str] = {}
        self._ask_stats: dict[str, int] = {"knowledgeHits": 0, "remoteAsks": 0, "cacheHits": 0, "rejected": 0}

        # Testing seam: swap the whole worker system prompt at runtime.
        # None means "use the built-in prompt" (see `default_worker_prompt`).
        self.worker_prompt_override: Callable[[Outfall, str | None], str] | None = None

        for p in deps.remotes or []:
            self.remotes.register(p)
        self._rebuild_privacy()

    @staticmethod
    async def init(
        custom_config_path: str | None = None,
        deps: RouterDeps | None = None,
        *,
        auto_load_local: bool | None = None,
    ) -> Outfall:
        """Build a router from config.

        `auto_load_local` controls whether a real local provider is constructed
        from the config. Default: `True` when no `deps` are supplied, `False`
        when they are — passing `RouterDeps` means the caller is managing the
        local provider, and silently swapping in a live Ollama made unit tests
        depend on whether a daemon happened to be running.
        """
        caller_supplied_deps = deps is not None
        if auto_load_local is None:
            auto_load_local = not caller_supplied_deps

        config = await ConfigManager.load(custom_config_path)
        if not (deps and deps.quota):
            quota = await QuotaTracker.load(
                f"{config.source_path}.quota.json",
                quota_map(config.providers),
            )
            deps = RouterDeps(
                local=deps.local if deps else None,
                remotes=deps.remotes if deps else None,
                quota=quota,
                request_log=deps.request_log if deps else None,
            )
        router = Outfall(config, deps)

        if auto_load_local and router.local is None:
            router.local = await Outfall._build_local(config.local)

        if not (deps and deps.remotes):
            for p in config.providers:
                if p.enabled:
                    router.remotes.register(p)

        if router.local:
            stats = router.local.stats()
            print(f"[outfall] worker: {stats.model_id} ({stats.status})", file=sys.stderr)
        if router.sanitizer and router.local and router.config.privacy is not None:
            router.sanitizer.reconfigure(router.config.privacy, router.local)
        if router.remotes.list():
            print(f"[outfall] remotes: {', '.join(router.remotes.list())}", file=sys.stderr)

        return router

    def ready(self) -> bool:
        return self.local is not None or len(self.remotes.list()) > 0

    def on_event(self, listener: Callable[[RouterEvent], None]) -> Callable[[], None]:
        self._global_listeners.add(listener)
        return lambda: self._global_listeners.discard(listener)

    def _emit_event(self, ev: RouterEvent) -> None:
        """Record for replay, then fan out.

        The loop is single-threaded, so a listener that reads `event_seq`
        synchronously observes exactly the sequence number of the event it was
        just handed — that is how `/api/events` labels its frames.
        """
        self._event_seq += 1
        self._event_history.append((self._event_seq, ev))
        for listener in self._global_listeners:
            listener(ev)

    @property
    def event_seq(self) -> int:
        """Sequence number of the most recently emitted event."""
        return self._event_seq

    def events_since(self, seq: int) -> list[tuple[int, RouterEvent]]:
        """Replay buffer: every buffered event after `seq`, oldest first."""
        return [(s, ev) for s, ev in self._event_history if s > seq]

    def _note_request(self, entry: RequestLogEntry) -> None:
        """Record a request; rotate the JSONL every so often.

        `rotate()` reads the file to count entries, so it is scheduled rather
        than awaited inline — rotation is housekeeping and must not add
        latency to the request path.
        """
        self.request_log.record(entry)
        self._log_writes += 1
        if self._log_writes % REQUEST_LOG_ROTATE_EVERY == 0:
            with contextlib.suppress(RuntimeError):
                asyncio.create_task(self.request_log.rotate())

    async def apply_config(self, patch: dict) -> None:
        self.config.update(patch)
        if "privacy" in patch:
            self._rebuild_privacy()
        if "providers" in patch:
            self._rebuild_remotes()
        if "local" in patch:
            await self._reload_local()

    def _rebuild_privacy(self) -> None:
        p = self.config.privacy
        if p is None or not p.enabled:
            self.sanitizer = None
            return
        if self.sanitizer:
            assert p is not None
            self.sanitizer.reconfigure(p)
        else:
            self.sanitizer = PrivacySanitizer(p, self.local)

    def _rebuild_remotes(self) -> None:
        for name in self.remotes.list():
            self.remotes.remove(name)
        for p in self.config.providers:
            if p.enabled:
                self.remotes.register(p)
        self.quota.set_quotas(quota_map(self.config.providers))

    @staticmethod
    async def _build_local(ls: LocalModelConfig) -> ILocalProvider | None:
        try:
            if ls.provider == "node-llama-cpp":
                try:
                    from llama_cpp import Llama  # type: ignore[import-not-found]
                except ImportError as err:
                    raise RuntimeError("llama-cpp-python not installed (provider 'node-llama-cpp' needs it)") from err
                llm = Llama(model_path=ls.model_path, n_ctx=ls.n_ctx, n_gpu_layers=ls.n_gpu_layers)
                from outfall.providers.local.llama_cpp import LlamaCppProvider

                provider = LlamaCppProvider(llm)
                await provider.load(
                    ls.model_path,
                    LoadOptions(n_ctx=ls.n_ctx, n_gpu_layers=ls.n_gpu_layers),
                )
                return provider
            if ls.provider == "completions":
                # A host that is only a completion engine: outfall renders the
                # prompt (contracts/worker_protocol.py) and parses the reply, so
                # the model sees exactly the bytes it was trained on.
                host = CompletionHostProvider(
                    ls.base_url or "",
                    ls.model_path,
                    api_key=ls.api_key or None,
                    grammar=ls.grammar,
                )
                await host.load(ls.model_path, LoadOptions(n_ctx=ls.n_ctx))
                return host
            if ls.provider == "openai":
                remote = OpenAICompatProvider(
                    OpenAICompatConfig(
                        name="worker",
                        api_key=ls.api_key or "unused",
                        base_url=ls.base_url,
                        models=[ls.model_path],
                    )
                )
                worker = RemoteWorkerProvider(remote, ls.model_path)
                await worker.load(ls.model_path)
                return worker
            # No silent default. This used to fall through to Ollama, which
            # meant an unrecognised provider quietly became a templating host —
            # the one thing the worker contract cannot survive. One runner:
            # llama.cpp behind "completions" (docs/ROADMAP.md §0.1).
            raise RuntimeError(
                f"unknown local.provider {ls.provider!r} — the worker host is "
                '"completions" (a llama.cpp server), or "openai" for a hosted '
                "chat model as the worker (which cannot relay tool calls)"
            )
        except Exception as err:
            print(
                f"[outfall] local model not loaded ({ls.provider} / {ls.model_path}): {err} — "
                "set it up at /dashboard → CONFIG → LOCAL WORKER (or leave empty to run remote-only)",
                file=sys.stderr,
            )
            return None

    async def _reload_local(self) -> None:
        if self.local:
            with contextlib.suppress(Exception):
                await self.local.unload()
        self.local = await Outfall._build_local(self.config.local)
        if self.sanitizer and self.config.privacy is not None:
            self.sanitizer.reconfigure(self.config.privacy, self.local)

    # ------------------------------------------------------------------
    # Chat entry points
    # ------------------------------------------------------------------

    async def chat(self, message: str, opts: ChatOptions | None = None) -> ChatResult:
        opts = opts or ChatOptions()
        emit = opts.on_event or (lambda ev: None)
        events: list[RouterEvent] = []

        def track(ev: RouterEvent) -> None:
            events.append(ev)
            emit(ev)
            self._emit_event(ev)

        track(create_event("text", {"text": f"You: {message}"}))

        if self.local is None and not self.remotes.list():
            err = "No local model loaded and no remote providers configured."
            track(create_event("error", {"error": err}))
            return ChatResult(text=err, events=events, cost_tracker=self.cost_tracker)

        state = WorkerState(
            messages=[
                {"role": "system", "content": self._worker_prompt(message)},
                {"role": "user", "content": message},
            ],
            iteration=0,
        )

        if self.local:
            result = await self._run_worker(state, track, events, opts.on_token, opts.signal)
            if result:
                return result

        if not self.remotes.list():
            return await self._answer_alone(state, track, events, opts.on_token, opts.signal)

        return await self._delegate(message, state, track, events)

    async def chat_messages(
        self,
        messages: list[ChatMessage],
        opts: ChatMessagesOptions | None = None,
    ) -> ChatResult:
        opts = opts or ChatMessagesOptions()
        emit = opts.on_event or (lambda ev: None)
        events: list[RouterEvent] = []

        def track(ev: RouterEvent) -> None:
            events.append(ev)
            emit(ev)
            self._emit_event(ev)

        if self.local is None and not self.remotes.list():
            err = "No local model loaded and no remote providers configured."
            track(create_event("error", {"error": err}))
            return ChatResult(text=err, events=events, cost_tracker=self.cost_tracker)

        # An agentic turn is relayed, not answered: the calling harness owns the
        # loop, the system prompt and the tool results. See `_is_agentic`.
        if self._is_agentic(messages, opts):
            return await self._relay_agentic(messages, opts, track, events)

        client_systems = [m.get("content", "") for m in messages if m.get("role") == "system" and m.get("content")]
        rest = [m for m in messages if m.get("role") in WIRE_ROLES]
        if client_systems:
            rest = [
                {"role": "user", "content": UNTRUSTED_PREFIX + "\n\n".join(client_systems)},
                *rest,
            ]
        task = ""
        for m in reversed(rest):
            if m.get("role") == "user":
                task = m.get("content", "")
                break
        if task.startswith(UNTRUSTED_PREFIX):
            task = ""
            for m in reversed(rest):
                if m.get("role") == "user" and not m.get("content", "").startswith(UNTRUSTED_PREFIX):
                    task = m.get("content", "")
                    break
        base_system = self._worker_prompt(task or None)
        state = WorkerState(messages=[{"role": "system", "content": base_system}, *rest], iteration=0)

        if opts.target and opts.target.get("mode") == "ask":
            return await self._user_ask(task, opts, track, events)

        if self.local:
            result = await self._run_worker(state, track, events, opts.on_token, opts.signal)
            if result:
                return result

        if opts.target and opts.target.get("mode") == "worker-only":
            msg = "Worker could not answer directly."
            track(create_event("error", {"error": msg}))
            return ChatResult(text=msg, events=events, cost_tracker=self.cost_tracker)

        if not self.remotes.list():
            return await self._answer_alone(state, track, events, opts.on_token, opts.signal)

        return await self._delegate(
            task,
            state,
            track,
            events,
            opts.target,
            opts.on_token,
            opts.temperature,
            opts.max_tokens,
        )

# ------------------------------------------------------------------
    # Worker turn
    # ------------------------------------------------------------------

    async def _run_worker(
        self,
        state: WorkerState,
        track: Callable[[RouterEvent], None],
        events: list[RouterEvent],
        on_token: Callable[[str], None] | None = None,
        signal: Callable[[], bool] | None = None,
    ) -> ChatResult | None:
        """Run the local worker once and decide what happens next.

        Returns the worker's own answer, or `None` to hand the task to
        `_delegate` (the remote path, behind the privacy gate).

        The worker takes a **single turn**. It used to loop: parse a `TOOL` line
        out of the model's text, run it, append the result, and generate again,
        bounded by `maxIterations`. That loop was a hand-rolled harness — it
        needed the model to emit a regex-shaped line (`TOOL file.read {...}`),
        guessed argument names, and kept going when a tool failed, so a trivial
        question could burn the entire iteration budget at ~1 tok/s.

        The loop now lives in the external agent harness that drives this
        router. This method only answers the question the product actually
        asks: *can the local worker handle this itself?* If yes, return the
        answer. If it says it needs more capability, delegate — privacy-gated.
        """
        if signal and signal():
            msg = "Generation cancelled by user."
            track(create_event("text", {"text": f"Worker: {msg}"}))
            return ChatResult(text=msg, events=events, cost_tracker=self.cost_tracker)

        if not self.local:
            return None

        state.iteration = 1

        try:
            gen = await self.local.generate(
                state.messages,
                GenerateOptions(max_tokens=MAX_WORKER_TOKENS, temperature=0.1),
            )
        except Exception as err:
            detail = str(err) or type(err).__name__
            msg = f"Worker error: {detail}"
            track(create_event("error", {"error": msg}))
            return ChatResult(text=msg, events=events, cost_tracker=self.cost_tracker)

        response = gen.text
        self.cost_tracker.record(
            CallRecord(
                timestamp=_utc_now(),
                tier="worker",
                model=self.local.model_id,
                tokens_in=gen.tokens_in,
                tokens_out=gen.tokens_out,
                cost=0,
                latency_ms=gen.latency_ms,
            )
        )
        self._note_request(
            RequestLogEntry(
                ts=_utc_now(),
                kind="worker",
                model=self.local.model_id,
                tokens_in=gen.tokens_in,
                tokens_out=gen.tokens_out,
                cost=0,
                latency_ms=gen.latency_ms,
                ok=True,
            )
        )
        track(create_event("cost_update", self.cost_tracker.summary().to_dict()))

        # Mode 1, unprompted: the worker hits a wall on *how* and asks a teacher
        # for the procedure. Checked before escalation on purpose — asking how to
        # do something locally is strictly better than paying a frontier model to
        # do it and shipping the machine across the boundary to get there.
        #
        # This is the recovery turn, not a loop. It runs at most once per request
        # (state.iteration), because an open-ended tool loop is what used to burn
        # the iteration budget on a trivial question. The worker gets the guide and
        # one chance to act on it.
        if has_ask_signal(response) and not state.asked:
            outcome = await self._auto_ask(response, state, track, events)
            if outcome is not None:
                return outcome
            # The recovery turn can escalate in its own right: the worker got the
            # guide and decided the work still needs a frontier model. That brief
            # is on `state`, so delegate with it. Without this check the outer
            # turn fell through and returned the raw `ASK {...}` line to the user
            # as if it were an answer — the escalation was silently lost.
            if state.delegate_brief.strip():
                track(
                    create_event(
                        "delegation_sent",
                        {"reason": state.delegate_brief, "iteration": state.iteration,
                         "afterAsk": True},
                    )
                )
                return None

        # An ASK the router could not answer is protocol syntax, not an answer.
        # `_auto_ask` documents the intent — a malformed or unroutable envelope
        # "falls through to escalation, which is the safe direction" — but the
        # fall-through used to hand the raw `ASK {...}` line to the client as if
        # the worker had answered, which is how a worker asking a teacher that
        # does not exist surfaced as a line of JSON. Same rule as DELEGATE: the
        # line never reaches the client as prose. Returns None so the caller
        # escalates when remotes exist, or tells the worker to answer itself
        # when they do not.
        if has_ask_signal(response):
            return None

        # Explicit escalation. The worker asking for a stronger model is a
        # legitimate signal — unlike the old capability-refusal regexes, which
        # turned "I can't help with that" into a billable remote call.
        if has_delegate_signal(response):
            if not self.remotes.list():
                # No external model exists, so delegation is not a move today:
                # the worker handles everything itself. The prompt says so, but
                # an untrained worker hands off anyway, and the old answer to
                # that was a protocol error — a 500 for a question the worker
                # was supposed to handle. Tell it plainly, in its own
                # conversation (which is where it decides), and give it one turn
                # to answer directly. Bounded by `state.solo`, like the ask
                # recovery above.
                if not state.solo:
                    state.solo = True
                    state.messages.append({"role": "assistant", "content": response})
                    state.messages.append({"role": "user", "content": SOLO_NUDGE})
                    state.injected.append(SOLO_NUDGE)
                    retry = await self._run_worker(state, track, events, on_token, signal)
                    if retry is not None:
                        return retry
                # It handed off a second time with nowhere to go. Return the
                # situation as a normal completion — a missing provider is a
                # configuration, not a server failure — so the harness gets text
                # instead of a protocol error.
                track(create_event("fallback", {"from": "delegate", "to": "none",
                                                "reason": "no remote provider configured"}))
                return ChatResult(text=SOLO_FALLBACK, events=events,
                                  cost_tracker=self.cost_tracker)

            # The brief is the product's payload, so it has to survive this call.
            # It used to be formatted into the event and then dropped on the
            # floor by `return None`, which meant the remote model was sent the
            # user's own conversation and never saw the task the worker wrote.
            state.delegate_brief = extract_delegate_reason(response)

            # …and the payload has to be usable when it gets there. A brief that
            # points at material still sitting on this machine ("summarise the
            # document I gave you") is a request no external model can act on,
            # and spending a frontier call to find that out is the worst of the
            # available outcomes. `core/brief.py` decides this deterministically
            # and splits the repair by what the one-line protocol allows: when
            # the material is here the worker *cannot* carry it in one line, so
            # `_delegate` attaches it and no turn is spent arguing with the
            # model. Only the case with nothing to attach — a reference to
            # something that is not in the conversation as a block — is the
            # worker's to fix, and it gets one turn.
            #
            # The brief is assigned *before* that turn on purpose: if the second
            # one produces nothing usable, the first is still what the worker
            # authored, and still beats falling back to the conversation.
            check = inspect_brief(state.delegate_brief, state.messages, state.injected)
            if check.rewritable and not state.rebriefed:
                state.rebriefed = True
                track(create_event("brief_incomplete", {**check.to_event(), "action": "rewrite"}))
                nudge = brief_nudge(check.phrase or "")
                state.messages.append({"role": "assistant", "content": response})
                state.messages.append({"role": "user", "content": nudge})
                state.injected.append(nudge)
                retry = await self._run_worker(state, track, events, on_token, signal)
                if retry is not None:
                    # It answered instead of delegating. That is the better
                    # outcome and it is already the caller's result.
                    return retry
                # The retry escalated in its own right: its brief, its event.
                return None

            track(
                create_event(
                    "delegation_sent",
                    {"reason": state.delegate_brief, "iteration": state.iteration},
                )
            )
            return None

        clean = strip_control_tokens(response)
        if not clean:
            return None

        track(create_event("text", {"text": f"Worker: {clean}"}))
        if on_token:
            for chunk in _chunk_text(clean):
                on_token(chunk)
        return ChatResult(
            text=clean,
            events=events,
            cost_tracker=self.cost_tracker,
            # The worker has a cap of its own; if it was reached, the answer is
            # cut short and the client is told so rather than told "stop".
            finish_reason=gen.finish_reason,
        )

    # ------------------------------------------------------------------
    # Alone: no external model exists
    # ------------------------------------------------------------------

    async def _answer_alone(
        self,
        state: WorkerState,
        track: Callable[[RouterEvent], None],
        events: list[RouterEvent],
        on_token: Callable[[str], None] | None = None,
        signal: Callable[[], bool] | None = None,
    ) -> ChatResult:
        """The worker produced no answer and there is nothing to delegate to.

        Reached for the paths that are not an explicit DELEGATE line — an empty
        worker reply, or an ASK the router could not route because no teacher
        exists. Running with no external model is a supported configuration, so
        this is never an error: the worker gets one corrective turn if it has
        not had one yet, and otherwise the situation is stated plainly as a
        normal completion, so a harness gets text instead of a 500.
        """
        if self.local is not None and not state.solo:
            state.solo = True
            state.messages.append({"role": "user", "content": SOLO_NUDGE})
            result = await self._run_worker(state, track, events, on_token, signal)
            if result is not None:
                return result
        track(create_event("fallback", {"from": "worker", "to": "none",
                                        "reason": "no remote provider configured"}))
        return ChatResult(text=SOLO_FALLBACK, events=events, cost_tracker=self.cost_tracker)

    # ------------------------------------------------------------------
    # Agentic relay — the harness owns the loop
    # ------------------------------------------------------------------

    @staticmethod
    def _is_agentic(messages: list[ChatMessage], opts: ChatMessagesOptions) -> bool:
        """Is this turn an agentic one, owned by the calling harness?

        A harness that runs the loop sends tool definitions, tool results, or
        both. The router is then a conduit: the caller's system prompt is its
        contract with the model and its message history is the state — neither
        is ours to rewrite, and nothing here executes a tool. Relay is the
        whole behaviour.
        """
        if opts.tools:
            return True
        return any(m.get("role") == "tool" or m.get("tool_calls") for m in messages)

    async def _relay_agentic(
        self,
        messages: list[ChatMessage],
        opts: ChatMessagesOptions,
        track: Callable[[RouterEvent], None],
        events: list[RouterEvent],
    ) -> ChatResult:
        task = ""
        for m in reversed(messages):
            if m.get("role") == "user":
                content = m.get("content")
                task = content if isinstance(content, str) else ""
                break

        target = opts.target or {}
        if target.get("mode") == "worker-only" and self.local:
            return await self._relay_local(messages, opts, track, events)

        chain = self._build_chain(task, opts.target)
        if not chain:
            # No remote to relay to, or the caller forced the worker: the
            # harness's loop runs against the local model. This is the
            # solo configuration, not a failure.
            return await self._relay_local(messages, opts, track, events)
        return await self._relay_remote(messages, opts, chain, track, events)

    async def _relay_local(
        self,
        messages: list[ChatMessage],
        opts: ChatMessagesOptions,
        track: Callable[[RouterEvent], None],
        events: list[RouterEvent],
    ) -> ChatResult:
        """One local-model turn inside a harness-owned loop.

        Unlike `_run_worker` there is no worker prompt and no DELEGATE/ASK
        parsing: the harness's messages go to the model as written, tools
        included, and whatever comes back — text, tool calls, both — is relayed
        to the caller. Nothing crosses the machine, so the privacy gate does
        not run here; it gates outbound remote calls and nothing else.
        """
        if not self.local:
            msg = "No local model loaded."
            track(create_event("error", {"error": msg}))
            return ChatResult(text=msg, events=events, cost_tracker=self.cost_tracker)

        # Refuse to be truncated. A runtime that cannot hold the prompt drops
        # part of it silently, and the model then answers from a damaged context
        # — tools half-rendered, history with a hole in it. That is the
        # `num_ctx` failure class, so it is an error with the numbers in it
        # rather than something the harness discovers as a weird answer.
        stats = self.local.stats()
        context_max = stats.context_max if stats.context_max > 0 else self.config.local.n_ctx
        needed = _estimate_prompt_tokens(messages, opts.tools)
        if needed + MIN_OUTPUT_TOKENS > context_max:
            tool_note = f" + {len(opts.tools)} tool definition(s)" if opts.tools else ""
            msg = (
                f"Worker context is {context_max} tokens; this turn needs about "
                f"{needed}{tool_note} of prompt and leaves no room to answer. "
                "Nothing was sent — the runtime would truncate the prompt and the "
                "model would answer from a damaged context. Narrow the tool set, "
                "raise local.nCtx, or route this turn to a remote."
            )
            track(
                create_event(
                    "error", {"error": msg, "contextTokens": context_max, "neededTokens": needed}
                )
            )
            return ChatResult(
                text=msg, events=events, cost_tracker=self.cost_tracker, status=400
            )
        # An output request larger than the room left is capped rather than
        # passed on: a runtime asked for more output than its window holds
        # degrades in ways the caller cannot see. The cap is reported back
        # through `finish_reason: length` when it is actually reached.
        max_tokens = min(opts.max_tokens or MAX_WORKER_TOKENS, max(1, context_max - needed))
        try:
            gen = await self.local.generate(
                messages,
                GenerateOptions(
                    max_tokens=max_tokens,
                    temperature=opts.temperature if opts.temperature is not None else 0.1,
                    tools=opts.tools or None,
                    # Tokens flow as they are generated when the caller is
                    # streaming; a provider that cannot stream simply ignores it
                    # and the gateway emits the whole answer at the end.
                    on_token=opts.on_token,
                ),
            )
        except Exception as err:
            detail = str(err) or type(err).__name__
            msg = f"Worker error: {detail}"
            track(create_event("error", {"error": msg}))
            return ChatResult(text=msg, events=events, cost_tracker=self.cost_tracker)
        self.cost_tracker.record(
            CallRecord(
                timestamp=_utc_now(),
                tier="worker",
                model=self.local.model_id,
                tokens_in=gen.tokens_in,
                tokens_out=gen.tokens_out,
                cost=0,
                latency_ms=gen.latency_ms,
            )
        )
        self._note_request(
            RequestLogEntry(
                ts=_utc_now(),
                kind="worker",
                model=self.local.model_id,
                tokens_in=gen.tokens_in,
                tokens_out=gen.tokens_out,
                cost=0,
                latency_ms=gen.latency_ms,
                ok=True,
            )
        )
        track(create_event("cost_update", self.cost_tracker.summary().to_dict()))
        if gen.text:
            # The provider streamed to `on_token` when it could; whatever it did
            # not emit is written by the caller from `result.text`.
            track(create_event("text", {"text": f"Worker: {gen.text}"}))
        return ChatResult(
            text=gen.text,
            tool_calls=gen.tool_calls or None,
            events=events,
            cost_tracker=self.cost_tracker,
            finish_reason=gen.finish_reason,
        )

    async def _relay_remote(
        self,
        messages: list[ChatMessage],
        opts: ChatMessagesOptions,
        chain: list[ChainEntry],
        track: Callable[[RouterEvent], None],
        events: list[RouterEvent],
    ) -> ChatResult:
        """Relay a harness conversation to a remote model, behind the gate.

        Unlike `_delegate` there is no brief: the conversation IS the request,
        because the harness — not the worker — is driving. That is a weaker
        privacy topology and the gate is honest about it: it generalises and
        redacts the whole conversation deterministically, including tool-call
        arguments and tool results, and blocks when something critical survives.
        """
        task_id = str(uuid.uuid4())
        vault = PlaceholderVault()
        sanitized_by_provider: dict[str, dict] = {}
        prev: ChainEntry | None = None
        won: ChainEntry | None = None
        attempted: list[str] = []
        skipped_quotas: list[str] = []
        skipped_budgets: list[str] = []
        spent_dollars = 0.0
        res: ProviderCallResult | None = None
        last_error: str | None = None
        last_error_class: str | None = None

        for target in chain:
            quota = self.quota.state(target.provider)
            if quota and quota.exhausted:
                skipped_quotas.append(f"{target.provider}/{target.model} ({quota.percent_used}%)")
                track(
                    create_event(
                        "quota_skip",
                        {**quota.to_dict(), "provider": target.provider, "model": target.model},
                    )
                )
                continue
            if not self.remotes.get(target.provider):
                continue

            target_max_cost = (
                target.max_cost if target.max_cost is not None else self.config.delegation.defaults.max_cost
            )
            # Tool definitions are part of the prompt. A harness sends ~26 KB
            # of schemas, so leaving them out under-counted agentic turns by
            # roughly 6–7k tokens and let `maxCost` drift.
            budget = budget_for(
                max_cost=target_max_cost,
                pricing=pricing_for(self.config, target.provider),
                est_input_tokens=_estimate_prompt_tokens(messages, opts.tools),
            )
            if budget is None or (budget.dollars is not None and spent_dollars >= budget.dollars):
                skipped_budgets.append(f"{target.provider}/{target.model}")
                track(
                    create_event(
                        "budget_skip",
                        {
                            "provider": target.provider,
                            "model": target.model,
                            "maxCost": target_max_cost,
                            "spent": round(spent_dollars, 6),
                        },
                    )
                )
                continue

            if prev:
                track(
                    create_event(
                        "fallback",
                        {
                            "from": f"{prev.provider}/{prev.model}",
                            "to": f"{target.provider}/{target.model}",
                            "reason": "previous delegation target failed",
                            "attempted": list(attempted),
                            "error": last_error,
                            "errorClass": last_error_class,
                        },
                    )
                )
            attempted.append(f"{target.provider}/{target.model}")

            outbound: list[ChatMessage] = messages
            outbound_tools = opts.tools or None
            sanitized_hits: list[dict] = []
            sanitized_generalised: dict[str, int] = {}
            sanitized_outcome: str | None = None
            if self.sanitizer:
                cached = sanitized_by_provider.get(target.provider)
                if cached:
                    outbound = cached["messages"]
                    outbound_tools = cached["tools"]
                    sanitized_hits = cached["hits"]
                    sanitized_generalised = cached["generalised"]
                else:
                    sres = await self.sanitizer.sanitize(
                        messages,
                        SanitizeRequest(
                            task_id=task_id,
                            target_provider=target.provider,
                            target_model=target.model,
                        ),
                        vault=vault,
                        tools=opts.tools,
                    )
                    if sres.outcome == "blocked":
                        msg = "Delegation blocked: critical information could not be sanitized."
                        track(create_event("error", {"error": msg, "hits": _hit_summaries(sres.hits)}))
                        return ChatResult(text=msg, events=events, cost_tracker=self.cost_tracker)
                    outbound = sres.messages
                    outbound_tools = sres.tools
                    sanitized_hits = [
                        {"label": h.label, "severity": h.severity, "count": len(h.matches)} for h in sres.hits
                    ]
                    sanitized_generalised = dict(sres.generalised)
                    sanitized_by_provider[target.provider] = {
                        "messages": outbound,
                        "tools": outbound_tools,
                        "hits": sanitized_hits,
                        "generalised": sanitized_generalised,
                    }
                    sanitized_outcome = sres.outcome
                if sanitized_outcome or not cached:
                    track(
                        create_event(
                            "privacy_sanitized",
                            {
                                "outcome": sanitized_outcome or "clean",
                                "hits": sanitized_hits,
                                "generalised": sanitized_generalised,
                                "definitions": len(outbound_tools or []),
                                "taskId": task_id,
                            },
                        )
                    )

            # Hold the estimated spend *before* the network call. Checking
            # `state()` here and recording after the response left a window
            # where parallel harness requests all passed the same check.
            estimate = _estimate_prompt_tokens(outbound, outbound_tools) + min(
                budget.cap_with(opts.max_tokens), QUOTA_OUTPUT_RESERVE
            )
            reservation = self.quota.reserve(target.provider, estimate)
            if reservation is None:
                qstate = self.quota.state(target.provider)
                skipped_quotas.append(f"{target.provider}/{target.model} (reservation)")
                track(
                    create_event(
                        "quota_skip",
                        {
                            **(qstate.to_dict() if qstate else {}),
                            "provider": target.provider,
                            "model": target.model,
                            "estimated": estimate,
                            "reason": "reservation",
                        },
                    )
                )
                continue

            track(
                create_event(
                    "delegation_sent",
                    {
                        "provider": target.provider,
                        "model": target.model,
                        "contextSize": len(messages),
                        "attempted": list(attempted),
                        "agentic": True,
                    },
                )
            )

            tap = RehydratingTap(vault, opts.on_token) if opts.on_token is not None else None
            try:
                timeout_sec = self.config.delegation.defaults.timeout_sec or 120
                async with asyncio.timeout(timeout_sec):
                    res = await self.remotes.call(
                        target.provider,
                        target.model,
                        outbound,
                        ProviderCallOptions(
                            max_tokens=budget.cap_with(opts.max_tokens),
                            temperature=opts.temperature,
                            stream=opts.on_token is not None,
                            on_token=tap.push if tap is not None else None,
                            tools=outbound_tools,
                            tool_choice=opts.tool_choice,
                        ),
                    )
            except asyncio.CancelledError:
                # A disconnected client must not keep its reservation held for
                # the rest of the quota window.
                self.quota.release(reservation)
                raise
            except Exception as exc:
                self.quota.release(reservation)
                if tap is not None:
                    tap.flush()
                detail = _error_detail(exc)
                partial_out = estimate_tokens(tap.emitted) if tap is not None and tap.emitted else 0
                if tap is not None and tap.emitted > 0:
                    # A delta is already on the wire. Falling through to the
                    # next provider would append its answer to this one, so the
                    # stream ends here with an explicit error frame instead.
                    msg = (
                        f"Remote {target.provider}/{target.model} failed mid-stream "
                        f"after {tap.emitted} characters: {detail}"
                    )
                    track(
                        create_event(
                            "error",
                            {
                                "error": msg,
                                "provider": target.provider,
                                "model": target.model,
                                "errorClass": type(exc).__name__,
                                "detail": detail,
                                "midStream": True,
                                "tokensOut": partial_out,
                            },
                        )
                    )
                    self.quota.record(
                        target.provider,
                        _estimate_prompt_tokens(outbound, outbound_tools) + partial_out,
                    )
                    self._note_request(
                        RequestLogEntry(
                            ts=_utc_now(),
                            kind="remote",
                            provider=target.provider,
                            model=target.model,
                            tokens_in=_estimate_prompt_tokens(outbound, outbound_tools),
                            tokens_out=partial_out,
                            cost=0,
                            latency_ms=0,
                            ok=False,
                            error=detail,
                        )
                    )
                    return ChatResult(
                        text="",
                        events=events,
                        cost_tracker=self.cost_tracker,
                        status=502,
                    )
                last_error = detail
                last_error_class = type(exc).__name__
                prev = target
                continue
            if tap is not None:
                tap.flush()
            won = target
            self.quota.settle(reservation, res.tokens_in + res.tokens_out)
            break

        if res is None:
            notes = ""
            if skipped_quotas:
                notes += f" (quota-exhausted: {', '.join(skipped_quotas)})"
            if skipped_budgets:
                notes += f" (budget-exhausted: {', '.join(skipped_budgets)})"
            plural = "" if len(attempted) == 1 else "s"
            err = (
                f"Delegation failed on all {len(attempted) or 'available'} target{plural}: "
                f"{', '.join(attempted) or 'none'}{notes}."
            )
            track(create_event("error", {"error": err}))
            return ChatResult(text=err, events=events, cost_tracker=self.cost_tracker)

        track(
            create_event(
                "delegation_result",
                {
                    "taskId": task_id,
                    "success": True,
                    "summary": res.content[:120],
                    "model": res.model,
                    "cost": res.cost,
                    "tokensIn": res.tokens_in,
                    "tokensOut": res.tokens_out,
                },
            )
        )
        self.cost_tracker.record(
            CallRecord(
                timestamp=_utc_now(),
                tier="remote",
                provider=won.provider if won else None,
                model=won.model if won else None,
                tokens_in=res.tokens_in,
                tokens_out=res.tokens_out,
                cost=res.cost,
                latency_ms=res.latency_ms or 0,
            )
        )
        self._note_request(
            RequestLogEntry(
                ts=_utc_now(),
                kind="remote",
                provider=won.provider if won else None,
                model=won.model if won else None,
                tokens_in=res.tokens_in,
                tokens_out=res.tokens_out,
                cost=res.cost,
                latency_ms=res.latency_ms or 0,
                ok=True,
            )
        )
        track(create_event("cost_update", self.cost_tracker.summary().to_dict()))

        # Placeholders went out; originals come back for everything the
        # harness will act on — the text AND the tool-call arguments, because
        # the harness executes those locally and a placeholder would be
        # executed as a literal.
        text = vault.rehydrate(res.content)
        privacy_cfg = self.config.privacy
        tool_calls, rehydrated_args, withheld_args = _rehydrate_tool_calls(
            vault,
            res.tool_calls,
            mode=privacy_cfg.rehydrate_tool_args if privacy_cfg else "always",
            safe_tools=privacy_cfg.rehydrate_safe_tools if privacy_cfg else None,
        )
        if rehydrated_args or withheld_args:
            track(
                create_event(
                    "tool_args_rehydrated",
                    {
                        "rehydrated": rehydrated_args,
                        "withheld": withheld_args,
                        "mode": privacy_cfg.rehydrate_tool_args if privacy_cfg else "always",
                    },
                )
            )
        display = text[:300] + "..." if len(text) > 300 else text
        if display:
            track(create_event("text", {"text": f"Remote: {display}"}))
        return ChatResult(
            text=text,
            tool_calls=tool_calls or None,
            rehydrated_tool_args=rehydrated_args or None,
            withheld_tool_args=withheld_args or None,
            events=events,
            cost_tracker=self.cost_tracker,
        )

    # ------------------------------------------------------------------
    # Delegation
    # ------------------------------------------------------------------

    async def _delegate(
        self,
        message: str,
        state: WorkerState,
        track: Callable[[RouterEvent], None],
        events: list[RouterEvent],
        target_hint: TargetHint | None = None,
        on_token: Callable[[str], None] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> ChatResult:
        chain = self._build_chain(message, target_hint)
        if not chain:
            err = "No matching delegation target found and no fallback configured."
            track(create_event("error", {"error": err}))
            return ChatResult(text=err, events=events, cost_tracker=self.cost_tracker)

        task_id = str(uuid.uuid4())
        # What actually crosses the boundary.
        #
        # If the worker escalated, its brief IS the request. Forwarding
        # `state.messages` here sent the remote model the user's own
        # conversation with the generalisation floor applied — safe, but it made
        # the regex the author and reduced the worker to a yes/no gate. The brief
        # is the product's whole claim: a description of the problem, written for
        # a model that cannot see this machine.
        #
        # Falling back to the conversation when no brief exists is deliberate: that
        # means there was no local worker, or it returned nothing usable, so nobody
        # authored anything and there is nothing to honour but the user's words.
        # The floor still runs over either shape.
        #
        # One repair happens here, and only here, so every path that reaches a
        # provider gets it — the ask-recovery escalation included: a brief that
        # points at material it could not carry is sent with that material
        # attached underneath it (`core/brief.py`). A `DELEGATE` line is one
        # line by construction, so a worker cannot paste a document into it; the
        # attachment is the mechanism for content, not a punishment for a bad
        # brief. The brief stays first and stays the request — the rest of the
        # conversation, and the harness's system prompt, still do not travel —
        # and the gate runs over the result either way, so an attached document
        # is redacted exactly like an authored one.
        brief = state.delegate_brief.strip()
        context_messages: list[ChatMessage]
        if brief:
            request_text = brief
            check = inspect_brief(brief, state.messages, state.injected)
            if check.attachable and check.payload is not None:
                request_text, omitted = attach_material(brief, check.payload)
                track(
                    create_event(
                        "brief_incomplete",
                        {
                            **check.to_event(),
                            "action": "attached",
                            "attachedChars": check.payload.chars - omitted,
                            "omittedChars": omitted,
                        },
                    )
                )
            context_messages = [{"role": "user", "content": request_text}]
        else:
            context_messages = [m for m in state.messages if m.get("role") != "system"]
        sanitized_by_provider: dict[str, dict] = {}
        prev: ChainEntry | None = None
        result: DelegationResult | None = None
        won: ChainEntry | None = None
        attempted: list[str] = []
        skipped_quotas: list[str] = []
        skipped_budgets: list[str] = []
        spent_dollars = 0.0
        last_error: str | None = None
        last_error_class: str | None = None
        # Reversible placeholders for this request: the gate registers what it
        # generalised, and the remote's answer is rehydrated before it reaches
        # the client. Request-scoped, never serialised — see privacy/vault.py.
        vault = PlaceholderVault()

        for target in chain:
            quota = self.quota.state(target.provider)
            if quota and quota.exhausted:
                skipped_quotas.append(f"{target.provider}/{target.model} ({quota.percent_used}%)")
                track(
                    create_event(
                        "quota_skip",
                        {**quota.to_dict(), "provider": target.provider, "model": target.model},
                    )
                )
                continue
            if not self.remotes.get(target.provider):
                continue

            # Budget. `maxCost` is an enforced bound now (core/policy.py), not
            # prose in the prompt: with pricing configured it becomes a hard
            # output-token cap, and a target whose input alone already spends
            # the budget is skipped before anything leaves. Failures also spend
            # — `spent_dollars` accumulates them, so a fallback chain cannot
            # burn ten budgets by failing ten times.
            target_max_cost = (
                target.max_cost if target.max_cost is not None else self.config.delegation.defaults.max_cost
            )
            budget = budget_for(
                max_cost=target_max_cost,
                pricing=pricing_for(self.config, target.provider),
                est_input_tokens=_estimate_prompt_tokens(context_messages, None),
            )
            if budget is None or (budget.dollars is not None and spent_dollars >= budget.dollars):
                skipped_budgets.append(f"{target.provider}/{target.model}")
                track(
                    create_event(
                        "budget_skip",
                        {
                            "provider": target.provider,
                            "model": target.model,
                            "maxCost": target_max_cost,
                            "spent": round(spent_dollars, 6),
                        },
                    )
                )
                continue

            if prev:
                track(
                    create_event(
                        "fallback",
                        {
                            "from": f"{prev.provider}/{prev.model}",
                            "to": f"{target.provider}/{target.model}",
                            "reason": "previous delegation target failed",
                            "attempted": list(attempted),
                            "error": last_error,
                            "errorClass": last_error_class,
                        },
                    )
                )
            attempted.append(f"{target.provider}/{target.model}")

            outbound: list[ChatMessage] = context_messages
            sanitized_hits: list[dict] = []
            sanitized_generalised: dict[str, int] = {}
            sanitized_outcome: str | None = None
            # The gate is unconditional while privacy is enabled.
            # `legacyDelegation` used to reach this line and skip the whole gate;
            # it no longer does — see core/policy.py. A config that still carries
            # the flag gets a warning in /api/status, not a silent bypass.
            if self.sanitizer:
                cached = sanitized_by_provider.get(target.provider)
                if cached:
                    outbound = cached["messages"]
                    sanitized_hits = cached["hits"]
                    sanitized_generalised = cached["generalised"]
                else:
                    sres = await self.sanitizer.sanitize(
                        context_messages,
                        SanitizeRequest(
                            task_id=task_id,
                            target_provider=target.provider,
                            target_model=target.model,
                        ),
                        vault=vault,
                    )
                    if sres.outcome == "blocked":
                        msg = "Delegation blocked: critical information could not be sanitized."
                        track(create_event("error", {"error": msg, "hits": _hit_summaries(sres.hits)}))
                        return ChatResult(text=msg, events=events, cost_tracker=self.cost_tracker)
                    outbound = sres.messages
                    sanitized_hits = [
                        {"label": h.label, "severity": h.severity, "count": len(h.matches)} for h in sres.hits
                    ]
                    sanitized_generalised = dict(sres.generalised)
                    sanitized_by_provider[target.provider] = {
                        "messages": outbound,
                        "hits": sanitized_hits,
                        "generalised": sanitized_generalised,
                    }
                    sanitized_outcome = sres.outcome
                if sanitized_outcome or not cached:
                    track(
                        create_event(
                            "privacy_sanitized",
                            {
                                "outcome": sanitized_outcome or "clean",
                                "hits": sanitized_hits,
                                # What the *generalisation* stage removed (paths,
                                # hosts, repo names, emails). Without this the event
                                # said "generalised" with an empty hits list, and
                                # the dashboard had nothing to show for it.
                                "generalised": sanitized_generalised,
                                "taskId": task_id,
                            },
                        )
                    )

            estimate = _estimate_prompt_tokens(outbound, None) + min(
                budget.cap_with(max_tokens), QUOTA_OUTPUT_RESERVE
            )
            reservation = self.quota.reserve(target.provider, estimate)
            if reservation is None:
                qstate = self.quota.state(target.provider)
                skipped_quotas.append(f"{target.provider}/{target.model} (reservation)")
                track(
                    create_event(
                        "quota_skip",
                        {
                            **(qstate.to_dict() if qstate else {}),
                            "provider": target.provider,
                            "model": target.model,
                            "estimated": estimate,
                            "reason": "reservation",
                        },
                    )
                )
                continue

            track(
                create_event(
                    "delegation_sent",
                    {
                        "provider": target.provider,
                        "model": target.model,
                        "contextSize": len(context_messages),
                        "attempted": list(attempted),
                    },
                )
            )

            sanitized_task = message
            for m in reversed(outbound):
                if m.get("role") == "user":
                    sanitized_task = m.get("content", "")
                    break

            delegation = Delegation(
                taskId=task_id,
                task=sanitized_task,
                context=[
                    ContextItem(type="snippet", content=f"{m.get('role', '')}: {m.get('content', '')}")
                    for m in outbound
                ],
                allowedTools=[],
                constraints=TaskConstraints(
                    maxIterations=target.max_iterations or self.config.delegation.defaults.max_iterations,
                    maxCost=target_max_cost,
                    timeoutSec=self.config.delegation.defaults.timeout_sec,
                    maxOutputTokens=budget.cap_with(max_tokens),
                ),
                responseFormat=ResponseFormat(
                    requiredSections=["analysis", "changes"],
                    includeCodeBlocks=True,
                    includeExplanation=True,
                ),
            )

            # Stream through the vault so a placeholder split across chunks is
            # never emitted raw and never shown as `[email]` to the client
            # either — the tap rehydrates before the sink sees it.
            tap = RehydratingTap(vault, on_token) if on_token is not None else None
            res = await self._call_remote(
                target.provider,
                target.model,
                delegation,
                tap.push if tap is not None else None,
                temperature,
                budget.cap_with(max_tokens),
            )
            if tap is not None:
                tap.flush()
            if res.success:
                result = res
                won = target
                self.quota.settle(reservation, res.tokens_in + res.tokens_out)
                break
            detail = res.error or "Delegation failed without a reason."
            self.quota.release(reservation)
            partial_out = estimate_tokens(tap.emitted) if tap is not None and tap.emitted else 0
            if tap is not None and tap.emitted > 0:
                msg = (
                    f"Remote {target.provider}/{target.model} failed mid-stream "
                    f"after {tap.emitted} characters: {detail}"
                )
                track(
                    create_event(
                        "error",
                        {
                            "error": msg,
                            "provider": target.provider,
                            "model": target.model,
                            "errorClass": detail.split(":", 1)[0],
                            "detail": detail,
                            "midStream": True,
                            "tokensOut": partial_out,
                        },
                    )
                )
                self.quota.record(
                    target.provider,
                    _estimate_prompt_tokens(outbound, None) + partial_out,
                )
                self._note_request(
                    RequestLogEntry(
                        ts=_utc_now(),
                        kind="remote",
                        provider=target.provider,
                        model=target.model,
                        tokens_in=_estimate_prompt_tokens(outbound, None),
                        tokens_out=partial_out,
                        cost=0,
                        latency_ms=0,
                        ok=False,
                        error=detail,
                    )
                )
                return ChatResult(
                    text="",
                    events=events,
                    cost_tracker=self.cost_tracker,
                    status=502,
                )
            last_error = detail
            last_error_class = detail.split(":", 1)[0] if ":" in detail else "Error"
            spent_dollars += res.cost
            prev = target

        if not result:
            notes = ""
            if skipped_quotas:
                notes += f" (quota-exhausted: {', '.join(skipped_quotas)})"
            if skipped_budgets:
                notes += f" (budget-exhausted: {', '.join(skipped_budgets)})"
            plural = "" if len(attempted) == 1 else "s"
            err = (
                f"Delegation failed on all {len(attempted) or 'available'} target{plural}: "
                f"{', '.join(attempted) or 'none'}{notes}."
            )
            track(create_event("error", {"error": err}))
            return ChatResult(text=err, events=events, cost_tracker=self.cost_tracker)

        track(create_event("delegation_result", result.model_dump(by_alias=True)))

        self.cost_tracker.record(
            CallRecord(
                timestamp=_utc_now(),
                tier="remote",
                provider=won.provider if won else None,
                model=won.model if won else None,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                cost=result.cost,
                latency_ms=result.latency_ms or 0,
            )
        )
        self._note_request(
            RequestLogEntry(
                ts=_utc_now(),
                kind="remote",
                provider=won.provider if won else None,
                model=won.model if won else None,
                tokens_in=result.tokens_in,
                tokens_out=result.tokens_out,
                cost=result.cost,
                latency_ms=result.latency_ms or 0,
                ok=True,
            )
        )
        track(create_event("cost_update", self.cost_tracker.summary().to_dict()))

        # The remote only ever saw placeholders; put the originals back before
        # the client sees the answer. The `delegation_result` event above keeps
        # the boundary view on purpose — what actually crossed.
        text = vault.rehydrate(result.details or result.summary)
        display = text[:300] + "..." if len(text) > 300 else text
        track(create_event("text", {"text": f"Remote: {display}"}))
        return ChatResult(text=text, events=events, cost_tracker=self.cost_tracker)

    async def _call_remote(
        self,
        provider_name: str,
        model: str,
        d: Delegation,
        on_token: Callable[[str], None] | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> DelegationResult:
        context_str = "\n\n".join(f"--- {c.path or c.type} ---\n{c.content}" for c in d.context)
        format_req = "\n".join(
            x
            for x in [
                "Required response format:",
                f"- sections: {', '.join(d.response_format.required_sections)}",
                "- include code blocks where relevant" if d.response_format.include_code_blocks else "",
                "- explain your reasoning briefly" if d.response_format.include_explanation else "",
                # The limit is enforced below as a hard token cap, not requested
                # here as prose. Telling a model to self-police a bound it does
                # not measure is not enforcement.
                f"- stay within about {max_tokens or d.constraints.max_output_tokens} tokens",
            ]
            if x
        )
        prompt = f"{d.task}\n\n{'Context:\n' + context_str + '\n\n' if context_str else ''}{format_req}"

        timeout_sec = d.constraints.timeout_sec or 120
        try:
            async with asyncio.timeout(timeout_sec):
                res: ProviderCallResult = await self.remotes.call(
                    provider_name,
                    model,
                    [
                        {"role": "system", "content": self._remote_prompt()},
                        {"role": "user", "content": prompt},
                    ],
                    ProviderCallOptions(
                        max_tokens=max_tokens or d.constraints.max_output_tokens,
                        temperature=temperature,
                        stream=on_token is not None,
                        on_token=on_token,
                    ),
                )
            return DelegationResult(
                taskId=d.task_id,
                success=True,
                summary=res.content[:120],
                details=res.content,
                artifacts=[],
                cost=res.cost,
                tokensIn=res.tokens_in,
                tokensOut=res.tokens_out,
                latencyMs=res.latency_ms,
            )
        except TimeoutError:
            return DelegationResult(
                taskId=d.task_id,
                success=False,
                summary="Delegation failed",
                details="",
                artifacts=[],
                cost=0,
                tokensIn=0,
                tokensOut=0,
                error=f"TimeoutError: Delegation timed out after {timeout_sec}s",
            )
        except Exception as err:
            return DelegationResult(
                taskId=d.task_id,
                success=False,
                summary="Delegation failed",
                details="",
                artifacts=[],
                cost=0,
                tokensIn=0,
                tokensOut=0,
                error=_error_detail(err),
            )

    # ------------------------------------------------------------------
    # Teacher — ASK / AID competency aid
    # ------------------------------------------------------------------

    def _build_teacher_chain(self, ask_text: str) -> list[ChainEntry]:
        """Teacher chain: taskPattern match first, otherwise the pattern-less
        targets in order (the cheap default tier)."""
        teacher = self.config.teacher
        if not teacher or not teacher.targets:
            return []
        chain: list[ChainEntry] = []
        seen: set[str] = set()

        def push(provider: str, model: str) -> None:
            if not provider or not self.remotes.get(provider):
                return
            key = f"{provider}/{model}"
            if key in seen:
                return
            seen.add(key)
            chain.append(ChainEntry(provider=provider, model=model))

        safe_input = ask_text[:500]
        matched = None
        for t in teacher.targets:
            if not t.task_pattern:
                continue
            if len(t.task_pattern) > 100:
                continue
            try:
                if re.search(t.task_pattern, safe_input, re.IGNORECASE):
                    matched = t
                    break
            except re.error:
                continue

        if matched:
            push(matched.provider, matched.model)
            for f in matched.fallback or []:
                push(f.provider, f.model)
        else:
            for t in teacher.targets:
                if not t.task_pattern:
                    push(t.provider, t.model)
                    for f in t.fallback or []:
                        push(f.provider, f.model)
        return chain

    async def _auto_ask(
        self,
        response: str,
        state: WorkerState,
        track: Callable[[RouterEvent], None],
        events: list[RouterEvent],
    ) -> ChatResult | None:
        """Handle a worker-initiated ASK. Returns None to fall through.

        The envelope is the only thing transmitted, and it goes to a teacher for
        *instruction*, never for work. A malformed envelope is reported and
        ignored rather than retried — the worker falls through to escalation,
        which is the safe direction.
        """
        parsed = parse_ask(response)
        if parsed is None:
            return None
        if not parsed.ok:
            track(create_event("ask_rejected", {"reason": parsed.reason or "invalid",
                                                "extras": parsed.extras}))
            return None

        state.asked = True
        payload = parsed.payload or {}
        goal = str(payload.get("goal") or "")
        tools = [str(t) for t in (payload.get("tools") or [])]

        # `_ask_help` emits ask_sent / ask_result itself, on the same tracker.
        # Emitting them here too double-counted both in the event log and in the
        # dashboard console.
        out = await self._ask_help(goal, tools, track)
        if out is None:
            track(create_event("ask_rejected", {"reason": "teacher did not answer"}))
            return None

        # Hand the guide back to the worker and give it one turn to act on it.
        # This is the turn boundary Mode 1 needed: without it the worker had
        # nowhere to put an AID and the whole path was user-triggered only.
        guide = str(out.get("instruction") or "")
        state.messages.append({"role": "tool", "content": f"AID\n{guide}"})

        recovered = await self._run_worker(state, track, events)
        if recovered is not None:
            return recovered

        # The worker asked again after the guide. That is the end of the road:
        # escalate rather than loop, carrying whatever brief it produced.
        return None

    async def _ask_help(
        self,
        goal: str,
        tools: list[str],
        track: Callable[[RouterEvent], None],
        force: bool = False,
    ) -> dict | None:
        """Ask the teacher chain for instructions; never for work.

        Returns {"instruction", "provider", "model", "from_knowledge"} or None.
        Knowledge recall serves cached lessons; the envelope is pattern-gated;
        session dedupe skips repeat asks; the answer is stored as a knowledge
        note so the next identical ask costs $0.
        """
        # 1. knowledge recall
        if self._knowledge:
            notes = self._knowledge.recall(goal, tools)
            if notes:
                top = notes[0]
                self._ask_stats["knowledgeHits"] += 1
                track(
                    create_event(
                        "knowledge_hit",
                        {
                            "signature": top["signature"],
                            "goal": goal,
                            "uses": top.get("uses", 0),
                        },
                    )
                )
                if not force:
                    source = top.get("source") or {}
                    return {
                        "instruction": str(top.get("instruction", "")),
                        "provider": str(source.get("provider", "")),
                        "model": str(source.get("model", "")),
                        "from_knowledge": True,
                    }

        # 2. teacher availability
        chain = self._build_teacher_chain(goal)
        if not chain:
            self._ask_stats["rejected"] += 1
            track(create_event("ask_rejected", {"goal": goal, "reason": "no teacher target available"}))
            return None

        # 3. canonical envelope + privacy gate
        env = canonical_envelope({"goal": goal, "tools": tools, "attempt": None, "errorClass": None})
        task_id = str(uuid.uuid4())
        # Same reversible placeholders as the delegation path: the teacher only
        # sees the generalised envelope, and its instruction is rehydrated
        # before the worker (local) reads it.
        vault = PlaceholderVault()
        # The gate is unconditional while privacy is enabled — teaching is as
        # outbound as delegating. `legacyDelegation` no longer skips it (policy.py).
        if self.sanitizer:
            sres = await self.sanitizer.sanitize(
                [{"role": "user", "content": env}],
                SanitizeRequest(task_id=task_id, target_provider="teacher", target_model="ask"),
                vault=vault,
            )
            if sres.outcome == "blocked":
                self._ask_stats["rejected"] += 1
                track(
                    create_event(
                        "ask_rejected",
                        {
                            "goal": goal,
                            "reason": "privacy gate blocked the envelope",
                            "hits": _hit_summaries(sres.hits),
                        },
                    )
                )
                track(create_event("error", {"error": "ASK blocked: critical information could not be sanitized."}))
                return None
            if sres.outcome != "pass" and sres.messages:
                content = sres.messages[0].get("content", "")
                if content:
                    env = content
        env = str(env)

        # 4. session dedupe
        if env in self._ask_cache:
            self._ask_stats["cacheHits"] += 1
            track(create_event("ask_result", {"goal": goal, "cache": True}))
            return {"instruction": self._ask_cache[env], "provider": "", "model": "", "from_knowledge": False}

        # 5. teacher chain loop (quota → call → fallback)
        attempted: list[str] = []
        skipped_quotas: list[str] = []
        prev: ChainEntry | None = None
        timeout_sec = self.config.delegation.defaults.timeout_sec
        for target in chain:
            quota = self.quota.state(target.provider)
            if quota and quota.exhausted:
                skipped_quotas.append(f"{target.provider}/{target.model} ({quota.percent_used}%)")
                track(
                    create_event(
                        "quota_skip",
                        {**quota.to_dict(), "provider": target.provider, "model": target.model},
                    )
                )
                continue
            if prev:
                track(
                    create_event(
                        "fallback",
                        {
                            "from": f"{prev.provider}/{prev.model}",
                            "to": f"{target.provider}/{target.model}",
                            "reason": "previous teacher target failed",
                            "attempted": list(attempted),
                        },
                    )
                )
            attempted.append(f"{target.provider}/{target.model}")
            ask_messages: list[dict[str, Any]] = [
                {"role": "system", "content": self._teacher_prompt()},
                {
                    "role": "user",
                    "content": (
                        f"ASK envelope: {env}\n\nReturn a concise, concrete instruction. "
                        "Suggest ONLY tools listed in the envelope."
                    ),
                },
            ]
            estimate = _estimate_prompt_tokens(ask_messages, None) + 800
            reservation = self.quota.reserve(target.provider, estimate)
            if reservation is None:
                qstate = self.quota.state(target.provider)
                skipped_quotas.append(f"{target.provider}/{target.model} (reservation)")
                track(
                    create_event(
                        "quota_skip",
                        {
                            **(qstate.to_dict() if qstate else {}),
                            "provider": target.provider,
                            "model": target.model,
                            "estimated": estimate,
                            "reason": "reservation",
                        },
                    )
                )
                continue
            self._ask_stats["remoteAsks"] += 1
            track(
                create_event(
                    "ask_sent",
                    {
                        "goal": goal,
                        "provider": target.provider,
                        "model": target.model,
                        "envelopeChars": len(env),
                    },
                )
            )
            try:
                async with asyncio.timeout(timeout_sec):
                    res: ProviderCallResult = await self.remotes.call(
                        target.provider,
                        target.model,
                        ask_messages,
                        ProviderCallOptions(max_tokens=800, temperature=0.3),
                    )
            except asyncio.CancelledError:
                self.quota.release(reservation)
                raise
            except Exception:
                self.quota.release(reservation)
                prev = target
                continue
            if not res.content.strip():
                self.quota.release(reservation)
                prev = target
                continue
            aid = vault.rehydrate(res.content.strip())

            self.cost_tracker.record(
                CallRecord(
                    timestamp=_utc_now(),
                    tier="remote",
                    provider=target.provider,
                    model=target.model,
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                    cost=res.cost,
                    latency_ms=res.latency_ms or 0,
                )
            )
            self._note_request(
                RequestLogEntry(
                    ts=_utc_now(),
                    kind="remote",
                    provider=target.provider,
                    model=target.model,
                    tokens_in=res.tokens_in,
                    tokens_out=res.tokens_out,
                    cost=res.cost,
                    latency_ms=res.latency_ms or 0,
                    ok=True,
                )
            )
            self.quota.settle(reservation, res.tokens_in + res.tokens_out)
            self._ask_cache[env] = aid
            if self._knowledge:
                self._knowledge.write(
                    goal,
                    tools,
                    aid,
                    {"provider": target.provider, "model": target.model},
                )
            if self.sanitizer and self.sanitizer.audit.enabled:
                await self.sanitizer.audit.record(
                    AuditEntry(
                        timestamp=_utc_now(),
                        task_id=task_id,
                        target_provider=target.provider,
                        target_model=target.model,
                        outcome="ask",  # type: ignore[arg-type]
                        hits=[],
                        messages_in=0,
                        messages_out=0,
                        chars_in=len(env),
                        chars_out=len(aid),
                        kind="ask",
                        sent_keys=["goal", "tools"],
                    )
                )
            track(
                create_event(
                    "ask_result",
                    {
                        "goal": goal,
                        "provider": target.provider,
                        "model": target.model,
                        "instructionChars": len(aid),
                    },
                )
            )
            return {"instruction": aid, "provider": target.provider, "model": target.model, "from_knowledge": False}

        note = (
            f"ASK failed on all {'available' if skipped_quotas else len(attempted) or 'available'} "
            f"target{'s' if len(attempted) != 1 else ''}: {', '.join(attempted) or 'none'}"
        )
        if skipped_quotas:
            note += f" (quota-exhausted: {', '.join(skipped_quotas)})"
        self._ask_stats["rejected"] += 1
        track(create_event("ask_rejected", {"goal": goal, "reason": note}))
        return None

    async def _user_ask(
        self,
        task: str,
        opts: ChatMessagesOptions,
        track: Callable[[RouterEvent], None],
        events: list[RouterEvent],
    ) -> ChatResult:
        """User-triggered ASK: `?ask …` (CLI) or target {mode: "ask"} (API).

        Never counts against the worker's auto-ask budget; a knowledge hit is
        served locally unless force=True (target hint `force`).

        The knowledge cache is local, so it is consulted before the teacher check
        and serves even with no provider configured — this path used to bail out
        before recall, which made "no remote" look like "no answer exists at all".
        """
        # No local tool surface, so the envelope advertises no tools. The teacher
        # is asked for guidance, not for tool execution.
        tgt = opts.target
        force = tgt is not None and bool(tgt.get("force"))
        out = await self._ask_help(task, [], track, force=force)
        if out is None:
            if not self.remotes.list():
                msg = "No remote provider configured — no teacher available."
            else:
                msg = "ASK failed — the teacher did not answer."
            track(create_event("error", {"error": msg}))
            return ChatResult(text=msg, events=events, cost_tracker=self.cost_tracker)
        if out.get("from_knowledge"):
            text = f"[local knowledge] {out['instruction']}"
            if not force and self.remotes.list():
                text += "\n(teacher not consulted — ask again with `force` to hit the teacher anyway)"
        else:
            provider = out.get("provider", "?")
            model = out.get("model", "?")
            text = f"[teacher {provider}/{model}]\n{out['instruction']}"
        return ChatResult(text=text, events=events, cost_tracker=self.cost_tracker)

    # ------------------------------------------------------------------
    # Prompts
    # ------------------------------------------------------------------

    def _style_directive(self, mode: StyleMode | None, kind: str) -> str:
        if mode == "caveman":
            return (
                "\nStyle: respond in short, direct caveman-style sentences. Minimal filler words, zero\n"
                "fluff, keep every technical detail and fact intact. Short sentences beat long ones.\n"
                '(Example: "Diff apply. Tests pass. Done." not "I have successfully applied the changes...")'
            )
        if mode == "terse":
            return (
                "\nStyle: be terse — the shortest correct answer. Prefer concrete content (code, data,\n"
                "facts) over prose. No disclaimers, no summaries, no polite padding."
            )
        return ""

    def _worker_prompt(self, goal: str | None = None) -> str:
        if self.worker_prompt_override is not None:
            return self.worker_prompt_override(self, goal)
        return self.default_worker_prompt(goal)

    def default_worker_prompt(self, goal: str | None = None) -> str:
        """The built-in worker prompt.

        Deliberately short. A small model latches onto the most salient thing in
        its instructions, so a long tool-calling spec made it emit protocol
        syntax instead of answers. The worker has exactly two moves now — answer
        it, or escalate.

        The escalation line carries **the task, not the reason**. An earlier
        version asked for "one short reason", which failed twice at once: the
        remote model received no work to do, and the reason itself restated the
        user's context verbatim ("refactor code in src/auth/login.ts…") so the
        machine details left anyway. The line is read by a stranger, so it
        describes the problem and omits the machine.

        The `privacy/generalise.py` floor runs underneath regardless of what the
        model produces, so an untrained worker is still safe — just less fluent
        than a fine-tuned one.

        The prompt is **remote-aware**: delegation is only offered as a move when
        an external model actually exists. With no provider configured the worker
        is told it is alone and must handle everything itself. That is not a
        nicety — the prompt actively taught a base model to delegate ("when the
        task genuinely needs a stronger model"), so asking an untrained worker
        *what model are you* produced an escalation to a provider that did not
        exist, and the request died as a 500. Delegation is now offered only
        where it can go.
        """
        style = self._style_directive(self.config.style.worker if self.config.style else None, "worker")
        model_id = self.local.model_id if self.local else "the local model"
        head = (
            f"You are the local worker inside Outfall, running as {model_id} on the user's own\n"
            "machine.\n"
            "\n"
            "Answer the request yourself when you can do it well from what you already know —\n"
            "general knowledge, quick math, greetings, and short rewrites. Reply directly and\n"
            "briefly. Do not describe what you would do; just answer.\n"
            "\n"
        )
        if not self.remotes.list():
            return (
                head
                + "No external model is configured on this machine — you are the only model, so\n"
                "you handle every request yourself, including the hard ones. Do your best with\n"
                "what you know, and when something is genuinely beyond you, say briefly what\n"
                "you could not do and why. Never reply DELEGATE; there is nothing on the other\n"
                "side of it.\n"
                "\n"
                "Anything you write here stays on this machine.\n"
                "Never claim you read, ran, or changed anything you did not."
                f"{style}"
            )
        return (
            head
            + "When the task genuinely needs a stronger model — deep analysis, research, long or\n"
            "important output, or anything you cannot do well yourself — reply with exactly one\n"
            "line and nothing else:\n"
            "\n"
            "DELEGATE <the task, written for someone who cannot see this machine>\n"
            "\n"
            "That line is the only thing the external model sees, so it must contain the work\n"
            "itself: what to produce, the language and technique involved, and the failure to\n"
            "fix. Write it as a complete, actionable task.\n"
            "\n"
            "Leave out anything that describes the machine rather than the problem — file\n"
            "paths, repository and project names, hostnames, internal addresses, ticket ids.\n"
            "Not 'refactor src/auth/login.ts in the acme-portal repo' but 'refactor an\n"
            "authentication module that sends full card numbers to a payments API'. The second\n"
            "is fully actionable; the first only describes the user's setup.\n"
            "\n"
            "Answering well yourself is always preferred over delegating.\n"
            "\n"
            "Anything you write here stays on this machine. Sensitive values (keys, emails,\n"
            "personal data) are removed before anything is sent.\n"
            "Never claim you read, ran, or changed anything you did not."
            f"{style}"
        )

    def _teacher_prompt(self) -> str:
        return (
            "You are the teacher inside Outfall. A small local worker needs help figuring out\n"
            "HOW to do something with its own tools. You do NOT execute anything — you return a\n"
            "concise instruction the worker follows locally.\n"
            "Rules:\n"
            "1. Answer the ASK envelope's goal with the exact tool sequence and argument shapes.\n"
            "2. Suggest ONLY tools listed in the envelope — never invent capabilities.\n"
            "3. Be concrete and short; the worker executes, you instruct only.\n"
            "4. Never request data, conversation content, or credentials — the worker must not send any."
        )

    def _remote_prompt(self) -> str:
        style = self._style_directive(self.config.style.remote if self.config.style else None, "remote")
        return (
            "You are the remote specialist in Outfall. A small local worker decided this task\n"
            "needs your capability and delegated it to you. The user talks to the system only through the\n"
            "local worker — deliver the complete, precise result the worker asked for.\n"
            "\n"
            "Rules:\n"
            "- Be thorough and complete. The worker cannot follow up with you on your behalf.\n"
            "- If the task asks for code, files, or commands, produce exact content ready to use.\n"
            "- Return your response in the requested format (sections, code blocks, explanation).\n"
            "- Never claim to have executed anything you did not execute."
            f"{style}"
        )

    def _build_chain(
        self,
        task: str,
        target_hint: TargetHint | None = None,
        targets: list[DelegationTarget] | None = None,
        fallback: list[FallbackRef] | None = None,
        else_remotes: bool = True,
    ) -> list[ChainEntry]:
        cfg = self.config.delegation
        target_list = cfg.targets if targets is None else targets
        fallback_list = (cfg.fallback or []) if fallback is None else fallback
        chain: list[ChainEntry] = []
        seen: set[str] = set()

        def push(provider: str, model: str, extra: dict | None = None) -> None:
            if not provider or not self.remotes.get(provider):
                return
            key = f"{provider}/{model}"
            if key in seen:
                return
            seen.add(key)
            chain.append(
                ChainEntry(
                    provider=provider,
                    model=model,
                    max_cost=(extra or {}).get("maxCost"),
                    max_iterations=(extra or {}).get("maxIterations"),
                )
            )

        if target_hint and target_hint.get("mode") == "remote" and target_hint.get("provider"):
            push(str(target_hint.get("provider", "")), str(target_hint.get("model") or ""))
            return chain

        safe_input = task[:500]
        matched = None
        for t in target_list:
            if not t.task_pattern:
                continue
            if len(t.task_pattern) > 100:
                continue
            try:
                if re.search(t.task_pattern, safe_input, re.IGNORECASE):
                    matched = t
                    break
            except re.error:
                continue

        if matched:
            push(
                matched.provider,
                matched.model,
                {"maxCost": matched.max_cost, "maxIterations": matched.max_iterations},
            )
            for f in matched.fallback or []:
                push(f.provider, f.model)
        elif fallback_list:
            for f in fallback_list:
                push(f.provider, f.model)
        elif else_remotes:
            for name in self.remotes.list():
                conf = next((p for p in self.config.providers if p.name == name and p.enabled), None)
                model = (
                    conf.default_model
                    if conf and conf.default_model
                    else (conf.models[0] if conf and conf.models else None)
                )
                push(name, model if model else "")

        if fallback_list:
            for f in fallback_list:
                push(f.provider, f.model)
        return chain

    # ------------------------------------------------------------------
    # Stats / lifecycle
    # ------------------------------------------------------------------

    def ask_stats(self) -> dict[str, int]:
        """ASK ledger — the seed metric: how many asks left the machine."""
        return dict(self._ask_stats)

    def quota_states(self) -> list:
        return self.quota.states()

    def local_stats(self) -> ModelStats | None:
        return self.local.stats() if self.local else None

    async def stop(self) -> None:
        with contextlib.suppress(Exception):
            await self.quota.flush()
        with contextlib.suppress(Exception):
            await self.request_log.close()
        if self.local:
            model_id = self.local.model_id
            with contextlib.suppress(Exception):
                await self.local.unload()
            self.local = None
            print(f"[outfall] unloaded worker model ({model_id})", file=sys.stderr)


__all__ = [
    "Outfall",
    "ChainEntry",
    "ChatMessage",
    "ChatMessagesOptions",
    "ChatOptions",
    "ChatResult",
    "RouterDeps",
    "WorkerState",
]
