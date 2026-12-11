#!/usr/bin/env python3
"""Deterministic multi-model router for the TEL99 agent team.

Given a task, the router:

  1. classifies its **difficulty** from observable signals (task kind, size,
     whether it needs tools, confidentiality);
  2. filters the catalogue by hard constraints — **free only**, **tools
     required**, **availability verified** (fail-closed), **quota** left;
  3. ranks the survivors by a transparent score that combines the **quality
     prior / measured quality**, **latency**, **locality** (a confidential task
     prefers a local model) and **cost** (all free, so cost only breaks ties);
  4. returns the best choice, an ordered **fallback** list, and a **decision
     journal** entry explaining every rejection.

Every decision is explainable and reproducible: no randomness, no hidden
state. The router never chooses a model it cannot prove is free; when nothing
qualifies it refuses with a reason rather than guessing.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import catalog
from .catalog import ModelSpec

# Difficulty levels, ordered.
EASY, MEDIUM, HARD = "easy", "medium", "hard"
DIFFICULTY_ORDER = {EASY: 0, MEDIUM: 1, HARD: 2}

# Minimum quality prior required per difficulty. A hard task needs a model we
# believe is strong; an easy one tolerates a small local model.
MIN_QUALITY = {EASY: 0.30, MEDIUM: 0.50, HARD: 0.65}


def utcnow_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


@dataclass
class TaskProfile:
    """Observable signals about a task, used to classify its difficulty."""

    kind: str = "general"          # "code" | "analysis" | "review" | "general"
    description: str = ""
    touches_files: int = 0
    needs_tools: bool = True
    confidential: bool = False
    estimated_tokens: int = 0
    code_complexity: int | None = None
    evidence_family: str = ""


@dataclass(frozen=True)
class ModelEvidence:
    """Task-scoped quality and resource measurements from a trusted producer."""

    family: str = ""
    quality: float | None = None
    tokens_s: float | None = None
    required_memory_mib: float | None = None
    failure_rate: float = 0.0
    attempts: int | None = None
    quota_remaining: int | None = None
    generation_seconds: float | None = None
    prompt_tokens_per_second: float | None = None

    def __post_init__(self):
        for value, limit in (
            (self.quality, 1),
            (self.failure_rate, 1),
            (self.tokens_s, 1_000_000),
            (self.required_memory_mib, 1_000_000),
            (self.generation_seconds, 1_000_000),
            (self.prompt_tokens_per_second, 1_000_000),
        ):
            if value is not None and (type(value) not in (float, int) or not 0 <= value <= limit):
                raise ValueError("invalid measured route evidence")
        if self.attempts is not None and (type(self.attempts) is not int or self.attempts < 1):
            raise ValueError("invalid verified attempt count")
        if self.quota_remaining is not None and (type(self.quota_remaining) is not int or self.quota_remaining < 0):
            raise ValueError("invalid model quota")


@dataclass
class Decision:
    """The outcome of a routing call, with full provenance."""

    task: TaskProfile
    difficulty: str
    chosen: ModelSpec | None
    fallbacks: list[ModelSpec]
    rejected: list[dict]
    reasons: list[str] = field(default_factory=list)
    decided_at: str = field(default_factory=utcnow_iso)

    @property
    def ok(self) -> bool:
        return self.chosen is not None

    def to_dict(self) -> dict:
        task = {
            "kind": self.task.kind,
            "touches_files": self.task.touches_files,
            "needs_tools": self.task.needs_tools,
            "confidential": self.task.confidential,
            "estimated_tokens": self.task.estimated_tokens,
        }
        if self.task.evidence_family:
            task["evidence_family"] = self.task.evidence_family
        if self.task.code_complexity is not None:
            task["code_complexity"] = self.task.code_complexity
        return {
            "decided_at": self.decided_at,
            "difficulty": self.difficulty,
            "task": task,
            "chosen": self.chosen.id if self.chosen else None,
            "fallbacks": [m.id for m in self.fallbacks],
            "rejected": self.rejected,
            "reasons": self.reasons,
        }


def classify_difficulty(task: TaskProfile) -> tuple[str, list[str]]:
    """Classify a task as easy / medium / hard from observable signals.

    Returns the level and the list of signals that drove it, so the decision is
    auditable rather than a black box.
    """
    complexity = task.code_complexity
    if task.kind == "code" and complexity is not None:
        if type(complexity) is not int or complexity < 0:
            raise ValueError("code complexity must be a nonnegative integer")
        level = EASY if complexity <= 2 else MEDIUM if complexity <= 6 else HARD
        return level, [f"code_complexity={complexity}", f"=> {level}"]

    signals: list[str] = []
    score = 0

    if task.kind in ("code", "analysis"):
        score += 1
        signals.append(f"kind={task.kind} (+1)")
    if task.kind == "review":
        score += 1
        signals.append("kind=review (+1)")

    if task.touches_files >= 5:
        score += 2
        signals.append(f"touches_files={task.touches_files} (+2)")
    elif task.touches_files >= 2:
        score += 1
        signals.append(f"touches_files={task.touches_files} (+1)")

    if task.estimated_tokens >= 60_000:
        score += 2
        signals.append(f"estimated_tokens={task.estimated_tokens} (+2)")
    elif task.estimated_tokens >= 20_000:
        score += 1
        signals.append(f"estimated_tokens={task.estimated_tokens} (+1)")

    if task.needs_tools:
        signals.append("needs_tools (+0)")

    if score >= 3:
        level = HARD
    elif score >= 1:
        level = MEDIUM
    else:
        level = EASY
    signals.append(f"=> {level}")
    return level, signals


def _rank_key(spec: ModelSpec, task: TaskProfile,
              measured: dict[str, float] | None,
              evidence: ModelEvidence | None = None) -> tuple:
    """Sort key: higher is better. Deterministic, no randomness."""
    quality = (measured or {}).get(spec.id, spec.quality_prior)
    locality = 1.0 if (task.confidential and spec.is_local) else 0.0
    latency = {"fast": 1.0, "medium": 0.5, "slow": 0.0}.get(spec.latency_tier, 0.0)
    verified = 1.0 if spec.verified else 0.0
    score = 3.0 * quality + 1.0 * locality + 0.5 * latency + 0.5 * verified
    if evidence is not None:
        if task.evidence_family == "verified-code-case":
            elapsed = evidence.generation_seconds
            return (evidence.attempts or math.inf, elapsed if elapsed is not None else math.inf, spec.id)
        score += 0.2 * min((evidence.tokens_s or 0) / 20, 1)
        score -= min(evidence.failure_rate or 0, 1)
        if evidence.prompt_tokens_per_second:
            prefill_seconds = task.estimated_tokens / evidence.prompt_tokens_per_second
            score -= min(prefill_seconds / 600, 3.0)
    return (-score, spec.id)


def _valid_quality_rates(rates):
    if not isinstance(rates, dict):
        return {}
    return {model: value for model, value in rates.items()
            if type(value) in (float, int) and 0 <= value <= 1}


def route(
    task: TaskProfile,
    *,
    quota_remaining: int | None = None,
    min_quota: int = 1,
    dry_run: bool = False,
    measured_quality: dict[str, float] | None = None,
    journal: list[dict] | None = None,
    approved_models: frozenset[str] | None = None,
    allow_local: bool = True,
    verified_local: tuple[ModelSpec, ...] | None = None,
    measured_evidence: dict[str, ModelEvidence] | None = None,
    available_memory_mib: float | None = None,
    memory_reserve_mib: int = 0,
) -> Decision:
    """Choose a model for ``task`` and explain the decision.

    Hard rules:
      * only ``cost_tier == free`` models are eligible (no-spend project rule);
      * a task that needs tools requires ``supports_tools``;
      * availability must be ``verified`` — except in ``dry_run``, where an
        unverified model is allowed but flagged, because a dry run spends
        nothing and its purpose is exactly to decide what to probe;
      * quota is checked fail-closed for a real run: an unknown quota refuses.

    The local supervisor can explicitly supply its verified loopback inventory.
    Only that inventory participates in its decision, with the same allowlist,
    tools, context, quality and budget checks.
    """
    difficulty, signals = classify_difficulty(task)
    min_quality = MIN_QUALITY[difficulty]
    measured_quality = _valid_quality_rates(measured_quality)
    evidence = {
        model: row
        for model, row in (measured_evidence or {}).items()
        if isinstance(row, ModelEvidence) and row.family == task.evidence_family
    }
    measured_quality.update(
        {model: row.quality for model, row in evidence.items() if row.quality is not None}
    )
    if type(memory_reserve_mib) is not int or memory_reserve_mib < 0:
        raise ValueError("invalid memory reserve")

    rejected: list[dict] = []
    eligible: list[ModelSpec] = []

    scoped_inventory = verified_local is not None
    candidates = verified_local if scoped_inventory else (
        spec for spec in catalog.MODEL_CATALOG if "inventory-only" not in spec.tags
    )
    for spec in candidates:
        if scoped_inventory and (not isinstance(spec, ModelSpec) or not spec.is_local
                                 or spec.verified is not True):
            rejected.append({"id": getattr(spec, "id", None),
                             "reason": "model is not verified in the local inventory"})
            continue
        if approved_models is not None and spec.id not in approved_models:
            rejected.append({"id": spec.id, "reason": "model not approved by the operator"})
            continue
        if not spec.is_free:
            rejected.append({"id": spec.id, "reason": f"cost_tier={spec.cost_tier} "
                             "(no-spend rule)"})
            continue
        if task.estimated_tokens > spec.context_tokens:
            rejected.append({"id": spec.id, "reason": "context exceeds the model window"})
            continue
        if task.confidential and not spec.is_local:
            rejected.append({"id": spec.id, "reason": "confidential task requires local inference"})
            continue
        if task.needs_tools and not spec.supports_tools:
            rejected.append({"id": spec.id, "reason": "does not support tools"})
            continue
        observation = evidence.get(spec.id)
        if task.evidence_family and observation is None:
            rejected.append({"id": spec.id, "reason": "no evidence for the requested task family"})
            continue
        if (not dry_run and observation is not None and observation.quota_remaining is not None
                and type(min_quota) is int and observation.quota_remaining < min_quota):
            rejected.append({"id": spec.id, "reason": "model quota below required reserve"})
            continue
        if spec.is_local and observation is not None and observation.required_memory_mib is not None:
            if (type(available_memory_mib) not in (float, int) or not math.isfinite(available_memory_mib)
                    or available_memory_mib < observation.required_memory_mib + memory_reserve_mib):
                rejected.append({"id": spec.id, "reason": "insufficient measured physical memory"})
                continue
        quality = (measured_quality or {}).get(spec.id, spec.quality_prior)
        if quality < min_quality:
            rejected.append({
                "id": spec.id,
                "reason": f"quality {quality:.2f} < minimum {min_quality:.2f} "
                          f"for {difficulty}",
            })
            continue
        if not spec.verified and not dry_run:
            rejected.append({"id": spec.id, "reason": "availability not verified "
                             "(fail-closed on a real run)"})
            continue
        if spec.is_local and (not allow_local or not (dry_run or scoped_inventory)):
            reason = ("local models are disabled" if scoped_inventory else
                      "local model unreachable when the operator's PC is off")
            rejected.append({"id": spec.id, "reason": reason})
            continue
        eligible.append(spec)

    # Quota: fail-closed on a real run.
    reasons: list[str] = []
    if not dry_run:
        if type(quota_remaining) is not int or type(min_quota) is not int or min_quota < 1:
            reasons.append("quota unknown or invalid: refusing to start a real run")
        elif quota_remaining < min_quota:
            reasons.append(f"quota too low: {quota_remaining} < {min_quota}")

    eligible.sort(key=lambda s: _rank_key(s, task, measured_quality, evidence.get(s.id)))

    chosen = eligible[0] if eligible and not reasons else None
    fallbacks = eligible[1:] if chosen else []

    decision = Decision(
        task=task,
        difficulty=difficulty,
        chosen=chosen,
        fallbacks=fallbacks,
        rejected=rejected,
        reasons=reasons + signals,
    )

    if journal is not None:
        journal.append(decision.to_dict())
    return decision


def load_measured_quality(path: str) -> dict[str, float]:
    """Read measured success rates written by the improvement loop.

    A missing or unreadable file yields an empty map, so the router falls back
    to the catalogue priors instead of failing.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return _valid_quality_rates({model: payload.get("success_rate")
                                 for model, payload in data.items()
                                 if isinstance(payload, dict)})
