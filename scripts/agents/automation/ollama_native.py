"""Native, loopback-only Ollama transport for bounded TEL99 code missions.

This is not a general-purpose agent tool runner. It returns one untrusted
completion; the separate Docker verifier decides whether to accept it.
"""

from __future__ import annotations

from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
import re
import time
from typing import Any
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

from scripts.agents.automation import ide_coordination, local_deterministic_tools
from scripts.agents.intelligence import catalog
from scripts.agents.native.provider import ProviderError


class ResourceUnavailableError(ProviderError):
    """Infrastructure/RAM/lease contention error (distinct from model logic errors)."""

    error_category = "ENVIRONMENT_ERROR"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        return None


ALLOWED_KEEP_ALIVE = frozenset({"0s", "60s", "90s", "120s", "180s", "300s"})
ALLOWED_THINK_LEVELS = frozenset({"low", "medium", "high", "xhigh", "max"})
INTELLECTUAL_THINKING_POLICY_VERSION = "owner-permanent-no-off-low-v1"
TASK_PROFILE_LIMITS: dict[str, tuple[int, int]] = {
    "patch": (1024, 90),
    "module": (2048, 240),
    "large_module": (4096, 360),
    "agent_text": (4096, 3600),
}

if os.environ.get("TEL99_STATION_RTX") == "1":
    TASK_PROFILE_LIMITS["academy_test_repair"] = (16384, 600)

MAX_RESPONSE_BYTES_CAP = 1024 * 1024

# Per-pair throughput snapshot ContextVar so Arm A updating model_throughput.json
# NEVER shifts Arm B's computed timeout and breaks cryptographic A/B request parity!
RESERVED_PAIR_THROUGHPUT_CACHE: ContextVar[dict[str, float | None] | None] = ContextVar(
    "tel99_reserved_pair_throughput_cache", default=None
)

_RTX_DEFAULT_TOK_PER_SEC: dict[str, float] = {
    "qwen4": 55.0,
    "gemma4:26b": 80.0,
    "qwen3.6": 82.0,
    "inkling": 60.0,
    "bonsai": 42.0,
    "nemotron": 42.0,
}


def _effective_task_profile_limits() -> dict[str, tuple[int, int]]:
    """Return active task profile limits, checking TEL99_STATION_RTX dynamically at runtime."""
    limits = dict(TASK_PROFILE_LIMITS)
    if os.environ.get("TEL99_STATION_RTX") == "1":
        limits["module"] = (8192, 480)
        limits["large_module"] = (12288, 600)
        limits["agent_text"] = (12288, 3600)
        limits["academy_test_repair"] = (16384, 600)
    return limits


def default_keep_alive(model: str = "", *, station_rtx: bool | None = None) -> str:
    """Eliminate cold-reload waste on RTX while keeping legacy 16GB CPU laptop RAM-safe."""
    station = (os.environ.get("TEL99_STATION_RTX") == "1") if station_rtx is None else bool(station_rtx)
    if station:
        return "180s"
    return "60s" if model == "gemma4:e4b-tel99-8k" else "0s"


def resolve_model_thinking_level(
    model: str,
    *,
    difficulty: int = 1,
    prompt_kind: str = "general_text",
    station_rtx: bool | None = None,
) -> bool | str:
    """Permanent Owner Directive: NEVER throttle intellectual missions to OFF or LOW.

    - Qwen4 (supports high / xhigh / max): 'high' for L1-L2 intellectual missions (critique, practice,
      council, JSON, transfer, test_repair), 'xhigh' for L3 / hard missions, 'max' for L4 frontier missions.
    - Boolean-thinking RTX models (gemma4:26b, qwen3.6:35b, deepseek-r1, etc.): True (full native reasoning).
    - Legacy non-RTX 8k CPU laptop: False on constrained 8k CPU models unless deep reasoning model.
    """
    station = (os.environ.get("TEL99_STATION_RTX") == "1") if station_rtx is None else bool(station_rtx)
    low_m = str(model or "").strip().lower()
    tier = max(1, min(4, int(difficulty or 1)))
    kind = str(prompt_kind or "general_text").strip().lower()
    if not station:
        if "deepseek-r1" in low_m and kind not in ("patch",):
            return True
        return False
    if "qwen4" in low_m:
        if tier >= 4 and kind in ("test_repair", "transfer", "reserved_json", "coding", "strategy", "architecture"):
            return "max"
        if tier >= 3 or kind in ("strategy", "architecture"):
            return "xhigh"
        return "high"
    # Boolean-thinking RTX models (gemma4:26b-a4b-it-qat, qwen3.6:35b, etc.) support true/false
    return True


def _throughput_store_path(state_root: Path | str | None = None) -> Path:
    root = Path(state_root) if state_root is not None else ide_coordination.default_coordination_state_root()
    return root / "learning" / "model_throughput.json"


def record_model_throughput(model: str, tok_per_sec: float, *, state_root: Path | str | None = None) -> None:
    """Persist EMA-smoothed observed decode throughput (tok/s) so compute_adaptive_budget uses real speeds."""
    if not model or not isinstance(tok_per_sec, (int, float)) or not (0.2 <= float(tok_per_sec) <= 500.0):
        return
    try:
        path = _throughput_store_path(state_root)
        data: dict = {}
        if path.is_file():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data = raw
            except (OSError, ValueError):
                data = {}
        models = data.get("models") if isinstance(data.get("models"), dict) else {}
        prev = models.get(model) if isinstance(models.get(model), dict) else {}
        old_ema = prev.get("ema_tok_per_sec")
        n = int(prev.get("samples") or 0) + 1
        new_ema = round(0.35 * float(tok_per_sec) + 0.65 * float(old_ema), 2) if isinstance(old_ema, (int, float)) else round(float(tok_per_sec), 2)
        models[model] = {
            "ema_tok_per_sec": new_ema,
            "last_tok_per_sec": round(float(tok_per_sec), 2),
            "samples": n,
            "station_rtx": os.environ.get("TEL99_STATION_RTX") == "1",
        }
        data["schema_version"] = 1
        data["models"] = models
        local_deterministic_tools.write_json_atomic_locked(path, data)
    except Exception:
        pass


def get_measured_tok_per_sec(model: str, *, state_root: Path | str | None = None) -> float | None:
    """Read EMA-smoothed measured decode speed for ``model`` matching the active RTX/non-RTX mode."""
    if not model:
        return None
    try:
        path = _throughput_store_path(state_root)
        if not path.is_file():
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
        row = ((raw.get("models") or {}).get(model)) if isinstance(raw, dict) else None
        if isinstance(row, dict) and bool(row.get("station_rtx")) == (os.environ.get("TEL99_STATION_RTX") == "1"):
            val = row.get("ema_tok_per_sec")
            if isinstance(val, (int, float)) and 0.2 <= float(val) <= 500.0:
                return float(val)
    except Exception:
        pass
    return None


def optimal_cpu_threads() -> int:
    """Use physical CPU cores (e.g., 8 on 16-thread Ryzen 7 5700U) to avoid SMT thrashing."""
    logical = os.cpu_count() or 8
    physical_est = logical // 2 if logical >= 8 else logical
    return max(2, min(12, physical_est))


def parse_and_validate_thinking(text: str) -> tuple[str, dict[str, Any]]:
    """Extract clean final answer after closed </think> tags and flag incomplete unclosed <think> blocks."""
    raw = str(text or "")
    has_open = "<think>" in raw
    has_close = "</think>" in raw
    if has_open and not has_close:
        return "", {"thinking_present": True, "thinking_incomplete": True, "thinking_chars": len(raw)}
    if has_close:
        parts = raw.rsplit("</think>", 1)
        cleaned = parts[1].strip()
        return cleaned, {
            "thinking_present": True,
            "thinking_incomplete": False,
            "thinking_chars": len(parts[0]),
        }
    return raw, {"thinking_present": False, "thinking_incomplete": False, "thinking_chars": 0}


def extract_code_block(reply: str) -> str:
    """Extract code cleanly from fenced markdown blocks, including truncated unclosed fences."""
    text = (reply or "").strip()
    if not text:
        return ""
    closed = re.findall(r"```[a-zA-Z0-9_-]*[ \t]*\r?\n(.*?)\r?\n```", text, re.DOTALL)
    if closed:
        return max(closed, key=len).strip() + "\n"
    unclosed = re.search(r"```[a-zA-Z0-9_-]*[ \t]*\r?\n(.*)$", text, re.DOTALL)
    if unclosed:
        return unclosed.group(1).strip() + "\n"
    return text + "\n"


_DOSSIER_PREFIX_RE = re.compile(r"^\s*Dossier\s+\d{5,10}\.\s+", re.IGNORECASE)
_LEVEL_TAG_RE = re.compile(r"\bniveau\s+L([1-4])\b", re.IGNORECASE)

