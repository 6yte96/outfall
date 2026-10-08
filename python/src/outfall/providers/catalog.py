"""Curated remote-provider registry — the "just add an API key" catalog.

The dashboard's providers tab lists these common providers instead of asking
for a full custom config. Each entry maps directly onto `ProviderConfig`
(`type` is the exact `Literal` used by the router, defaults are the models
offered by that provider today). Entries are *hints*: the user can override
baseUrl and model on the form, and the test button validates live.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

KINDS = ("openai-compat", "anthropic")
TypeKind = Literal["openai-compat", "anthropic"]


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    name: str
    type: TypeKind
    baseUrl: str
    defaultModel: str
    models: list[str] = field(default_factory=list)
    note: str = ""


PROVIDER_CATALOG: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        "openai",
        "OpenAI",
        "openai-compat",
        "https://api.openai.com/v1",
        "gpt-4o-mini",
        ["gpt-4o-mini", "gpt-4o", "gpt-4.1", "o3-mini"],
        "the flagship — gpt-4o family",
    ),
    ProviderSpec(
        "anthropic",
        "Anthropic",
        "anthropic",
        "https://api.anthropic.com",
        "claude-sonnet-4-20250514",
        ["claude-sonnet-4-20250514", "claude-opus-4-20250514", "claude-3-7-sonnet-latest", "claude-3-5-haiku-latest"],
        "claude models — strong coding + reasoning",
    ),
    ProviderSpec(
        "google",
        "Google Gemini",
        "openai-compat",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        "gemini-2.5-flash",
        ["gemini-2.5-flash", "gemini-2.5-pro", "gemini-2.0-flash"],
        "gemini via the official OpenAI-compatible endpoint",
    ),
    ProviderSpec(
        "openrouter",
        "OpenRouter",
        "openai-compat",
        "https://openrouter.ai/api/v1",
        "openai/gpt-4o-mini",
        ["openai/gpt-4o-mini", "anthropic/claude-sonnet-4", "meta-llama/llama-3.3-70b-instruct"],
        "one key for hundreds of models across vendors",
    ),
    ProviderSpec(
        "groq",
        "Groq",
        "openai-compat",
        "https://api.groq.com/openai/v1",
        "llama-3.3-70b-versatile",
        ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "deepseek-r1-distill-llama-70b"],
        "LPU-accelerated — very fast inference",
    ),
    ProviderSpec(
        "mistral",
        "Mistral AI",
        "openai-compat",
        "https://api.mistral.ai/v1",
        "mistral-small-latest",
        ["mistral-small-latest", "mistral-large-latest", "mistral-medium-latest"],
        "european frontier lab",
    ),
    ProviderSpec(
        "deepseek",
        "DeepSeek",
        "openai-compat",
        "https://api.deepseek.com/v1",
        "deepseek-chat",
        ["deepseek-chat", "deepseek-reasoner"],
        "cheap + strong; deepseek-chat / reasoner",
    ),
    ProviderSpec(
        "xai",
        "xAI · Grok",
        "openai-compat",
        "https://api.x.ai/v1",
        "grok-4",
        ["grok-4", "grok-4-fast", "grok-3-mini"],
        "grok models from xAI",
    ),
    ProviderSpec(
        "fireworks",
        "Fireworks AI",
        "openai-compat",
        "https://api.fireworks.ai/inference/v1",
        "accounts/fireworks/models/llama-v3p3-70b-instruct",
        [
            "accounts/fireworks/models/llama-v3p3-70b-instruct",
            "accounts/fireworks/models/qwen3-32b",
            "accounts/fireworks/models/deepseek-r1",
        ],
        "fast serverless open models",
    ),
    ProviderSpec(
        "together",
        "Together AI",
        "openai-compat",
        "https://api.together.xyz/v1",
        "meta-llama/Llama-3.3-70B-Instruct-Turbo",
        ["meta-llama/Llama-3.3-70B-Instruct-Turbo", "Qwen/Qwen2.5-72B-Instruct-Turbo", "deepseek-ai/DeepSeek-V3"],
        "big open-model catalog, native tool calls",
    ),
    ProviderSpec(
        "cerebras",
        "Cerebras",
        "openai-compat",
        "https://api.cerebras.ai/v1",
        "llama-3.3-70b",
        ["llama-3.3-70b", "llama-3.1-8b", "llama-3.3-70b-instruct"],
        "wafer-scale silicon — sub-second responses",
    ),
    ProviderSpec(
        "sambanova",
        "SambaNova",
        "openai-compat",
        "https://api.sambanova.ai/v1",
        "Llama-3.3-70B-Instruct",
        ["Llama-3.3-70B-Instruct", "Qwen2.5-72B-Instruct", "DeepSeek-R1-Distill-Llama-70B"],
        "enterprise open models at speed",
    ),
    ProviderSpec(
        "perplexity",
        "Perplexity",
        "openai-compat",
        "https://api.perplexity.ai",
        "sonar-pro",
        ["sonar-pro", "sonar", "sonar-reasoning-pro"],
        "sonar family — search-grounded answers",
    ),
    ProviderSpec(
        "novita",
        "Novita AI",
        "openai-compat",
        "https://api.novita.ai/v3/openai",
        "deepseek-r1-0528",
        ["deepseek-r1-0528", "qwen/qwen2.5-72b-instruct", "meta-llama/llama-3.3-70b-instruct"],
        "pay-as-you-go open models",
    ),
    ProviderSpec(
        "deepinfra",
        "DeepInfra",
        "openai-compat",
        "https://api.deepinfra.com/v1/openai",
        "meta-llama/Meta-Llama-3.1-8B-Instruct",
        ["meta-llama/Meta-Llama-3.1-8B-Instruct", "deepseek-ai/DeepSeek-V3", "Qwen/Qwen3-32B"],
        "serverless open models, generous free tier",
    ),
    ProviderSpec(
        "hyperbolic",
        "Hyperbolic",
        "openai-compat",
        "https://api.hyperbolic.xyz/v1",
        "deepseek-ai/DeepSeek-V3",
        ["deepseek-ai/DeepSeek-V3", "meta-llama/Meta-Llama-3.3-70B-Instruct", "qwen/Qwen2.5-72B-Instruct"],
        "gpu marketplace + hosted inference",
    ),
    ProviderSpec(
        "nebius",
        "Nebius AI Studio",
        "openai-compat",
        "https://api.studio.nebius.ai/v1",
        "meta-llama/Llama-3.3-70B-Instruct",
        ["meta-llama/Llama-3.3-70B-Instruct", "Qwen/Qwen2.5-72B-Instruct", "deepseek-ai/DeepSeek-V3"],
        "gpu cloud with fast templates",
    ),
    ProviderSpec(
        "siliconflow",
        "SiliconFlow",
        "openai-compat",
        "https://api.siliconflow.cn/v1",
        "deepseek-ai/DeepSeek-V3",
        ["deepseek-ai/DeepSeek-V3", "Qwen/Qwen2.5-72B-Instruct", "deepseek-ai/DeepSeek-R1"],
        "china-hosted open models, free tiers",
    ),
    ProviderSpec(
        "moonshot",
        "Moonshot · Kimi",
        "openai-compat",
        "https://api.moonshot.cn/v1",
        "kimi-k2",
        ["kimi-k2", "moonshot-v1-8k", "moonshot-v1-32k"],
        "kimi models; api.moonshot.ai for international",
    ),
    ProviderSpec(
        "zhipu",
        "Zhipu · GLM",
        "openai-compat",
        "https://open.bigmodel.cn/api/paas/v4",
        "glm-4-plus",
        ["glm-4-plus", "glm-4-flash", "glm-4.5"],
        "glm family — glm-4-flash is free",
    ),
    ProviderSpec(
        "alibaba",
        "Alibaba · Qwen",
        "openai-compat",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "qwen-max",
        ["qwen-max", "qwen-plus", "qwen2.5-72b-instruct"],
        "dashscope — home of qwen",
    ),
    ProviderSpec(
        "tencent",
        "Tencent · Hunyuan",
        "openai-compat",
        "https://api.hunyuan.cloud.tencent.com/v1",
        "hunyuan-turbo",
        ["hunyuan-turbo", "hunyuan-lite", "hunyuan-standard"],
        "hunyuan family, OpenAI-compatible mode",
    ),
    ProviderSpec(
        "baidu",
        "Baidu · ERNIE",
        "openai-compat",
        "https://qianfan.baidubce.com/v2",
        "ernie-4.0-8k",
        ["ernie-4.0-8k", "ernie-3.5-8k", "ernie-speed-8k"],
        "qianfan — ernie family",
    ),
    ProviderSpec(
        "minimax",
        "MiniMax",
        "openai-compat",
        "https://api.minimax.chat/v1",
        "MiniMax-M1",
        ["MiniMax-M1", "abab6.5s-chat", "abab6.5g-chat"],
        "m1 reasoning + abab chat models",
    ),
    ProviderSpec(
        "ai21",
        "AI21 Labs",
        "openai-compat",
        "https://api.ai21.com/studio/v1",
        "jamba-1.5-large",
        ["jamba-1.5-large", "jamba-1.5-mini"],
        "jamba family — long context",
    ),
    ProviderSpec(
        "nvidia",
        "NVIDIA NIM",
        "openai-compat",
        "https://integrate.api.nvidia.com/v1",
        "meta/llama-3.1-8b-instruct",
        ["meta/llama-3.1-8b-instruct", "mistralai/mistral-7b-instruct-v0.3", "deepseek-ai/deepseek-r1"],
        "nvidia-hosted open models, free credits",
    ),
    ProviderSpec(
        "jina",
        "Jina AI",
        "openai-compat",
        "https://api.jina.ai/v1",
        "jina-deepsearch-v1",
        ["jina-deepsearch-v1", "jina-chat-v1"],
        "deepsearch — agentic retrieval + inference",
    ),
    ProviderSpec(
        "azure-openai",
        "Azure OpenAI",
        "openai-compat",
        "https://<your-resource>.openai.azure.com/openai/v1",
        "gpt-4o-mini",
        ["gpt-4o-mini", "gpt-4o", "gpt-4.1"],
        "resource-scoped endpoint — override the baseUrl",
    ),
)

CATALOG: dict[str, ProviderSpec] = {p.id: p for p in PROVIDER_CATALOG}
CATALOG_IDS: tuple[str, ...] = tuple(p.id for p in PROVIDER_CATALOG)


def spec_for(pid: str) -> ProviderSpec | None:
    return CATALOG.get(pid)


def catalog_dicts() -> list[dict]:
    return [
        {
            "id": p.id,
            "name": p.name,
            "type": p.type,
            "baseUrl": p.baseUrl,
            "defaultModel": p.defaultModel,
            "models": p.models,
            "note": p.note,
        }
        for p in PROVIDER_CATALOG
    ]


__all__ = ["CATALOG", "CATALOG_IDS", "KINDS", "PROVIDER_CATALOG", "ProviderSpec", "catalog_dicts", "spec_for"]
