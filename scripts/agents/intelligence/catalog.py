#!/usr/bin/env python3
"""Declared model catalogue for the TEL99 router.

Every field carries its own evidence. This matters because issue #67 forbids
inventing model availability: a model that was never probed is marked
``verified = False`` and the router treats an unverified *availability* as
unavailable for a real run (fail-closed), while still allowing it in a dry run.

Nothing here is a price list of a paid service: the project is under a
no-spend rule, so ``cost_tier`` is either ``free`` or ``unknown``; the router
refuses anything that is not explicitly free.

The quality numbers are *priors*, not measured results. ``evidence`` says where
each number comes from, and ``verified`` says whether it was measured in this
repository. The controlled-improvement loop (``improvement.py``) replaces the
prior with a measured success rate once real outcomes exist.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# A model is only usable when it is free AND its availability was probed.
COST_FREE = "free"
COST_UNKNOWN = "unknown"

LOCAL = "local"
CLOUD = "cloud"


@dataclass(frozen=True)
class ModelSpec:
    id: str
    provider: str
    location: str            # LOCAL or CLOUD
    cost_tier: str           # COST_FREE or COST_UNKNOWN
    supports_tools: bool
    context_tokens: int
    latency_tier: str        # "fast" | "medium" | "slow"
    quality_prior: float     # 0..1, a PRIOR, not a measurement
    evidence: str            # where the numbers come from
    verified: bool = False   # was availability actually probed in this repo?
    tags: tuple[str, ...] = field(default_factory=tuple)
    endpoint: str = ""
    memory_mib: int | None = None
    served_ids: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_free(self) -> bool:
        return self.cost_tier == COST_FREE

    @property
    def is_local(self) -> bool:
        return self.location == LOCAL


# --- Catalogue -------------------------------------------------------------
# Sources (all read from this repository, no invented availability):
#  * ``openhands/deepseek-v4.1-flash`` — ``scripts/agents/team_config.py``
#    DEFAULT_MODEL, documented as "free model currently available in this
#    environment". Availability NOT probed here => verified = False.
#  * LM Studio / Ollama endpoints — ``docs/agents/LOCAL_FREE_MODELS.md``,
#    documented as "not tested in this environment" => verified = False.
#  * ``gpt-5.6`` — observed as the agent-server's configured model in
#    ``/api/settings`` on 2026-11-15. Cost is unknown, so it is excluded from a
#    real run (the project may not spend).
MODEL_CATALOG: tuple[ModelSpec, ...] = (
    ModelSpec(
        id="local/station-qwen4",
        provider="ollama",
        location=LOCAL,
        cost_tier=COST_FREE,
        supports_tools=False,
        context_tokens=32768,
        latency_tier="fast",
        quality_prior=0.65,
        evidence="Station RTX 5060 Ti: prior provisoire; recette agents requise.",
        verified=False,
        tags=("free", "local", "ollama-native"),
        endpoint="http://127.0.0.1:11434/api/generate",
        served_ids=('qwen4:35b-a3b-q4_K_M',),
    ),

    ModelSpec(
        id="local/station-qwen36",
        provider="ollama",
        location=LOCAL,
        cost_tier=COST_FREE,
        supports_tools=False,
        context_tokens=32768,
        latency_tier="fast",
        quality_prior=0.65,
        evidence="Station RTX 5060 Ti: prior provisoire; recette agents requise.",
        verified=False,
        tags=("free", "local", "ollama-native"),
        endpoint="http://127.0.0.1:11434/api/generate",
        served_ids=('qwen3.6:35b',),
    ),

    ModelSpec(
        id="local/station-gemma4",
        provider="ollama",
        location=LOCAL,
        cost_tier=COST_FREE,
        supports_tools=False,
        context_tokens=32768,
        latency_tier="fast",
        quality_prior=0.65,
        evidence="Station RTX 5060 Ti: prior provisoire; recette agents requise.",
        verified=False,
        tags=("free", "local", "ollama-native"),
        endpoint="http://127.0.0.1:11434/api/generate",
        served_ids=('gemma4:26b-a4b-it-qat',),
    ),

    # TEL99 Linux local catalogue 2026-11-30
    ModelSpec(
        id='local/ollama-mimo-v2.6-9b', provider="ollama", location=LOCAL, cost_tier=COST_FREE,
        supports_tools=False, context_tokens=8192, latency_tier='slow',
        quality_prior=0.50, verified=False,
        evidence="Linux 2026-11-30: installed alias observed via loopback; RAM and latency planning estimates; quality prior uncalibrated; native text transport only; runtime probe required.",
        tags=('free', 'local', 'ollama-native', 'general', 'coordination', 'strategy'),
        endpoint="http://127.0.0.1:11434/api/generate",
        memory_mib=7500, served_ids=('mimo-v2.6:9b-q4_K_M',),
    ),
    ModelSpec(
        id='local/ollama-gemma4-12b-qat', provider="ollama", location=LOCAL, cost_tier=COST_FREE,
        supports_tools=False, context_tokens=8192, latency_tier='slow',
        quality_prior=0.50, verified=False,
        evidence="Linux 2026-11-30: installed alias observed via loopback; RAM and latency planning estimates; quality prior uncalibrated; native text transport only; runtime probe required.",
        tags=('free', 'local', 'ollama-native', 'code', 'strategy', 'review'),
        endpoint="http://127.0.0.1:11434/api/generate",
        memory_mib=8200, served_ids=('gemma4:12b-it-qat',),
    ),
    ModelSpec(
        id='local/ollama-deepseek-r1-14b', provider="ollama", location=LOCAL, cost_tier=COST_FREE,
        supports_tools=False, context_tokens=8192, latency_tier='slow',
        quality_prior=0.50, verified=False,
        evidence="Linux 2026-11-30: installed alias observed via loopback; RAM and latency planning estimates; quality prior uncalibrated; native text transport only; runtime probe required.",
        tags=('free', 'local', 'ollama-native', 'reasoning', 'review'),
        endpoint="http://127.0.0.1:11434/api/generate",
        memory_mib=10000, served_ids=('deepseek-r1:14b',),
    ),
    ModelSpec(
        id='local/ollama-ministral3-8b', provider="ollama", location=LOCAL, cost_tier=COST_FREE,
        supports_tools=False, context_tokens=8192, latency_tier='medium',
        quality_prior=0.50, verified=False,
        evidence="Linux 2026-11-30: installed alias observed via loopback; RAM and latency planning estimates; quality prior uncalibrated; native text transport only; runtime probe required.",
        tags=('free', 'local', 'ollama-native', 'business', 'research', 'documentation'),
        endpoint="http://127.0.0.1:11434/api/generate",
        memory_mib=7000, served_ids=('ministral-3:8b',),
    ),
    ModelSpec(
        id='local/ollama-nemotron3.5-bolt', provider="ollama", location=LOCAL, cost_tier=COST_FREE,
        supports_tools=False, context_tokens=8192, latency_tier='medium',
        quality_prior=0.50, verified=False,
        evidence="Linux 2026-11-30: installed alias observed via loopback; RAM and latency planning estimates; quality prior uncalibrated; native text transport only; runtime probe required.",
        tags=('free', 'local', 'ollama-native', 'coordination', 'automation'),
        endpoint="http://127.0.0.1:11434/api/generate",
        memory_mib=9000, served_ids=('nemotron-3.5-bolt:e4b',),
    ),
    ModelSpec(
        id="openhands/deepseek-v4.1-flash",
        provider="openhands",
        location=CLOUD,
        cost_tier=COST_FREE,
        supports_tools=True,
        context_tokens=128_000,
        latency_tier="fast",
        quality_prior=0.60,
        evidence=(
            "team_config.py DEFAULT_MODEL; comment states it is the free model "
            "available in this environment. No benchmark run in this repo."
        ),
        verified=False,
        tags=("free", "cloud", "tools", "default"),
    ),
    ModelSpec(
        id="local/qwen2.5-coder-7b",
        provider="lmstudio",
        location=LOCAL,
        cost_tier=COST_FREE,
        supports_tools=True,
        context_tokens=32_000,
        latency_tier="fast",
        quality_prior=0.40,
        evidence=(
            "docs/agents/LOCAL_FREE_MODELS.md (LM Studio, Qwen2.5-Coder 7B Q4). "
            "Documented as a lead, explicitly not tested in this environment."
        ),
        verified=False,
        tags=("free", "local", "tools", "code"),
        endpoint="http://localhost:1234/v1",
    ),
    ModelSpec(
        id="local/ollama-qwen2.5-coder-7b",
        provider="ollama",
        location=LOCAL,
        cost_tier=COST_FREE,
        supports_tools=True,
        context_tokens=32_000,
        latency_tier="fast",
        quality_prior=0.40,
        evidence=(
            "docs/agents/LOCAL_FREE_MODELS.md (Ollama, qwen2.5-coder:7b). "
            "Documented as a lead, explicitly not tested in this environment."
        ),
        verified=False,
        tags=("free", "local", "tools", "code"),
        endpoint="http://127.0.0.1:11434/api/generate",
        memory_mib=5500,
        served_ids=("qwen2.5-coder:7b",),
    ),
    ModelSpec(
        id="local/ollama-gemma4-e4b",
        provider="ollama",
        location=LOCAL,
        cost_tier=COST_FREE,
        supports_tools=False,
        context_tokens=8192,
        latency_tier="slow",
        quality_prior=0.55,
        evidence=(
            "2026-11-23 observed Gemma 4 E4B (8k profile) accept an approved "
            "TEL99 load_json repair through native Ollama + independent Docker. "
            "Quality prior is uncalibrated; availability checked at runtime."
        ),
        verified=False,
        tags=("free", "local", "code", "ollama-native"),
        endpoint="http://127.0.0.1:11434/api/generate",
        memory_mib=6800,
        served_ids=("gemma4:e4b-tel99-8k",),
    ),
    ModelSpec(
        id="local/ollama-qwen3.5-9b",
        provider="ollama",
        location=LOCAL,
        cost_tier=COST_FREE,
        supports_tools=False,
        context_tokens=8192,
        latency_tier="slow",
        quality_prior=0.55,
        evidence=(
            "2026-11-23 user-observed Ollama installation qwen3.5:9b-q4_K_M; "
            "quality/context/latency are planning estimates, not Docker benchmark."
        ),
        verified=False,
        tags=("free", "local", "code", "ollama-native"),
        endpoint="http://127.0.0.1:11434/api/generate",
        memory_mib=7500,
        served_ids=("qwen3.5:9b-q4_K_M",),
    ),
    ModelSpec(
        id="local/llama-qwen2.5-3b",
        provider="llama.cpp",
        location=LOCAL,
        cost_tier=COST_FREE,
        supports_tools=False,
        context_tokens=4096,
        latency_tier="fast",
        quality_prior=0.55,
        evidence=(
            "TEL99 Windows local CODE runs in PR #159 establish historical use of Qwen2.5 3B. "
            "Context, memory, latency and quality are planning estimates. Current availability needs a probe."
        ),
        tags=("free", "local", "code", "inventory-only"),
        endpoint="http://127.0.0.1:18089/v1",
        memory_mib=2400,
        served_ids=("qwen2.5-3b-instruct",),
    ),
    ModelSpec(
        id="local/llama-qwen2.5-coder-7b",
        provider="llama.cpp",
        location=LOCAL,
        cost_tier=COST_FREE,
        supports_tools=False,
        context_tokens=4096,
        latency_tier="slow",
        quality_prior=0.68,
        evidence=(
            "docs/agents/LOCAL_FREE_MODELS.md documents Qwen2.5-Coder 7B Q4 as a local option. "
            "Serving alias, context, memory, latency and quality are provisional. Current availability needs a probe."
        ),
        tags=("free", "local", "code", "inventory-only"),
        memory_mib=5500,
        served_ids=("qwen2.5-coder-7b-instruct",),
    ),
    ModelSpec(
        id="gpt-5.6",
        provider="openhands-runtime",
        location=CLOUD,
        cost_tier=COST_UNKNOWN,
        supports_tools=True,
        context_tokens=128_000,
        latency_tier="medium",
        quality_prior=0.75,
        evidence=(
            "Observed as the agent-server's configured model in /api/settings "
            "on 2026-11-15. Cost tier unknown => excluded from a real run."
        ),
        verified=False,
        tags=("cloud", "tools", "runtime-default"),
    ),
)


def by_id(model_id: str) -> ModelSpec | None:
    for spec in MODEL_CATALOG:
        if spec.id == model_id:
            return spec
    return None


def free_models() -> list[ModelSpec]:
    return [m for m in MODEL_CATALOG if m.is_free]