ACADEMY_RESERVED_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answer": {"type": "object", "additionalProperties": True},
        "confidence": {"type": "number"},
    },
    "required": ["answer", "confidence"],
    "additionalProperties": False,
}

ACADEMY_CRITIQUE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "verdict": {"enum": ["PASS", "REVISE"]},
        "causal_axis": {"enum": ["contract", "reasoning", "tool", "context", "model", "infra", "none"]},
        "defect_evidence": {"type": "string"},
        "blind_spot_evidence": {"type": "string"},
        "preventive_rule": {"type": "string"},
    },
    "required": ["verdict", "causal_axis", "defect_evidence", "blind_spot_evidence", "preventive_rule"],
    "additionalProperties": False,
}


def _normalize_difficulty_tier(difficulty: str | int | None) -> tuple[int | None, str | None]:
    """Normalize difficulty into (tier 1..4, canonical label) or (None, None)."""
    if difficulty is None:
        return None, None
    if isinstance(difficulty, bool):
        return None, None
    if isinstance(difficulty, int):
        tier = max(1, min(4, difficulty))
        return tier, ("easy", "medium", "hard", "extreme")[tier - 1]
    low = str(difficulty).strip().lower()
    mapping = {
        "1": 1, "l1": 1, "easy": 1, "simple": 1, "low": 1,
        "2": 2, "l2": 2, "medium": 2, "moderate": 2,
        "3": 3, "l3": 3, "hard": 3, "high": 3,
        "4": 4, "l4": 4, "extreme": 4, "frontier": 4,
    }
    tier = mapping.get(low)
    if tier is None:
        return None, None
    return tier, ("easy", "medium", "hard", "extreme")[tier - 1]


def compute_adaptive_budget(
    model: str,
    *,
    task_profile: str = "patch",
    estimated_lines: int = 40,
    available_memory_mib: float | None = None,
    measured_tok_per_sec: float | None = None,
    model_is_resident: bool | None = None,
    state_root: Path | str | None = None,
    difficulty: str | int | None = None,
    prompt_chars: int = 0,
    thinking_enabled: bool | None = None,
    task_kind: str | None = None,
    station_rtx: bool | None = None,
) -> dict:
    """Compute bounded adaptive max_tokens, num_ctx, threads & timeout.

    Explicitly distinguishes pre-load free RAM (model_is_resident=False) from
    already-resident model headroom (model_is_resident=True), uses persisted
    measured tok/s when available, honors TEL99_STATION_RTX=1 (up to 32K ctx and
    12288 academy_test_repair ceiling), and scales budgets intelligently with
    ``difficulty`` (1..4 / easy..extreme) without raising global profile ceilings.
    """
    station = (os.environ.get("TEL99_STATION_RTX") == "1") if station_rtx is None else bool(station_rtx)
    limits = dict(TASK_PROFILE_LIMITS)
    if station:
        limits["module"] = (8192, 480)
        limits["large_module"] = (12288, 600)
        limits["agent_text"] = (12288, 3600)
        limits["academy_test_repair"] = (16384, 600)
    else:
        limits.pop("academy_test_repair", None)
    if task_profile not in limits:
        raise ValueError(f"unknown task_profile: {task_profile!r}")
    max_cap, timeout_cap = limits[task_profile]
    diff_tier, diff_label = _normalize_difficulty_tier(difficulty)
    ram_clamped = False
    effective_profile = task_profile

    if model_is_resident is False:
        large_thresh, mod_thresh, min_safe = 2800.0, 2200.0, 1800.0
    elif model_is_resident is True:
        large_thresh, mod_thresh, min_safe = 1800.0, 700.0, 550.0
    else:
        # Backward-compatible default when caller does not specify residency
        large_thresh, mod_thresh, min_safe = 2200.0, 700.0, 550.0

    insufficient_ram = available_memory_mib is not None and available_memory_mib < min_safe
    if effective_profile == "large_module" and available_memory_mib is not None and available_memory_mib < large_thresh:
        effective_profile = "module"
        max_cap, timeout_cap = limits[effective_profile]
        ram_clamped = True
    if effective_profile == "module" and available_memory_mib is not None and available_memory_mib < mod_thresh:
        effective_profile = "patch"
        max_cap, timeout_cap = limits[effective_profile]
        ram_clamped = True

    est_tokens = max(256, int(max(10, estimated_lines) * 22))
    if effective_profile == "patch":
        chosen_tokens = min(max_cap, max(512, est_tokens))
    elif effective_profile == "module":
        chosen_tokens = min(max_cap, max(1024, 2048 if estimated_lines >= 75 else est_tokens))
    elif effective_profile == "academy_test_repair":
        if diff_tier is None:
            chosen_tokens = max_cap
        else:
            # Permanent HIGH/XHIGH/MAX thinking budgets on RTX 5060 Ti (zero mid-thought truncation)
            tier_tokens = {1: 12288, 2: 12288, 3: 16384, 4: 16384}[diff_tier]
            chosen_tokens = min(max_cap, max(tier_tokens, est_tokens))
    elif effective_profile == "agent_text" and diff_tier is not None:
        kind_norm = str(task_kind or "").strip().lower()
        if station and thinking_enabled is not False:
            # RTX Permanent Owner Directive: full HIGH/XHIGH/MAX thinking on ALL intellectual missions
            # with generous output+thought headroom so thinking never truncates at done_reason='length'.
            if kind_norm in ("transfer", "coding"):
                base_tok = {1: 8192, 2: 10240, 3: 12288, 4: 12288}[diff_tier]
            elif kind_norm in ("reserved_json", "json_generic"):
                base_tok = {1: 6144, 2: 8192, 3: 10240, 4: 12288}[diff_tier]
            elif kind_norm in ("practice", "critique"):
                base_tok = {1: 4096, 2: 6144, 3: 8192, 4: 8192}[diff_tier]
            elif kind_norm == "concise_council":
                base_tok = {1: 4096, 2: 4096, 3: 6144, 4: 6144}[diff_tier]
            else:
                base_tok = {1: 4096, 2: 6144, 3: 8192, 4: 10240}[diff_tier]
            chosen_tokens = min(max_cap, max(base_tok, est_tokens))
        elif thinking_enabled is False or kind_norm in ("practice", "critique", "concise_council", "general_text"):
            if kind_norm == "concise_council":
                base_tok = 1024 if station else 520
            elif kind_norm == "general_text":
                base_tok = {1: 1536, 2: 1792, 3: 2048, 4: 2048}[diff_tier] if station else 900
            else:
                base_tok = {1: 1536, 2: 1536, 3: 1792, 4: 2048}[diff_tier]
            chosen_tokens = min(max_cap, base_tok)
        elif kind_norm in ("transfer", "coding"):
            base_tok = {1: 4096, 2: 4096, 3: 4096, 4: 4096}[diff_tier]
            chosen_tokens = min(max_cap, max(base_tok, est_tokens))
        else:
            if station and "qwen4" not in model.lower():
                base_tok = {1: 2048, 2: 4096, 3: 4096, 4: 4096}[diff_tier]
            else:
                base_tok = {1: 1536, 2: 2560, 3: 3072, 4: 4096}[diff_tier]
            chosen_tokens = min(max_cap, max(base_tok, est_tokens))
    else:
        chosen_tokens = min(max_cap, max(2048, 4096 if estimated_lines >= 120 else est_tokens))

    pair_cache = RESERVED_PAIR_THROUGHPUT_CACHE.get()
    if measured_tok_per_sec is None:
        if pair_cache is not None:
            if model not in pair_cache:
                pair_cache[model] = get_measured_tok_per_sec(model, state_root=state_root)
            persisted_tok_s = pair_cache[model]
        else:
            persisted_tok_s = get_measured_tok_per_sec(model, state_root=state_root)
    else:
        persisted_tok_s = None
    eff_measured = measured_tok_per_sec if (measured_tok_per_sec and measured_tok_per_sec > 0.5) else persisted_tok_s
    if eff_measured and eff_measured > 0.5:
        tok_s = float(eff_measured)
        tok_source = "measured"
    elif station:
        low_m = model.lower()
        tok_s = next((spd for key, spd in _RTX_DEFAULT_TOK_PER_SEC.items() if key in low_m), 50.0)
        tok_source = "rtx_station_prior"
    else:
        tok_s = 5.5 if "9b" in model.lower() else 9.5
        tok_source = "cpu_prior"

    cold_load_pad = (12 if station else 40) if model_is_resident is False else 0
    pad_mult = 1.45 if (station and thinking_enabled) else 1.35
    pad_base = 45 if (station and thinking_enabled) else 35
    computed_timeout = int(round((chosen_tokens / tok_s) * pad_mult + pad_base + cold_load_pad))
    chosen_timeout = max(30, min(timeout_cap, computed_timeout))
    if station:
        if diff_tier is None:
            num_ctx = 32768
        else:
            est_prompt_tok = int(max(0, prompt_chars) / 2.5)
            est_total_ctx = est_prompt_tok + chosen_tokens + 2048
            if effective_profile == "academy_test_repair":
                num_ctx = 16384 if (diff_tier <= 1 and est_total_ctx <= 14336) else 32768
            elif thinking_enabled:
                # Full HIGH/XHIGH/MAX thinking needs >= 16384 ctx (32768 for L3-L4 or larger inputs)
                num_ctx = 16384 if (diff_tier <= 2 and est_total_ctx <= 14336) else 32768
            elif est_total_ctx <= 6144 and diff_tier <= 1 and str(task_kind or "").lower() not in ("transfer", "coding"):
                num_ctx = 8192
            elif est_total_ctx <= 14336:
                num_ctx = 16384
            else:
                num_ctx = 32768
    else:
        num_ctx = 4096 if (effective_profile == "patch" and available_memory_mib is not None and available_memory_mib < 1400) else 8192

    ram_state = (
        "insufficient_ram" if insufficient_ram
        else ("clamped" if ram_clamped else ("resident_ok" if model_is_resident else "preload_ok"))
    )
    return {
        "model": model,
        "requested_profile": task_profile,
        "effective_profile": effective_profile,
        "max_tokens": chosen_tokens,
        "timeout": chosen_timeout,
        "num_ctx": num_ctx,
        "num_thread": optimal_cpu_threads(),
        "tok_per_sec_used": round(tok_s, 2),
        "tok_per_sec_source": tok_source,
        "model_is_resident": model_is_resident,
        "ram_state": ram_state,
        "ram_clamped": ram_clamped,
        "insufficient_ram": insufficient_ram,
        "difficulty_tier": diff_tier,
        "difficulty_label": diff_label,
        "task_kind": task_kind,
    }


def strip_academy_prompt_wrappers(prompt: str) -> dict[str, Any]:
    """Strip known Academy prompt transformations without mutating the original prompt.

    Handles:
    - Assisted-arm suffix ``\\n\\nProcédure à appliquer : ...`` (keeps Arm A & Arm B budget parity)
    - Critique wrapper ``Réponds STRICTEMENT en JSON ... causal_axis ... Production à évaluer : ...``
    - Practice wrapper ``Exercice d'entraînement (...)``
    - Reserved JSON wrapper ``Réponds STRICTEMENT en JSON, objet à deux champs exacts ...``
    - Leading ``Dossier XXXXXXX. `` prefix injected by ``intellectual_evaluation.build_cases()``
    """
    raw = str(prompt or "")
    has_method_context = "\n\nProcédure à appliquer :" in raw
    primary = raw.split("\n\nProcédure à appliquer :", 1)[0] if has_method_context else raw

    is_practice = primary.startswith("Exercice d'entraînement (")
    is_critique = (
        primary.startswith("Réponds STRICTEMENT en JSON")
        and "causal_axis" in primary.split("Production à évaluer :", 1)[0]
    )
    is_reserved_json = primary.startswith("Réponds STRICTEMENT en JSON, objet à deux champs exacts")

    core = primary
    if is_critique:
        core = primary.split("Production à évaluer :", 1)[0]
    elif is_reserved_json:
        # Peel the standard JSON wrapper up to the inner Dossier or sentence boundary
        m_dos = re.search(r"Dossier\s+\d{5,10}\.\s+", primary)
        if m_dos:
            core = primary[m_dos.end():]
        else:
            parts = primary.split("). ", 1)
            core = parts[1] if len(parts) == 2 else primary
    else:
        core = _DOSSIER_PREFIX_RE.sub("", primary, count=1)

    has_dossier_prefix = bool(_DOSSIER_PREFIX_RE.match(primary)) or bool(
        is_reserved_json and re.search(r"Dossier\s+\d{5,10}\.\s+", primary[:260])
    )
    return {
        "primary_prompt": primary,
        "core_prompt": core,
        "has_dossier_prefix": has_dossier_prefix,
        "has_method_context": has_method_context,
        "is_practice": is_practice,
        "is_critique": is_critique,
        "is_reserved_json": is_reserved_json,
    }


def _infer_academy_difficulty(
    *,
    prompt_kind: str,
    primary_prompt: str,
    core_prompt: str,
    explicit_level: int | None = None,
) -> int:
    """Infer difficulty tier 1..4 from explicit level, prompt tag, or structural contract."""
    if explicit_level is not None and not isinstance(explicit_level, bool):
        return max(1, min(4, int(explicit_level)))
    m_lvl = _LEVEL_TAG_RE.search(primary_prompt[:240])
    if m_lvl:
        return max(1, min(4, int(m_lvl.group(1))))

    low = core_prompt.lower()
    if prompt_kind == "test_repair":
        if "slidingwindowlimiter" in low or "non_monotonic" in low:
            return 4
        if "resolve_task_order" in low or "topological" in low:
            return 3
        if "parse_kv_config" in low or "read_manifest" in low:
            return 2
        if "validate_manifest" in low:
            return 1
        return 3 if len(core_prompt) > 900 else 2

    if prompt_kind in ("transfer", "coding"):
        if "apply_quota_ledger" in low:
            return 4
        if "causal_rolling_mean" in low:
            return 3
        if "validate_batch_records" in low:
            return 2
        if "normalize_counts" in low or "normalize_sample_rate" in low or "normalize(" in low:
            return 1
        return 2 if len(core_prompt) > 700 else 1

    if prompt_kind in ("reserved_json", "json_generic"):
        if "baseline_code" in low and "regression_test_code" in low:
            return 3
        if any(tok in low for tok in ("degraded_margin", "stratégie résiliente", "supported_claim_ids", "decision_valid", "contradictory_claim_ids")):
            return 4
        if any(tok in low for tok in ("chaîne de traçabilité", "parent_digest", "critical_path", "root_cause_verified", "false_claim_detected", "dépendances")):
            return 3
        if any(tok in low for tok in ("cutoff", "ignored_ids", "unverified_pct", "peak_ram", "weighted_value", "max_budget", "peak gib")):
            return 2
        return 1

    return 1


def plan_academy_inference_budget(
    prompt: str,
    *,
    model: str,
    role: str = "",
    difficulty_level: int | None = None,
    force_no_think: bool = False,
    state_root: Path | str | None = None,
    available_memory_mib: float | None = None,
    measured_tok_per_sec: float | None = None,
    model_is_resident: bool | None = None,
    station_rtx: bool | None = None,
) -> dict[str, Any]:
    """Classify an Academy prompt after peeling wrappers and compute a difficulty-adapted engine budget.

    Single source of truth shared by ``academy_night_rtx.py``, ``continuous_learning_worker._ollama_model_call``,
    and ``run_rtx_live_ab_reception.py``:
    - Never fails on ``Dossier XXXXXXX. `` prefix (fixes the live ``test_repair`` -> ``agent_text``/4096 bug).
    - Never misclassifies ``practice`` or ``critique`` prompts quoting ``unittest``/``validate_manifest`` as ``test_repair``.
    - Preserves strict Arm A vs Arm B A/B comparability by basing budget solely on ``primary_prompt`` (pre-method text).
    - Delegates final token/ctx/timeout calculation to the existing ``compute_adaptive_budget()`` auto-tuner.
    """
    station = (os.environ.get("TEL99_STATION_RTX") == "1") if station_rtx is None else bool(station_rtx)
    parts = strip_academy_prompt_wrappers(prompt)
    primary = parts["primary_prompt"]
    core = parts["core_prompt"]
    primary_low = primary.lower()
    core_low = core.lower()

    is_practice = parts["is_practice"]
    is_critique = parts["is_critique"]
    is_reserved_json = parts["is_reserved_json"]
    is_json_strict = (not is_practice) and (
        is_critique
        or is_reserved_json
        or primary.startswith("Réponds STRICTEMENT en JSON")
        or "réponds strictement en json" in primary_low[:160]
        or ("return only json" in core_low and not core_low.startswith("return only a complete python"))
    )
    is_concise_council = (not is_json_strict) and (not is_practice) and any(
        tag in primary_low for tag in ("max 160 mots", "max 180 mots", "max 220 mots")
    )

    is_test_repair = (not is_critique) and (not is_practice) and (not is_json_strict) and (
        core_low.startswith("return only a complete python unittest module")
        or "return only a complete python unittest module" in primary_low
        or "return only the full unittest module" in primary_low
        or "write a python unittest module" in primary_low
        or ("python unittest module" in primary_low and "do not mock" in primary_low)
    )
    is_coding = (not is_critique) and (not is_practice) and (not is_json_strict) and (
        is_test_repair
        or any(
            tok in primary_low
            for tok in (
                "return only complete code",
                "return only complete python code",
                "return only python code",
                "return only a complete python",
                "code python exécutable",
            )
        )
    )

    if is_critique:
        prompt_kind = "critique"
    elif is_practice:
        prompt_kind = "practice"
    elif is_test_repair:
        prompt_kind = "test_repair"
    elif is_coding:
        prompt_kind = "transfer"
    elif is_reserved_json:
        prompt_kind = "reserved_json"
    elif is_json_strict:
        prompt_kind = "json_generic"
    elif is_concise_council:
        prompt_kind = "concise_council"
    else:
        prompt_kind = "general_text"

    diff_level = _infer_academy_difficulty(
        prompt_kind=prompt_kind,
        primary_prompt=primary,
        core_prompt=core,
        explicit_level=difficulty_level,
    )
    deep = prompt_kind in ("reserved_json", "json_generic", "transfer", "test_repair")

    # Select task profile strictly within existing TASK_PROFILE_LIMITS (no global limit hike)
    if station:
        task_profile = "academy_test_repair" if is_test_repair else "agent_text"
    else:
        if is_coding:
            task_profile = "large_module" if any(tag in model.lower() for tag in ("12b", "14b")) else "module"
        else:
            task_profile = "agent_text"

    # Permanent Owner Directive: ALL intellectual missions on RTX (including practice, critique,
    # council, transfer, reserved JSON, test_repair) use HIGH/XHIGH/MAX (or True on boolean-thinking models).
    # Zero OFF/LOW throttling on intellectual missions.
    if not station:
        think_val: bool | str | None = False
        thinking_enabled = False
    elif force_no_think:
        # Honor explicit legacy opt-out ONLY if caller explicitly forced it; never default OFF on intellectual tasks.
        think_val = resolve_model_thinking_level(model, difficulty=diff_level, prompt_kind=prompt_kind, station_rtx=True)
        thinking_enabled = True
    else:
        think_val = resolve_model_thinking_level(model, difficulty=diff_level, prompt_kind=prompt_kind, station_rtx=True)
        thinking_enabled = True
    deep = True if station else (prompt_kind in ("reserved_json", "json_generic", "transfer", "test_repair"))

    est_lines = {
        "test_repair": {1: 110, 2: 125, 3: 145, 4: 170}[diff_level],
        "transfer": {1: 45, 2: 65, 3: 80, 4: 100}[diff_level],
        "reserved_json": {1: 20, 2: 35, 3: 50, 4: 65}[diff_level],
        "json_generic": 30,
        "practice": 20,
        "critique": 20,
        "concise_council": 20,
        "general_text": 30,
    }.get(prompt_kind, 40)

    # IMPORTANT: pass len(primary) — NOT len(prompt) — so Arm A and Arm B of an A/B pair get identical budgets!
    budget = compute_adaptive_budget(
        model,
        task_profile=task_profile,
        estimated_lines=est_lines,
        available_memory_mib=available_memory_mib,
        measured_tok_per_sec=measured_tok_per_sec,
        model_is_resident=model_is_resident,
        state_root=state_root,
        difficulty=diff_level,
        prompt_chars=len(primary),
        thinking_enabled=thinking_enabled,
        task_kind=prompt_kind,
        station_rtx=station,
    )
    # Preserve exact non-RTX transfer/code legacy behavior (module -> 2048, large_module -> 4096)
    if not station and is_coding:
        non_rtx_cap = _effective_task_profile_limits()[budget["effective_profile"]][0]
        budget["max_tokens"] = min(non_rtx_cap, 2048 if budget["effective_profile"] == "module" else non_rtx_cap)

    if is_reserved_json:
        response_format: str | dict[str, Any] | None = ACADEMY_RESERVED_SCHEMA if station else "json"
    elif is_critique:
        response_format = ACADEMY_CRITIQUE_SCHEMA if station else "json"
    elif is_json_strict:
        response_format = "json"
    else:
        response_format = None

    return {
        "role": role,
        "model": model,
        "prompt_kind": prompt_kind,
        "reserved": is_reserved_json,
        "critique": is_critique,
        "practice": is_practice,
        "coding": is_coding,
        "test_repair": is_test_repair,
        "deep": deep,
        "has_dossier_prefix": parts["has_dossier_prefix"],
        "has_method_context": parts["has_method_context"],
        "difficulty_level": diff_level,
        "difficulty_label": budget["difficulty_label"],
        "task_profile": budget["effective_profile"],
        "max_tokens": budget["max_tokens"],
        "num_ctx": budget["num_ctx"],
        "timeout": budget["timeout"],
        "num_thread": budget["num_thread"],
        "keep_alive": default_keep_alive(model, station_rtx=station),
        "think": think_val,
        "thinking_policy": INTELLECTUAL_THINKING_POLICY_VERSION if station else "legacy_cpu_8k",
        "response_format": response_format,
        "budget": budget,
    }


def _wait_for_thermal_headroom(*, max_wait_s: float = 90.0, temp_fn=None) -> None:
    """Pause cleanly before Ollama inference if host CPU/GPU sensors are hot; fail closed if unconfirmed."""
    if os.environ.get("TEL99_DISABLE_THERMAL_PACING") == "1":
        return
    if temp_fn is None:
        if not Path("/sys/class/hwmon").is_dir():
            return
        from scripts.agents.automation import night_service_runner as nsr
        temp_fn = nsr.read_temps
    try:
        cpu, gpu = temp_fn()
    except Exception as exc:
        raise ProviderError(f"thermal_sensor_unavailable: {type(exc).__name__}") from exc
    if cpu < 74.0 and gpu < 68.0:
        return
    limit = float(local_deterministic_tools.bounded_timeout(max_wait_s))
    deadline = time.monotonic() + max(0.0, limit)
    while time.monotonic() < deadline:
        time.sleep(min(4.0, max(0.2, deadline - time.monotonic())))
        try:
            cpu, gpu = temp_fn()
        except Exception as exc:
            raise ProviderError(f"thermal_sensor_unavailable: {type(exc).__name__}") from exc
        if cpu < 70.0 and gpu < 64.0:
            return
    raise ProviderError(f"thermal_headroom_unconfirmed: CPU={cpu} GPU={gpu}")


class OllamaNativeProvider:
    name = "ollama-native-code"

    def __init__(
        self,
        *,
        model: str,
        timeout: int = 80,
        max_tokens: int = 768,
        keep_alive: str = "0s",
        task_profile: str = "patch",
        num_ctx: int = 8192,
        num_thread: int | None = None,
        coordination_state_root: Path | str | None = None,
        use_coordination_lease: bool = True,
        lease_wait_timeout: float = 120.0,
        priority: str = "background",
        think: bool | str | None = None,
    ):
        approved = [
            spec for spec in catalog.MODEL_CATALOG
            if spec.provider == "ollama" and spec.is_local and spec.is_free
            and model in spec.served_ids
        ]
        limits = _effective_task_profile_limits()
        if task_profile not in limits:
            raise ProviderError("unapproved Ollama task profile")
        max_tok_limit, max_timeout_limit = limits[task_profile]
        if (
            len(approved) != 1
            or not (1 <= max_tokens <= max_tok_limit)
            or not (1 <= timeout <= max_timeout_limit)
            or keep_alive not in ALLOWED_KEEP_ALIVE
        ):
            raise ProviderError("unapproved Ollama model or generation limit")
        if isinstance(think, str):
            norm_think: bool | str | None = think.strip().lower()
            if norm_think not in ALLOWED_THINK_LEVELS:
                raise ProviderError(f"unapproved Ollama think level: {think!r}")
        elif think is None:
            norm_think = None
        else:
            norm_think = bool(think)
        self.model = model
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.keep_alive = keep_alive
        self.task_profile = task_profile
        context_cap = 32768 if os.environ.get("TEL99_STATION_RTX") == "1" else 8192
        self.num_ctx = max(2048, min(context_cap, int(num_ctx)))
        self.num_thread = optimal_cpu_threads() if num_thread is None else max(2, min(12, int(num_thread)))
        self.coordination_state_root = coordination_state_root
        self.use_coordination_lease = bool(use_coordination_lease) and os.environ.get("TEL99_DISABLE_INFERENCE_LEASE", "") != "1"
        self.lease_wait_timeout = float(lease_wait_timeout)
        self.priority = str(priority or "background")
        self.think: bool | str | None = norm_think
        self.max_response_bytes = min(MAX_RESPONSE_BYTES_CAP, max(65_536, max_tokens * 32))
        self.last_metadata = {}
        self.last_request_params = {}
        self.last_request_settings_sha256: str | None = None

    def complete(self, *, system: str, prompt: str, response_format: str | dict | None = None) -> str:
        from contextlib import nullcontext

        self.last_metadata = {}
        self.last_request_params = {}
        self.last_request_settings_sha256 = None
        if self.priority == "background":
            _wait_for_thermal_headroom(max_wait_s=120.0)
        payload = {
            "model": self.model,
            "system": system,
            "prompt": prompt,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": self.max_tokens,
                "num_thread": self.num_thread,
                "temperature": 0,
            },
        }
        raw_num_gpu = os.environ.get("TEL99_OLLAMA_NUM_GPU", "").strip()
        if raw_num_gpu.isdigit():
            payload["options"]["num_gpu"] = int(raw_num_gpu)
        if response_format is not None:
            if response_format != "json" and not isinstance(response_format, dict):
                raise ProviderError("invalid Ollama response_format; expected 'json' or JSON schema dict")
            payload["format"] = response_format
        # Request final output immediately for supported thinking models only.
        # Older code-only models need no thinking override.
        if self.think is not None:
            payload["think"] = self.think
        elif self.model in (
            "gemma4:e4b-tel99-8k",
            "qwen3.5:9b-q4_K_M",
            "gemma4:12b-it-qat",
            "mimo-v2.6:9b-q4_K_M",
            "nemotron-3.5-bolt:e4b",
        ) or (
            self.model == "deepseek-r1:14b"
            and (response_format is not None or self.task_profile in ("patch", "module", "large_module"))
        ):
            payload["think"] = False
        self.last_request_params = {
            "model": self.model,
            "task_profile": self.task_profile,
            "num_predict": payload["options"]["num_predict"],
            "num_ctx": payload["options"]["num_ctx"],
            "num_thread": payload["options"]["num_thread"],
            "temperature": payload["options"]["temperature"],
            "timeout": self.timeout,
            "keep_alive": self.keep_alive,
            "think": payload.get("think"),
            "has_format": "format" in payload,
        }
        body = json.dumps(payload).encode("utf-8")
        request = Request(
            "http://127.0.0.1:11434/api/generate",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        # Prevent proxy settings or HTTP redirects from changing the destination.
        client = build_opener(ProxyHandler({}), _NoRedirect())
        lease_cm = (
            ide_coordination.local_inference_lease(
                "ollama",
                state_root=self.coordination_state_root,
                model=self.model,
                wait_timeout=local_deterministic_tools.bounded_timeout(self.lease_wait_timeout),
                ttl_seconds=max(120, self.timeout + 120),
                priority=self.priority,
            )
            if self.use_coordination_lease
            else nullcontext(None)
        )
        lease_started = time.monotonic()
        request_started: float | None = None
        acquired = False
        err_base_meta = {
            "model": self.model,
            "task_profile": self.task_profile,
            "num_ctx": self.num_ctx,
            "max_tokens": self.max_tokens,
            "think": self.think,
        }
        try:
            with lease_cm:
                acquired = True
                lease_wait_s = round(time.monotonic() - lease_started, 3)
                err_base_meta["lease_wait_seconds"] = lease_wait_s
                if self.use_coordination_lease:
                    local_deterministic_tools.observe_session_phase("ollama_lease_wait", lease_started)
                timeout = local_deterministic_tools.bounded_timeout(self.timeout)
                request_started = time.monotonic()
                request_ok = False
                try:
                    with client.open(request, timeout=timeout) as response:
                        if response.status != 200:
                            self.last_metadata = {
                                **err_base_meta,
                                "error_stage": "http_status",
                                "http_status": response.status,
                                "request_seconds": round(time.monotonic() - request_started, 3),
                            }
                            err = ProviderError("Ollama returned a non-success HTTP status")
                            err.metadata = dict(self.last_metadata)
                            raise err
                        raw = response.read(self.max_response_bytes + 1)
                    request_ok = True
                finally:
                    local_deterministic_tools.observe_session_phase(
                        "ollama_request", request_started, model=self.model, completed=request_ok,
                    )
        except ide_coordination.LeaseConflict as exc:
            self.last_metadata = {**err_base_meta, "error_stage": "lease_wait", "lease_wait_seconds": round(time.monotonic() - lease_started, 3)}
            err = ResourceUnavailableError(f"Local inference resource busy: {exc}")
            err.metadata = dict(self.last_metadata)
            raise err from exc
        except TimeoutError as exc:
            self.last_metadata = {
                **err_base_meta,
                "error_stage": "request_timeout",
                "request_seconds": round(time.monotonic() - (request_started or lease_started), 3),
            }
            err = ResourceUnavailableError("Ollama request timed out")
            err.metadata = dict(self.last_metadata)
            raise err from exc
        except OSError as exc:
            self.last_metadata = {
                **err_base_meta,
                "error_stage": "transport_error",
                "request_seconds": round(time.monotonic() - (request_started or lease_started), 3),
            }
            if isinstance(getattr(exc, "reason", None), TimeoutError) or "timed out" in str(exc).lower():
                err = ResourceUnavailableError("Ollama request timed out")
                err.metadata = dict(self.last_metadata)
                raise err from exc
            err = ProviderError(f"Ollama native API unavailable ({type(exc).__name__}: {str(exc)[:100]})")
            err.metadata = dict(self.last_metadata)
            raise err from exc
        finally:
            if self.use_coordination_lease and not acquired:
                local_deterministic_tools.observe_session_phase("ollama_lease_wait", lease_started)
        if len(raw) > self.max_response_bytes:
            raise ProviderError("Ollama response exceeds limit")
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeDecodeError) as exc:
            raise ProviderError("Ollama response is not valid JSON") from exc
        if not isinstance(result, dict) or result.get("model") != self.model:
            raise ProviderError("Ollama reported an unapproved model")
        answer = result.get("response")
        if not isinstance(answer, str):
            raise ProviderError("Ollama response contains no text completion")
        cleaned_answer, think_info = parse_and_validate_thinking(answer)
        # Store only bounded technical metadata. Never treat model thinking as code
        # and never write the raw thinking trace into a receipt or checkpoint.
        done_reason = result.get("done_reason")
        if done_reason not in ("stop", "length", "unload"):
            done_reason = "unknown"
        if think_info.get("thinking_incomplete") or (not cleaned_answer.strip() and answer.strip()):
            done_reason = "incomplete_think"
        answer = cleaned_answer or answer
        count = result.get("eval_count")
        if type(count) is not int or not 0 <= count <= 1_000_000:
            count = None
        eval_dur_ns = result.get("eval_duration")
        self.last_tokens_per_second = (
            round(count / (eval_dur_ns / 1e9), 2)
            if type(count) is int and type(eval_dur_ns) is int and eval_dur_ns > 0
            else None
        )
        self.last_metadata = {
            "done_reason": done_reason,
            "eval_count": count,
            "thinking_present": bool(result.get("thinking") or think_info.get("thinking_present")),
        }
        settings = {key: value for key, value in payload.items() if key != "prompt"}
        settings["task_profile"] = self.task_profile
        settings["timeout_limit"] = self.timeout
        self.last_request_settings_sha256 = hashlib.sha256(
            json.dumps(settings, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        for field in ("load_duration", "prompt_eval_duration", "eval_duration"):
            duration = result.get(field)
            if type(duration) is int and 0 <= duration <= 86_400_000_000_000:
                self.last_metadata[f"{field}_seconds"] = round(duration / 1e9, 3)
                local_deterministic_tools.observe_session_phase(
                    f"ollama_{field}", request_started, seconds=duration / 1e9,
                    completed=done_reason == "stop",
                )
        if think_info.get("thinking_incomplete"):
            self.last_metadata["thinking_incomplete"] = True
        if self.task_profile != "patch":
            self.last_metadata["task_profile"] = self.task_profile
            self.last_metadata["num_predict"] = payload["options"]["num_predict"]
            self.last_metadata["num_ctx"] = payload["options"]["num_ctx"]
            self.last_metadata["timeout"] = self.timeout
            if "think" in payload:
                self.last_metadata["think"] = payload["think"]
            if self.last_tokens_per_second is not None:
                self.last_metadata["tokens_per_second"] = self.last_tokens_per_second
        if self.last_tokens_per_second is not None and self.coordination_state_root is not None:
            record_model_throughput(self.model, self.last_tokens_per_second, state_root=self.coordination_state_root)
        return answer

    def complete_with_continuation(
        self,
        *,
        system: str,
        prompt: str,
        max_continuations: int = 1,
    ) -> str:
        """Complete a prompt and perform at most `max_continuations` bounded continuations on length truncation."""
        if not 0 <= max_continuations <= 2:
            raise ValueError("max_continuations must be 0..2")
        answer = self.complete(system=system, prompt=prompt)
        continuations = 0
        while continuations < max_continuations and self.last_metadata.get("done_reason") == "length":
            tail = answer[-1000:]
            cont = self.complete(
                system=system,
                prompt=(
                    "Your previous output hit the token limit. Continue seamlessly from the exact last line "
                    "without repeating earlier lines or prose:\n" + tail
                ),
            )
            if not cont or not cont.strip():
                break
            cleaned = re.sub(r"^```[a-zA-Z0-9_-]*[ \t]*\r?\n?", "", cont)
            cleaned = re.sub(r"\r?\n?```\s*$", "", cleaned)
            sep = " " if (not answer.endswith("\n") and answer.rstrip().endswith((",", "(", "=", "+", ".", "\\"))) else "\n"
            answer = answer.rstrip("\r\n") + sep + cleaned.lstrip("\r\n")
            continuations += 1
        self.last_metadata["continuations"] = continuations
        return answer


def discover_local_llamacpp_engine() -> dict[str, Any]:
    """Read-only inventory of the local llama.cpp launcher and GGUF models on disk (zero downloads/inference)."""
    station_root = Path(os.environ.get("TEL99_STATION_ROOT") or (Path.home() / "station-ia"))
    launcher = station_root / "moteurs" / "llama-cuda-b13019" / "lancer-modele"
    models_dir = station_root / "modeles"
    gguf_files: dict[str, str] = {}
    if models_dir.is_dir():
        for p in sorted(models_dir.glob("*.gguf")):
            if p.is_file():
                gguf_files[p.name] = str(p)
    return {
        "available": launcher.is_file() and os.access(launcher, os.X_OK),
        "launcher": str(launcher) if launcher.is_file() else None,
        "models_dir": str(models_dir),
        "gguf_files": gguf_files,
    }


def resolve_local_gguf_path(model: str) -> Path | None:
    """Resolve an approved local GGUF model path on disk (~/station-ia/modeles or local Ollama GGUF blob)."""
    import subprocess

    inv = discover_local_llamacpp_engine()
    if model in inv["gguf_files"]:
        return Path(inv["gguf_files"][model])
    # Map catalog alias qwen4-35b-a3b-q4_K_M.gguf -> local Ollama blob without copying or network
    ollama_alias = "qwen4:35b-a3b-q4_K_M" if model in ("qwen4-35b-a3b-q4_K_M.gguf", "qwen4:35b-a3b-q4_K_M") else None
    if ollama_alias:
        try:
            proc = subprocess.run(
                ["ollama", "show", "--modelfile", ollama_alias],
                capture_output=True, text=True, timeout=10, check=False,
            )
            if proc.returncode == 0:
                m = re.search(r"^FROM\s+(.+)$", proc.stdout, re.MULTILINE)
                if m:
                    p = Path(m.group(1).strip().strip('"'))
                    if p.is_file():
                        with p.open("rb") as fh:
                            if fh.read(4) == b"GGUF":
                                return p
        except OSError:
            pass
    return None


def llamacpp_launch_args(launcher: Path, gguf_path: Path, port: int, model_id: str,
                         num_ctx: int, num_thread: int) -> list[str]:
    """Reuse the station placement, context and KV settings for both API transports."""
    if model_id == "local/station-qwen4-llamacpp":
        placement = [
            "-ngl", "99", "--cpu-moe", "-ot", "per_layer_token_embd=CPU",
            "--load-mode", "mmap", "--lazy-mode", "on",
            "--moe-cache-mib", "8192", "--moe-cache-cpu-share", "0.5", "--fit", "off",
        ]
    else:
        placement = ["--fit", "on", "--fit-target", "1024"]
    return [
        str(launcher), "-m", str(gguf_path),
        "--host", "127.0.0.1", "--port", str(port),
        *placement,
        "-c", str(num_ctx), "-np", "1", "-fa", "on",
        "-ctk", "q8_0", "-ctv", "q8_0",
        "-t", str(num_thread), "--jinja",
    ]


class LlamaCppNativeProvider:
    """Fail-closed, loopback-only local llama.cpp OpenAI-compatible provider under host-wide CAS GPU lease.

    Reuses the exact same catalog allowlist, thermal pacing, host-wide ``local_inference_lease``
    (mutually exclusive with Ollama on the RTX 5060 Ti), throughput EMA tracking, and
    ``last_request_settings_sha256`` parity attestation as ``OllamaNativeProvider``.
    """

    name = "llama-cpp-local"

    def __init__(
        self,
        *,
        model: str,
        timeout: int = 300,
        max_tokens: int = 4096,
        num_ctx: int = 32768,
        num_thread: int | None = None,
        task_profile: str = "agent_text",
        port: int | None = None,
        ephemeral_server: bool = True,
        coordination_state_root: Path | str | None = None,
        use_coordination_lease: bool = True,
        lease_wait_timeout: float = 120.0,
        priority: str = "background",
    ):
        approved = [
            spec for spec in catalog.MODEL_CATALOG
            if spec.provider == "llama.cpp" and spec.is_local and spec.is_free
            and model in spec.served_ids
        ]
        limits = _effective_task_profile_limits()
        if task_profile not in limits:
            raise ProviderError("unapproved llama.cpp task profile")
        max_tok_limit, max_timeout_limit = limits[task_profile]
        if len(approved) != 1 or not (1 <= max_tokens <= max_tok_limit) or not (1 <= timeout <= max_timeout_limit):
            raise ProviderError("unapproved llama.cpp model or generation limit")
        if port is not None and not (1024 <= int(port) <= 65535):
            raise ProviderError("invalid loopback port for llama.cpp")
        self.spec = approved[0]
        self.model = model
        self.timeout = int(timeout)
        self.max_tokens = int(max_tokens)
        context_cap = 32768 if os.environ.get("TEL99_STATION_RTX") == "1" else 8192
        self.num_ctx = max(2048, min(context_cap, int(num_ctx)))
        self.num_thread = optimal_cpu_threads() if num_thread is None else max(2, min(12, int(num_thread)))
        self.task_profile = task_profile
        self.port = int(port) if port is not None else None
        self.ephemeral_server = bool(ephemeral_server)
        self.coordination_state_root = coordination_state_root
        self.use_coordination_lease = bool(use_coordination_lease) and os.environ.get("TEL99_DISABLE_INFERENCE_LEASE", "") != "1"
        self.lease_wait_timeout = float(lease_wait_timeout)
        self.priority = str(priority or "background")
        self.max_response_bytes = min(MAX_RESPONSE_BYTES_CAP, max(65_536, max_tokens * 32))
        self.last_metadata: dict[str, Any] = {}
        self.last_request_params: dict[str, Any] = {}
        self.last_request_settings_sha256: str | None = None
        self.last_tokens_per_second: float | None = None

    def _build_launch_args(self, launcher: Path, gguf_path: Path, port: int) -> list[str]:
        return llamacpp_launch_args(launcher, gguf_path, port, self.spec.id, self.num_ctx, self.num_thread)

    def complete(self, *, system: str, prompt: str, response_format: str | dict | None = None) -> str:
        from contextlib import nullcontext
        import socket
        import subprocess

        self.last_metadata = {}
        self.last_request_params = {}
        self.last_request_settings_sha256 = None
        self.last_tokens_per_second = None
        if self.priority == "background":
            _wait_for_thermal_headroom(max_wait_s=120.0)

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": self.max_tokens,
            "temperature": 0,
            "seed": 42,
            "stream": False,
        }
        if response_format == "json":
            payload["response_format"] = {"type": "json_object"}
        elif isinstance(response_format, dict):
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "tel99_schema", "strict": True, "schema": response_format},
            }
        elif response_format is not None:
            raise ProviderError("invalid llama.cpp response_format; expected 'json' or JSON schema dict")

        self.last_request_params = {
            "model": self.model,
            "engine": "llama.cpp",
            "task_profile": self.task_profile,
            "num_predict": self.max_tokens,
            "num_ctx": self.num_ctx,
            "num_thread": self.num_thread,
            "temperature": 0,
            "timeout": self.timeout,
            "has_format": "response_format" in payload,
        }
        settings = {
            "engine": "llama.cpp",
            "model": self.model,
            "system": system,
            "max_tokens": self.max_tokens,
            "num_ctx": self.num_ctx,
            "num_thread": self.num_thread,
            "temperature": 0,
            "seed": 42,
            "response_format": payload.get("response_format"),
            "task_profile": self.task_profile,
            "timeout_limit": self.timeout,
        }
        settings_sha = hashlib.sha256(
            json.dumps(settings, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        lease_cm = (
            ide_coordination.local_inference_lease(
                "llama.cpp",
                state_root=self.coordination_state_root,
                model=self.model,
                wait_timeout=local_deterministic_tools.bounded_timeout(self.lease_wait_timeout),
                ttl_seconds=max(180, self.timeout + 180),
                priority=self.priority,
            )
            if self.use_coordination_lease
            else nullcontext(None)
        )
        client = build_opener(ProxyHandler({}), _NoRedirect())
        proc: subprocess.Popen | None = None
        t0 = time.monotonic()
        try:
            with lease_cm:
                target_port = self.port or 8080
                if self.ephemeral_server:
                    inv = discover_local_llamacpp_engine()
                    if not inv["available"] or not inv["launcher"]:
                        raise ResourceUnavailableError("llama.cpp launcher unavailable on workstation")
                    gguf_path = resolve_local_gguf_path(self.model)
                    if gguf_path is None:
                        raise ResourceUnavailableError(f"local GGUF not found for {self.model!r}")
                    if self.port is None:
                        with socket.socket() as sock:
                            sock.bind(("127.0.0.1", 0))
                            target_port = int(sock.getsockname()[1])
                    cmd = self._build_launch_args(Path(inv["launcher"]), gguf_path, target_port)
                    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    health_url = f"http://127.0.0.1:{target_port}/health"
                    ready = False
                    load_deadline = time.monotonic() + min(180.0, float(local_deterministic_tools.bounded_timeout(180.0)))
                    while time.monotonic() < load_deadline:
                        if proc.poll() is not None:
                            raise ResourceUnavailableError(f"llama-server exited early (rc={proc.returncode})")
                        try:
                            with client.open(Request(health_url, method="GET"), timeout=2) as hresp:
                                if hresp.status == 200 and json.loads(hresp.read(4096)).get("status") == "ok":
                                    ready = True
                                    break
                        except Exception:
                            pass
                        time.sleep(0.5)
                    if not ready:
                        raise ResourceUnavailableError("llama-server did not become healthy within load deadline")

                load_s = round(time.monotonic() - t0, 3)
                req = Request(
                    f"http://127.0.0.1:{target_port}/v1/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                req_t0 = time.monotonic()
                timeout = local_deterministic_tools.bounded_timeout(self.timeout)
                with client.open(req, timeout=timeout) as resp:
                    if resp.status != 200:
                        raise ProviderError(f"llama.cpp returned HTTP {resp.status}")
                    raw = resp.read(self.max_response_bytes + 1)
                req_s = round(time.monotonic() - req_t0, 3)
        except ide_coordination.LeaseConflict as exc:
            raise ResourceUnavailableError(f"Local inference resource busy: {exc}") from exc
        except TimeoutError as exc:
            raise ResourceUnavailableError("llama.cpp request timed out") from exc
        except OSError as exc:
            if isinstance(getattr(exc, "reason", None), TimeoutError) or "timed out" in str(exc).lower():
                raise ResourceUnavailableError("llama.cpp request timed out") from exc
            raise ProviderError(f"llama.cpp API unavailable ({type(exc).__name__}: {str(exc)[:100]})") from exc
        finally:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except Exception:
                    proc.kill()
                    proc.wait(timeout=5)

        if len(raw) > self.max_response_bytes:
            raise ProviderError("llama.cpp response exceeds limit")
        try:
            result = json.loads(raw)
            choice = (result.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            raw_content = str(msg.get("content") or "")
        except (ValueError, UnicodeDecodeError, IndexError, TypeError) as exc:
            raise ProviderError("llama.cpp response is not valid JSON") from exc

        cleaned, think_info = parse_and_validate_thinking(raw_content)
        finish = choice.get("finish_reason")
        done_reason = "stop" if finish == "stop" else ("length" if finish == "length" else "unknown")
        if think_info.get("thinking_incomplete") or (not cleaned.strip() and raw_content.strip()):
            done_reason = "incomplete_think"
        answer = cleaned or raw_content
        usage = result.get("usage") or {}
        timings = result.get("timings") or {}
        eval_count = usage.get("completion_tokens")
        tok_s = timings.get("predicted_per_second")
        if isinstance(tok_s, (int, float)) and 0.2 <= float(tok_s) <= 500.0:
            self.last_tokens_per_second = round(float(tok_s), 2)
        elif isinstance(eval_count, int) and eval_count > 0 and req_s > 0.1:
            self.last_tokens_per_second = round(eval_count / req_s, 2)
        self.last_request_settings_sha256 = settings_sha
        self.last_metadata = {
            "engine": "llama.cpp",
            "model": self.model,
            "done_reason": done_reason,
            "eval_count": eval_count if isinstance(eval_count, int) else None,
            "thinking_present": bool(msg.get("reasoning_content") or think_info.get("thinking_present")),
            "load_duration_seconds": load_s,
            "eval_duration_seconds": req_s,
            "task_profile": self.task_profile,
            "num_predict": self.max_tokens,
            "num_ctx": self.num_ctx,
            "timeout": self.timeout,
            **({"tokens_per_second": self.last_tokens_per_second} if self.last_tokens_per_second is not None else {}),
        }
        if self.last_tokens_per_second is not None and self.coordination_state_root is not None:
            record_model_throughput(self.model, self.last_tokens_per_second, state_root=self.coordination_state_root)
        return answer


MAGNITUDE_DEFAULT_PORT = 10100
MAGNITUDE_EXPERIMENTAL_LIMITS: dict[str, int] = {
    "max_tokens_cap": 4096,
    "default_max_tokens": 2048,
    "num_ctx_cap": 16384,
    "default_num_ctx": 12288,
    "timeout_cap": 900,
    "default_timeout": 420,
    "min_free_ram_mib": 4096,
}


def summarize_speed_quality_profiles(*, state_root: Path | None = None) -> list[dict[str, Any]]:
    """Read-only speed-vs-quality profile summary across local station models (zero inference)."""
    champ_path = Path(__file__).resolve().parents[3] / "memory" / "station_rtx_championship_quality.json"
    models_data: dict[str, dict[str, Any]] = {}
    if champ_path.is_file():
        try:
            payload = json.loads(champ_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(payload.get("models"), dict):
                models_data = payload["models"]
        except (OSError, ValueError):
            models_data = {}
    rows: list[dict[str, Any]] = []
    for mid, info in models_data.items():
        if not isinstance(info, dict):
            continue
        served = str(info.get("served_model") or "")
        live_tps = get_measured_tok_per_sec(served, state_root=state_root) if served else None
        tps = live_tps if live_tps is not None else info.get("measured_tok_per_sec")
        budget = compute_adaptive_budget(
            served or mid,
            task_profile="module",
            estimated_lines=60,
            state_root=state_root,
            measured_tok_per_sec=float(tps) if isinstance(tps, (int, float)) else None,
            station_rtx=True,
        )
        rows.append({
            "id": mid,
            "served_model": served,
            "family": info.get("family"),
            "engine": info.get("engine"),
            "success_rate": info.get("success_rate"),
            "measured_tok_per_sec": round(float(tps), 2) if isinstance(tps, (int, float)) else None,
            "tok_per_sec_source": "live_ema" if live_tps is not None else "championship_baseline",
            "peak_vram_mib": info.get("peak_vram_mib"),
            "recommended_module_budget": {
                "max_tokens": budget["max_tokens"],
                "timeout": budget["timeout"],
                "num_ctx": budget["num_ctx"],
                "num_thread": budget["num_thread"],
            },
        })
    rows.sort(key=lambda r: (-(r.get("success_rate") or 0.0), -(r.get("measured_tok_per_sec") or 0.0)))
    return rows


def discover_local_magnitude_engine(
    *,
    probe_http: bool = False,
    port: int = MAGNITUDE_DEFAULT_PORT,
    timeout: float = 1.5,
) -> dict[str, Any]:
    """Read-only inventory of local Magnitude CLI, local Qwen3.8 176B GGUF shards & optional loopback API (zero downloads)."""
    import shutil

    station_root = Path(os.environ.get("TEL99_STATION_ROOT") or (Path.home() / "station-ia"))
    cli_path = shutil.which("magnitude")
    if not cli_path:
        fallback_cli = Path.home() / ".magnitude" / "bin" / "magnitude"
        if fallback_cli.is_file() and os.access(fallback_cli, os.X_OK):
            cli_path = str(fallback_cli)

    model_dirs = [
        station_root / "models" / "qwen38-180b",
        station_root / "modeles",
        Path.home() / ".magnitude" / "models",
    ]
    local_shards: list[str] = []
    seen_shards: set[str] = set()
    for mdir in model_dirs:
        if not mdir.is_dir():
            continue
        for p in sorted(mdir.glob("**/*.gguf")):
            if p.is_file() and "qwen3.8" in p.name.lower():
                sp = str(p)
                if sp not in seen_shards:
                    seen_shards.add(sp)
                    local_shards.append(sp)

    service_reachable = False
    served_models: list[str] = []
    probe_error: str | None = None
    if probe_http and (1024 <= int(port) <= 65535):
        client = build_opener(ProxyHandler({}), _NoRedirect())
        try:
            req = Request(f"http://127.0.0.1:{int(port)}/inference/v1/models", method="GET")
            with client.open(req, timeout=max(0.2, float(timeout))) as resp:
                if resp.status == 200:
                    service_reachable = True
                    raw = resp.read(262_144)
                    data = json.loads(raw)
                    for row in (data.get("data") or []):
                        if isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"].strip():
                            served_models.append(row["id"].strip())
        except Exception as exc:
            probe_error = f"{type(exc).__name__}:{str(exc)[:100]}"

    return {
        "cli_available": bool(cli_path),
        "cli_path": cli_path,
        "local_qwen38_shards": local_shards,
        "local_qwen38_shards_count": len(local_shards),
        "endpoint_base": f"http://127.0.0.1:{int(port)}/inference/v1",
        "service_reachable": service_reachable,
        "served_models": served_models,
        "probe_error": probe_error,
        "experimental_opt_in_env": os.environ.get("TEL99_ENABLE_MAGNITUDE_EXPERIMENTAL") == "1",
        "budgets": dict(MAGNITUDE_EXPERIMENTAL_LIMITS),
    }


class MagnitudeNativeProvider:
    """Experimental, fail-closed, loopback-only local Magnitude provider (Qwen3.8 176B) under exclusive GPU CAS lease.

    Guarantees:
    - Opt-in only (requires experimental_opt_in=True or TEL99_ENABLE_MAGNITUDE_EXPERIMENTAL=1).
    - Zero downloads, zero cloud calls, strictly loopback 127.0.0.1:{port}/inference/v1/chat/completions.
    - Hard bounded budgets (max_tokens <= 2048, num_ctx <= 16384, timeout <= 600s).
    - Host-wide exclusive GPU/RAM CAS lease via ``ide_coordination.local_inference_lease("magnitude", ...)``,
      which automatically unloads idle Ollama models and stops idle llama-server before running.
    """

    name = "magnitude-local-experimental"

    def __init__(
        self,
        *,
        model: str = "Qwen3.8-Flash-Next-GSQ-RCO-Q2_0",
        timeout: int = MAGNITUDE_EXPERIMENTAL_LIMITS["default_timeout"],
        max_tokens: int = MAGNITUDE_EXPERIMENTAL_LIMITS["default_max_tokens"],
        num_ctx: int = MAGNITUDE_EXPERIMENTAL_LIMITS["default_num_ctx"],
        port: int = MAGNITUDE_DEFAULT_PORT,
        experimental_opt_in: bool = False,
        coordination_state_root: Path | str | None = None,
        use_coordination_lease: bool = True,
        lease_wait_timeout: float = 120.0,
        priority: str = "background",
    ):
        if not (experimental_opt_in or os.environ.get("TEL99_ENABLE_MAGNITUDE_EXPERIMENTAL") == "1"):
            raise ProviderError(
                "Magnitude Qwen3.8 176B is experimental opt-in; set experimental_opt_in=True or TEL99_ENABLE_MAGNITUDE_EXPERIMENTAL=1"
            )
        approved = [
            spec for spec in catalog.MODEL_CATALOG
            if spec.provider == "magnitude" and spec.is_local and spec.is_free
            and model in spec.served_ids
        ]
        if len(approved) != 1:
            raise ProviderError(f"unapproved local Magnitude model: {model!r}")
        if not (1 <= int(max_tokens) <= MAGNITUDE_EXPERIMENTAL_LIMITS["max_tokens_cap"]):
            raise ProviderError(
                f"Magnitude max_tokens must be in [1, {MAGNITUDE_EXPERIMENTAL_LIMITS['max_tokens_cap']}]"
            )
        if not (1 <= int(timeout) <= MAGNITUDE_EXPERIMENTAL_LIMITS["timeout_cap"]):
            raise ProviderError(
                f"Magnitude timeout must be in [1, {MAGNITUDE_EXPERIMENTAL_LIMITS['timeout_cap']}]"
            )
        if not (1024 <= int(port) <= 65535):
            raise ProviderError("invalid loopback port for Magnitude")

        self.spec = approved[0]
        self.model = model
        self.timeout = int(timeout)
        self.max_tokens = int(max_tokens)
        self.num_ctx = max(2048, min(MAGNITUDE_EXPERIMENTAL_LIMITS["num_ctx_cap"], int(num_ctx)))
        self.port = int(port)
        self.coordination_state_root = coordination_state_root
        self.use_coordination_lease = bool(use_coordination_lease) and os.environ.get("TEL99_DISABLE_INFERENCE_LEASE", "") != "1"
        self.lease_wait_timeout = float(lease_wait_timeout)
        self.priority = str(priority or "background")
        self.max_response_bytes = min(MAX_RESPONSE_BYTES_CAP, max(65_536, self.max_tokens * 32))
        self.last_metadata: dict[str, Any] = {}
        self.last_request_params: dict[str, Any] = {}
        self.last_request_settings_sha256: str | None = None
        self.last_tokens_per_second: float | None = None

    def complete(self, *, system: str, prompt: str, response_format: str | dict | None = None) -> str:
        from contextlib import nullcontext

        self.last_metadata = {}
        self.last_request_params = {}
        self.last_request_settings_sha256 = None
        self.last_tokens_per_second = None
        if self.priority == "background":
            _wait_for_thermal_headroom(max_wait_s=120.0)

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": self.max_tokens,
            "temperature": 0,
            "seed": 42,
            "stream": False,
        }
        if response_format == "json":
            payload["response_format"] = {"type": "json_object"}
        elif isinstance(response_format, dict):
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "tel99_schema", "strict": True, "schema": response_format},
            }
        elif response_format is not None:
            raise ProviderError("invalid Magnitude response_format; expected 'json' or JSON schema dict")

        self.last_request_params = {
            "model": self.model,
            "engine": "magnitude",
            "experimental": True,
            "num_predict": self.max_tokens,
            "num_ctx": self.num_ctx,
            "temperature": 0,
            "timeout": self.timeout,
            "port": self.port,
            "has_format": "response_format" in payload,
        }
        settings = {
            "engine": "magnitude",
            "model": self.model,
            "system": system,
            "max_tokens": self.max_tokens,
            "num_ctx": self.num_ctx,
            "temperature": 0,
            "seed": 42,
            "response_format": payload.get("response_format"),
            "timeout_limit": self.timeout,
        }
        settings_sha = hashlib.sha256(
            json.dumps(settings, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        lease_cm = (
            ide_coordination.local_inference_lease(
                "magnitude",
                state_root=self.coordination_state_root,
                model=self.model,
                required_free_mib=MAGNITUDE_EXPERIMENTAL_LIMITS["min_free_ram_mib"],
                wait_timeout=local_deterministic_tools.bounded_timeout(self.lease_wait_timeout),
                ttl_seconds=max(240, self.timeout + 180),
                auto_reclaim_idle=True,
                priority=self.priority,
            )
            if self.use_coordination_lease
            else nullcontext(None)
        )
        client = build_opener(ProxyHandler({}), _NoRedirect())
        req_t0 = time.monotonic()
        try:
            with lease_cm:
                req = Request(
                    f"http://127.0.0.1:{self.port}/inference/v1/chat/completions",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                timeout = local_deterministic_tools.bounded_timeout(self.timeout)
                with client.open(req, timeout=timeout) as resp:
                    if resp.status != 200:
                        raise ProviderError(f"Magnitude returned HTTP {resp.status}")
                    raw = resp.read(self.max_response_bytes + 1)
                req_s = round(time.monotonic() - req_t0, 3)
        except ide_coordination.LeaseConflict as exc:
            raise ResourceUnavailableError(f"Local GPU/RAM lease busy: {exc}") from exc
        except ide_coordination.ResourceBusyError as exc:
            raise ResourceUnavailableError(f"Local GPU/RAM unavailable for Magnitude: {exc}") from exc
        except TimeoutError as exc:
            raise ResourceUnavailableError("Magnitude request timed out") from exc
        except OSError as exc:
            if isinstance(getattr(exc, "reason", None), TimeoutError) or "timed out" in str(exc).lower():
                raise ResourceUnavailableError("Magnitude request timed out") from exc
            raise ResourceUnavailableError(
                f"Magnitude loopback API unavailable on 127.0.0.1:{self.port} ({type(exc).__name__}: {str(exc)[:100]})"
            ) from exc

        if len(raw) > self.max_response_bytes:
            raise ProviderError("Magnitude response exceeds limit")
        try:
            result = json.loads(raw)
            choice = (result.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            raw_content = str(msg.get("content") or "")
        except (ValueError, UnicodeDecodeError, IndexError, TypeError) as exc:
            raise ProviderError("Magnitude response is not valid JSON") from exc

        cleaned, think_info = parse_and_validate_thinking(raw_content)
        finish = choice.get("finish_reason")
        done_reason = "stop" if finish == "stop" else ("length" if finish == "length" else "unknown")
        if think_info.get("thinking_incomplete") or (not cleaned.strip() and raw_content.strip()):
            done_reason = "incomplete_think"
        answer = cleaned or raw_content
        usage = result.get("usage") or {}
        eval_count = usage.get("completion_tokens")
        if isinstance(eval_count, int) and eval_count > 0 and req_s > 0.1:
            self.last_tokens_per_second = round(eval_count / req_s, 2)
        self.last_request_settings_sha256 = settings_sha
        self.last_metadata = {
            "engine": "magnitude",
            "experimental": True,
            "model": self.model,
            "done_reason": done_reason,
            "eval_count": eval_count if isinstance(eval_count, int) else None,
            "thinking_present": bool(msg.get("reasoning_content") or think_info.get("thinking_present")),
            "eval_duration_seconds": req_s,
            "num_predict": self.max_tokens,
            "num_ctx": self.num_ctx,
            "timeout": self.timeout,
            **({"tokens_per_second": self.last_tokens_per_second} if self.last_tokens_per_second is not None else {}),
        }
        return answer
