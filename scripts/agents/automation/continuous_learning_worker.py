"""Safe, user-prioritized background continuous learning & proactive initiative worker (G5, G6 & G8).

Strictly Reuse-First (ZERO second supervisor, ZERO parallel system):
- Reuses ``MemoryStore`` + ``Entry`` (``scripts/agents/intelligence/memory.py``)
- Reuses ``learning_loop.retrieve_scoped_lessons``
- Reuses ``metacognition.explore_approaches`` (bounded <= 3 approaches) and ``scrub_secrets``
- Reuses ``ide_coordination`` (owner interactive priority, RAM guard, local inference lease)
- Reuses ``local_deterministic_tools.deterministic_security_gate``
- NEVER runs LoRA weight training on the 16 GB host (knowledge/memory/procedural only).
- NEVER competes with owner interactive sessions: yields immediately when
  ``owner_interactive_priority_active()`` is true or RAM is below guard threshold.
- NEVER creates human approvals, NEVER modifies production, NEVER merges ``main``,
  NEVER sends external messages, NEVER places financial orders, NEVER scans private data.
- NEVER uses held-out V3/V4 benchmark task IDs for training.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import shutil
import subprocess
import sys
import time
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agents.automation import (
    evolution_lab,
    ide_coordination,
    learning_missions,
    learning_loop,
    local_deterministic_tools,
    metacognition,
    ollama_native,
    technology_watch,
)
from scripts.agents.intelligence import improvement
from scripts.agents.intelligence.memory import COMMON_PROJECT, Entry, MemoryStore

DEFAULT_MIN_FREE_RAM_MIB = 2500
RESIDENT_MIN_FREE_RAM_MIB = 950
TRAINING_PROJECT = "tel99"
PROACTIVE_STATUSES = ("DONE", "PARTIAL", "PROPOSAL", "NO_USEFUL_TASK")
FEEDBACK_VALUES = ("accept", "reject", "useful", "not_useful")

ORCHESTRATION_CATEGORY_TARGETS: dict[str, float] = {
    "learning": 0.40,
    "production": 0.30,
    "research": 0.15,
    "verification": 0.10,
    "strategy": 0.05,
}


def compute_orchestration_allocation(
    daily_category_seconds: dict[str, float],
    *,
    targets: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compute current daily time shares, target deficits (40/30/15/10/5), and ordered priority categories."""
    tgt = dict(targets or ORCHESTRATION_CATEGORY_TARGETS)
    clean_sec = {
        k: round(max(0.0, float(daily_category_seconds.get(k) or 0.0)), 2)
        for k in tgt
    }
    total = sum(clean_sec.values())
    shares = {k: (round(clean_sec[k] / total, 4) if total > 0.0 else 0.0) for k in tgt}
    deficits = {k: round(tgt[k] - shares[k], 4) for k in tgt}
    ordered = sorted(tgt.keys(), key=lambda k: (-deficits[k], -tgt[k], k))
    return {
        "targets": tgt,
        "seconds": clean_sec,
        "total_seconds": round(total, 2),
        "shares": shares,
        "deficits": deficits,
        "priority_order": ordered,
    }


def _make_diverse_critic_call(
    base_call: Callable[..., str] | None,
    *,
    state_root: Path | None = None,
) -> Callable[..., str] | None:
    """Wrap a model_call/pinned_model_call so Academy V3 critics automatically exclude the producer's model family."""
    if base_call is None:
        return None
    import inspect
    from scripts.agents.automation import provider_router

    try:
        sig = inspect.signature(base_call)
        params = sig.parameters
        supports_excl_fam = "exclude_families" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        supports_excl_mod = "exclude_models" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        supports_state = "state_root" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    except (TypeError, ValueError):
        return None
    if not (supports_excl_fam or supports_excl_mod):
        return None

    def _critic(critic_role: str, prompt: str, *, exclude_model: str | None = None) -> str:
        kwargs: dict[str, Any] = {}
        if exclude_model:
            if supports_excl_mod:
                kwargs["exclude_models"] = (exclude_model,)
            if supports_excl_fam:
                fam = provider_router.model_family_for(exclude_model)
                if fam:
                    kwargs["exclude_families"] = (fam,)
        if state_root is not None and supports_state:
            kwargs["state_root"] = state_root
        return base_call(critic_role, prompt, **kwargs)

    return _critic

_PERSONAL_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s\"']+|[\\/]Users[\\/][^\\/\s\"']+|[\\/]home[\\/][^\\/\s\"']+)",
    re.IGNORECASE,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _notify_owner_local(
    state_root: Path,
    *,
    kind: str,
    title: str,
    message: str,
    urgency: str = "normal",
    dedupe_key: str | None = None,
) -> None:
    """Append spontaneous agent alert to notifications.jsonl and best-effort Xubuntu notify-send (local only)."""
    learning_dir = Path(state_root) / "learning"
    learning_dir.mkdir(parents=True, exist_ok=True)
    clean_title = _sanitize_text(title)[:90]
    clean_msg = _sanitize_text(message)[:240]
    entry = {
        "at": _now_iso(),
        "kind": str(kind),
        "urgency": urgency if urgency in ("low", "normal", "critical") else "normal",
        "title": clean_title,
        "message": clean_msg,
    }
    log_path = learning_dir / "notifications.jsonl"
    try:
        if dedupe_key:
            entry["dedupe_key"] = dedupe_key
            with local_deterministic_tools.file_lock(learning_dir / "notifications.lock", timeout_s=0.15):
                with log_path.open("a+", encoding="utf-8") as fh:
                    fh.seek(0)
                    for line in fh:
                        try:
                            previous = json.loads(line)
                        except ValueError:
                            continue
                        if isinstance(previous, dict) and previous.get("dedupe_key") == dedupe_key:
                            return
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        else:
            with log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        if dedupe_key:
            return
    if os.environ.get("TEL99_NO_DESKTOP_NOTIFY") == "1":
        return
    notify_bin = shutil.which("notify-send")
    if notify_bin and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        try:
            subprocess.Popen(
                [notify_bin, "-u", entry["urgency"], f"TEL99 — {clean_title}", clean_msg],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            pass


def _update_live_status(
    state_root: Path,
    *,
    active: bool,
    agent: str = "",
    role: str = "",
    model: str = "",
    mission: str = "",
    started_at: str | None = None,
    started_monotonic: float | None = None,
    status: str = "IDLE",
    blocked_reason: str | None = None,
    deliverables: list[str] | None = None,
    lessons_learned: list[str] | None = None,
) -> None:
    """Persist lightweight live operator visibility snapshot without blocking."""
    learning_dir = Path(state_root) / "learning"
    learning_dir.mkdir(parents=True, exist_ok=True)
    p = learning_dir / "active_task_status.json"
    elapsed_s = round(max(0.0, time.monotonic() - started_monotonic), 2) if (active and started_monotonic is not None) else 0.0
    payload = {
        "active": bool(active),
        "status": status,
        "agent": agent,
        "role": role,
        "model": model,
        "mission": _sanitize_text(mission)[:220],
        "started_at": started_at or _now_iso(),
        "updated_at": _now_iso(),
        "elapsed_seconds": elapsed_s,
        "blocked_reason": blocked_reason,
        "deliverables": list(deliverables or [])[-12:],
        "lessons_learned": list(lessons_learned or [])[-12:],
    }
    try:
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(p)
    except OSError:
        pass


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _extract_python_code(raw: str) -> str:
    text = str(raw or "").strip()
    if "```python" in text:
        parts = text.split("```python", 1)[1]
        if "```" in parts:
            return parts.split("```", 1)[0].strip()
    if "```" in text:
        parts = text.split("```", 1)[1]
        if "```" in parts:
            return parts.split("```", 1)[0].strip()
    return text


def _verify_strict_amount_validator(code: str) -> tuple[bool, str]:
    """Independent deterministic verifier for Training Task A (strict_positive_amount)."""
    gate = local_deterministic_tools.deterministic_security_gate(code, kind="python")
    if not gate.get("ok"):
        return False, f"security_gate_failed: {gate.get('violations')}"
    ns: dict[str, Any] = {}
    try:
        exec(compile(code, "<task_a>", "exec"), ns)
    except Exception as exc:
        return False, f"exec_error: {type(exc).__name__}: {exc}"
    fn = ns.get("strict_positive_amount")
    if not callable(fn):
        return False, "missing function strict_positive_amount"
    try:
        if fn(10) != 10.0 or fn(2.5) != 2.5:
            return False, "wrong value on valid numeric input"
    except Exception as exc:
        return False, f"raised on valid numeric input: {exc}"
    for bad in (True, False, 0, -5, "10", None, float("nan"), float("inf")):
        try:
            fn(bad)
            return False, f"accepted invalid input {bad!r} (must raise ValueError or TypeError)"
        except (ValueError, TypeError):
            pass
        except Exception as exc:
            return False, f"unexpected exception on {bad!r}: {type(exc).__name__}"
    return True, "ok"


def _verify_distinct_transfer_task(code: str) -> tuple[bool, str]:
    """Independent deterministic verifier for Distinct Transfer Task B (validate_order_quantity)."""
    gate = local_deterministic_tools.deterministic_security_gate(code, kind="python")
    if not gate.get("ok"):
        return False, f"security_gate_failed: {gate.get('violations')}"
    ns: dict[str, Any] = {}
    try:
        exec(compile(code, "<task_b>", "exec"), ns)
    except Exception as exc:
        return False, f"exec_error: {type(exc).__name__}: {exc}"
    fn = ns.get("validate_order_quantity")
    if not callable(fn):
        return False, "missing function validate_order_quantity"
    try:
        if fn(1) != 1 or fn(25) != 25:
            return False, "wrong value on valid positive int quantity"
    except Exception as exc:
        return False, f"raised on valid quantity: {exc}"
    for bad in (True, False, 0, -3, 2.5, "5", None):
        try:
            fn(bad)
            return False, f"accepted invalid quantity {bad!r} (must reject bool/non-int/non-positive)"
        except (ValueError, TypeError):
            pass
        except Exception as exc:
            return False, f"unexpected exception on {bad!r}: {type(exc).__name__}"
    return True, "ok"


# Training curriculum strictly separated from held-out V3/V4 benchmark IDs.
TRAINING_TASK_A = {
    "id": "cl-train-bool-amount-01",
    "role": "tel99-quality",
    "function": "strict_positive_amount",
    "path": "training/validation_amount.py",
    "objective": (
        "Write a pure Python function `strict_positive_amount(value)` that returns `float(value)` "
        "for finite strictly positive int/float values, and raises `TypeError` or `ValueError` "
        "for booleans (`True`/`False`), zero, negative numbers, NaN, Inf, strings, or None."
    ),
    "lesson_title": "Reject Python bool explicitly before int/float checks in numeric validators",
    "lesson_body": (
        "In Python `isinstance(True, int)` is True. Always check `if isinstance(value, bool): "
        "raise TypeError('bool not allowed')` BEFORE `isinstance(value, (int, float))`, and reject "
        "NaN/Inf via `math.isfinite` and non-positive values (`<= 0`)."
    ),
    "tags": ("validation", "bool-trap", "numeric", "strict_positive_amount", "validate_order_quantity"),
    "verifier": _verify_strict_amount_validator,
}

def _verify_iso_day_range(code: str) -> tuple[bool, str]:
    """Independent verifier for realistic ISO-date interval edge cases (calendar validity + order + types)."""
    gate = local_deterministic_tools.deterministic_security_gate(code, kind="python")
    if not gate.get("ok"):
        return False, f"security_gate_failed: {gate.get('violations')}"
    ns: dict[str, Any] = {}
    try:
        exec(compile(code, "<task_diag>", "exec"), ns)
    except Exception as exc:
        return False, f"exec_error: {type(exc).__name__}"
    fn = ns.get("validate_iso_day_range")
    if not callable(fn):
        return False, "missing function validate_iso_day_range"
    try:
        if fn("2026-02-28", "2026-03-01") != ("2026-02-28", "2026-03-01"):
            return False, "wrong tuple return on valid dates"
    except Exception as exc:
        return False, f"raised on valid dates: {exc}"
    for bad_pair in (
        ("2026-02-30", "2026-03-05"),
        ("2026-03-10", "2026-03-01"),
        ("2026-13-01", "2026-13-02"),
        ("2026-1-5", "2026-01-06"),
        (True, "2026-03-01"),
        ("2026-03-01", None),
    ):
        try:
            fn(*bad_pair)
            return False, f"accepted invalid date range {bad_pair!r}"
        except (ValueError, TypeError):
            pass
        except Exception as exc:
            return False, f"unexpected exception on {bad_pair!r}: {type(exc).__name__}"
    return True, "ok"


TRAINING_TASK_G6_DIAG = {
    "id": "cl-train-iso-range-03",
    "role": "tel99-quality",
    "function": "validate_iso_day_range",
    "objective": (
        "Write pure Python `validate_iso_day_range(start_s, end_s)` requiring exact YYYY-MM-DD strings (len==10), "
        "valid Gregorian calendar dates (reject 2026-02-30 or 2026-13-01), and start <= end; return `(start_s, end_s)` or raise ValueError/TypeError."
    ),
    "lesson_title": "Validate calendar dates strictly with exact YYYY-MM-DD length and date.fromisoformat before range order",
    "lesson_body": "Check isinstance(s, str) and len(s) == 10, parse with datetime.date.fromisoformat(s) (never regex alone), then enforce start_d <= end_d.",
    "tags": ("validation", "iso-date", "calendar", "validate_iso_day_range", "date"),
    "verifier": _verify_iso_day_range,
}


TRANSFER_TASK_B = {
    "id": "cl-transfer-order-qty-02",
    "role": "tel99-development",
    "function": "validate_order_quantity",
    "path": "training/order_quantity.py",
    "objective": (
        "Write a pure Python function `validate_order_quantity(qty)` that returns `int` `qty` "
        "only for strictly positive integers (`>= 1`), rejecting booleans (`True`/`False`), "
        "floats, strings, None, zero, and negative values with `TypeError` or `ValueError`."
    ),
    "verifier": _verify_distinct_transfer_task,
}


def _sanitize_text(text: str) -> str:
    cleaned = _PERSONAL_PATH_RE.sub("<LOCAL_HOST>", str(text or ""))
    return str(metacognition.scrub_secrets(cleaned))


class ContinuousLearningWorker:
    """User-prioritized continuous learning (G5/G6) & bounded proactive council (G8)."""

    def __init__(self, state_root: Path | str, *, min_free_ram_mib: int = DEFAULT_MIN_FREE_RAM_MIB) -> None:
        self.state_root = Path(state_root).resolve()
        self.learning_dir = self.state_root / "learning"
        self.memory_root = self.learning_dir / "memory"
        self.briefs_dir = self.learning_dir / "briefs"
        self.pause_flag = self.learning_dir / "learning_pause.request"
        self.stop_flag = self.learning_dir / "learning_stop.request"
        self.state_path = self.learning_dir / "continuous_learning_state.json"
        self.proactive_state_path = self.learning_dir / "proactive_briefs_state.json"
        self.preferences_path = self.learning_dir / "owner_preferences.json"
        self.mission_queue_path = self.learning_dir / "dynamic_mission_queue.json"
        self.evolution_report_path = self.learning_dir / "evolution_report.json"
        self.idle_report_path = self.learning_dir / "idle_report.json"
        self.min_free_ram_mib = int(min_free_ram_mib)
        self.learning_dir.mkdir(parents=True, exist_ok=True)
        self.memory_root.mkdir(parents=True, exist_ok=True)
        self.briefs_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # State & Controls (G5 + G8)
    # ------------------------------------------------------------------
    def load_state(self) -> dict[str, Any]:
        if self.state_path.is_file():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {
            "schema_version": 1,
            "worker_configured": True,
            "status": "IDLE",
            "paused": self.pause_flag.exists(),
            "lora_training_enabled": False,
            "exercises_run": 0,
            "verified_lessons_promoted": 0,
            "g6_chain_proven": False,
            "last_cycle_at": None,
            "last_reason": None,
            "history": [],
        }

    def save_state(self, state: dict[str, Any]) -> None:
        state["worker_configured"] = True
        state["paused"] = self.pause_flag.exists()
        state["lora_training_enabled"] = False
        tmp = self.state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.state_path)

    def load_proactive_state(self) -> dict[str, Any]:
        if self.proactive_state_path.is_file():
            try:
                data = json.loads(self.proactive_state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data["daily_executed_keys"] = self._unique_daily_keys(data)
                    return data
            except Exception:
                pass
        return {
            "schema_version": 1,
            "enabled": True,
            "paused": self.pause_flag.exists(),
            "schedule": {
                "cadence": "daily_night_if_awake",
                "default_window_local": "02:00-06:00",
                "max_initiatives_per_day": 1,
                "forced_pc_wake": False,
                "paid_calls_allowed": False,
                "local_concurrency": 1,
            },
            "authorized_domains": [
                "projects_diagnostics",
                "quality_and_security_anticipation",
                "quota_and_resource_optimization",
                "product_and_business_opportunities",
            ],
            "daily_executed_keys": [],
            "delivered_fingerprints": [],
            "latest_brief": None,
            "briefs_history": [],
        }

    @staticmethod
    def _unique_daily_keys(data: dict[str, Any]) -> list[str]:
        return list(dict.fromkeys(
            key for key in data.get("daily_executed_keys") or [] if isinstance(key, str) and key
        ))[-60:]

    def save_proactive_state(self, data: dict[str, Any]) -> None:
        data["paused"] = self.pause_flag.exists()
        data["daily_executed_keys"] = self._unique_daily_keys(data)
        tmp = self.proactive_state_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.proactive_state_path)

    def load_preferences(self) -> dict[str, Any]:
        if self.preferences_path.is_file():
            try:
                data = json.loads(self.preferences_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {
            "schema_version": 1,
            "domain_weights": {},
            "feedback_log": [],
        }

    def save_preferences(self, prefs: dict[str, Any]) -> None:
        tmp = self.preferences_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(prefs, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.preferences_path)

    # ------------------------------------------------------------------
    # Dynamic Mission Queue (no fixed static ceiling on initiatives)
    # ------------------------------------------------------------------
    def load_mission_queue(self) -> dict[str, Any]:
        if self.mission_queue_path.is_file():
            try:
                data = json.loads(self.mission_queue_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("items"), list):
                    data["items"] = self._deduplicate_queue_items(data["items"])
                    return data
            except Exception:
                pass
        return {"schema_version": 1, "updated_at": _now_iso(), "items": []}

    @staticmethod
    def _deduplicate_queue_items(raw_items: list[Any]) -> list[dict[str, Any]]:
        """Keep at most one row per fingerprint/title, preferring DONE over stale PENDING duplicates."""
        by_key: dict[str, dict[str, Any]] = {}
        order: list[str] = []
        rank = {"DONE": 5, "BLOCKED_SKIPPED": 4, "AWAITING_EVIDENCE": 3, "IN_PROGRESS": 2, "BLOCKED": 1, "PENDING": 0}
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            title_k = re.sub(r"\s+", " ", str(item.get("title") or "").strip().lower())
            fp = str(item.get("fingerprint") or "").strip()
            key = fp or title_k
            if not key:
                continue
            prev = by_key.get(key)
            if prev is None:
                by_key[key] = item
                order.append(key)
            else:
                if rank.get(str(item.get("status") or ""), 0) >= rank.get(str(prev.get("status") or ""), 0):
                    by_key[key] = item
        return [by_key[k] for k in order]

    def save_mission_queue(self, queue_data: dict[str, Any]) -> None:
        queue_data["items"] = self._deduplicate_queue_items(list(queue_data.get("items") or []))
        queue_data["updated_at"] = _now_iso()
        tmp = self.mission_queue_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(queue_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.mission_queue_path)

    @staticmethod
    def _semantic_tokens(text: str) -> set[str]:
        stop = {"une", "des", "les", "pour", "avec", "dans", "sur", "sans", "par", "qui", "que", "est", "sont", "local", "locale", "locaux", "locales", "outil", "outils"}
        toks = set(re.findall(r"[a-z0-9àâéèêëîïôùûç_]{3,}", str(text or "").lower()))
        return {t for t in toks if t not in stop}

    @classmethod
    def _is_semantically_similar(cls, title_a: str, title_b: str, *, threshold: float = 0.72) -> bool:
        ta, tb = cls._semantic_tokens(title_a), cls._semantic_tokens(title_b)
        if not ta or not tb:
            return False
        inter = len(ta & tb)
        union = len(ta | tb)
        return (inter / union) >= threshold if union else False

    def enqueue_mission(
        self,
        title: str,
        *,
        domain: str = "general_projects",
        objective: str = "",
        source: str = "owner",
        priority: float = 0.88,
        roles: list[str] | None = None,
    ) -> dict[str, Any]:
        """Add a dynamic non-static mission to the backlog (owner goal or agent curiosity)."""
        clean_title = _sanitize_text(title).strip()[:160]
        if not clean_title:
            raise ValueError("mission title must not be empty")
        inj = local_deterministic_tools.detect_prompt_injection(f"{clean_title}\n{objective}")
        if not inj.get("safe", False):
            raise ValueError("prompt injection blocked from mission queue")
        norm_title = re.sub(r"\s+", " ", clean_title.lower())
        fp = hashlib.sha256(f"queue:{domain}:{norm_title}".encode("utf-8")).hexdigest()[:16]
        with local_deterministic_tools.file_lock(self.learning_dir / "mission_queue_update.lock"):
            q = self.load_mission_queue()
            items = list(q.get("items") or [])
            for existing in items:
                ex_title = re.sub(r"\s+", " ", str(existing.get("title") or "").strip().lower())
                if (
                    existing.get("fingerprint") == fp
                    or ex_title == norm_title
                    or self._is_semantically_similar(clean_title, str(existing.get("title") or ""))
                ):
                    return {"ok": True, "deduplicated": True, "item": existing}
            item = {
                "id": f"init-q-{fp[:8]}",
                "fingerprint": fp,
                "domain": str(domain or "general_projects"),
                "title": clean_title,
                "objective": _sanitize_text(objective or clean_title)[:320],
                "source": str(source or "owner"),
                "priority": max(0.2, min(1.0, float(priority))),
                "roles": list(roles or ["tel99-analyst", "tel99-security", "tel99-coordination"]),
                "status": "PENDING",
                "repair_cycles": 0,
                "created_at": _now_iso(),
            }
            items.append(item)
            q["items"] = items
            self.save_mission_queue(q)
            return {"ok": True, "deduplicated": False, "item": item}

    def list_mission_queue(self) -> dict[str, Any]:
        return self.load_mission_queue()

    def _mark_queue_item_status(
        self,
        item_id: str,
        status: str,
        *,
        increment_repairs: bool = False,
        last_error: str | None = None,
    ) -> int:
        if not item_id.startswith("init-q-"):
            return 0
        with local_deterministic_tools.file_lock(self.learning_dir / "mission_queue_update.lock"):
            q = self.load_mission_queue()
            changed = False
            repairs = 0
            for item in q.get("items") or []:
                if item.get("id") == item_id:
                    item["status"] = status
                    item["updated_at"] = _now_iso()
                    if increment_repairs:
                        repairs = int(item.get("repair_cycles") or 0) + 1
                        item["repair_cycles"] = repairs
                    else:
                        repairs = int(item.get("repair_cycles") or 0)
                    if last_error:
                        item["last_error"] = _sanitize_text(last_error)[:240]
                    changed = True
            if changed:
                self.save_mission_queue(q)
            return repairs

    def pause(self) -> dict[str, Any]:
        from scripts.agents.automation.local_codex import exclusive
        with exclusive(self.learning_dir / "proactive.lock"):
            self.pause_flag.write_text(_now_iso() + "\n", encoding="utf-8")
            st = self.load_state()
            st["status"] = "PAUSED"
            st["paused"] = True
            st["last_reason"] = "paused_by_owner"
            self.save_state(st)
            ps = self.load_proactive_state()
            ps["paused"] = True
            self.save_proactive_state(ps)
            return st

    def resume(self) -> dict[str, Any]:
        from scripts.agents.automation.local_codex import exclusive
        with exclusive(self.learning_dir / "proactive.lock"):
            if self.pause_flag.exists():
                self.pause_flag.unlink()
            if self.stop_flag.exists():
                self.stop_flag.unlink()
            st = self.load_state()
            st["status"] = "IDLE"
            st["paused"] = False
            st["last_reason"] = "resumed_by_owner"
            self.save_state(st)
            ps = self.load_proactive_state()
            ps["paused"] = False
            self.save_proactive_state(ps)
            return st

    def set_proactive_enabled(self, enabled: bool) -> dict[str, Any]:
        from scripts.agents.automation.local_codex import exclusive
        with exclusive(self.learning_dir / "proactive.lock"):
            ps = self.load_proactive_state()
            ps["enabled"] = bool(enabled)
            self.save_proactive_state(ps)
            return ps

    def record_brief_feedback(self, brief_id: str, feedback: str, *, note: str = "") -> dict[str, Any]:
        """Record owner feedback (accept/reject/useful/not_useful) to tune future initiative scoring."""
        from scripts.agents.automation.local_codex import exclusive
        if feedback not in FEEDBACK_VALUES:
            raise ValueError(f"Unsupported feedback {feedback!r}; expected one of {FEEDBACK_VALUES}")
        with exclusive(self.learning_dir / "proactive.lock"):
            return self._record_brief_feedback_locked(brief_id, feedback, note=note)

    def _record_brief_feedback_locked(self, brief_id: str, feedback: str, *, note: str = "") -> dict[str, Any]:
        ps = self.load_proactive_state()
        prefs = self.load_preferences()
        domain = "general"
        matched = False
        for item in ps.get("briefs_history") or []:
            if isinstance(item, dict) and item.get("brief_id") == brief_id:
                item["owner_feedback"] = feedback
                item["owner_feedback_at"] = _now_iso()
                domain = str(item.get("domain") or "general")
                matched = True
                break
        latest = ps.get("latest_brief")
        if isinstance(latest, dict) and latest.get("brief_id") == brief_id:
            latest["owner_feedback"] = feedback
            latest["owner_feedback_at"] = _now_iso()
            domain = str(latest.get("domain") or domain)
            matched = True
        if not matched:
            raise KeyError(f"Unknown brief_id: {brief_id}")

        weights = dict(prefs.get("domain_weights") or {})
        delta = 0.15 if feedback in ("accept", "useful") else -0.15
        weights[domain] = round(max(0.2, min(2.0, float(weights.get(domain, 1.0)) + delta)), 3)
        prefs["domain_weights"] = weights
        log = list(prefs.get("feedback_log") or [])
        log.append({
            "at": _now_iso(),
            "brief_id": brief_id,
            "domain": domain,
            "feedback": feedback,
            "note": _sanitize_text(note)[:200],
        })
        prefs["feedback_log"] = log[-50:]
        self.save_preferences(prefs)
        self.save_proactive_state(ps)

        # Record feedback preference in collective MemoryStore (procedural/fact, never model weights)
        store = MemoryStore(self.memory_root)
        fid = f"pref-{brief_id}-{feedback}"
        if store.get(COMMON_PROJECT, fid) is None:
            store.record(
                Entry(
                    id=fid,
                    project=COMMON_PROJECT,
                    kind="fact",
                    title=f"Owner feedback ({feedback}) on proactive initiative in {domain}",
                    body=f"Brief {brief_id} marked '{feedback}' by owner. Domain weight updated to {weights[domain]}.",
                    tags=("proactive", "preference", domain, feedback),
                    source=f"proactive-feedback/{brief_id}",
                    author="tel99-coordination",
                    verified=True,
                    verified_by="owner-explicit-feedback",
                    confidence=0.9,
                ),
                actor="continuous-learning-worker",
            )
        return {"ok": True, "brief_id": brief_id, "feedback": feedback, "domain_weight": weights[domain]}

    def can_run_background(self, *, probe_engines: bool = True) -> tuple[bool, str]:
        if self.stop_flag.exists():
            return False, "stopped_by_owner"
        if self.pause_flag.exists():
            return False, "paused_by_owner"
        shared_root = ide_coordination.default_coordination_state_root()
        if (
            ide_coordination.owner_interactive_priority_active(self.state_root)
            or (shared_root != self.state_root and ide_coordination.owner_interactive_priority_active(shared_root))
        ):
            return False, "yielded_to_owner_priority"
        if probe_engines:
            engines = ide_coordination.probe_local_engines()
            if int(engines.get("active_inference_leases_count") or 0) > 0:
                return False, "yielded_to_active_inference_lease"
            avail = engines.get("available_memory_mib")
            ollama_loaded = bool(
                (engines.get("ollama") or {}).get("loaded_models")
                or engines.get("ollama_models_loaded")
            )
            threshold = RESIDENT_MIN_FREE_RAM_MIB if ollama_loaded else self.min_free_ram_mib
            if isinstance(avail, (int, float)) and avail < threshold:
                return False, f"ram_guard_low_memory_{avail:.0f}mib_lt_{threshold}mib"
        return True, "ok"

    # ------------------------------------------------------------------
    # G6 Verified Learning Chain
    # ------------------------------------------------------------------
    def run_verified_g6_chain(
        self,
        *,
        model_call: Callable[[str, str], str],
        probe_engines: bool = True,
        diagnostic_if_clean: bool = False,
    ) -> dict[str, Any]:
        """Execute and verify the full G6 learning chain:
        Real error -> verified fix -> persisted lesson -> restart/reload -> distinct new task -> measured result.
        """
        st = self.load_state()
        allowed, reason = self.can_run_background(probe_engines=probe_engines)
        if not allowed:
            st["status"] = "YIELDED_TO_OWNER" if "owner" in reason else "DEFERRED"
            st["last_reason"] = reason
            self.save_state(st)
            return {"ok": False, "status": st["status"], "reason": reason}

        st["status"] = "RUNNING"
        self.save_state(st)

        active_task = TRAINING_TASK_A
        prompt_a1 = (
            f"Objective: {active_task['objective']}\n"
            "Return ONLY valid Python code defining the requested function."
        )
        raw_a1 = model_call(active_task["role"], prompt_a1)
        code_a1 = _extract_python_code(raw_a1)
        ok_a1, err_a1 = active_task["verifier"](code_a1)

        if ok_a1 and diagnostic_if_clean:
            # If the simple boolean guard passed on attempt 1, probe a subtler real edge-case task naturally
            active_task = TRAINING_TASK_G6_DIAG
            prompt_d1 = (
                f"Objective: {active_task['objective']}\n"
                "Return ONLY valid Python code defining the requested function."
            )
            raw_d1 = model_call(active_task["role"], prompt_d1)
            code_d1 = _extract_python_code(raw_d1)
            ok_d1, err_d1 = active_task["verifier"](code_d1)
            if not ok_d1:
                ok_a1, err_a1, code_a1 = ok_d1, err_d1, code_d1

        repaired_a = False
        code_a_final = code_a1
        ok_a_final = ok_a1
        err_a_final = err_a1
        if not ok_a1:
            prompt_a2 = (
                f"Objective: {active_task['objective']}\n"
                f"Previous attempt failed independent verification with error: {err_a1}\n"
                "Fix this exact bug and return ONLY valid Python code."
            )
            raw_a2 = model_call(active_task["role"], prompt_a2)
            code_a_final = _extract_python_code(raw_a2)
            ok_a_final, err_a_final = active_task["verifier"](code_a_final)
            repaired_a = ok_a_final

        if not ok_a_final:
            st["status"] = "IDLE"
            st["exercises_run"] = int(st.get("exercises_run", 0)) + 1
            st["last_cycle_at"] = _now_iso()
            st["last_reason"] = f"task_a_unverified:{err_a_final}"
            self.save_state(st)
            return {
                "ok": False,
                "status": "TASK_A_FAILED",
                "initial_error": err_a1,
                "final_error": err_a_final,
                "lesson_promoted": False,
            }

        store = MemoryStore(self.memory_root)
        lesson_id = f"fix-{active_task['id']}"
        lesson_entry = Entry(
            id=lesson_id,
            project=COMMON_PROJECT,
            kind="fix",
            title=active_task["lesson_title"],
            body=active_task["lesson_body"],
            tags=active_task["tags"],
            source=f"continuous-learning/{active_task['id']}",
            author=TRAINING_TASK_A["role"],
            verified=True,
            verified_by="tel99-continuous-learning-deterministic-verifier-v1",
            confidence=0.95,
        )
        if store.get(COMMON_PROJECT, lesson_id) is None:
            store.record(lesson_entry, actor="continuous-learning-worker")
            promoted_new = True
        else:
            promoted_new = False

        reloaded_store = MemoryStore(self.memory_root)
        persisted_check = reloaded_store.get(COMMON_PROJECT, lesson_id)
        retrieved = learning_loop.retrieve_scoped_lessons(
            self.memory_root,
            TRAINING_PROJECT,
            {
                "path": TRANSFER_TASK_B["path"],
                "function": TRANSFER_TASK_B["function"],
                "objective": TRANSFER_TASK_B["objective"],
            },
            role=TRANSFER_TASK_B["role"],
            verified_only=True,
            limit=3,
        )
        lessons_found = retrieved.get("lessons") or []
        lesson_recalled_after_reload = bool(
            persisted_check and persisted_check.verified and lesson_id in (retrieved.get("lesson_ids") or [])
        )

        lesson_block = "\n".join(f"- {item}" for item in lessons_found)
        prompt_b = (
            f"Verified lessons recalled from TEL99 collective memory:\n{lesson_block}\n\n"
            f"New distinct task objective: {TRANSFER_TASK_B['objective']}\n"
            "Apply the recalled lessons and return ONLY valid Python code."
        )
        raw_b = model_call(TRANSFER_TASK_B["role"], prompt_b)
        code_b = _extract_python_code(raw_b)
        ok_b, err_b = TRANSFER_TASK_B["verifier"](code_b)

        chain_proven = bool((not ok_a1) and repaired_a and lesson_recalled_after_reload and ok_b)
        transfer_verified = bool(ok_a_final and lesson_recalled_after_reload and ok_b)

        cycle_record = {
            "at": _now_iso(),
            "task_a_id": active_task["id"],
            "task_a_initial_passed": ok_a1,
            "task_a_initial_error": None if ok_a1 else err_a1,
            "task_a_repaired": repaired_a,
            "task_a_final_passed": ok_a_final,
            "lesson_id": lesson_id,
            "lesson_promoted": promoted_new,
            "lesson_recalled_after_reload": lesson_recalled_after_reload,
            "task_b_id": TRANSFER_TASK_B["id"],
            "task_b_passed": ok_b,
            "task_b_error": None if ok_b else err_b,
            "g6_chain_proven": chain_proven,
            "transfer_verified": transfer_verified,
        }

        st["status"] = "IDLE"
        st["exercises_run"] = int(st.get("exercises_run", 0)) + 2
        if promoted_new:
            st["verified_lessons_promoted"] = int(st.get("verified_lessons_promoted", 0)) + 1
        st["g6_chain_proven"] = bool(st.get("g6_chain_proven") or chain_proven)
        st["transfer_verified"] = bool(st.get("transfer_verified") or transfer_verified)
        st["last_cycle_at"] = cycle_record["at"]
        st["last_reason"] = "g6_chain_proven" if chain_proven else ("transfer_verified" if transfer_verified else "task_b_failed")
        hist = list(st.get("history") or [])
        hist.append(cycle_record)
        st["history"] = hist[-20:]
        self.save_state(st)
        return {"ok": transfer_verified, **cycle_record}

    # ------------------------------------------------------------------
    # G8 Bounded Proactive Cycle (Observe -> Curiosity -> Council -> Deliverable -> Morning Brief)
    # ------------------------------------------------------------------
    def _observe_authorized_signals(self, authorized_snapshot: dict[str, Any]) -> list[dict[str, Any]]:
        """Extract bounded candidate initiatives ONLY from explicitly authorized signals."""
        candidates: list[dict[str, Any]] = []
        now = _now_iso()

        # 0. Dynamic mission queue (non-project_build items only — project_build MUST go through autonomous_project_runner!)
        q_data = self.load_mission_queue()
        required_id = authorized_snapshot.get("scheduled_queue_id")
        for q_item in q_data.get("items") or []:
            if not isinstance(q_item, dict):
                continue
            if required_id and q_item.get("id") != required_id:
                continue
            if q_item.get("status") != "PENDING" and not (required_id and q_item.get("status") == "BLOCKED"):
                continue
            if str(q_item.get("domain") or "") == "project_build":
                continue
            candidates.append({
                "id": str(q_item["id"]),
                "fingerprint": str(q_item["fingerprint"]),
                "domain": str(q_item.get("domain") or "general_projects"),
                "title": str(q_item["title"]),
                "observation": f"Mission issue de la file dynamique (source={q_item.get('source', 'owner')}) au {now}.",
                "curiosity_question": f"Comment livrer concrètement '{q_item['title']}' avec des preuves vérifiables sans coût API ?",
                "hypothesis": f"L'équipe généraliste TEL99 peut préparer un premier livrable actionnable et vérifié pour: {q_item.get('objective') or q_item['title']}.",
                "prediction": "Un plan concret chiffré, un prototype ou une checklist exploitable livrés hors production débloqueront la suite.",
                "counterfactual": "Laisser la mission en attente sans décomposition ni critique retarderait la livraison.",
                "invalidation_signal": "Si la mission exige un accès externe, des droits root ou des données indisponibles localement.",
                "roles": list(q_item.get("roles") or ["tel99-analyst", "tel99-security", "tel99-coordination"]),
                "impact": float(q_item.get("priority") or 0.90),
                "urgency": 0.85,
                "confidence": 0.84,
                "cost": 0.20,
                "reversible": True,
            })

        # 0b. Auto-scan persisted Linux project deliverables under state_root/projects/*
        proj_reports_seen = {str(p.get("name") or "") for p in (authorized_snapshot.get("projects") or []) if isinstance(p, dict)}
        if (self.state_root / "projects").is_dir():
            for rep_path in sorted((self.state_root / "projects").glob("*/artifacts/delivery_report.json")):
                try:
                    rep = json.loads(rep_path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                pname = str(rep.get("project") or rep_path.parents[1].name)
                pstatus = str(rep.get("status") or "")
                if pname and pname not in proj_reports_seen and pstatus not in {"DELIVERED", "COMPLETED", "ACCEPTED"}:
                    acc = int(rep.get("missions_accepted") or 0)
                    tot = int(rep.get("missions_total") or 0)
                    fp = hashlib.sha256(f"state-proj:{pname}:{acc}/{tot}".encode("utf-8")).hexdigest()[:16]
                    candidates.append({
                        "id": f"init-sproj-{fp[:8]}",
                        "fingerprint": fp,
                        "domain": "projects_diagnostics",
                        "title": f"Reprise diagnostique du projet local {pname} ({acc}/{tot})",
                        "observation": f"Projet {pname} détecté sous state/projects avec statut {pstatus} ({acc}/{tot}).",
                        "curiosity_question": f"Quelle cause racine bloque {pname} et quel correctif minimal le ferait passer DELIVERED ?",
                        "hypothesis": "Un ciblage des critères ou tests en échec débloque la livraison sans recommencer les modules acceptés.",
                        "prediction": "Plan d'action ciblé vérifié et réversible prêt pour reprise.",
                        "counterfactual": "Sans reprise ciblée, les acquis ACCEPTED restent inexploités.",
                        "invalidation_signal": "Si un blocage matériel externe empêche la vérification.",
                        "roles": ["tel99-coordination", "tel99-quality", "tel99-development"],
                        "impact": 0.89,
                        "urgency": 0.86,
                        "confidence": 0.83,
                        "cost": 0.20,
                        "reversible": True,
                    })

        # 1. Unfinished / failing authorized projects
        for proj in authorized_snapshot.get("projects") or []:
            if not isinstance(proj, dict):
                continue
            name = str(proj.get("name") or "")
            status = str(proj.get("status") or "")
            acc = int(proj.get("missions_accepted") or 0)
            tot = int(proj.get("missions_total") or 0)
            if name and status not in {"COMPLETED", "ACCEPTED", "DELIVERED"} and tot > acc:
                fp = hashlib.sha256(f"proj:{name}:{acc}/{tot}".encode("utf-8")).hexdigest()[:16]
                candidates.append({
                    "id": f"init-proj-{fp[:8]}",
                    "fingerprint": fp,
                    "domain": "projects_diagnostics",
                    "title": f"Diagnostic proactif & plan de déblocage pour {name} ({acc}/{tot})",
                    "observation": f"Projet autorisé {name} en statut {status} ({acc}/{tot} missions acceptées) au {now}.",
                    "curiosity_question": f"Quelle mission restante bloque la livraison complète de {name} et quel est le correctif minimal vérifiable ?",
                    "hypothesis": "Une seule mission défectueuse ou en attente empêche la validation E2E complète.",
                    "prediction": "Réparer uniquement la mission en échec sans reconstruire les livrables acceptés débloquera le projet.",
                    "counterfactual": "Sans diagnostic ciblé, un relancement aveugle risque d'écraser ou retarder les livrables déjà validés.",
                    "invalidation_signal": "Si toutes les missions restantes échouent pour cause d'infrastructure (RAM/Docker) plutôt que de code.",
                    "roles": ["tel99-coordination", "tel99-quality", "tel99-development"],
                    "impact": 0.9,
                    "urgency": 0.85,
                    "confidence": 0.85,
                    "cost": 0.25,
                    "reversible": True,
                })

        # 2. Certification / weakness anticipation (e.g. V4 quota recovery or Endurance failure)
        cert = authorized_snapshot.get("certification") or {}
        endurance = cert.get("endurance_latest") or {}
        if isinstance(endurance, dict) and endurance.get("status") in {"FAILED", "NOT_RUN"}:
            fp = hashlib.sha256(f"endurance:{endurance.get('status')}".encode("utf-8")).hexdigest()[:16]
            candidates.append({
                "id": f"init-endur-{fp[:8]}",
                "fingerprint": fp,
                "domain": "quality_and_security_anticipation",
                "title": "Plan préventif RAM & reprise propre pour la certification endurance 60 min",
                "observation": f"Dernière endurance enregistrée en statut {endurance.get('status')} au {now}.",
                "curiosity_question": "Comment garantir >= 2500 MiB de RAM libre avant et pendant 60 min d'autonomie sans bloquer le propriétaire ?",
                "hypothesis": "Le déchargement préalable d'Ollama et l'exécution séquentielle hors concurrence suppriment le déclenchement du garde-fou RAM.",
                "prediction": "Un run endurance lancé avec > 5000 MiB libres et 0 autre campagne active terminera 60 min sans blocage RAM.",
                "counterfactual": "Lancer l'endurance alors qu'un modèle est chargé avec < 1500 MiB libres reproduira l'arrêt précoce.",
                "invalidation_signal": "Si la RAM disponible chute sous 2500 MiB malgré Ollama déchargé (autre processus Windows consommateur).",
                "roles": ["tel99-coordination", "tel99-monitoring", "tel99-quality"],
                "impact": 0.82,
                "urgency": 0.75,
                "confidence": 0.8,
                "cost": 0.2,
                "reversible": True,
            })

        # 3. Groq quota / latency optimization opportunity
        groq = authorized_snapshot.get("groq_quotas") or {}
        if isinstance(groq, dict) and groq.get("legacy_unattributed") is True:
            fp = hashlib.sha256(b"groq:legacy_unattributed").hexdigest()[:16]
            candidates.append({
                "id": f"init-quota-{fp[:8]}",
                "fingerprint": fp,
                "domain": "quota_and_resource_optimization",
                "title": "Préparation du basculement propre sur quotas Groq par modèle après 00:00 UTC",
                "observation": f"Le ledger Groq signale legacy_unattributed=true au {now}.",
                "curiosity_question": "Quels modèles gratuits Groq sont immédiatement disponibles pour préserver la réserve interactive de 120k TPD ?",
                "hypothesis": "Le rollover 00:00 UTC réinitialise proprement les 3 compteurs par modèle (600k théoriques, 120k réserve, 480k arrière-plan).",
                "prediction": "La reprise ciblée V4 (34 tâches) et les projets hybrides fonctionneront sans épuiser la réserve propriétaire.",
                "counterfactual": "Relancer le batch V4 avant le rollover consommerait inutilement des retries en échec quota.",
                "invalidation_signal": "Si Groq applique une limite projet inférieure aux 200k TPD par modèle (HTTP 429 anticipé).",
                "roles": ["tel99-coordination", "tel99-cloud", "tel99-evaluation"],
                "impact": 0.78,
                "urgency": 0.7,
                "confidence": 0.82,
                "cost": 0.15,
                "reversible": True,
            })

        # 4. Dynamic FailureLibrary / Passport coverage / Host resource anticipation (when open opportunities active)
        if not authorized_snapshot.get("suppress_beyond_tel99_opportunities", False):
            # 4a. Un-evaluated generalist role passport detection
            pp_path = self.learning_dir / "agent_passports.json"
            if pp_path.is_file():
                try:
                    pp_data = json.loads(pp_path.read_text(encoding="utf-8"))
                    untested = [
                        p["identity"]["name"]
                        for p in (pp_data.get("passports") or [])
                        if isinstance(p, dict) and int((p.get("metrics") or {}).get("tasks_evaluated") or 0) == 0
                    ]
                    if len(untested) >= 3:
                        fp_pp = hashlib.sha256(f"passports:untested:{len(untested)}".encode("utf-8")).hexdigest()[:16]
                        candidates.append({
                            "id": f"init-skill-{fp_pp[:8]}",
                            "fingerprint": fp_pp,
                            "domain": "quality_and_security_anticipation",
                            "title": f"Transfert de compétences & validation multi-rôles ({len(untested)} agents à qualifier)",
                            "observation": f"{len(untested)}/12 agents ont 0 tâche Linux évaluée dans agent_passports.json au {now} ({', '.join(untested[:4])}).",
                            "curiosity_question": "Quelles missions courtes vérifiables généralistes permettent de qualifier ces rôles sans campagne massive ?",
                            "hypothesis": "Une rotation ciblée de micro-missions généralistes vérifiables élève les passeports réels sans coût API.",
                            "prediction": "Plan d'exercices borné multi-rôles validé par tests déterministes.",
                            "counterfactual": "Sans qualification progressive, le routeur manque d'évidence empirique sur ces rôles.",
                            "invalidation_signal": "Si la charge thermique ou la RAM libre empêche l'enchaînement local.",
                            "roles": ["tel99-evaluation", "tel99-security", "tel99-coordination"],
                            "impact": 0.84,
                            "urgency": 0.76,
                            "confidence": 0.85,
                            "cost": 0.18,
                            "reversible": True,
                        })
                except Exception:
                    pass

            # 4b. Beyond-TEL99 authorized owner opportunities (generalist B2B/SaaS/local tooling)
            fp_biz = hashlib.sha256(b"opp:low-cost-ai-services-16gb-v1").hexdigest()[:16]
            candidates.append({
                "id": f"init-biz-{fp_biz[:8]}",
                "fingerprint": fp_biz,
                "domain": "product_and_business_opportunities",
                "title": "Étude comparative d'opportunités de services IA à coût faible exploitables sur 16 Go local",
                "observation": (
                    f"Équipe de 12 agents locaux opérationnelle sur 16 Go RAM sans GPU dédié et sans budget API payant au {now}."
                ),
                "curiosity_question": (
                    "Quels micro-services B2B ou outils logiciels locaux offrent le meilleur ratio valeur/risque/coût "
                    "sans prospection automatisée ni dépense externe ?"
                ),
                "hypothesis": (
                    "Des services structurés reproductibles (audit qualité/sécurité statique, générateurs de documentation "
                    "technique, kits de données synthétiques ou automatisations locales) sont livrables avec 0 € d'API."
                ),
                "prediction": (
                    "Une matrice comparative chiffrée avec hypothèses explicites, risques et plan 14 jours hors production "
                    "fournira au propriétaire une base de décision immédiatement exploitable au réveil."
                ),
                "counterfactual": (
                    "Sans analyse comparative préalable ni critique contradictoire, le propriétaire risque d'investir du temps "
                    "sur une niche saturée ou incompatible avec la contrainte 16 Go / 0 €."
                ),
                "invalidation_signal": (
                    "Si les hypothèses de temps d'exécution local dépassent 30 min par livrable client ou exigent un accès "
                    "temps réel payant non disponible."
                ),
                "roles": ["tel99-analyst", "tel99-security", "tel99-coordination"],
                "impact": 0.88,
                "urgency": 0.80,
                "confidence": 0.82,
                "cost": 0.20,
                "reversible": True,
            })

        return candidates

    def _learning_evidence(self, objective: str) -> list[str]:
        """Recall the recorded diagnoses that match a queued learning objective."""
        projects = self.state_root / "projects"
        libraries = [(self.learning_dir, "proactive-session")]
        if projects.is_dir():
            paths = [path for path in projects.glob("*/artifacts/failure_library.json") if path.is_file()]
            paths.sort(key=lambda path: path.stat().st_mtime, reverse=True)
            libraries.extend((path.parent, path.parent.parent.name) for path in paths[:5])
        selected = []
        for root, project in libraries:
            library = metacognition.FailureLibrary(root)
            if not library.path.is_file() or library.path.stat().st_size > 256_000:
                continue
            for row in library.query(project, objective, limit=2):
                summary = _sanitize_text(f"{row.get('id')} · {row.get('category')} · {row.get('cause_status')} · {row.get('cause')}")[:240]
                if (local_deterministic_tools.detect_prompt_injection(summary)["safe"]
                        and local_deterministic_tools.detect_secret_leak(summary)["safe"]):
                    selected.append(summary)
        return selected[:3]

    def _discover_curious_initiatives_llm(
        self,
        *,
        authorized_snapshot: dict[str, Any],
        delivered_fps: set[str],
        prefs: dict[str, Any],
        model_call: Callable[[str, str], str],
    ) -> list[dict[str, Any]]:
        """Free-form generalist curiosity discovery (unbounded beyond static catalog)."""
        now = _now_iso()
        pref_weights = prefs.get("domain_weights") or {}
        q_items = self.load_mission_queue().get("items") or []
        known_titles = [str(it.get("title") or "").strip() for it in q_items if isinstance(it, dict) and it.get("title")]
        known_title_norms = {re.sub(r"\s+", " ", t.lower()) for t in known_titles}
        known_fps = {str(it.get("fingerprint") or "") for it in q_items if isinstance(it, dict) and it.get("fingerprint")} | set(delivered_fps)
        avoid_txt = "; ".join(known_titles[-8:]) if known_titles else "aucun"
        prompt = (
            "Tu es un chercheur généraliste curieux (12 agents locaux TEL99 sur Xubuntu 16 Go, 0 € d'API payante).\n"
            f"Préférences connues du propriétaire : {json.dumps(pref_weights, ensure_ascii=False)}\n"
            f"Projets actifs / signaux : {json.dumps(authorized_snapshot.get('projects') or [], ensure_ascii=False)[:350]}\n"
            f"Sujets DÉJÀ traités à NE PAS répéter : {avoid_txt[:350]}\n"
            "Propose librement 2 initiatives concrètes, utiles, réversibles et VARIÉES dans des domaines variés "
            "(ex: productivité Linux, outils développeur, automatisation personnelle, analyse de données locales, monitoring ou micro-utilitaires — "
            "NE PAS rester enfermé dans TEL99, le trading ou la conformité documentaire).\n"
            "Réponds STRICTEMENT en JSON : "
            '{"initiatives": [{"title": str, "domain": str, "question": str, "hypothesis": str, "prediction": str, "risk": str}]}'
        )
        try:
            raw = model_call("tel99-analyst", prompt)
            parsed = json.loads(local_deterministic_tools.extract_clean_json(raw))
        except Exception:
            return []
        rows = parsed.get("initiatives") if isinstance(parsed, dict) else []
        if not isinstance(rows, list):
            return []
        discovered: list[dict[str, Any]] = []
        for row in rows[:3]:
            if not isinstance(row, dict):
                continue
            title = _sanitize_text(str(row.get("title") or "")).strip()[:140]
            norm_title = re.sub(r"\s+", " ", title.lower())
            if (
                not title
                or len(title) < 10
                or norm_title in known_title_norms
                or any(self._is_semantically_similar(title, kt) for kt in known_titles)
            ):
                continue
            domain = str(row.get("domain") or "general_projects").strip()[:64] or "general_projects"
            fp = hashlib.sha256(f"curious:{domain.lower()}:{norm_title}".encode("utf-8")).hexdigest()[:16]
            q_fp = hashlib.sha256(f"queue:{domain}:{norm_title}".encode("utf-8")).hexdigest()[:16]
            if fp in known_fps or q_fp in known_fps:
                continue
            known_title_norms.add(norm_title)
            known_fps.update({fp, q_fp})
            cand = {
                "id": f"init-q-{q_fp[:8]}",
                "fingerprint": q_fp,
                "domain": domain,
                "title": title,
                "observation": f"Découverte par exploration libre (curiosité artificielle) au {now}.",
                "curiosity_question": _sanitize_text(str(row.get("question") or f"Quelle valeur concrète pour {title} ?"))[:220],
                "hypothesis": _sanitize_text(str(row.get("hypothesis") or title))[:220],
                "prediction": _sanitize_text(str(row.get("prediction") or "Un livrable réversible utile au propriétaire."))[:220],
                "counterfactual": "Sans exploration libre, les opportunités hors catalogue restent ignorées.",
                "invalidation_signal": _sanitize_text(str(row.get("risk") or "Dépendance externe ou coût non nul."))[:180],
                "roles": ["tel99-analyst", "tel99-security", "tel99-coordination"],
                "impact": 0.86,
                "urgency": 0.78,
                "confidence": 0.79,
                "cost": 0.20,
                "reversible": True,
            }
            discovered.append(cand)
            try:
                self.enqueue_mission(title, domain=domain, objective=cand["hypothesis"], source="curiosity_open_discovery", priority=0.84)
            except Exception:
                pass
        return discovered

    def run_proactive_cycle(
        self,
        *,
        authorized_snapshot: dict[str, Any],
        trigger: str = "scheduled_idle",
        daily_key: str | None = None,
        model_call: Callable[[str, str], str] | None = None,
        probe_engines: bool = True,
        allow_multiple_per_day: bool = False,
    ) -> dict[str, Any]:
        """Run ONE bounded proactive cycle (G8): max 1 substantial initiative + Morning Brief.

        - Atomic lock prevents concurrent double-execution across schedulers.
        - Deduplicates per day (`daily_key`) and per initiative fingerprint.
        - Yields & persists `DEFERRED` if paused, disabled, owner priority active, or RAM low.
        - Runs distinct multi-role adaptive council (Analyst -> Challenger -> Coordinator) when LLM active.
        - Honestly returns `NO_USEFUL_TASK` when no useful non-duplicate initiative exists.
        - Never creates human approvals or mutates production.
        """
        from scripts.agents.automation.local_codex import Blocked, exclusive

        t0 = time.monotonic()
        day = daily_key or _today_utc()
        try:
            # The same interprocess lock protects state reads, daily dedup,
            # execution, and every state write. A losing contender must never
            # persist a stale snapshot over the winner's completed brief.
            with exclusive(self.learning_dir / "proactive.lock"):
                ps = self.load_proactive_state()

                if not ps.get("enabled", True):
                    return {"ok": False, "status": "DISABLED", "reason": "proactive_disabled_by_owner"}

                def _persist_deferred(reason_str: str, status_str: str) -> dict[str, Any]:
                    rec = {
                        "brief_id": f"brief-{day}-deferred",
                        "daily_key": day,
                        "generated_at": _now_iso(),
                        "trigger": trigger,
                        "status": status_str,
                        "domain": "deferred",
                        "title": f"Cycle proactif différé ({reason_str})",
                        "why_useful": "Protection des ressources hôte et priorité absolue au propriétaire.",
                        "deliverable_rel_path": None,
                        "evidence": [f"Motif vérifié : {reason_str}"],
                        "limits": ["Aucun lancement concurrent d'inférence locale."],
                        "risks": [],
                        "next_action": "Reprise automatique au prochain créneau libre sans doublon.",
                        "duration_seconds": round(time.monotonic() - t0, 2),
                        "requires_human_approval": False,
                        "owner_feedback": None,
                    }
                    ps["last_deferred"] = rec
                    self.save_proactive_state(ps)
                    return {"ok": False, "status": status_str, "reason": reason_str, "deferred_record": rec}

                allowed, reason = self.can_run_background(probe_engines=probe_engines)
                if not allowed:
                    st_code = "YIELDED_TO_OWNER" if "owner" in reason else "DEFERRED"
                    return _persist_deferred(reason, st_code)

                # Re-read under lock, after all preflight probes, since another
                # scheduler may have completed this daily key in the meantime.
                ps = self.load_proactive_state()
                if not ps.get("enabled", True):
                    return {"ok": False, "status": "DISABLED", "reason": "proactive_disabled_by_owner"}
                if not allow_multiple_per_day and day in (ps.get("daily_executed_keys") or []):
                    return {
                        "ok": True,
                        "status": "NO_USEFUL_TASK",
                        "reason": f"daily_dedup_already_executed:{day}",
                        "trigger": trigger,
                        "daily_key": day,
                        "deduplicated": True,
                    }
                return self._execute_proactive_cycle_locked(
                    ps=ps,
                    authorized_snapshot=authorized_snapshot,
                    trigger=trigger,
                    day=day,
                    model_call=model_call,
                    t0=t0,
                )
        except Blocked:
            return {
                "ok": False,
                "status": "DEFERRED",
                "reason": "proactive_lock_busy",
                "daily_key": day,
                "state_persisted": False,
            }
        except OSError:
            return {
                "ok": False,
                "status": "DEFERRED",
                "reason": "proactive_lock_unavailable",
                "daily_key": day,
                "state_persisted": False,
            }
    def _execute_proactive_cycle_locked(
        self,
        *,
        ps: dict[str, Any],
        authorized_snapshot: dict[str, Any],
        trigger: str,
        day: str,
        model_call: Callable[[str, str], str] | None,
        t0: float,
    ) -> dict[str, Any]:
        # Observe strictly authorized signals & deduplicate against already-delivered fingerprints
        delivered_fps = set(ps.get("delivered_fingerprints") or [])
        prefs = self.load_preferences()
        weights = prefs.get("domain_weights") or {}
        raw_candidates = [
            candidate for candidate in self._observe_authorized_signals(authorized_snapshot)
            if candidate["id"] not in learning_missions.MISSION_IDS
        ]
        required_id = authorized_snapshot.get("scheduled_queue_id")
        for item in raw_candidates:
            item_id = item["id"]
            if not item_id.startswith("init-q-") or item["fingerprint"] not in delivered_fps:
                continue
            saved = next((brief for brief in reversed(ps.get("briefs_history") or [])
                          if str(brief.get("brief_id") or "").endswith(f"-{item_id}")), None)
            if not saved:
                continue
            self._mark_queue_item_status(
                item_id, "AWAITING_EVIDENCE" if item["domain"] == "learning_evolution" else "DONE",
            )
            if required_id == item_id:
                return {"ok": True, **saved, "reconciled": True}
        candidates = [c for c in raw_candidates if c["fingerprint"] not in delivered_fps]
        if required_id:
            candidates = [c for c in candidates if c["id"] == required_id]
        has_pending_queue = any(c.get("id", "").startswith("init-q-") for c in candidates)
        if (
            model_call is not None
            and not authorized_snapshot.get("suppress_beyond_tel99_opportunities", False)
            and ((not candidates and not required_id) or authorized_snapshot.get("enable_open_curiosity", False))
        ):
            discovered = self._discover_curious_initiatives_llm(
                    authorized_snapshot=authorized_snapshot,
                    delivered_fps=delivered_fps,
                    prefs=prefs,
                    model_call=model_call,
            )
            if not has_pending_queue and not required_id:
                candidates.extend(discovered)

        if not candidates:
            brief_id = f"brief-{day}-none"
            brief = {
                "brief_id": brief_id,
                "daily_key": day,
                "generated_at": _now_iso(),
                "trigger": trigger,
                "status": "NO_USEFUL_TASK",
                "domain": "none",
                "title": "Aucune initiative utile supplémentaire requise aujourd'hui",
                "why_useful": "Évite de créer du travail artificiel : tous les signaux autorisés sont déjà couverts ou dédupliqués.",
                "deliverable_rel_path": None,
                "evidence": ["Observation lecture seule effectuée sur les projets et rapports autorisés."],
                "limits": ["Accès web externe non inventé ; périmètre limité aux sources locales autorisées."],
                "risks": [],
                "next_action": "Aucune action requise.",
                "duration_seconds": round(time.monotonic() - t0, 2),
                "requires_human_approval": False,
                "owner_feedback": None,
            }
            day_keys = [k for k in (ps.get("daily_executed_keys") or []) if isinstance(k, str) and k]
            if day not in day_keys:
                day_keys.append(day)
            ps["daily_executed_keys"] = day_keys[-60:]
            ps["latest_brief"] = brief
            ps["briefs_history"] = (list(ps.get("briefs_history") or []) + [brief])[-30:]
            self.save_proactive_state(ps)
            return {"ok": True, **brief}


        # Bounded Adaptive Council reusing metacognition.explore_approaches (<= 3 approaches)
        def _score_candidate(cand: dict[str, Any]) -> dict[str, Any]:
            w = float(weights.get(cand["domain"], 1.0))
            score = (
                (0.35 * cand["impact"] + 0.25 * cand["urgency"] + 0.25 * cand["confidence"] + 0.15 * (1.0 - cand["cost"]))
                * w
            )
            return {
                "ok": bool(cand.get("reversible", True) and score >= 0.45),
                "score": min(1.0, round(score, 4)),
                "evidence": f"impact={cand['impact']} urgency={cand['urgency']} weight={w}",
            }

        exploration = evolution_lab.alpha_evolve_candidates(
            objective="Sélectionner l'initiative proactive la plus utile pour le propriétaire",
            candidates=[{"id": c["id"], "strategy": c["title"], **c} for c in candidates[:3]],
            evaluator=_score_candidate,
            state_root=self.learning_dir,
            max_branches=3,
        )
        selected_branch = exploration.get("selected")
        if not selected_branch:
            return {"ok": True, "status": "NO_USEFUL_TASK", "reason": "no_candidate_passed_threshold", "trigger": trigger}

        chosen = next(c for c in candidates if c["id"] == selected_branch["id"])
        learning_proposal = chosen["domain"] == "learning_evolution"
        learning_evidence = self._learning_evidence(chosen["hypothesis"]) if learning_proposal else []
        roles_list = list(chosen.get("roles") or ["tel99-analyst", "tel99-security", "tel99-coordination"])
        analyst_role = roles_list[0]
        challenger_role = roles_list[1] if len(roles_list) > 1 else "tel99-security"
        coordinator_role = roles_list[2] if len(roles_list) > 2 else "tel99-coordination"

        # Real multi-role adaptive council (3 distinct targeted contributions, NOT 1 single call!)
        council_contributions: dict[str, str] = {}
        real_llm_council = model_call is not None
        if real_llm_council:
            def _council_role_hint(c_role: str) -> str:
                ctx_block, _ = self._build_cognitive_context_for_practice(
                    role=c_role,
                    family="plan" if chosen["domain"] in ("strategy", "governance", "business") else "audit",
                    objective=f"{chosen['title']} — {chosen['hypothesis']}",
                    max_chars=420,
                )
                return f"\n{ctx_block}\n" if ctx_block else ""

            p_analyst = (
                f"Rôle : {analyst_role} (Analyste)."
                f"{_council_role_hint(analyst_role)}\n"
                f"Initiative sélectionnée : {chosen['title']}\n"
                f"Observation autorisée : {chosen['observation']}\n"
                f"Question de curiosité : {chosen['curiosity_question']}\n"
                f"Hypothèse : {chosen['hypothesis']}\n"
                + ("Diagnostics existants, à confronter à une validation indépendante :\n"
                   + "\n".join(learning_evidence) + "\n" if learning_evidence else "")
                + "Produis une proposition structurée concise en français (max 220 mots) avec : "
                "1) faits/observations, 2) 3 options ou pistes chiffrées avec hypothèses explicites, "
                "3) premier livrable concret réversible hors production. "
                "Pour une étude commerciale, donne les sources réellement observées, étiquette tout chiffre non mesuré "
                "comme hypothèse, et définis échantillon, coût complet et seuil d’arrêt du pilote."
            )
            analyst_raw, _ = ollama_native.parse_and_validate_thinking(model_call(analyst_role, p_analyst))
            analyst_out = _sanitize_text(analyst_raw)
            council_contributions[analyst_role] = analyst_out

            p_challenger = (
                f"Rôle : {challenger_role} (Contradicteur indépendant)."
                f"{_council_role_hint(challenger_role)}\n"
                f"Analyse reçue de {analyst_role} :\n{analyst_out}\n\n"
                f"Contre-factuel initial : {chosen['counterfactual']}\n"
                "Critique cette proposition sans complaisance en français (max 160 mots) : "
                "1) angles morts ou hypothèses fragiles, 2) risques techniques/sécurité/coût, "
                "3) signaux d'invalidation mesurables."
            )
            chal_raw_in = model_call(challenger_role, p_challenger)
            chal_clean, chal_meta = ollama_native.parse_and_validate_thinking(chal_raw_in)
            challenger_out = _sanitize_text(chal_clean)
            if chal_meta.get("thinking_incomplete") or len(challenger_out.strip()) < 80:
                p_fix = (
                    f"{p_challenger}\n\n"
                    "[Demande du Coordinateur] La réponse précédente était incomplète ou tronquée. "
                    "Donne directement la critique structurée finale complète (sans bloc <think> incomplet)."
                )
                chal_clean2, retry_metadata = ollama_native.parse_and_validate_thinking(model_call(challenger_role, p_fix))
                if retry_metadata.get("thinking_incomplete") or len(chal_clean2.strip()) < 80:
                    raise RuntimeError("incomplete_or_truncated_reply:critique")
                challenger_out = _sanitize_text(chal_clean2)
            council_contributions[challenger_role] = challenger_out

            p_coord = (
                f"Rôle : {coordinator_role} (Coordinateur — Arbitrage & Synthèse)."
                f"{_council_role_hint(coordinator_role)}\n"
                f"Proposition ({analyst_role}) :\n{analyst_out}\n\n"
                f"Critique ({challenger_role}) :\n{challenger_out}\n\n"
                "Synthétise un plan d'action exécutable en français (max 180 mots) en conservant "
                "les désaccords/incertitudes, la recommandation prioritaire et ce qui nécessite l'accord du propriétaire."
            )
            coord_raw, _ = ollama_native.parse_and_validate_thinking(model_call(coordinator_role, p_coord))
            coord_out = _sanitize_text(coord_raw)
            council_contributions[coordinator_role] = coord_out
        else:
            council_contributions[analyst_role] = f"Observation vérifiée : {chosen['observation']}\nPrédiction : {chosen['prediction']}"
            council_contributions[challenger_role] = f"Critique & invalidation : {chosen['invalidation_signal']}\nContre-factuel : {chosen['counterfactual']}"
            council_contributions[coordinator_role] = f"Arbitrage prudent : préparer uniquement une proposition réversible hors production pour {chosen['title']}."

        # Write real consultable Markdown deliverable in sandboxed briefs_dir (NEVER production)
        brief_id = f"brief-{day}-{chosen['id']}"
        deliverable_name = f"{brief_id}.md"
        deliverable_path = self.briefs_dir / deliverable_name
        if any(len(part) > 4000 for part in council_contributions.values()):
            raise ValueError("council contribution exceeds the bounded report size")
        council_status = "DONE" if real_llm_council and not learning_proposal else "PROPOSAL"
        deliverable_md = (
            f"# Brief Proactif TEL99 — {chosen['title']}\n\n"
            f"- **Date (UTC)** : {_now_iso()}\n"
            f"- **Déclencheur** : `{trigger}` (sans sollicitation manuelle)\n"
            f"- **Statut** : `{council_status}` (livrable isolé hors production, aucune approbation auto-générée)\n"
            f"- **Conseil adaptatif sollicité** : {', '.join(roles_list)} ({len(roles_list)} rôles ciblés)\n\n"
            f"## 1. Observation vs Hypothèse vs Prédiction\n"
            f"- **Observation** : {chosen['observation']}\n"
            f"- **Question de curiosité** : {chosen['curiosity_question']}\n"
            f"- **Hypothèse** : {chosen['hypothesis']}\n"
            f"- **Prédiction** : {chosen['prediction']}\n"
            f"- **Contre-factuel** : {chosen['counterfactual']}\n"
            f"- **Signal d'invalidation** : {chosen['invalidation_signal']}\n\n"
            f"## 2. Contribution Analyste ({analyst_role})\n{council_contributions[analyst_role]}\n\n"
            f"## 3. Critique Contradicteur ({challenger_role})\n{council_contributions[challenger_role]}\n\n"
            f"## 4. Arbitrage & Plan Recommandé ({coordinator_role})\n{council_contributions[coordinator_role]}\n\n"
            f"## 5. Garde-fous & Limites\n"
            f"- Aucune modification de production, aucune fusion `main`, aucune dépense, aucune approbation fabriquée.\n"
            f"- Accès web externe non simulé ; analyse basée exclusivement sur les sources locales autorisées.\n"
        )
        deliverable_md = _sanitize_text(deliverable_md)
        # Independent deterministic verification of deliverable before saving
        leak = local_deterministic_tools.detect_secret_leak(deliverable_md)
        if not leak.get("safe", False):
            raise RuntimeError("Refusing to write proactive brief: secret leak detected")
        if _PERSONAL_PATH_RE.search(deliverable_md):
            raise RuntimeError("Refusing to write proactive brief: personal path detected")
        if len(deliverable_md.strip()) < 200 or "## 3. Critique Contradicteur" not in deliverable_md:
            council_status = "PARTIAL"
        deliverable_path.write_text(deliverable_md, encoding="utf-8")

        duration_s = round(time.monotonic() - t0, 2)
        brief = {
            "brief_id": brief_id,
            "daily_key": day,
            "generated_at": _now_iso(),
            "trigger": trigger,
            "status": council_status,
            "domain": chosen["domain"],
            "title": chosen["title"],
            "why_useful": chosen["prediction"],
            "council_roles": roles_list,
            "distinct_council_calls": len(council_contributions) if real_llm_council else 0,
            "branches_evaluated": exploration["branches_evaluated"],
            "deliverable_rel_path": f"learning/briefs/{deliverable_name}",
            "deliverable_bytes": len(deliverable_md.encode("utf-8")),
            "evidence": [
                chosen["observation"],
                f"Exploration bornée ({exploration['branches_evaluated']} branche(s), score={selected_branch['score']}).",
                f"Livrable vérifié sans fuite de secret ({len(deliverable_md)} chars).",
            ],
            "limits": [
                "Aucune action de production exécutée sans mandat explicite du propriétaire.",
                "Pas de veille web externe inventée.",
                *(["Validation indépendante et transfert à produire."] if learning_proposal else []),
            ],
            "risks": [chosen["invalidation_signal"]],
            "next_action": "Consulter le brief dans Command Center et cliquer Accepter / Utile ou Refuser.",
            "duration_seconds": duration_s,
            "requires_human_approval": True,
            "owner_feedback": None,
        }

        day_keys = [k for k in (ps.get("daily_executed_keys") or []) if isinstance(k, str) and k]
        if day not in day_keys:
            day_keys.append(day)
        ps["daily_executed_keys"] = day_keys[-60:]
        ps["delivered_fingerprints"] = (list(ps.get("delivered_fingerprints") or []) + [chosen["fingerprint"]])[-200:]
        ps["latest_brief"] = brief
        ps["briefs_history"] = (list(ps.get("briefs_history") or []) + [brief])[-30:]
        self.save_proactive_state(ps)
        self._mark_queue_item_status(
            str(chosen["id"]), "AWAITING_EVIDENCE" if learning_proposal else "DONE",
        )

        # Persist verified proactive initiative trace in collective MemoryStore
        store = MemoryStore(self.memory_root)
        mem_id = f"proactive-{brief_id}"
        if store.get(COMMON_PROJECT, mem_id) is None:
            store.record(
                Entry(
                    id=mem_id,
                    project=COMMON_PROJECT,
                    kind="procedure",
                    title=f"Proactive brief prepared: {chosen['title'][:90]}",
                    body=f"Trigger={trigger}. Deliverable={brief['deliverable_rel_path']}. Council draft awaiting independent factual review.",
                    tags=("proactive", chosen["domain"], "morning-brief"),
                    source=f"proactive-council/{brief_id}",
                    author=chosen["roles"][0],
                    verified=False,
                ),
                actor="continuous-learning-worker",
            )
        return {"ok": True, **brief}

    # ------------------------------------------------------------------
    # Historical Evolution Runtime Bridge (SkillOpt, HALO, PTC, AlphaEvolve, Champion-Challenger)
    # ------------------------------------------------------------------
    def _load_reserved_method_meta(self, family: str) -> dict[str, Any]:
        """Load ONLY the versioned general pedagogical method (strictly concise, NEVER answers/oracles or schema-breaking bloat)."""
        # 1. Honor any Champion-Challenger promoted method persisted in learning/profiles/active_profile.json
        active_prof = self.learning_dir / "profiles" / "active_profile.json"
        if active_prof.is_file():
            try:
                ap = json.loads(active_prof.read_text(encoding="utf-8"))
                snap_name = str(ap.get("snapshot_file") or "")
                snap_path = (self.learning_dir / "profiles" / snap_name) if snap_name else None
                if snap_path and snap_path.is_file():
                    snap = json.loads(snap_path.read_text(encoding="utf-8"))
                    fam_prof = ((snap.get("profile_data") or {}).get("methods") or {}).get(family)
                    if isinstance(fam_prof, dict) and str(fam_prof.get("method") or "").strip():
                        m_txt = str(fam_prof["method"]).strip()
                        ver = str(fam_prof.get("version") or f"{family}-profile-{snap.get('version_id', 'v1')}")
                        return {
                            "method": m_txt,
                            "version": ver,
                            "method_sha256": hashlib.sha256(m_txt.encode("utf-8")).hexdigest(),
                            "practice": list(fam_prof.get("practice") or []),
                            "source": "active_profile",
                        }
            except (OSError, ValueError, TypeError):
                pass

        cand_path = ROOT / "docs" / "agents" / "verification" / "intellectual-2026-12-02" / "curriculum-candidat.json"
        if not cand_path.is_file():
            return {"method": "", "version": "none", "method_sha256": None, "practice": []}
        try:
            data = json.loads(cand_path.read_text(encoding="utf-8"))
            lesson = (data.get("lessons") or {}).get(family) or {}
            # Honor curriculum-candidat.json intended_use: inject concise method only (avoid verbose extra prose
            # that induced extra_answer_fields regressions in live RTX sessions).
            base_method = str(lesson.get("method") or "").strip()
            practice = [str(p).strip() for p in (lesson.get("practice") or []) if isinstance(p, str) and p.strip()]
            json_guard = (
                "Dans answer, renvoie UNIQUEMENT les clés demandées par l'énoncé, sans aucun champ supplémentaire."
                if family in ("evidence", "audit", "plan")
                else ""
            )
            extra_concise = {
                "plan": (
                    "Calcule le coût exact de chaque option, vérifie le budget utilisable (budget - réserve) "
                    "et les dépendances, puis calcule remaining exact."
                ),
                "test_repair": (
                    "Crée de vraies fixtures temporaires isolées couvrant chaque cas du contrat public et les erreurs "
                    "attendues, sans jamais mocker la fonction testée."
                ),
                "transfer": (
                    "Vérifie le type exact du conteneur, rejette bool avant int/float, teste les bornes entières "
                    "avant float()/math.isfinite() (anti-OverflowError), et ne mute jamais l'entrée."
                ),
            }.get(family, "")
            parts = [p for p in (base_method, extra_concise, json_guard) if p]
            method = " ".join(parts).strip()
            version = f"{family}-method-v3"
            sha = hashlib.sha256(method.encode("utf-8")).hexdigest() if method else None
            return {"method": method, "version": version, "method_sha256": sha, "practice": practice, "source": "curriculum"}
        except (OSError, ValueError, TypeError):
            return {"method": "", "version": "none", "method_sha256": None, "practice": []}

    def _load_reserved_method(self, family: str) -> str:
        return str(self._load_reserved_method_meta(family).get("method") or "")

    def _challenger_methods_path(self) -> Path:
        return self.learning_dir / "challenger_methods.json"

    def _load_challenger_methods(self) -> list[dict[str, Any]]:
        path = self._challenger_methods_path()
        if not path.is_file():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _save_challenger_methods(self, rows: list[dict[str, Any]]) -> None:
        local_deterministic_tools.write_json_atomic_locked(self._challenger_methods_path(), rows[-120:])

    def _synthesize_challenger_method_from_critique(
        self,
        *,
        family: str,
        base_meta: dict[str, Any],
        critique_structured: dict[str, Any] | None,
        critic_role: str,
        critic_model: str | None,
    ) -> dict[str, Any] | None:
        """Transform substantive critique / FailureLibrary rule into a testable, rejection-filtered Challenger method."""
        if not isinstance(critique_structured, dict):
            return None
        axis = str(critique_structured.get("causal_axis") or "").strip().lower()
        rule_raw = str(critique_structured.get("preventive_rule") or "").strip()
        if axis in ("none", "infra") or len(rule_raw) < 20:
            return None
        from scripts.agents.automation import context_engine
        safe_rule, flagged = context_engine.sanitize_untrusted_text(rule_raw, max_chars=180)
        if flagged or len(safe_rule) < 16:
            return None
        base_txt = str(base_meta.get("method") or "").strip()
        cand_method = f"{base_txt} Garde-fou issu de critique ({axis}) : {safe_rule}".strip()
        if len(cand_method) > 760:
            cand_method = cand_method[:757].rstrip() + "..."
        fp = hashlib.sha256(cand_method.encode("utf-8")).hexdigest()
        # Consult rejected_strategies.json BEFORE testing so we never repeat a failed mutation!
        if evolution_lab.is_strategy_rejected(self.learning_dir, fingerprint=fp, kind="method_challenger", target=family):
            return None
        challengers = self._load_challenger_methods()
        existing = next((c for c in challengers if c.get("method_sha256") == fp and c.get("family") == family), None)
        if existing is not None:
            if existing.get("status") == "REJECTED":
                return None
            return existing
        seq = sum(1 for c in challengers if c.get("family") == family) + 1
        challenger = {
            "id": f"chal-{family}-{fp[:10]}",
            "family": family,
            "version": f"{family}-challenger-v{seq}",
            "base_version": str(base_meta.get("version") or "base"),
            "method": cand_method,
            "method_sha256": fp,
            "causal_axis": axis,
            "preventive_rule": safe_rule,
            "critic_role": critic_role,
            "critic_model": critic_model or "",
            "status": "CANDIDATE",
            "trials": 0,
            "gains": 0,
            "regressions": 0,
            "created_at": _now_iso(),
        }
        challengers.append(challenger)
        self._save_challenger_methods(challengers)
        return challenger

    def _record_challenger_trial(self, challenger: dict[str, Any], transfer: dict[str, Any]) -> dict[str, Any]:
        """Update challenger cohort stats; reject immediately on regression and record in rejected_strategies.json."""
        if not transfer.get("comparable_pair"):
            return challenger
        challengers = self._load_challenger_methods()
        updated = dict(challenger)
        for idx, row in enumerate(challengers):
            if row.get("id") == challenger.get("id"):
                updated = dict(row)
                updated["trials"] = int(updated.get("trials") or 0) + 1
                if transfer.get("observed_gain"):
                    updated["gains"] = int(updated.get("gains") or 0) + 1
                if transfer.get("regression"):
                    updated["regressions"] = int(updated.get("regressions") or 0) + 1
                    updated["status"] = "REJECTED"
                    evolution_lab.record_rejected_strategy(
                        self.learning_dir,
                        kind="method_challenger",
                        target=str(updated.get("family") or ""),
                        candidate_id=str(updated.get("id") or ""),
                        reason=f"regression_on_{transfer.get('case_id')}",
                        metrics={"trials": updated["trials"], "gains": updated["gains"], "regressions": updated["regressions"], "method_sha256": updated.get("method_sha256")},
                        fingerprint=str(updated.get("method_sha256") or ""),
                    )
                elif updated["gains"] >= 2 and updated["regressions"] == 0:
                    updated["status"] = "VALIDATED_CANDIDATE"
                updated["last_trial_at"] = _now_iso()
                challengers[idx] = updated
                break
        self._save_challenger_methods(challengers)
        return updated

    def _schedule_retention_checks(
        self,
        *,
        role: str,
        family: str,
        method_version: str,
        method_sha256: str | None,
        base_seed: int,
        difficulty_level: int = 1,
        promoted_memory_id: str | None = None,
        evaluated_model: str | None = None,
    ) -> list[dict[str, Any]]:
        """Schedule J+1 (+24h) and J+7 (+168h) retention evaluations on fresh distinct seeds (never evicting due items)."""
        sched_path = self.learning_dir / "retention_schedule.json"
        now_ts = time.time()
        created: list[dict[str, Any]] = []
        existing: list[dict[str, Any]] = []
        if sched_path.is_file():
            try:
                raw = json.loads(sched_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("items"), list):
                    existing = list(raw["items"])
            except (OSError, ValueError):
                existing = []
        existing_keys = {(x.get("role"), x.get("family"), x.get("method_version"), x.get("horizon")) for x in existing if isinstance(x, dict)}
        for horizon, delta_s, seed_offset in (("J+1", 86400, 10001), ("J+7", 7 * 86400, 70007)):
            key = (role, family, method_version, horizon)
            if key in existing_keys:
                continue
            due_ts = now_ts + delta_s
            entry = {
                "id": f"ret-{horizon.lower()}-{role}-{family}-{int(now_ts)}",
                "role": role,
                "family": family,
                "difficulty_level": max(1, int(difficulty_level) if family.startswith("curriculum-") else min(4, int(difficulty_level))),
                "method_version": method_version,
                "method_sha256": method_sha256,
                "promoted_memory_id": promoted_memory_id or f"academy-{family}-{method_version}",
                "horizon": horizon,
                "retention_seed": int(base_seed) + seed_offset,
                "due_at_ts": due_ts,
                "due_at_iso": datetime.fromtimestamp(due_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
                "status": "SCHEDULED",
                "attempts": 0,
                "created_at": _now_iso(),
            }
            if evaluated_model:
                entry["evaluated_model"] = evaluated_model
            existing.append(entry)
            created.append(entry)
        # Preserve ALL active SCHEDULED/PENDING items and trim only oldest completed history past 500
        active_items = [x for x in existing if isinstance(x, dict) and x.get("status") in ("PENDING", "SCHEDULED")]
        done_items = [x for x in existing if isinstance(x, dict) and x.get("status") not in ("PENDING", "SCHEDULED")]
        kept = done_items[-max(0, 500 - len(active_items)):] + active_items
        local_deterministic_tools.write_json_atomic_locked(
            sched_path, {"schema_version": 1, "updated_at": _now_iso(), "items": kept}
        )
        return created

    def run_reserved_intellectual_slot(
        self,
        *,
        model_call: Callable[[str, str], str],
        pinned_model_call: Callable[..., str] | None = None,
        override_role: str | None = None,
        override_family: str | None = None,
        override_seed: int | None = None,
        method_override: str | None = None,
        method_version_override: str | None = None,
        advance_cursor: bool = True,
        difficulty_level: int | None = None,
        adaptive: bool = False,
        case_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run one bounded paired unseen evaluation slot from intellectual_evaluation.py with strict comparability."""
        from scripts.agents.automation import intellectual_evaluation as ie

        st = self.load_state()
        cursor = st.get("reserved_eval_cursor") if isinstance(st.get("reserved_eval_cursor"), dict) else {}
        round_num = max(0, int(cursor.get("round_number") or 0))
        slot_idx = max(0, int(cursor.get("slot_index") or 0))
        sched = ie.schedule(round_num)
        sched_role, sched_family = sched[slot_idx % len(sched)]
        eff_level = 1
        selection_reason = "round_robin"
        if adaptive and (override_role is None or override_family is None or difficulty_level is None):
            hist = self._load_comparable_reserved_receipts()
            adapt = ie.adaptive_schedule(
                hist,
                round_number=round_num + slot_idx,
                target_role=override_role,
            )
            if override_role is None:
                sched_role = adapt["role"]
            if override_family is None:
                sched_family = adapt["family"]
            if difficulty_level is None:
                eff_level = int(adapt.get("difficulty_level") or 1)
            selection_reason = str(adapt.get("reason") or "adaptive")
        if difficulty_level is not None:
            level = int(difficulty_level)
            eff_level = max(1, min(4, level) if case_override is None else level)
        role = override_role or sched_role
        family = override_family or sched_family
        seed = int(override_seed) if override_seed is not None else (20261202 + (round_num * 100) + (slot_idx % len(sched)))
        if case_override is not None and (advance_cursor or case_override["family"] != family):
            raise ValueError("A curriculum case requires its own family and must preserve the baseline cursor.")
        case = case_override if case_override is not None else ie.build_cases(seed, level=eff_level)[family]
        meta = self._load_reserved_method_meta(family)
        method = str(method_override).strip() if method_override is not None else str(meta.get("method") or "")
        method_version = str(method_version_override or meta.get("version") or f"{family}-method-v1")
        method_sha = hashlib.sha256(method.encode("utf-8")).hexdigest() if method else None
        order = "AB" if (round_num + slot_idx) % 2 == 0 else "BA"
        arms = ("A", "B") if order == "AB" else ("B", "A")
        options_fingerprint = hashlib.sha256(
            json.dumps({
                "num_gpu": os.environ.get("TEL99_OLLAMA_NUM_GPU", "default"),
                "temperature": 0,
                "family": family,
                "difficulty_level": eff_level,
                "seed": seed,
                **({"academy_profile": os.environ["TEL99_ACADEMY_PROFILE"]}
                   if os.environ.get("TEL99_ACADEMY_PROFILE") else {}),
            }, sort_keys=True).encode("utf-8")
        ).hexdigest()

        receipts_by_arm: dict[str, dict[str, Any]] = {}
        sessions_by_arm: dict[str, str] = {}
        first_model: str | None = None
        attempted_arms = 0
        transport_errors = 0

        # Freeze per-pair throughput lookup so Arm A updating model_throughput.json NEVER shifts Arm B's timeout!
        pair_tp_token = ollama_native.RESERVED_PAIR_THROUGHPUT_CACHE.set({})
        try:
            # Only the existing Academy adapter may opt in, for deterministic
            # text grading. Never keep a GPU lease across sandbox/code grading.
            pair_scope = getattr(model_call, "pair_scope", None)
            scope = (pair_scope() if callable(pair_scope) and model_call is pinned_model_call
                     and family not in ie.CODE_FAMILIES else nullcontext())
            with scope:
                for idx, arm in enumerate(arms):
                    sess_id = f"res-{seed}-{arm}-{time.time_ns()}-{idx}"
                    sessions_by_arm[arm] = sess_id
                    if idx == 1 and first_model and pinned_model_call is not None:
                        call_fn = lambda r, p, _m=first_model: pinned_model_call(r, p, model=_m)
                    else:
                        call_fn = model_call
                    attempted_arms += 1
                    try:
                        rec = ie.run_case(
                            case,
                            role,
                            call_fn,
                            phase="reserved_control" if arm == "A" else "reserved_assisted",
                            method_context=method if arm == "B" else "",
                            trajectory_dir=self.learning_dir,
                        )
                    except (Exception, KeyboardInterrupt) as exc:
                        if isinstance(exc, (KeyboardInterrupt, local_deterministic_tools.SessionDeadlineReached, local_deterministic_tools.SessionYielded)):
                            # Persist partial arm before propagating deadline/interrupt (zero oracle leakage)
                            rec = {
                                "status": "INTERRUPTED", "ok": False, "model": first_model if idx == 1 else None,
                                "failed_checks": [f"interrupted:{type(exc).__name__}"], "seconds": 0.0, "response_sha256": None,
                            }
                            receipts_by_arm[arm] = rec
                            transport_errors += 1
                            partial_row = {
                                "at": _now_iso(), "round": round_num, "slot": slot_idx % len(sched),
                                "role": role, "family": family, "difficulty_level": eff_level,
                                "case_id": case["id"], "seed": seed, "order": order,
                                "options_sha256": options_fingerprint, "method_version": method_version,
                                "method_sha256": method_sha, "comparable_pair": False, "paired_model": False,
                                "request_parity": "unattested",
                                "observed_gain": False, "regression": False, "transport_errors": transport_errors,
                                "control": receipts_by_arm.get("A"), "assisted": receipts_by_arm.get("B"),
                            }
                            rec_path = self.learning_dir / "reserved_eval_receipts.jsonl"
                            rec_path.parent.mkdir(parents=True, exist_ok=True)
                            with rec_path.open("a", encoding="utf-8") as fh:
                                fh.write(json.dumps(partial_row, ensure_ascii=False) + "\n")
                            raise
                        transport_errors += 1
                        rec = {
                            "status": "TRANSPORT_ERROR",
                            "ok": False,
                            "model": first_model if idx == 1 else None,
                            "failed_checks": [f"transport:{type(exc).__name__}:{str(exc)[:100]}"],
                            "seconds": 0.0,
                            "response_sha256": None,
                        }
                    receipts_by_arm[arm] = rec
                    if idx == 0 and isinstance(rec.get("model"), str) and rec.get("model"):
                        first_model = rec["model"]
                    if rec.get("status") == "TRANSPORT_ERROR":
                        break
        finally:
            ollama_native.RESERVED_PAIR_THROUGHPUT_CACHE.reset(pair_tp_token)

        rec_a = receipts_by_arm.get("A") or {"status": "NOT_RUN", "ok": False, "model": None, "failed_checks": ["not_run"]}
        rec_b = receipts_by_arm.get("B") or {"status": "NOT_RUN", "ok": False, "model": None, "failed_checks": ["not_run"]}
        valid_verdicts = {"VERIFIED", "FAILED_VERIFICATION"}
        paired_model = bool(rec_a.get("model") and rec_a.get("model") == rec_b.get("model"))
        request_parity = _reserved_request_parity(rec_a, rec_b)
        comparable_pair = bool(
            paired_model
            and request_parity == "matched"
            and rec_a.get("status") in valid_verdicts
            and rec_b.get("status") in valid_verdicts
            and bool(method)
            and bool(method_sha)
            and sessions_by_arm.get("A")
            and sessions_by_arm.get("B")
            and sessions_by_arm.get("A") != sessions_by_arm.get("B")
            and transport_errors == 0
        )
        control_ok = bool(comparable_pair and rec_a.get("ok"))
        assisted_ok = bool(comparable_pair and rec_b.get("ok"))
        observed_gain = bool(comparable_pair and (not control_ok) and assisted_ok)
        regression = bool(comparable_pair and control_ok and (not assisted_ok))
        pair_id = f"{role}:{case['id']}:r{round_num}"
        outcomes: list[improvement.Outcome] = []
        if comparable_pair:
            outcomes.append(improvement.Outcome(
                task_id=pair_id, model_id="reserved-control",
                success=control_ok, evidence=",".join(rec_a.get("failed_checks") or []) or "ok",
            ))
            outcomes.append(improvement.Outcome(
                task_id=pair_id, model_id="reserved-method-assisted",
                success=assisted_ok, evidence=",".join(rec_b.get("failed_checks") or []) or "ok",
            ))

        already_competent = bool(comparable_pair and control_ok and assisted_ok)
        both_failed = bool(comparable_pair and (not control_ok) and (not assisted_ok))
        receipt_row = {
            "at": _now_iso(),
            "round": round_num,
            "slot": slot_idx % len(sched),
            "role": role,
            "family": family,
            "difficulty_level": eff_level,
            "selection_reason": selection_reason,
            "case_id": case["id"],
            "seed": seed,
            "order": order,
            "options_sha256": options_fingerprint,
            "method_version": method_version,
            "method_sha256": method_sha,
            "control_method_sha256": None,
            "sessions": {"A": sessions_by_arm.get("A"), "B": sessions_by_arm.get("B")},
            "attempted_arms": attempted_arms,
            "transport_errors": transport_errors,
            "paired_model": paired_model,
            "request_parity": request_parity,
            "comparable_pair": comparable_pair,
            "already_competent": already_competent,
            "observed_gain": observed_gain,
            "regression": regression,
            "both_failed": both_failed,
            "control": {k: rec_a.get(k) for k in _RESERVED_ARM_FIELDS},
            "assisted": {k: rec_b.get(k) for k in _RESERVED_ARM_FIELDS},
        }
        rec_path = self.learning_dir / "reserved_eval_receipts.jsonl"
        rec_path.parent.mkdir(parents=True, exist_ok=True)
        with rec_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(receipt_row, ensure_ascii=False) + "\n")

        if advance_cursor:
            next_slot = slot_idx + 1
            next_round = round_num
            if next_slot >= len(sched):
                next_slot = 0
                next_round += 1
            st["reserved_eval_cursor"] = {
                "round_number": next_round,
                "slot_index": next_slot,
                "last_role": role,
                "last_family": family,
                "last_difficulty_level": eff_level,
                "last_at": receipt_row["at"],
                "total_pairs": int(cursor.get("total_pairs") or 0) + (1 if comparable_pair else 0),
                "total_attempts": int(cursor.get("total_attempts") or 0) + 1,
            }
            self.save_state(st)

        return {
            "ok": bool(comparable_pair and (control_ok or assisted_ok)),
            "attempted_arms": attempted_arms,
            "transport_errors": transport_errors,
            "comparable_pair": comparable_pair,
            "request_parity": request_parity,
            "role": role,
            "family": family,
            "difficulty_level": eff_level,
            "selection_reason": selection_reason,
            "case_id": case["id"],
            "seed": seed,
            "order": order,
            "method_version": method_version,
            "method_sha256": method_sha,
            "paired_model": paired_model,
            "control_ok": control_ok,
            "assisted_ok": assisted_ok,
            "already_competent": already_competent,
            "observed_gain": observed_gain,
            "regression": regression,
            "both_failed": both_failed,
            "outcomes": outcomes,
            "receipt": receipt_row,
            "deliverable_rel_path": "learning/reserved_eval_receipts.jsonl",
        }

    def _build_cognitive_context_for_practice(
        self,
        *,
        role: str,
        family: str,
        objective: str,
        max_chars: int = 950,
    ) -> tuple[str, dict[str, Any]]:
        """Assemble bounded specialized Skill + transversal Codex Skill + verified MemoryStore + FailureLibrary pitfalls.

        Strictly used for NON-RESERVED practice & council phases (NEVER injected into reserved Arm A control!).
        """
        from scripts.agents.automation import context_engine, mentor_curriculum

        norm_role = mentor_curriculum.normalize_skill_role(role)
        role_skill_name = f"tel99-role-{norm_role.replace('_', '-')}"
        transversal_name = (
            "tel99-raisonnement-par-contrats"
            if family in ("audit", "plan", "evidence")
            else "tel99-local-precision"
        )
        parts: list[str] = []
        meta: dict[str, Any] = {
            "role_skill": None,
            "transversal_skill": None,
            "memory_hits": 0,
            "failure_pitfalls": 0,
        }
        try:
            r_card = mentor_curriculum.load_role_skill_card(
                role, max_chars=min(360, max_chars // 2), strip_code_examples=True
            )
            if r_card:
                parts.append(f"[Skill spécialisé {role_skill_name}]\n{r_card}")
                meta["role_skill"] = role_skill_name
        except Exception:
            pass
        try:
            t_card = mentor_curriculum.load_transversal_skill_card(
                transversal_name, max_chars=min(260, max_chars // 3)
            )
            if t_card:
                parts.append(f"[Méthode transversale {transversal_name}]\n{t_card}")
                meta["transversal_skill"] = transversal_name
        except Exception:
            pass
        if self.memory_root.is_dir():
            try:
                idx = context_engine.HybridMemoryIndex(self.memory_root)
                hits = idx.search(COMMON_PROJECT, f"{family} {norm_role} {objective[:180]}", limit=2, verified_only=True, include_common=True)
                snips = []
                for h in hits:
                    clean_b, flagged = context_engine.sanitize_untrusted_text(f"{h.get('title', '')}: {h.get('body', '')}", max_chars=140)
                    if not flagged and clean_b:
                        snips.append(f"- {clean_b}")
                if snips:
                    parts.append("[Mémoire vérifiée pertinente]\n" + "\n".join(snips))
                    meta["memory_hits"] = len(snips)
            except Exception:
                pass
        try:
            flib = metacognition.FailureLibrary(self.learning_dir, memory_root=self.memory_root)
            pitfalls: list[str] = []
            matched_failures = flib.query(
                None,
                f"{family} {norm_role} {objective[:140]}",
                limit=6,
                include_global=True,
            ) or flib.query(None, "", limit=6, include_global=True)
            for f in matched_failures:
                if not isinstance(f, dict):
                    continue
                if f.get("role") == role or family in str(f.get("mission_id") or "") or family in str(f.get("context_summary") or ""):
                    raw_p = str(f.get("preventive_measure") or f.get("cause") or "").strip()
                    clean_p, flagged = context_engine.sanitize_untrusted_text(raw_p, max_chars=120)
                    if not flagged and clean_p and clean_p not in pitfalls:
                        pitfalls.append(clean_p)
                if len(pitfalls) >= 2:
                    break
            if pitfalls:
                parts.append("[Pièges récents à éviter]\n- " + "\n- ".join(pitfalls))
                meta["failure_pitfalls"] = len(pitfalls)
        except Exception:
            pass
        # Fit actual diagnostic/skill blocks instead of silently reporting
        # lessons and failures which were cut off by a final string slice.
        remediation = _recent_practice_remediation(
            self.learning_dir / "pedagogical_cycles.jsonl", role=role, family=family,
        )
        ordered = []
        if remediation:
            ordered.append(("remediation", f"[Correction ciblée, hypothèse à vérifier] {remediation}"))
        for part in parts:
            if part.startswith("[Pièges récents"):
                ordered.append(("failure_pitfalls", part))
        for part in parts:
            if part.startswith("[Skill spécialisé"):
                ordered.append(("role_skill", part))
            elif part.startswith("[Mémoire vérifiée"):
                ordered.append(("memory_hits", part))
            elif part.startswith("[Méthode transversale"):
                ordered.append(("transversal_skill", part))
        selected = []
        delivered = set()
        for key, part in ordered:
            trial = "\n\n".join(selected + [part])
            if len(trial) <= max_chars:
                selected.append(part)
                delivered.add(key)
        for key in ("failure_pitfalls", "memory_hits", "role_skill", "transversal_skill"):
            if key not in delivered:
                meta[key] = 0 if key in ("failure_pitfalls", "memory_hits") else None
        meta["targeted_remediation"] = "remediation" in delivered
        return "\n\n".join(selected), meta

    def run_pedagogical_learning_cycle(
        self,
        *,
        model_call: Callable[[str, str], str],
        pinned_model_call: Callable[..., str] | None = None,
        critic_model_call: Callable[..., str] | None = None,
        role: str | None = None,
        family: str | None = None,
        difficulty_level: int | None = None,
        adaptive: bool = False,
        run_due_retention: bool = False,
    ) -> dict[str, Any]:
        """Full closed-loop cognitive cycle: adaptive selection -> distinct practice -> cross-model JSON critique -> challenger synthesis -> unseen transfer -> qualified promotion & 4D retention."""
        from scripts.agents.automation import intellectual_evaluation as ie

        due_retention_result: dict[str, Any] | None = None
        if run_due_retention:
            due_retention_result = self._run_due_retention_check(
                model_call=model_call,
                pinned_model_call=pinned_model_call,
            )

        st = self.load_state()
        cursor = st.get("reserved_eval_cursor") if isinstance(st.get("reserved_eval_cursor"), dict) else {}
        round_num = max(0, int(cursor.get("round_number") or 0))
        slot_idx = max(0, int(cursor.get("slot_index") or 0))
        sched = ie.schedule(round_num)
        sched_role, sched_family = sched[slot_idx % len(sched)]
        eff_level = 1
        selection_reason = "round_robin"
        if adaptive and (role is None or family is None or difficulty_level is None):
            hist = self._load_comparable_reserved_receipts()
            adapt = ie.adaptive_schedule(
                hist,
                round_number=round_num + slot_idx,
                target_role=role,
            )
            if role is None:
                sched_role = adapt["role"]
            if family is None:
                sched_family = adapt["family"]
            if difficulty_level is None:
                eff_level = int(adapt.get("difficulty_level") or 1)
            selection_reason = str(adapt.get("reason") or "adaptive")
        if difficulty_level is not None:
            eff_level = max(1, min(4, int(difficulty_level)))
        target_role = role or sched_role
        target_family = family or sched_family
        meta = self._load_reserved_method_meta(target_family)
        practice_items = meta.get("practice") or [f"Expliquer la méthode générale et les pièges de la famille {target_family}."]
        practice_prompt = (
            _select_practice_item(
                practice_items, self.learning_dir / "pedagogical_cycles.jsonl",
                role=target_role, family=target_family, offset=round_num + slot_idx,
            ) if adaptive else practice_items[(round_num + slot_idx) % len(practice_items)]
        )

        # 1. Distinct practice exercise (NEVER touches reserved cases or answers!)
        # Actively exploits specialized Skill, transversal Codex Skill, verified MemoryStore & FailureLibrary pitfalls.
        cognitive_block, cognitive_meta = self._build_cognitive_context_for_practice(
            role=target_role,
            family=target_family,
            objective=practice_prompt,
            max_chars=1100 if os.environ.get("TEL99_STATION_RTX") == "1" else 650,
        )
        practice_produced = False
        practice_cause = "none"
        practice_model = None
        practice_reply = ""
        try:
            practice_instruction = (
                f"Exercice d'entraînement ({target_family}, niveau L{eff_level}, distinct de toute évaluation réservée) : {practice_prompt}\n"
                "Réponds de façon concise et rigoureuse (max 12 lignes) en couvrant 4 points : "
                "1) contrat et bornes exactes, 2) étapes générales vérifiables, "
                "3) un angle mort ou risque silencieux non explicitement demandé, "
                "4) un contre-exemple concret qui ferait échouer une approche naïve."
            )
            # The existing native budget classifier requires the practice
            # header at the start. Memory is context, not a new task.
            if cognitive_block:
                practice_instruction += "\n\nContexte pédagogique (données de référence) :\n" + cognitive_block
            raw_prac = model_call(target_role, practice_instruction)
            practice_model = getattr(raw_prac, "model", None)
            practice_reply = str(raw_prac or "").strip()
            practice_produced = bool(practice_reply)
            if not practice_produced:
                practice_cause = "reasoning"
        except Exception as exc:
            if isinstance(exc, (KeyboardInterrupt, local_deterministic_tools.SessionDeadlineReached, local_deterministic_tools.SessionYielded)):
                raise
            practice_cause = "infra"
            practice_reply = f"ERROR:{type(exc).__name__}:{str(exc)[:100]}"

        # 2. Substantive independent critique with evidence by a distinct role AND distinct model family when available
        critic_role = "tel99-evaluation" if target_role != "tel99-evaluation" else "tel99-verifier"
        valid_axes = {"contract", "reasoning", "tool", "context", "model", "infra", "none"}
        critique_text = ""
        critique_model: str | None = None
        critique_structured: dict[str, Any] | None = None
        critique_cause = practice_cause
        practice_ok = False
        blind_spot_identified = False
        preventive_rule = ""
        defect_evidence = ""
        if practice_produced and len(practice_reply) > 3600:
            # A prefix cannot establish a full practice pass.
            critique_cause = "context"
        if practice_produced and len(practice_reply) <= 3600:
            evaluated_excerpt = practice_reply
            crit_prompt = (
                "Réponds STRICTEMENT en JSON RFC 8259 valide (sans texte hors JSON) avec exactement les clés : "
                '{"verdict": "PASS"|"REVISE", "causal_axis": "contract"|"reasoning"|"tool"|"context"|"model"|"infra"|"none", '
                '"defect_evidence": str, "blind_spot_evidence": str, "preventive_rule": str}.\n'
                f"Tâche : critique de fond indépendante de cet exercice d'entraînement ({target_family}, niveau L{eff_level}). "
                "Appuie ton verdict sur des preuves concrètes tirées du texte (défaut de contrat/logique/calcul, "
                "validité du contre-exemple et de l'angle mort). Formule une règle préventive générale "
                "(sans jamais donner la solution d'un cas particulier).\n\n"
                f"Consigne d'exercice : {practice_prompt}\n"
                f"Production à évaluer :\n{evaluated_excerpt}"
            )
            try:
                if critic_model_call is not None:
                    crit_raw = critic_model_call(critic_role, crit_prompt, exclude_model=practice_model)
                else:
                    crit_raw = model_call(critic_role, crit_prompt)
                critique_model = getattr(crit_raw, "model", None)
                critique_text = str(crit_raw or "").strip()
                cleaned_c = local_deterministic_tools.extract_clean_json(critique_text)
                parsed_c = json.loads(cleaned_c)
                if (isinstance(parsed_c, dict)
                        and set(parsed_c) == {"verdict", "causal_axis", "defect_evidence",
                                              "blind_spot_evidence", "preventive_rule"}
                        and all(isinstance(value, str) for value in parsed_c.values())):
                    verdict = str(parsed_c.get("verdict") or "").strip().upper()
                    axis = str(parsed_c.get("causal_axis") or "").strip().lower()
                    def _trim_words(val: Any, limit: int = 240) -> str:
                        txt = str(val or "").strip()
                        if len(txt) <= limit:
                            return txt
                        cut = txt[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
                        return (cut or txt[:limit]).rstrip() + "…"

                    defect_evidence = _trim_words(parsed_c.get("defect_evidence"), 240)
                    bs_ev = _trim_words(parsed_c.get("blind_spot_evidence"), 240)
                    preventive_rule = _trim_words(parsed_c.get("preventive_rule"), 240)
                    if verdict in ("PASS", "REVISE") and axis in valid_axes and (defect_evidence or preventive_rule):
                        critique_structured = {
                            "verdict": verdict,
                            "causal_axis": axis,
                            "defect_evidence": defect_evidence,
                            "blind_spot_evidence": bs_ev,
                            "preventive_rule": preventive_rule,
                        }
                        practice_ok = verdict == "PASS"
                        blind_spot_identified = len(bs_ev) >= 15 and bs_ev.lower() not in ("aucun", "none", "n/a")
                        critique_cause = "none" if (practice_ok and axis == "none") else (axis if axis != "none" else "reasoning")
                    else:
                        critique_cause = "reasoning"
            except Exception as exc:
                if isinstance(exc, (KeyboardInterrupt, local_deterministic_tools.SessionDeadlineReached, local_deterministic_tools.SessionYielded)):
                    raise
                critique_cause = "infra" if not critique_text else "reasoning"

        from scripts.agents.automation import provider_router
        producer_family = provider_router.model_family_for(practice_model)
        critic_family = provider_router.model_family_for(critique_model)
        model_diversity = bool(producer_family and critic_family and producer_family != critic_family)
        if critique_structured is not None and not model_diversity:
            practice_ok = False
            blind_spot_identified = False
            # An unconfirmed reviewer must not supply a corrective rule.
            preventive_rule = ""
            defect_evidence = ""
            critique_cause = "infra"

        # Record causal diagnosis in FailureLibrary using VALID categories & NEVER auto-promoting unverified prose as verified=True!
        if critique_cause != "none":
            try:
                flib = metacognition.FailureLibrary(self.learning_dir, memory_root=self.memory_root)
                flib.record_failure(
                    project="tel99-academy",
                    mission_id=f"pedagogical-{target_family}-{target_role}",
                    category=metacognition.map_causal_axis_to_category(critique_cause),
                    context_summary=f"Practice diagnostic ({target_family}/L{eff_level}/{target_role}): {practice_prompt[:180]}",
                    cause=f"causal_axis={critique_cause}" + (f" | {defect_evidence[:160]}" if defect_evidence else ""),
                    cause_confirmed=False,  # Practice prose critique is a hypothesis until verified by independent oracle
                    evidence=defect_evidence or "practice_independent_critique",
                    validated_solution="",
                    preventive_measure=(preventive_rule or "Apply versioned procedural method before independent unseen transfer.")[:280],
                    model=str(practice_model or "auto"),
                    role=target_role,
                    verified_by_oracle=False,
                    promote_to_memory=False,
                )
            except Exception:
                pass

        # 2b. Critique -> Experimental Challenger synthesis (closing the open critique loop!)
        challenger = self._synthesize_challenger_method_from_critique(
            family=target_family,
            base_meta=meta,
            critique_structured=critique_structured if model_diversity else None,
            critic_role=critic_role,
            critic_model=critique_model,
        )
        active_method = challenger["method"] if challenger else meta["method"]
        active_version = challenger["version"] if challenger else meta["version"]
        active_sha = challenger["method_sha256"] if challenger else meta["method_sha256"]

        # 3. Independent unseen transfer evaluation (paired A/B on fresh reserved case)
        transfer = self.run_reserved_intellectual_slot(
            model_call=model_call,
            pinned_model_call=pinned_model_call,
            override_role=target_role,
            override_family=target_family,
            method_override=active_method,
            method_version_override=active_version,
            advance_cursor=True,
            difficulty_level=eff_level,
        )
        if challenger is not None:
            challenger = self._record_challenger_trial(challenger, transfer)

        # 4. Strict qualification: separate already_competent (A=OK/B=OK) from observed_gain (A=KO/B=OK)!
        promoted_entry_id = None
        already_competent = bool(transfer.get("already_competent"))
        observed_gain = bool(transfer.get("observed_gain"))
        regression = bool(transfer.get("regression"))
        method_confirmed = bool(transfer.get("comparable_pair") and transfer.get("assisted_ok") and not regression)
        acquisition_verified = bool(transfer.get("comparable_pair") and observed_gain and not regression)
        scheduled_retention: list[dict[str, Any]] = []
        if acquisition_verified and active_method:
            try:
                from scripts.agents.intelligence.memory import COMMON_PROJECT, Entry, MemoryStore
                ms = MemoryStore(self.memory_root)
                entry_id = f"academy-{target_family}-{active_version}"
                ms.record(Entry(
                    id=entry_id,
                    project=COMMON_PROJECT,
                    kind="procedure",
                    title=f"Méthode vérifiée par gain {target_family} ({active_version})",
                    body=active_method,
                    tags=("method", target_family, active_version, f"L{eff_level}", "academy-verified", "observed-gain"),
                    source=f"pedagogical_transfer:{transfer['case_id']}",
                    author=target_role,
                    verified=True,
                    verified_by=f"independent-reserved-oracle:{transfer['case_id']}",
                    confidence=0.9,
                ), actor="tel99-pedagogical-loop")
                promoted_entry_id = entry_id
                try:
                    from scripts.agents.automation import competency_matrix
                    competency_matrix.sync_cross_agent_shared_knowledge(self.memory_root)
                except Exception:
                    pass
            except Exception:
                pass
        # Schedule J+1/J+7 retention ONLY when skill acquisition or clean non-regressing mastery was verified (never on regressions or double failures!)
        if transfer.get("comparable_pair") and not regression and (observed_gain or already_competent):
            scheduled_retention = self._schedule_retention_checks(
                role=target_role,
                family=target_family,
                method_version=active_version,
                method_sha256=active_sha,
                base_seed=int(transfer["seed"]),
                difficulty_level=eff_level,
                promoted_memory_id=promoted_entry_id or f"academy-{target_family}-{active_version}",
            )

        cycle_row = {
            "at": _now_iso(),
            "role": target_role,
            "critic_role": critic_role,
            "producer_model": practice_model,
            "critic_model": critique_model,
            "model_diversity_achieved": model_diversity,
            "producer_family": producer_family or None,
            "critic_family": critic_family or None,
            "family": target_family,
            "difficulty_level": eff_level,
            "selection_reason": selection_reason,
            "cognitive_context_used": cognitive_meta,
            "practice_prompt_sha256": hashlib.sha256(practice_prompt.encode("utf-8")).hexdigest(),
            "practice_ok": practice_ok,
            "practice_review_status": (
                "no_production" if not practice_produced else
                "invalid_or_missing_review" if critique_structured is None else
                "independence_unconfirmed" if not model_diversity else
                "pass" if practice_ok else "revise"
            ),
            "critique_structured": critique_structured,
            "critical_thinking_checked": bool(critique_structured is not None),
            "blind_spot_identified": blind_spot_identified,
            "causal_diagnosis": critique_cause,
            "critique_recorded": bool(critique_text),
            "challenger_id": challenger["id"] if challenger else None,
            "challenger_status": challenger["status"] if challenger else None,
            "method_version": active_version,
            "method_sha256": active_sha,
            "transfer_case_id": transfer.get("case_id"),
            "comparable_pair": bool(transfer.get("comparable_pair")),
            "control_ok": bool(transfer.get("control_ok")),
            "assisted_ok": bool(transfer.get("assisted_ok")),
            "already_competent": already_competent,
            "observed_gain": observed_gain,
            "regression": regression,
            "both_failed": bool(transfer.get("both_failed")),
            "method_confirmed": method_confirmed,
            "transport_errors": int(transfer.get("transport_errors") or 0),
            "acquisition_verified": acquisition_verified,
            "promoted_memory_id": promoted_entry_id,
            "retention_scheduled": [x["horizon"] for x in scheduled_retention],
        }
        cyc_path = self.learning_dir / "pedagogical_cycles.jsonl"
        cyc_path.parent.mkdir(parents=True, exist_ok=True)
        with cyc_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(cycle_row, ensure_ascii=False) + "\n")

        return {
            **transfer,
            "pedagogical_cycle": cycle_row,
            "challenger": challenger,
            "due_retention_result": due_retention_result,
            "method_confirmed": method_confirmed,
            "acquisition_verified": acquisition_verified,
            "promoted_memory_id": promoted_entry_id,
            "retention_scheduled": scheduled_retention,
            "deliverable_rel_path": "learning/pedagogical_cycles.jsonl",
        }

    def _run_due_retention_check(
        self,
        *,
        model_call: Callable[[str, str], str],
        pinned_model_call: Callable[..., str] | None = None,
        test_generalization: bool = False,
    ) -> dict[str, Any] | None:
        """Execute at most ONE due J+1 or J+7 retention check strictly separating 4 dimensions:
        1) autonomous_retention_ok (zero-hint Arm A on unseen seed),
        2) memory_retrieval_hit (HybridMemoryIndex recall from persisted MemoryStore, NEVER cheating from disk),
        3) memory_assisted_ok (Arm M using ONLY retrieved memory body),
        4) zero_hint_generalization_ok (zero-hint pass on a structurally shifted level min(4, L+1) when probed,
           explicitly False if autonomous Arm A already failed, and None when not separately probed).

        NEVER marks ``retained=True`` merely because the assisted arm passed!
        """
        from scripts.agents.automation import context_engine, intellectual_evaluation as ie
        from scripts.agents.intelligence.memory import COMMON_PROJECT, MemoryStore

        sched_path = self.learning_dir / "retention_schedule.json"
        if not sched_path.is_file():
            return None
        try:
            payload = json.loads(sched_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        items = payload.get("items") if isinstance(payload, dict) else None
        if not isinstance(items, list) or not items:
            return None
        now_ts = time.time()
        due_idx = None
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            if item.get("status") not in ("PENDING", "SCHEDULED"):
                continue
            if int(item.get("attempts") or 0) >= 3:
                # Prevent permanently failing transport items from starving the retention queue
                item["status"] = "DEFERRED_TRANSPORT"
                continue
            if float(item.get("due_at_ts") or 0.0) <= now_ts:
                due_idx = idx
                break
        if due_idx is None:
            return None
        entry = dict(items[due_idx])
        family = str(entry.get("family") or "evidence")
        role = str(entry.get("role") or "tel99-dev")
        ret_seed = int(entry.get("retention_seed") or entry.get("seed") or 1)
        custom = family.startswith("curriculum-")
        ret_level = max(1, int(entry.get("difficulty_level") or 1))
        if not custom:
            ret_level = min(4, ret_level)
        expected_mem_id = str(entry.get("promoted_memory_id") or f"academy-{family}-{entry.get('method_version') or ''}")

        evaluated_model = entry.get("evaluated_model")
        if evaluated_model:
            if pinned_model_call is None:
                return None
            model_call = lambda r, p: pinned_model_call(r, p, model=evaluated_model)

        # Probe real MemoryStore retrieval via HybridMemoryIndex (NOT disk curriculum-candidat.json!)
        if custom:
            from scripts.agents.automation import academy_curriculum
            program_memory = MemoryStore(self.memory_root)
            case = academy_curriculum.retained_case(program_memory, family, ret_level, ret_seed)
            if case is None:
                entry["status"] = "DEFERRED_CURRICULUM"
                items[due_idx] = entry
                local_deterministic_tools.write_json_atomic_locked(sched_path, payload)
                return {"retention_check": entry, "ok": False}
        else:
            case = ie.build_cases(ret_seed, level=ret_level)[family]
        recalled_hits: list[dict[str, Any]] = []
        retrieved_method_body = ""
        retrieved_entry_id = None
        if self.memory_root.is_dir():
            idx_mem = context_engine.HybridMemoryIndex(self.memory_root)
            recalled_hits = idx_mem.search(
                COMMON_PROJECT,
                f"{family} {case['prompt'][:600]}",
                limit=3,
                verified_only=True,
                include_common=True,
            )
            ms = MemoryStore(self.memory_root)
            for hit in recalled_hits:
                hid = str(hit.get("id") or "")
                if hid == expected_mem_id or (
                    not evaluated_model and hit.get("kind") == "procedure" and family in hid
                ):
                    full_entry = ms.get(COMMON_PROJECT, hid)
                    if full_entry and not full_entry.superseded_by and full_entry.body.strip():
                        retrieved_method_body = full_entry.body.strip()
                        retrieved_entry_id = hid
                        break
        memory_retrieval_hit = bool(retrieved_method_body)

        # Always run Arm A (zero-hint autonomous retention) and Arm M (using ONLY retrieved memory if hit!)
        if memory_retrieval_hit:
            res = self.run_reserved_intellectual_slot(
                model_call=model_call,
                pinned_model_call=pinned_model_call,
                override_role=role,
                override_family=family,
                override_seed=ret_seed,
                method_override=retrieved_method_body,
                method_version_override=str(entry.get("method_version") or "memory-recalled"),
                advance_cursor=False,
                difficulty_level=ret_level,
                **({"case_override": case} if custom else {}),
            )
            comparable = bool(res.get("comparable_pair"))
            autonomous_ok = bool(res.get("control_ok")) if comparable else False
            memory_assisted_ok = bool(res.get("assisted_ok")) if comparable else False
            regression = bool(res.get("regression")) if comparable else False
        else:
            # Memory missed! Test autonomous Arm A honestly without fabricating assisted retention from disk.
            try:
                rec_a = ie.run_case(
                    case, role, model_call,
                    phase="retention_autonomous",
                    method_context="",
                    trajectory_dir=self.learning_dir,
                )
                comparable = rec_a.get("status") in {"VERIFIED", "FAILED_VERIFICATION"}
                autonomous_ok = bool(comparable and rec_a.get("ok"))
                memory_assisted_ok = False
                regression = False
                res = {
                    "ok": autonomous_ok,
                    "comparable_pair": comparable,
                    "transport_errors": 0 if comparable else 1,
                    "case_id": case["id"],
                    "seed": ret_seed,
                    "role": role,
                    "family": family,
                    "control_ok": autonomous_ok,
                    "assisted_ok": False,
                    "observed_gain": False,
                    "regression": False,
                }
            except Exception as exc:
                if isinstance(exc, (KeyboardInterrupt, local_deterministic_tools.SessionDeadlineReached, local_deterministic_tools.SessionYielded)):
                    raise
                comparable = False
                autonomous_ok = False
                memory_assisted_ok = False
                regression = False
                res = {"ok": False, "comparable_pair": False, "transport_errors": 1, "case_id": case["id"]}

        entry["attempts"] = int(entry.get("attempts") or 0) + 1
        entry["last_checked_at"] = _now_iso()
        entry["case_id"] = res.get("case_id")
        entry["memory_retrieval_hit"] = memory_retrieval_hit
        entry["retrieved_memory_id"] = retrieved_entry_id

        if comparable:
            retained_autonomously = bool(autonomous_ok and not regression)
            retained_with_memory = bool(memory_retrieval_hit and memory_assisted_ok and not regression)
            gen_ok: bool | None = False if not retained_autonomously else None
            gen_case_id: str | None = None
            if retained_autonomously and test_generalization:
                gen_level = ret_level + 1 if custom else min(4, ret_level + 1)
                gen_seed = ret_seed + 1009
                gen_case = (academy_curriculum.retained_case(program_memory, family, gen_level, gen_seed)
                            if custom else ie.build_cases(gen_seed, level=gen_level)[family])
                gen_case_id = gen_case["id"]
                try:
                    rec_g = ie.run_case(
                        gen_case, role, model_call,
                        phase="retention_autonomous",
                        method_context="",
                        trajectory_dir=self.learning_dir,
                    )
                    if rec_g.get("status") in {"VERIFIED", "FAILED_VERIFICATION"}:
                        gen_ok = bool(rec_g.get("ok"))
                except Exception as exc:
                    if isinstance(exc, (KeyboardInterrupt, local_deterministic_tools.SessionDeadlineReached, local_deterministic_tools.SessionYielded)):
                        raise
                    gen_ok = None

            if regression:
                mode = "regression"
                status = "FAILED"
            elif retained_autonomously:
                mode = "autonomous"
                status = "PASSED_AUTONOMOUS"
            elif retained_with_memory:
                mode = "memory_assisted"
                status = "PASSED_MEMORY_ASSISTED"
            elif not memory_retrieval_hit:
                mode = "retrieval_miss"
                status = "FAILED"
            else:
                mode = "lost"
                status = "FAILED"
            entry["autonomous_retention_ok"] = retained_autonomously
            entry["memory_assisted_ok"] = retained_with_memory
            entry["zero_hint_generalization_ok"] = gen_ok
            if gen_case_id is not None:
                entry["generalization_case_id"] = gen_case_id
            entry["retained_autonomously"] = retained_autonomously
            entry["retained_with_memory"] = retained_with_memory
            entry["autonomous_retained"] = retained_autonomously
            # Strict retention invariant: NEVER claim autonomous retention from assisted success alone!
            entry["retained"] = retained_autonomously
            entry["retention_mode"] = mode
            entry["status"] = status
            entry["control_ok"] = autonomous_ok
            entry["assisted_ok"] = memory_assisted_ok
            entry["observed_gain"] = bool((not autonomous_ok) and memory_assisted_ok)
            entry["regression"] = regression
        else:
            entry["last_error"] = f"transport_errors={int(res.get('transport_errors') or 0)}"
            if entry["attempts"] >= 3:
                entry["status"] = "DEFERRED_TRANSPORT"

        items[due_idx] = entry
        payload["updated_at"] = _now_iso()
        payload["items"] = items[-500:]
        local_deterministic_tools.write_json_atomic_locked(sched_path, payload)
        return {
            **res,
            "retention_check": entry,
            "acquisition_verified": bool(entry.get("retained_autonomously")),
            "deliverable_rel_path": "learning/retention_schedule.json",
        }

    def _load_comparable_reserved_receipts(
        self,
        *,
        family: str | None = None,
        method_version: str | None = None,
    ) -> list[dict[str, Any]]:
        """Load strictly comparable, zero-transport-error receipts from reserved_eval_receipts.jsonl."""
        rec_path = self.learning_dir / "reserved_eval_receipts.jsonl"
        if not rec_path.is_file():
            return []
        rows: list[dict[str, Any]] = []
        try:
            for line in rec_path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict):
                    continue
                if row.get("comparable_pair") is not True or row.get("request_parity") != "matched":
                    continue
                control, assisted = row.get("control"), row.get("assisted")
                if not isinstance(control, dict) or not isinstance(assisted, dict):
                    continue
                if _reserved_request_parity(control, assisted) != "matched" or row.get("transport_errors") != 0:
                    continue
                if family and row.get("family") != family:
                    continue
                if method_version and row.get("method_version") != method_version:
                    continue
                rows.append(row)
        except OSError:
            return []
        return rows

    def run_local_mentor_distillation_step(
        self,
        *,
        role: str,
        family: str | None = None,
        model_call: Callable[..., str],
        unseen_verify_call: Callable[..., str] | None = None,
        include_experimental_magnitude: bool = False,
        update_skill_file: bool = False,
        eval_seed: int = 20261209,
        mission_lesson: str = "",
        qualified_ids: set[str] | None = None,
        rotation: int = 0,
        verification_gate=None,
    ) -> dict[str, Any]:
        """Run a bounded local multi-family mentor distillation step and register verified methods as Challengers."""
        from scripts.agents.automation import mentor_curriculum

        res = mentor_curriculum.distill_role_with_local_mentors(
            role,
            model_call=model_call,
            unseen_verify_call=unseen_verify_call,
            eval_family=family,
            memory_dir=self.memory_root,
            artifacts_dir=self.learning_dir / "artifacts",
            state_root=self.state_root,
            include_experimental_magnitude=include_experimental_magnitude,
            update_skill_file=update_skill_file,
            eval_seed=eval_seed,
            mission_lesson=mission_lesson,
            qualified_ids=qualified_ids,
            rotation=rotation,
            verification_gate=verification_gate,
        )
        if res.get("promoted") and res.get("distilled_method"):
            challengers = self._load_challenger_methods()
            fp = str(res["method_sha256"])
            fam = str(res["family"])
            if not any(c.get("method_sha256") == fp and c.get("family") == fam for c in challengers):
                challengers.append({
                    "id": f"mentor-{fam}-{fp[:10]}",
                    "family": fam,
                    "version": f"{fam}-local-mentor-{fp[:8]}",
                    "method": res["distilled_method"],
                    "method_sha256": fp,
                    "status": "CANDIDATE",
                    "source": "local_mentor_curriculum",
                    "trials": 1,
                    "gains": 1 if (res.get("unseen_verification") or {}).get("observed_gain") else 0,
                    "regressions": 0,
                    "created_at": _now_iso(),
                })
                self._save_challenger_methods(challengers)
        return res

    def run_local_capitalization(self) -> dict[str, Any]:
        """Offline deterministic capitalization: synthesize recurring FailureLibrary causes, reserved eval gaps & retention status."""
        fl_path = self.learning_dir / "failure_library.json"
        failures: list[dict[str, Any]] = []
        if fl_path.is_file():
            try:
                raw = json.loads(fl_path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    failures = [x for x in raw if isinstance(x, dict)]
            except (OSError, ValueError):
                pass
        cause_counts: dict[str, int] = {}
        cat_counts: dict[str, int] = {}
        for f in failures[-60:]:
            cat = str(f.get("category") or "UNKNOWN")
            cat_counts[cat] = cat_counts.get(cat, 0) + 1
            cause = str(f.get("cause") or "")[:80].strip()
            if cause:
                cause_counts[cause] = cause_counts.get(cause, 0) + 1
        top_causes = sorted(cause_counts.items(), key=lambda kv: -kv[1])[:5]

        comparable = self._load_comparable_reserved_receipts()
        fam_stats: dict[str, dict[str, int]] = {}
        for r in comparable:
            fam = str(r.get("family") or "unknown")
            st = fam_stats.setdefault(fam, {"pairs": 0, "control_ok": 0, "assisted_ok": 0, "gains": 0, "regressions": 0})
            st["pairs"] += 1
            if (r.get("control") or {}).get("ok"):
                st["control_ok"] += 1
            if (r.get("assisted") or {}).get("ok"):
                st["assisted_ok"] += 1
            if r.get("observed_gain"):
                st["gains"] += 1
            if r.get("regression"):
                st["regressions"] += 1

        ret_path = self.learning_dir / "retention_schedule.json"
        ret_pending = ret_due = ret_passed_auto = ret_passed_mem = ret_failed = 0
        if ret_path.is_file():
            try:
                ret_items = (json.loads(ret_path.read_text(encoding="utf-8")) or {}).get("items") or []
                now_ts = time.time()
                for x in ret_items:
                    if not isinstance(x, dict):
                        continue
                    st_ret = str(x.get("status") or "")
                    if st_ret in ("PENDING", "SCHEDULED"):
                        ret_pending += 1
                        if float(x.get("due_at_ts") or 0.0) <= now_ts:
                            ret_due += 1
                    elif st_ret == "PASSED_AUTONOMOUS" or (st_ret == "PASSED" and x.get("autonomous_retention_ok")):
                        ret_passed_auto += 1
                    elif st_ret == "PASSED_MEMORY_ASSISTED" or st_ret == "PASSED":
                        ret_passed_mem += 1
                    elif st_ret == "FAILED":
                        ret_failed += 1
            except (OSError, ValueError):
                pass

        report = {
            "schema_version": 1,
            "ok": True,
            "generated_at": _now_iso(),
            "offline_capable": True,
            "failures_analyzed": len(failures),
            "failure_categories": cat_counts,
            "top_recurring_causes": [{"cause": c, "count": n} for c, n in top_causes],
            "comparable_reserved_pairs": len(comparable),
            "family_performance": fam_stats,
            "retention": {
                "pending": ret_pending,
                "due_now": ret_due,
                "passed": ret_passed_auto,
                "passed_autonomous": ret_passed_auto,
                "passed_memory_assisted": ret_passed_mem,
                "failed": ret_failed,
            },
            "deliverable_rel_path": "learning/capitalization_report.json",
        }
        out_path = self.learning_dir / "capitalization_report.json"
        local_deterministic_tools.write_json_atomic_locked(out_path, report)
        return report

    def _extract_real_project_halo_artifact(self) -> dict[str, str] | None:
        """Scan local state projects for a real recorded failure/repair code artifact."""
        proj_root = self.state_root / "projects"
        if not proj_root.is_dir():
            return None
        for art_file in sorted(proj_root.glob("*/halo_candidates/*.json")):
            try:
                data = json.loads(art_file.read_text(encoding="utf-8"))
                if isinstance(data, dict) and all(
                    isinstance(data.get(k), str) and data[k].strip()
                    for k in ("target_path", "baseline_code", "candidate_patch_code", "regression_test_code")
                ):
                    return data
            except (OSError, ValueError):
                continue
        return None

    def run_method_alpha_evolve(
        self,
        *,
        family: str,
        role: str,
        model_call: Callable[[str, str], str],
        failures: Sequence[dict[str, Any]] = (),
        difficulty_level: int = 1,
        eval_seeds: Sequence[int] = (20261301, 20261307),
        max_branches: int = 2,
        max_generations: int = 2,
    ) -> dict[str, Any]:
        """Run multi-generation Pareto AlphaEvolve search over procedural methods on independent unseen cases.

        Draws reflective mutations from real FailureLibrary preventive rules, filters against
        ``rejected_strategies.json``, evaluates on unseen tasks via ``intellectual_evaluation.run_case``,
        and registers any Pareto-superior candidate in ``challenger_methods.json`` for Champion-Challenger.
        """
        from scripts.agents.automation import context_engine, intellectual_evaluation as ie

        base_meta = self._load_reserved_method_meta(family)
        base_method = str(base_meta.get("method") or "").strip()
        cases = [ie.build_cases(int(s), level=difficulty_level)[family] for s in eval_seeds]

        rules: list[str] = []
        for f in failures:
            if not isinstance(f, dict):
                continue
            raw_r = str(f.get("preventive_measure") or f.get("validated_solution") or "").strip()
            clean_r, flagged = context_engine.sanitize_untrusted_text(raw_r, max_chars=160)
            if not flagged and len(clean_r) >= 16 and clean_r not in rules:
                rules.append(clean_r)
        if not rules:
            rules = [
                "Vérifie explicitement chaque précondition, type exact et cas limite avant toute conclusion ou conversion.",
                "Contrôle chaque clé attendue et élimine tout champ ou hypothèse non prouvé par le reçu source.",
            ]

        seed_candidates: list[dict[str, Any]] = []
        for idx, rule in enumerate(rules[:max_branches], 1):
            cand_m = f"{base_method} {rule}".strip()[:760]
            seed_candidates.append({
                "id": f"ae-{family}-g1-{idx}",
                "method": cand_m,
                "rule": rule,
            })

        def _eval_method(cand: dict[str, Any]) -> dict[str, Any]:
            m_txt = str(cand.get("method") or "").strip()
            if not m_txt or not local_deterministic_tools.detect_secret_leak(m_txt).get("safe", False):
                return {"ok": False, "score": 0.0, "evidence": "invalid_or_unsafe_method"}
            passed = 0
            sec_fails = 0
            failed_ids: list[str] = []
            for case in cases:
                res = ie.run_case(case, role, model_call, phase="alpha_evolve_eval", method_context=m_txt)
                if res.get("ok"):
                    passed += 1
                else:
                    failed_ids.append(case["id"])
                    if any("security" in str(fc).lower() or "programmatic_precheck" in str(fc).lower() for fc in (res.get("failed_checks") or [])):
                        sec_fails += 1
            total = max(1, len(cases))
            score = round(passed / total, 4)
            ok = (sec_fails == 0) and (score >= 0.5)
            return {
                "ok": ok,
                "score": score,
                "evidence": f"passed={passed}/{total}" + (f" failed={','.join(failed_ids[:2])}" if failed_ids else ""),
            }

        def _mutate_method(parent: dict[str, Any], rejected_hist: list[dict[str, Any]]) -> list[dict[str, Any]]:
            rejected_fps = {str(r.get("fingerprint") or "") for r in rejected_hist}
            p_method = str(parent.get("method") or base_method).strip()
            next_pool: list[dict[str, Any]] = []
            suffixes = [
                "Vérifie un contre-exemple concret avant de finaliser la réponse.",
                "Contrôle strictement la conformité exacte au schéma et aux types exigés.",
            ] + rules[max_branches:]
            for idx, suf in enumerate(suffixes, 1):
                if suf.lower() in p_method.lower():
                    continue
                cand_m = f"{p_method} {suf}".strip()[:760]
                cand = {"id": f"ae-{family}-mut-{idx}", "method": cand_m, "rule": suf}
                fp = hashlib.sha256(json.dumps(cand, sort_keys=True, default=str).encode("utf-8")).hexdigest()
                if fp not in rejected_fps:
                    next_pool.append(cand)
                if len(next_pool) >= max_branches:
                    break
            return next_pool

        search_res = evolution_lab.alpha_evolve_search(
            objective=f"method_evolution:{family}:L{difficulty_level}",
            seed_candidates=seed_candidates,
            evaluator=_eval_method,
            state_root=self.learning_dir,
            mutator=_mutate_method,
            max_branches=max_branches,
            max_generations=max_generations,
            early_stop_score=0.98,
        )

        registered_challenger = None
        sel_cand = search_res.get("selected_candidate")
        if search_res.get("decision") == "SELECTED" and isinstance(sel_cand, dict) and str(sel_cand.get("method") or "").strip():
            m_txt = str(sel_cand["method"]).strip()
            fp = hashlib.sha256(m_txt.encode("utf-8")).hexdigest()
            if not evolution_lab.is_strategy_rejected(self.learning_dir, fingerprint=fp, kind="method_challenger", target=family):
                challengers = self._load_challenger_methods()
                if not any(c.get("method_sha256") == fp and c.get("family") == family for c in challengers):
                    seq = sum(1 for c in challengers if c.get("family") == family) + 1
                    registered_challenger = {
                        "id": f"ae-chal-{family}-{fp[:10]}",
                        "family": family,
                        "version": f"{family}-alphaevolve-v{seq}",
                        "base_version": str(base_meta.get("version") or "base"),
                        "method": m_txt,
                        "method_sha256": fp,
                        "source": "alpha_evolve_search",
                        "status": "CANDIDATE",
                        "trials": 0,
                        "gains": 0,
                        "regressions": 0,
                        "created_at": _now_iso(),
                    }
                    challengers.append(registered_challenger)
                    self._save_challenger_methods(challengers)
        search_res["registered_challenger"] = registered_challenger
        return search_res

    def run_evolution_cycle(
        self,
        *,
        model_call: Callable[[str, str], str] | None = None,
        pinned_model_call: Callable[..., str] | None = None,
        probe_engines: bool = True,
    ) -> dict[str, Any]:
        """Execute ONE bounded evolution & verification cycle wiring SkillOpt, HALO, PTC, AlphaEvolve & Champion-Challenger."""
        allowed, reason = self.can_run_background(probe_engines=probe_engines)
        if not allowed:
            return {"ok": False, "status": "YIELDED_TO_OWNER" if "owner" in reason else "DEFERRED", "reason": reason}

        t0 = time.monotonic()

        # 1. PTC (0 LLM calls deterministic batch check across core agent modules, memory & generated project files)
        ptc_targets: dict[str, str] = {}
        for rel in (
            "scripts/agents/automation/agent_cli.py",
            "scripts/agents/specialist_dispatch.py",
            "scripts/agents/team_config.py",
            "memory/common.json",
        ):
            fp = ROOT / rel
            if fp.is_file():
                ptc_targets[rel] = fp.read_text(encoding="utf-8", errors="replace")
        if (self.state_root / "projects").is_dir():
            for proj_py in sorted((self.state_root / "projects").glob("*/app/*.py"))[:5]:
                ptc_targets[str(proj_py.relative_to(self.state_root))] = proj_py.read_text(encoding="utf-8", errors="replace")
        ptc_res = evolution_lab.run_programmatic_tool_batch(ptc_targets)

        # 2. HALO: strictly driven from REAL project/FailureLibrary failures (ZERO hardcoded numeric validation demo!)
        flib = metacognition.FailureLibrary(self.learning_dir, memory_root=self.memory_root)
        recurring_failures = flib.get_recurring_failures(min_count=1, limit=5)
        latest_failure = recurring_failures[0] if recurring_failures else None
        latest_failure_id = latest_failure.get("id") if isinstance(latest_failure, dict) else None

        project_halo_artifact = self._extract_real_project_halo_artifact()
        halo_res = evolution_lab.synthesize_and_verify_halo_from_failure(
            failure_record=latest_failure,
            state_root=self.learning_dir,
            model_call=model_call if (project_halo_artifact is None and latest_failure is not None) else None,
            project_artifact=project_halo_artifact,
            require_mutation_kill=True,
        )
        halo_scope = str(halo_res.get("halo_scope") or "offline_preflight_no_real_failure")

        # 3. SkillOpt: preserve promoted workspace (NEVER overwrite promoted skills on subsequent cycles!)
        skill_src = ROOT / ".agents" / "skills" / "tel99-local-precision" / "SKILL.md"
        skill_work = self.learning_dir / "skill_workspace" / "tel99-local-precision" / "SKILL.md"
        skill_work.parent.mkdir(parents=True, exist_ok=True)
        if not skill_work.is_file():
            if skill_src.is_file():
                skill_work.write_text(skill_src.read_text(encoding="utf-8"), encoding="utf-8")
            else:
                skill_work.write_text("# tel99-local-precision\nRespecter strictement les contrats et oracles indépendants.\n", encoding="utf-8")

        base_skill_text = skill_work.read_text(encoding="utf-8")
        recurring_for_skill = flib.get_recurring_failures(min_count=2, limit=5)
        drafted_skill_cands = evolution_lab.draft_skill_candidates_from_failures(
            base_skill_text,
            recurring_for_skill or recurring_failures,
            rejected_state_root=self.learning_dir,
            target_name=skill_work.name,
            max_candidates=3,
        )

        # 4. Strict comparable reserved 12-role evaluation + Champion-Challenger (NEVER mixes unpinned legacy probes)
        reserved_eval_summary: dict[str, Any] | None = None
        base_id = "baseline-zero-skill"
        cand_id = "tel99-skill-memory-challenger"
        if model_call is not None:
            try:
                res_slot = self.run_reserved_intellectual_slot(
                    model_call=model_call,
                    pinned_model_call=pinned_model_call,
                    adaptive=True,
                )
                reserved_eval_summary = {k: v for k, v in res_slot.items() if k != "outcomes"}
            except Exception as exc:
                if isinstance(exc, (KeyboardInterrupt, local_deterministic_tools.SessionDeadlineReached, local_deterministic_tools.SessionYielded)):
                    raise
                reserved_eval_summary = {
                    "ok": False,
                    "attempted_arms": 0,
                    "transport_errors": 1,
                    "comparable_pair": False,
                    "error": f"{type(exc).__name__}: {str(exc)[:140]}",
                }

        active_role = str((reserved_eval_summary or {}).get("role") or "tel99-dev")
        active_fam = str((reserved_eval_summary or {}).get("family") or "evidence")
        active_lvl = max(1, min(4, int((reserved_eval_summary or {}).get("difficulty_level") or 1)))

        if model_call is not None and recurring_for_skill and drafted_skill_cands:
            skillopt_scope = "behavioral_unseen_eval"
            skillopt_res = evolution_lab.run_behavioral_skillopt(
                skill_path=skill_work,
                state_root=self.learning_dir,
                role=active_role,
                family=active_fam,
                model_call=model_call,
                candidates=drafted_skill_cands,
                eval_seeds=(20261211, 20261217, 20261223),
                difficulty_level=active_lvl,
                min_gain=0.05,
            )
            if skillopt_res.get("promoted"):
                prom_path = self.learning_dir / "skill_promotions.json"
                prom_list = []
                if prom_path.is_file():
                    try:
                        loaded = json.loads(prom_path.read_text(encoding="utf-8"))
                        if isinstance(loaded, list):
                            prom_list = loaded
                    except (OSError, ValueError):
                        prom_list = []
                prom_list.append({
                    "at": _now_iso(),
                    "skill_target": skillopt_res.get("skill_target"),
                    "candidate_id": skillopt_res.get("promoted_candidate_id"),
                    "family": active_fam,
                    "difficulty_level": active_lvl,
                    "rollback_backup_path": skillopt_res.get("rollback_backup_path"),
                })
                local_deterministic_tools.write_json_atomic_locked(prom_path, prom_list[-100:])
        else:
            # Honest offline/preflight check (zero fake keyword scoring, never promotes without behavioral evidence!)
            from scripts.agents.automation import context_engine
            sec_ok = local_deterministic_tools.detect_secret_leak(base_skill_text).get("safe", False)
            _, inj = context_engine.sanitize_untrusted_text(base_skill_text, max_chars=max(400, len(base_skill_text)))
            skillopt_scope = "offline_preflight_no_behavioral_eval"
            skillopt_res = {
                "schema_version": 1,
                "skill_target": skill_work.parent.name,
                "weights_modified": False,
                "evaluation_mode": skillopt_scope,
                "baseline": {"pass_rate": None, "critical_security_rate": 1.0 if (sec_ok and not inj) else 0.0},
                "candidates_drafted_from_failures": len(drafted_skill_cands),
                "candidates_evaluated": [],
                "promoted": False,
                "promoted_candidate_id": None,
                "rollback_backup_path": None,
                "blocked_reason": (
                    "requires_model_call_for_behavioral_unseen_evaluation"
                    if model_call is None
                    else "awaiting_recurring_failure_min_count_2"
                ),
            }

        # 4b. Multi-generation Pareto AlphaEvolve method search (wired into real evolution path!)
        alpha_evolve_res: dict[str, Any] = {
            "status": "SKIPPED",
            "reason": "no_unsolved_failure_trigger",
        }
        needs_ae = bool(
            model_call is not None
            and (
                bool((reserved_eval_summary or {}).get("both_failed"))
                or bool((reserved_eval_summary or {}).get("regression"))
                or len(recurring_for_skill) > 0
            )
        )
        if needs_ae and model_call is not None:
            try:
                alpha_evolve_res = self.run_method_alpha_evolve(
                    family=active_fam,
                    role=active_role,
                    model_call=model_call,
                    failures=recurring_for_skill or recurring_failures,
                    difficulty_level=active_lvl,
                    max_branches=2,
                    max_generations=2,
                )
            except Exception as exc:
                if isinstance(exc, (KeyboardInterrupt, local_deterministic_tools.SessionDeadlineReached, local_deterministic_tools.SessionYielded)):
                    raise
                alpha_evolve_res = {"status": "ERROR", "error": f"{type(exc).__name__}: {str(exc)[:120]}"}

        # Aggregate ONLY strictly comparable, deduplicated paired receipts (same family + method_version when scoped)
        target_fam = (reserved_eval_summary or {}).get("family")
        target_ver = (reserved_eval_summary or {}).get("method_version")
        cohort_rows = self._load_comparable_reserved_receipts(family=target_fam, method_version=target_ver)
        cohort_key = f"{target_fam}:{target_ver}" if target_fam and target_ver else "all_comparable"
        if not cohort_rows and target_fam is None:
            cohort_rows = self._load_comparable_reserved_receipts()

        # Deduplicate exact identical session pairs while ensuring distinct trials get unique task_ids for improvement.compare
        seen_sessions: set[tuple[str, str]] = set()
        used_task_ids: set[str] = set()
        dedup_rows: list[tuple[str, dict[str, Any]]] = []
        models_in_cohort: set[str] = set()
        for idx, row in enumerate(cohort_rows):
            sess = row.get("sessions") if isinstance(row.get("sessions"), dict) else {}
            s_key = (str(sess.get("A") or ""), str(sess.get("B") or ""))
            if s_key != ("", "") and s_key in seen_sessions:
                continue
            if s_key != ("", ""):
                seen_sessions.add(s_key)
            base_cid = str(row.get("case_id") or f"seed-{row.get('seed')}-{idx}")
            tid = base_cid if base_cid not in used_task_ids else f"{base_cid}:t{idx}"
            used_task_ids.add(tid)
            dedup_rows.append((tid, row))
            m_name = str((row.get("control") or {}).get("model") or "")
            if m_name:
                models_in_cohort.add(m_name)

        paired_outcomes: list[improvement.Outcome] = []
        for cid, row in dedup_rows:
            ctrl = row.get("control") or {}
            asst = row.get("assisted") or {}
            paired_outcomes.append(improvement.Outcome(
                task_id=cid,
                model_id=base_id,
                success=bool(ctrl.get("ok")),
                evidence="ok" if ctrl.get("ok") else ",".join(ctrl.get("failed_checks") or ["failed"]),
            ))
            paired_outcomes.append(improvement.Outcome(
                task_id=cid,
                model_id=cand_id,
                success=bool(asst.get("ok")),
                evidence="ok" if asst.get("ok") else ",".join(asst.get("failed_checks") or ["failed"]),
            ))

        min_required_pairs = 3
        stat_min_pairs = 10
        comparable_count = len(dedup_rows)
        if comparable_count >= min_required_pairs:
            # Populate concrete `methods` payload so Champion-Challenger promotion activates in _load_reserved_method_meta()!
            fam_meta = self._load_reserved_method_meta(target_fam) if target_fam else {}
            chal_method_payload: dict[str, Any] = {}
            if target_fam:
                # Check if cohort matches a specific challenger method
                matched_chal = next(
                    (c for c in self._load_challenger_methods() if c.get("family") == target_fam and c.get("version") == target_ver),
                    None,
                )
                if matched_chal and str(matched_chal.get("method") or "").strip():
                    chal_method_payload[target_fam] = {
                        "method": matched_chal["method"],
                        "version": matched_chal["version"],
                        "method_sha256": matched_chal.get("method_sha256"),
                        "practice": list(fam_meta.get("practice") or []),
                    }
                elif str(fam_meta.get("method") or "").strip():
                    chal_method_payload[target_fam] = {
                        "method": fam_meta["method"],
                        "version": str(target_ver or fam_meta.get("version") or f"{target_fam}-method-v3"),
                        "method_sha256": fam_meta.get("method_sha256"),
                        "practice": list(fam_meta.get("practice") or []),
                    }
            cc_res = evolution_lab.run_champion_challenger(
                champion_id=base_id,
                challenger_id=cand_id,
                champion_profile={"mode": "baseline", "cohort": cohort_key, "methods": {}},
                challenger_profile={"mode": "skill_memory_transfer", "cohort": cohort_key, "methods": chal_method_payload},
                paired_outcomes=paired_outcomes,
                store_dir=self.learning_dir / "profiles",
            )
            cc_res["comparable_pairs"] = comparable_count
            cc_res["min_required"] = min_required_pairs
            cc_res["stat_significance_min_pairs"] = stat_min_pairs
            cc_res["models_in_cohort"] = sorted(models_in_cohort)
            cc_res["homogeneous_model_cohort"] = len(models_in_cohort) <= 1
            cc_res["cohort_key"] = cohort_key
        elif comparable_count > 0:
            cc_res = {
                "action": "HOLD_INSUFFICIENT_SAMPLE",
                "comparable_pairs": comparable_count,
                "min_required": min_required_pairs,
                "stat_significance_min_pairs": stat_min_pairs,
                "models_in_cohort": sorted(models_in_cohort),
                "cohort_key": cohort_key,
                "reason": "need_at_least_3_comparable_pairs",
            }
        else:
            cc_res = {
                "action": "NOT_EVALUATED",
                "comparable_pairs": 0,
                "min_required": min_required_pairs,
                "stat_significance_min_pairs": stat_min_pairs,
                "models_in_cohort": [],
                "cohort_key": cohort_key,
                "reason": "no_comparable_reserved_pairs",
            }

        from scripts.agents.automation import agent_academy, mentor_curriculum
        academy_audit = agent_academy.audit_12_roles_curriculum()
        local_mentor_panel = mentor_curriculum.select_local_mentors_for_role(
            active_role, family=active_fam, state_root=self.state_root
        )
        speed_quality_profiles = ollama_native.summarize_speed_quality_profiles(state_root=self.state_root)
        # Persist the 3 dashboard telemetry files that multi_cockpit.py expects (closing write-only gaps!)
        local_deterministic_tools.write_json_atomic_locked(self.learning_dir / "champion_challenger.json", cc_res)
        local_deterministic_tools.write_json_atomic_locked(
            self.learning_dir / "academy_summary.json",
            {
                "schema_version": 1,
                "updated_at": _now_iso(),
                "total_roles": academy_audit.get("total_roles", 12),
                "comparable_pairs": comparable_count,
                "cohort_key": cohort_key,
                "challengers_count": len(self._load_challenger_methods()),
                "curriculum": academy_audit,
            },
        )
        cal_obs = []
        for _, r in dedup_rows:
            ctrl = r.get("control") or {}
            raw_conf = ctrl.get("confidence")
            if isinstance(raw_conf, (int, float)) and not isinstance(raw_conf, bool) and 0.0 <= float(raw_conf) <= 1.0:
                conf_val = float(raw_conf)
            else:
                conf_val = metacognition.resolve_role_prior(self.learning_dir, str(r.get("role") or "tel99-dev"), default=0.75)
            cal_obs.append({"confidence": conf_val, "success": bool(ctrl.get("ok"))})
        if cal_obs:
            metacognition.save_calibration_metrics(self.learning_dir, cal_obs)

        is_comparable = bool(reserved_eval_summary and reserved_eval_summary.get("comparable_pair"))
        counted_real_learning = is_comparable
        smoke_ok = bool(ptc_res.get("all_ok") and halo_res.get("ok"))
        learning_verified = bool(
            is_comparable
            and reserved_eval_summary.get("observed_gain")
            and not reserved_eval_summary.get("regression")
        )
        report = {
            "ok": smoke_ok,
            "smoke_ok": smoke_ok,
            "learning_verified": learning_verified,
            "comparable_pair": is_comparable,
            "transport_errors": int((reserved_eval_summary or {}).get("transport_errors") or 0),
            "executed_at": _now_iso(),
            "duration_seconds": round(time.monotonic() - t0, 2),
            "ptc": ptc_res,
            "halo": halo_res,
            "halo_scope": halo_scope,
            "latest_failure_id": latest_failure_id,
            "skillopt": skillopt_res,
            "skillopt_scope": skillopt_scope,
            "alpha_evolve": alpha_evolve_res,
            "local_mentor_panel": local_mentor_panel,
            "speed_quality_profiles": speed_quality_profiles,
            "agent_academy": academy_audit,
            "agent_academy_scope": "curriculum_audit_only",
            "smoke_checks_only": {
                "counted_as_learning": False,
                "halo_scope": halo_scope,
                "skillopt_scope": skillopt_scope,
                "agent_academy_scope": "curriculum_audit_only",
                "ptc_all_ok": bool(ptc_res.get("all_ok")),
                "halo_ok": bool(halo_res.get("ok")),
            },
            "real_learning_verified": {
                "counted_as_learning": counted_real_learning,
                "smoke_tests_excluded": True,
                "legacy_unpinned_probes_excluded": True,
                "reserved_eval": reserved_eval_summary,
                "comparable_pairs_in_cohort": comparable_count,
                "paired_outcomes_count": comparable_count,
                "observed_gain": bool((reserved_eval_summary or {}).get("observed_gain")),
                "regression": bool((reserved_eval_summary or {}).get("regression")),
                "transport_errors": int((reserved_eval_summary or {}).get("transport_errors") or 0),
                "champion_challenger": cc_res,
                "alpha_evolve": alpha_evolve_res,
            },
            "unseen_comparison": [reserved_eval_summary] if reserved_eval_summary else [],
            "benchmark_fixture_replay": [],
            "champion_challenger": cc_res,
            "cross_agent_memory_synced": False,
        }
        tmp = self.evolution_report_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.evolution_report_path)
        return report

    def run_idle_cycle(
        self,
        *,
        authorized_snapshot: dict[str, Any],
        trigger: str = "scheduled_idle",
        model_call: Callable[[str, str], str] | None = None,
        probe_engines: bool = True,
    ) -> dict[str, Any]:
        """Idle-period autonomous coordinator: yields immediately to owner, advances queue/G6/curiosity/passports."""
        allowed, reason = self.can_run_background(probe_engines=probe_engines)
        if not allowed:
            return {
                "ok": False,
                "status": "YIELDED_TO_OWNER" if "owner" in reason else "DEFERRED",
                "reason": reason,
            }

        steps_run: list[str] = []
        st = self.load_state()
        g6_res = None
        if not st.get("transfer_verified"):
            if model_call is not None:
                g6_res = self.run_verified_g6_chain(model_call=model_call, probe_engines=probe_engines)
                steps_run.append("g6_learning_transfer")

        # Run proactive curiosity/dynamic queue cycle if no brief done today
        ps = self.load_proactive_state()
        pro_res = None
        if _today_utc() not in (ps.get("daily_executed_keys") or []):
            snap_open = dict(authorized_snapshot or {})
            snap_open.setdefault("enable_open_curiosity", True)
            pro_res = self.run_proactive_cycle(
                authorized_snapshot=snap_open,
                trigger=trigger,
                model_call=model_call,
                probe_engines=probe_engines,
            )
            steps_run.append("proactive_curiosity_council")

        # Refresh passports strictly from on-disk Linux trajectories
        pp_summary = None
        try:
            from scripts.agents.automation import refresh_passports
            pp = refresh_passports.refresh_linux_passports(self.state_root)
            pp_summary = {"evaluated_agents": f"{pp.get('evaluated_agents')}/{pp.get('total_agents')}", "version": pp.get("version")}
            steps_run.append("refresh_linux_passports")
        except Exception as exc:
            pp_summary = {"error": f"{type(exc).__name__}: {exc}"}

        out = {
            "ok": True,
            "at": _now_iso(),
            "trigger": trigger,
            "steps_run": steps_run,
            "g6": g6_res,
            "proactive": pro_res,
            "passports": pp_summary,
        }
        tmp = self.idle_report_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(self.idle_report_path)
        return out

    def _notify_radar(self, verdict: str, item_id: str, key: str) -> None:
        _notify_owner_local(
            self.state_root, kind="technology_watch", title=f"AI Radar · {verdict}",
            message=item_id, urgency="critical" if verdict == "ALERTE" else "normal",
            dedupe_key=key,
        )

    def run_autonomous_session(
        self,
        *,
        authorized_snapshot: dict[str, Any],
        max_minutes: int = 60,
        max_initiatives: int = 6,
        trigger: str = "autonomous_session",
        model_call: Callable[[str, str], str] | None = None,
        pinned_model_call: Callable[..., str] | None = None,
        critic_model_call: Callable[..., str] | None = None,
        academy_v3_adaptive: bool = True,
        probe_engines: bool = True,
        build_queued_projects: bool = True,
        radar_source: Path | None = None,
        radar_collector=None,
        stop_at: float | None = None,
    ) -> dict[str, Any]:
        """Bounded multi-initiative autonomous session (no rigid 1/day ceiling, respects owner & hardware guards)."""
        from scripts.agents.automation.local_codex import Blocked, exclusive

        try:
            with exclusive(self.learning_dir / "autonomous_session.lock"):
                return self._run_autonomous_session(
                    authorized_snapshot=authorized_snapshot, max_minutes=max_minutes,
                    max_initiatives=max_initiatives, trigger=trigger, model_call=model_call,
                    probe_engines=probe_engines, build_queued_projects=build_queued_projects,
                    radar_source=radar_source, radar_collector=radar_collector, stop_at=stop_at,
                    pinned_model_call=pinned_model_call, critic_model_call=critic_model_call,
                    academy_v3_adaptive=academy_v3_adaptive,
                )
        except Blocked:
            return {"ok": False, "stop_reason": "autonomous_session_lock_busy"}

    def _run_autonomous_session(
        self, *, authorized_snapshot, max_minutes, max_initiatives,
        trigger, model_call, probe_engines, build_queued_projects, radar_source, radar_collector, stop_at,
        pinned_model_call=None, critic_model_call=None, academy_v3_adaptive: bool = True,
    ) -> dict[str, Any]:
        t0 = time.monotonic()
        started_iso = _now_iso()
        today_key = datetime.now(timezone.utc).date().isoformat()
        daily_targets = dict(ORCHESTRATION_CATEGORY_TARGETS)
        effective_critic_call = (
            critic_model_call
            if critic_model_call is not None
            else _make_diverse_critic_call(pinned_model_call, state_root=self.state_root)
        )

        def _classify_category(mode: str, item: dict[str, Any] | None = None) -> str:
            if mode in ("learning_evolution", "learning_reserved_eval", "learning_g6"):
                return "learning"
            if mode == "project_build":
                return "production"
            if mode in ("evolution", "local_capitalization"):
                return "verification"
            if item is not None:
                dom = str(item.get("domain") or "").lower()
                if dom == "project_build":
                    return "production"
                if dom == "learning_evolution":
                    return "learning"
                if dom in ("strategy", "governance", "business", "entrepreneurship"):
                    return "strategy"
                txt = f"{item.get('title') or ''} {item.get('objective') or ''}".lower()
                if any(tok in txt for tok in ("stratég", "offre de services", "décision collective", "gouvernance", "priorit", "rentabilité", "business", "entrepreneur")):
                    return "strategy"
            return "research"

        budget_s = float(max_minutes) * 60.0
        if not math.isfinite(budget_s) or budget_s <= 0:
            raise ValueError("session budget must be positive and finite")
        stop_at = min(t0 + min(7200.0, budget_s), stop_at if stop_at is not None else math.inf)
        cap_init = max(1, min(12, int(max_initiatives)))
        actions_log: list[dict[str, Any]] = []
        files_produced: list[str] = []
        errors_repaired = 0
        accepted_decode_times: list[float] = []
        lessons_learned: list[str] = []
        consecutive_failures = 0
        g6_attempted_in_session = False
        reserved_eval_slots_done = 0
        capitalization_done = False
        refill_attempted = False
        evolution_attempted = set()
        session_blocked_ids: set[str] = set()
        offline_mode = str(os.environ.get("TEL99_OFFLINE_ONLY", "")).strip().lower() in {"1", "true", "yes", "on"}
        power_mode = str(os.environ.get("TEL99_POWER_MODE") or "AC")
        radar_result = None
        stop_reason = "completed_backlog"
        sig_flag: list[str] = []
        in_flight = None
        action_started = t0
        observed_phases: dict[str, dict[str, Any]] = {}
        session_category_seconds: dict[str, float] = {k: 0.0 for k in daily_targets}
        daily_category_seconds: dict[str, float] = {k: 0.0 for k in daily_targets}
        checkpoint_path = self.learning_dir / "session_checkpoint.json"
        last_scheduled: dict[str, float] = {}
        last_role_scheduled: dict[str, float] = {}
        resume_pending = None
        try:
            checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8"))
            previous_action = checkpoint.get("in_flight") or checkpoint.get("resume_pending")
            if isinstance(previous_action, dict) and previous_action.get("id"):
                resume_pending = previous_action
            last_scheduled = {
                name: stamp for name, stamp in (checkpoint.get("last_scheduled") or {}).items()
                if isinstance(name, str) and type(stamp) in (float, int)
            }
            last_role_scheduled = {
                name: stamp for name, stamp in (checkpoint.get("last_role_scheduled") or {}).items()
                if isinstance(name, str) and type(stamp) in (float, int)
            }
            saved_daily = checkpoint.get("daily_category_seconds") or {}
            if checkpoint.get("daily_category_date") == today_key and isinstance(saved_daily, dict):
                for cat in daily_targets:
                    val = saved_daily.get(cat)
                    if type(val) in (float, int) and math.isfinite(val) and val >= 0:
                        daily_category_seconds[cat] = float(val)
        except (OSError, ValueError, AttributeError):
            pass

        def _daily_shares() -> dict[str, float]:
            tot = sum(daily_category_seconds.values())
            if tot <= 0.0:
                return {k: 0.0 for k in daily_targets}
            return {k: round(daily_category_seconds[k] / tot, 4) for k in daily_targets}

        def _category_deficit(cat: str) -> float:
            shares = _daily_shares()
            return daily_targets.get(cat, 0.0) - shares.get(cat, 0.0)

        def _checkpoint() -> None:
            local_deterministic_tools.write_json_atomic_locked(checkpoint_path, {
                "started_at": started_iso, "updated_at": _now_iso(),
                "in_flight": in_flight, "resume_pending": resume_pending, "actions": actions_log,
                "last_scheduled": last_scheduled, "last_role_scheduled": last_role_scheduled,
                "daily_category_date": today_key,
                "daily_category_seconds": {k: round(v, 2) for k, v in daily_category_seconds.items()},
                "observed_phases": observed_phases,
                "files_produced": files_produced, "technology_watch": radar_result,
            })

        def _observe_phase(phase: str, duration: float, **details: Any) -> None:
            row = observed_phases.setdefault(phase, {"seconds": 0.0, "count": 0, "incomplete": 0})
            row["seconds"] = round(row["seconds"] + duration, 3)
            row["count"] += 1
            row["incomplete"] += details.get("completed") is False
            _checkpoint()

        def _begin_action(mode: str, item: dict[str, Any] | None = None) -> None:
            nonlocal in_flight, action_started, resume_pending
            action_started = time.monotonic()
            cat = _classify_category(mode, item)
            in_flight = {"mode": mode, "category": cat, "started_at": _now_iso()}
            if item is not None:
                domain = str(item.get("domain") or "general_projects")
                in_flight.update(id=item["id"], domain=domain)
                started = time.time()
                last_scheduled[domain] = started
                for role in item.get("roles") or ():
                    if isinstance(role, str):
                        last_role_scheduled[role] = started
                if resume_pending and resume_pending.get("id") == item["id"]:
                    resume_pending = None
            _checkpoint()

        def _record_action(row: dict[str, Any]) -> None:
            nonlocal in_flight
            dur_s = round(max(0.0, time.monotonic() - action_started), 2)
            cat = str((in_flight or {}).get("category") or _classify_category(str(row.get("mode") or "")))
            session_category_seconds[cat] = round(session_category_seconds.get(cat, 0.0) + dur_s, 2)
            daily_category_seconds[cat] = round(daily_category_seconds.get(cat, 0.0) + dur_s, 2)
            actions_log.append({**row, "category": cat, "duration_seconds": dur_s})
            in_flight = None
            _checkpoint()

        def _on_signal(signum: int, _frame: Any) -> None:
            sig_flag.append("stopped_by_owner" if self.stop_flag.exists() else f"interrupted_signal_{signum}_recoverable")
            raise KeyboardInterrupt()

        old_sigterm = old_sigint = None
        try:
            old_sigterm = signal.signal(signal.SIGTERM, _on_signal)
            old_sigint = signal.signal(signal.SIGINT, _on_signal)
        except (ValueError, OSError):
            old_sigterm = old_sigint = None

        def _is_critical_session_error(exc: BaseException) -> bool:
            if isinstance(exc, (KeyboardInterrupt, PermissionError)):
                return True
            msg = f"{type(exc).__name__}: {exc}".lower()
            critical_markers = (
                "security",
                "secret_leak",
                "prompt_injection",
                "sandbox_unavailable",
                "unauthorized",
                "kill_switch",
                "stopped_by_owner",
                "thermal",
                "temperature",
                "overheat",
                "disk_full",
                "no space left",
                "out of memory",
                "memory_critical",
                "hardware",
            )
            return any(tok in msg for tok in critical_markers)

        def _record_recoverable_mission_error(
            *,
            mission_id: str,
            category: str,
            context_summary: str,
            err_msg: str,
        ) -> None:
            try:
                flib = metacognition.FailureLibrary(self.learning_dir, memory_root=self.memory_root)
                flib.record_failure(
                    project="proactive-session",
                    mission_id=mission_id,
                    category=category,
                    context_summary=context_summary[:180],
                    cause=err_msg[:240],
                    cause_confirmed=False,
                    evidence="isolated_by_autonomous_session_resilience",
                    validated_solution="",
                    preventive_measure="Enforce per-mission isolation and acyclic DAG fallback.",
                    model="session-worker",
                    role="tel99-coordination",
                )
            except Exception:
                pass

        def _write_summary(final_stop_reason: str) -> dict[str, Any]:
            dur = round(time.monotonic() - t0, 2)
            # Account for in-flight time if session stopped mid-action (e.g. deadline/signal)
            if in_flight is not None:
                inflight_dur = round(max(0.0, time.monotonic() - action_started), 2)
                if_cat = str(in_flight.get("category") or _classify_category(str(in_flight.get("mode") or "")))
                session_category_seconds[if_cat] = round(session_category_seconds.get(if_cat, 0.0) + inflight_dur, 2)
                daily_category_seconds[if_cat] = round(daily_category_seconds.get(if_cat, 0.0) + inflight_dur, 2)
            attempted_learning = [
                a for a in actions_log
                if a.get("mode") in ("learning_evolution", "learning_reserved_eval", "learning_g6")
                or (a.get("mode") == "evolution" and (a.get("comparable_pair") or int(a.get("transport_errors") or 0) > 0))
            ]
            comparable_actions = [a for a in actions_log if a.get("comparable_pair")]
            transport_error_count = sum(int(a.get("transport_errors") or 0) for a in actions_log)
            real_learning_actions = [
                a for a in actions_log
                if a.get("comparable_pair")
                or (a.get("mode") in ("learning_evolution", "learning_g6") and not int(a.get("transport_errors") or 0))
            ]
            verified_learning_summary = {
                "smoke_tests_excluded": True,
                "attempted_learning_actions": len(attempted_learning),
                "transport_errors": transport_error_count,
                "comparable_pairs": len(comparable_actions),
                "real_learning_actions": len(real_learning_actions),
                "verified_learning_actions": sum(1 for a in real_learning_actions if a.get("ok")),
                "reserved_eval_pairs": len(comparable_actions),
                "observed_gains": sum(1 for a in comparable_actions if a.get("observed_gain")),
                "regressions": sum(1 for a in comparable_actions if a.get("regression")),
                "acquisitions_verified": sum(1 for a in actions_log if a.get("acquisition_verified")),
                "roles_evaluated": sorted({
                    str(a["role"]) for a in actions_log
                    if a.get("role") and (a.get("comparable_pair") or (a.get("mode") in ("learning_evolution", "learning_g6") and a.get("ok")))
                }),
            }
            productive_evidence = {
                "comparable_pairs": verified_learning_summary["comparable_pairs"],
                "verified_learning_actions": verified_learning_summary["verified_learning_actions"],
                "acquisitions_verified": verified_learning_summary["acquisitions_verified"],
                "projects_delivered": sum(1 for a in actions_log if a.get("mode") == "project_build" and a.get("ok")),
                "verified_briefs": sum(1 for a in actions_log if a.get("mode") == "proactivity_curiosity" and a.get("ok")),
                "reflection_capitalized": sum(1 for a in actions_log if a.get("mode") == "local_capitalization" and a.get("ok")),
                "errors_repaired": errors_repaired,
                "lessons_learned": len(set(lessons_learned)),
                "files_produced": len(set(files_produced)),
            }
            has_verified_progress = bool(
                productive_evidence["comparable_pairs"] > 0
                or productive_evidence["verified_learning_actions"] > 0
                or productive_evidence["acquisitions_verified"] > 0
                or productive_evidence["projects_delivered"] > 0
                or productive_evidence["verified_briefs"] > 0
                or productive_evidence["reflection_capitalized"] > 0
                or productive_evidence["errors_repaired"] > 0
                or productive_evidence["lessons_learned"] > 0
            )
            base_ok = (
                final_stop_reason not in {"circuit_breaker_consecutive_failures"}
                and not final_stop_reason.startswith("error_recoverable:")
                and not final_stop_reason.startswith("critical_stop:")
            )
            defer_reasons = {
                "yielded_to_owner_priority",
                "stopped_by_owner",
                "paused_by_owner",
                "yielded_to_active_inference_lease",
                "battery_power_deferred",
            }
            if len(actions_log) == 0 and (
                final_stop_reason in defer_reasons
                or final_stop_reason.startswith("ram_guard_")
                or final_stop_reason.startswith("battery_")
            ):
                session_classification = "DEFERRED"
            elif base_ok and has_verified_progress:
                session_classification = "PRODUCTIVE"
            else:
                session_classification = "FAILED"

            summ = {
                "ok": base_ok,
                "session_classification": session_classification,
                "productive_evidence": productive_evidence,
                "power_mode": power_mode,
                "offline_mode": bool(offline_mode or (isinstance(radar_result, dict) and radar_result.get("offline"))),
                "session_at": _now_iso(),
                "started_at": started_iso,
                "trigger": trigger,
                "stop_reason": final_stop_reason,
                "elapsed_seconds": dur,
                "productive_seconds": round(sum(accepted_decode_times), 3) if accepted_decode_times else None,
                "productive_scope": "Ollama decoding of complete accepted project artifacts in this invocation (lower bound)",
                "time_by_category_seconds": {k: round(v, 2) for k, v in session_category_seconds.items()},
                "daily_time_by_category_seconds": {k: round(v, 2) for k, v in daily_category_seconds.items()},
                "daily_category_shares": _daily_shares(),
                "daily_category_targets": dict(daily_targets),
                "verified_learning_summary": verified_learning_summary,
                "observed_phases": observed_phases,
                "technology_watch": radar_result,
                "in_flight": in_flight,
                "initiatives_executed": len(actions_log),
                "actions": list(actions_log),
                "errors_repaired": errors_repaired,
                "lessons_learned": sorted(set(lessons_learned)),
                "files_produced": sorted(set(files_produced)),
            }

            # Archive immutable per-session snapshot FIRST, then reconstruct daily rollup strictly from immutable files
            try:
                hist_dir = self.learning_dir / "session_history"
                hist_dir.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
                sess_path = hist_dir / f"session-{stamp}.json"
                suffix = 1
                while sess_path.exists():
                    sess_path = hist_dir / f"session-{stamp}-{suffix}.json"
                    suffix += 1
                local_deterministic_tools.write_json_atomic_locked(sess_path, summ)

                today_compact = today_key.replace("-", "")
                reconstructed_cats: dict[str, float] = {k: 0.0 for k in daily_targets}
                reconstructed_sessions: list[dict[str, Any]] = []
                roles_today: set[str] = set()
                files_today: set[str] = set()
                lessons_today: set[str] = set()
                comparable_today = 0
                gains_today = 0
                regressions_today = 0
                transport_errors_today = 0
                acquisitions_today = 0
                total_elapsed_today = 0.0

                for sp in sorted(hist_dir.glob(f"session-{today_compact}-*.json")):
                    try:
                        sdata = json.loads(sp.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        continue
                    if not isinstance(sdata, dict):
                        continue
                    s_cats = sdata.get("time_by_category_seconds") or {}
                    for cat in daily_targets:
                        val = s_cats.get(cat)
                        if type(val) in (float, int) and math.isfinite(val) and val >= 0:
                            reconstructed_cats[cat] = round(reconstructed_cats[cat] + float(val), 2)
                    s_el = float(sdata.get("elapsed_seconds") or 0.0)
                    if math.isfinite(s_el) and s_el >= 0:
                        total_elapsed_today += s_el
                    vls = sdata.get("verified_learning_summary") or {}
                    roles_today.update(str(r) for r in (vls.get("roles_evaluated") or []) if r)
                    files_today.update(str(f) for f in (sdata.get("files_produced") or []) if f)
                    lessons_today.update(str(l) for l in (sdata.get("lessons_learned") or []) if l)
                    comparable_today += int(vls.get("comparable_pairs") if "comparable_pairs" in vls else (vls.get("reserved_eval_pairs") or 0))
                    gains_today += int(vls.get("observed_gains") or 0)
                    regressions_today += int(vls.get("regressions") or 0)
                    transport_errors_today += int(vls.get("transport_errors") or 0)
                    acquisitions_today += int(vls.get("acquisitions_verified") or 0)
                    reconstructed_sessions.append({
                        "file": sp.name,
                        "started_at": sdata.get("started_at"),
                        "session_at": sdata.get("session_at"),
                        "stop_reason": sdata.get("stop_reason"),
                        "elapsed_seconds": sdata.get("elapsed_seconds"),
                        "initiatives_executed": sdata.get("initiatives_executed"),
                        "time_by_category_seconds": s_cats,
                        "verified_learning_summary": vls,
                    })

                tot_cat = sum(reconstructed_cats.values())
                reconstructed_shares = (
                    {k: round(reconstructed_cats[k] / tot_cat, 4) for k in daily_targets}
                    if tot_cat > 0.0 else {k: 0.0 for k in daily_targets}
                )
                for cat in daily_targets:
                    daily_category_seconds[cat] = reconstructed_cats[cat]
                summ["daily_time_by_category_seconds"] = dict(reconstructed_cats)
                summ["daily_category_shares"] = dict(reconstructed_shares)
                local_deterministic_tools.write_json_atomic_locked(sess_path, summ)

                daily_path = hist_dir / f"daily-{today_key}.json"
                daily_rollup = {
                    "date": today_key,
                    "updated_at": summ["session_at"],
                    "reconstructed_from_immutable_sessions": True,
                    "sessions_count": len(reconstructed_sessions),
                    "total_elapsed_seconds": round(total_elapsed_today, 2),
                    "daily_time_by_category_seconds": reconstructed_cats,
                    "daily_category_shares": reconstructed_shares,
                    "daily_category_targets": dict(daily_targets),
                    "comparable_pairs_today": comparable_today,
                    "observed_gains_today": gains_today,
                    "regressions_today": regressions_today,
                    "transport_errors_today": transport_errors_today,
                    "acquisitions_verified_today": acquisitions_today,
                    "roles_evaluated_today": sorted(roles_today),
                    "files_produced_today": sorted(files_today),
                    "lessons_learned_today": sorted(lessons_today),
                    "sessions": reconstructed_sessions,
                }
                local_deterministic_tools.write_json_atomic_locked(daily_path, daily_rollup)
                _checkpoint()
            except (OSError, ValueError):
                pass

            s_json = self.learning_dir / "session_summary.json"
            s_md = self.learning_dir / "session_summary.md"
            tmp = s_json.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(summ, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            tmp.replace(s_json)

            shares = summ["daily_category_shares"]
            md_lines = [
                f"# Bilan Autonome TEL99 ({summ['session_at']})",
                f"- **Classification vérifiée** : `{session_classification}` (mode énergie : `{power_mode}`, hors-ligne : `{summ['offline_mode']}`)",
                f"- **Déclencheur** : `{trigger}`",
                f"- **Arrêt** : `{final_stop_reason}`",
                f"- **Temps écoulé** : {dur} s",
                (f"- **Décodage des productions vérifiées** : {summ['productive_seconds']} s mesurées (borne basse)"
                 if accepted_decode_times else "- **Décodage des productions vérifiées** : aucune mesure disponible"),
                f"- **Initiatives / actions** : {len(actions_log)}",
                f"- **Erreurs réparées** : {errors_repaired}",
                f"- **Leçons apprises** : {', '.join(summ['lessons_learned']) or 'aucune nouvelle'}",
                f"- **Apprentissage réel vérifié (hors smoke tests/audits)** : {verified_learning_summary['comparable_pairs']} paire(s) comparable(s), gains={verified_learning_summary['observed_gains']}, régressions={verified_learning_summary['regressions']}, erreurs_transport={verified_learning_summary['transport_errors']}, acquisitions={verified_learning_summary['acquisitions_verified']}",
                "",
                "## Répartition temporelle du jour (cible 40/30/15/10/5)",
                *[
                    f"- **{cat}** : {summ['daily_time_by_category_seconds'][cat]} s ({round(shares[cat]*100, 1)}% / cible {int(daily_targets[cat]*100)}%)"
                    for cat in daily_targets
                ],
                "",
                "## Fichiers produits",
                *([f"- `{f}`" for f in summ["files_produced"]] or ["- Aucun fichier produit"]),
            ]
            s_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
            return summ

        budget_context = local_deterministic_tools.session_deadline(
            stop_at, observer=_observe_phase, enforce_wall_clock=True,
            guard=lambda: self.can_run_background(probe_engines=False),
        )
        budget_context.__enter__()
        try:
            while len(actions_log) < cap_init:
                in_flight = None
                _checkpoint()
                local_deterministic_tools.bounded_timeout(1.0)
                allowed, reason = self.can_run_background(probe_engines=probe_engines)
                if not allowed:
                    stop_reason = reason
                    if reason not in ("yielded_to_owner_priority", "stopped_by_owner", "paused_by_owner"):
                        _notify_owner_local(
                            self.state_root,
                            kind="intervention_needed",
                            title="Session autonome différée",
                            message=f"Raison : {reason}",
                        )
                    break
                if consecutive_failures >= 4:
                    stop_reason = "circuit_breaker_consecutive_failures"
                    _notify_owner_local(
                        self.state_root,
                        kind="problem",
                        title="Disjoncteur session autonome déclenché",
                        message="4 échecs consécutifs détectés ; reprise manuelle ou correction requise.",
                        urgency="critical",
                    )
                    break

                if radar_result is None:
                    try:
                        radar_result = technology_watch.run_daily(
                            self.learning_dir, day=datetime.now(timezone.utc).date(), source=radar_source,
                            collector=radar_collector, notify=self._notify_radar,
                        )
                    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                        radar_result = {"ok": False, "status": "collector_failed", "error": type(exc).__name__}
                    if isinstance(radar_result, dict) and radar_result.get("offline"):
                        offline_mode = True
                    if radar_result.get("ok"):
                        try:
                            technology_watch.export_benchmark_candidates(self.state_root)
                        except (OSError, ValueError) as exc:
                            radar_result["benchmark_export_error"] = type(exc).__name__
                    if radar_result.get("deliverable_rel_path"):
                        files_produced.append(radar_result["deliverable_rel_path"])
                    _checkpoint()

                did_work = False
                q_items = self.load_mission_queue()["items"]
                pending_all = [x for x in q_items if x.get("status") == "PENDING"]
                eligible = [x for x in pending_all if build_queued_projects or x.get("domain") != "project_build"]
                eligible.extend(x for x in q_items if (build_queued_projects or x.get("domain") != "project_build")
                                and x.get("status") == "BLOCKED" and int(x.get("repair_cycles") or 0) < 2)
                eligible.extend(x for x in q_items if x.get("status") == "AWAITING_EVIDENCE"
                                and x["id"] in learning_missions.MISSION_IDS)
                now_loop_ts = time.time()
                eligible = [
                    x for x in eligible
                    if x["id"] not in evolution_attempted
                    and x["id"] not in session_blocked_ids
                    and float(x.get("stagnation_cooldown_until") or 0.0) <= now_loop_ts
                    and (model_call is not None or x["id"] not in learning_missions.MISSION_IDS)
                ]
                owner_ready = any(x.get("source") == "owner" for x in eligible)

                # G6 uses an idle slot while the owner has no executable queue item.
                st = self.load_state()
                if (not owner_ready and not g6_attempted_in_session and model_call is not None
                        and (not st.get("g6_chain_proven") or not st.get("transfer_verified"))):
                    g6_attempted_in_session = True
                    _begin_action("learning_g6")
                    _update_live_status(
                        self.state_root, active=True, status="RUNNING", agent="tel99-quality/tel99-dev",
                        role="quality", model="router-auto", mission="Cycle apprentissage G6 + transfert",
                        started_at=started_iso, started_monotonic=t0,
                        deliverables=files_produced, lessons_learned=lessons_learned,
                    )
                    try:
                        g6 = self.run_verified_g6_chain(model_call=model_call, probe_engines=probe_engines)
                    except Exception as exc:
                        if _is_critical_session_error(exc):
                            raise
                        err_txt = f"{type(exc).__name__}: {str(exc)[:180]}"
                        _record_recoverable_mission_error(
                            mission_id="learning-g6",
                            category="ENGINE_ERROR",
                            context_summary="run_verified_g6_chain",
                            err_msg=err_txt,
                        )
                        _record_action({"mode": "learning_g6", "ok": False, "error": err_txt})
                        consecutive_failures += 1
                        did_work = True
                        continue
                    _record_action({"mode": "learning_g6", "ok": g6.get("ok"), "detail": g6.get("lesson_id")})
                    if g6.get("task_a_repaired"):
                        errors_repaired += 1
                    if g6.get("lesson_promoted") and g6.get("lesson_id"):
                        lessons_learned.append(str(g6["lesson_id"]))
                    consecutive_failures = 0 if g6.get("ok") else (consecutive_failures + 1)
                    did_work = True
                    continue

                if owner_ready:
                    eligible = [x for x in eligible if x.get("source") == "owner"]
                resume_id = (resume_pending or {}).get("id")

                # Interleave Academy V3 (adaptive L1->L4, fair 12-role rotation, cross-family critic, 4D retention)
                # honoring the 40% learning target so long projects never starve cognitive progression across the day.
                rem_budget_s = max(0.0, stop_at - time.monotonic())
                has_pending_known_learning = any(x["id"] in learning_missions.MISSION_IDS for x in eligible)
                learning_interleave_cap = max(1, int(round(cap_init * daily_targets["learning"])))
                if (
                    cap_init >= 2
                    and model_call is not None
                    and not resume_id
                    and reserved_eval_slots_done < learning_interleave_cap
                    and rem_budget_s >= 120.0
                    and (not has_pending_known_learning or _category_deficit("learning") > 0.15)
                    and (
                        (reserved_eval_slots_done == 0 and (len(actions_log) >= 1 or not eligible or _category_deficit("learning") >= 0.25))
                        or (reserved_eval_slots_done > 0 and _category_deficit("learning") >= 0.15 and not owner_ready)
                    )
                ):
                    reserved_eval_slots_done += 1
                    _begin_action("learning_reserved_eval")
                    _update_live_status(
                        self.state_root, active=True, status="RUNNING", agent="tel99-academy-v3/12-roles",
                        role="evaluation", model="router-auto", mission="Academy V3 adaptatif (rotation 12 rôles + critique multi-familles)",
                        started_at=started_iso, started_monotonic=t0,
                        deliverables=files_produced, lessons_learned=lessons_learned,
                    )
                    try:
                        res_eval = self._run_due_retention_check(
                            model_call=model_call, pinned_model_call=pinned_model_call,
                        )
                        if res_eval is None:
                            res_eval = self.run_pedagogical_learning_cycle(
                                model_call=model_call,
                                pinned_model_call=pinned_model_call,
                                critic_model_call=effective_critic_call,
                                adaptive=academy_v3_adaptive,
                                run_due_retention=False,
                            )
                    except Exception as exc:
                        if _is_critical_session_error(exc):
                            raise
                        err_txt = f"{type(exc).__name__}: {str(exc)[:180]}"
                        _record_recoverable_mission_error(
                            mission_id="learning-reserved-eval", category="VERIFICATION_ERROR",
                            context_summary="run_pedagogical_learning_cycle", err_msg=err_txt,
                        )
                        _record_action({
                            "mode": "learning_reserved_eval",
                            "academy_v3": bool(academy_v3_adaptive),
                            "ok": False,
                            "comparable_pair": False,
                            "transport_errors": 1,
                            "error": err_txt,
                        })
                        consecutive_failures += 1
                        did_work = True
                        continue
                    is_comp = bool(res_eval.get("comparable_pair"))
                    ped_row = res_eval.get("pedagogical_cycle") if isinstance(res_eval.get("pedagogical_cycle"), dict) else {}
                    _record_action({
                        "mode": "learning_reserved_eval",
                        "academy_v3": bool(academy_v3_adaptive),
                        "ok": bool(res_eval.get("ok")),
                        "role": res_eval.get("role") if is_comp else None,
                        "attempted_role": res_eval.get("role"),
                        "family": res_eval.get("family"),
                        "difficulty_level": ped_row.get("difficulty_level") or res_eval.get("difficulty_level"),
                        "selection_reason": ped_row.get("selection_reason") or res_eval.get("selection_reason"),
                        "model_diversity_achieved": bool(ped_row.get("model_diversity_achieved")),
                        "cognitive_context_used": ped_row.get("cognitive_context_used"),
                        "case_id": res_eval.get("case_id"),
                        "paired_model": bool(res_eval.get("paired_model")),
                        "comparable_pair": is_comp,
                        "transport_errors": int(res_eval.get("transport_errors") or 0),
                        "already_competent": bool(res_eval.get("already_competent")),
                        "observed_gain": bool(res_eval.get("observed_gain")),
                        "regression": bool(res_eval.get("regression")),
                        "acquisition_verified": bool(res_eval.get("acquisition_verified")),
                        "retention_scheduled": [x.get("horizon") for x in (res_eval.get("retention_scheduled") or [])],
                    })
                    if res_eval.get("deliverable_rel_path"):
                        files_produced.append(str(res_eval["deliverable_rel_path"]))
                    if res_eval.get("promoted_memory_id"):
                        lessons_learned.append(str(res_eval["promoted_memory_id"]))
                    consecutive_failures = 0 if is_comp else (consecutive_failures + 1)
                    did_work = True
                    continue

                if (
                    cap_init >= 2
                    and not resume_id
                    and not any(a["mode"] == "evolution" for a in actions_log)
                    and rem_budget_s >= 90.0
                    and (
                        (len(actions_log) >= 2 and _category_deficit("verification") > 0.0)
                        or (len(actions_log) >= 1 and _category_deficit("verification") >= 0.08 and not eligible)
                    )
                ):
                    _begin_action("evolution")
                    _update_live_status(
                        self.state_root, active=True, status="RUNNING", agent="tel99-evolution",
                        role="evaluation", model="router-auto", mission="Cycle évolution réel (épreuve réservée + Champion-Challenger)",
                        started_at=started_iso, started_monotonic=t0,
                        deliverables=files_produced, lessons_learned=lessons_learned,
                    )
                    try:
                        evo = self.run_evolution_cycle(
                            model_call=model_call,
                            pinned_model_call=pinned_model_call,
                            probe_engines=probe_engines,
                        )
                    except Exception as exc:
                        if _is_critical_session_error(exc):
                            raise
                        err_txt = f"{type(exc).__name__}: {str(exc)[:180]}"
                        _record_recoverable_mission_error(
                            mission_id="evolution-cycle", category="ENGINE_ERROR",
                            context_summary="run_evolution_cycle", err_msg=err_txt,
                        )
                        _record_action({"mode": "evolution", "ok": False, "comparable_pair": False, "transport_errors": 1, "error": err_txt})
                        consecutive_failures += 1
                        did_work = True
                        continue
                    real_lrn = evo.get("real_learning_verified") or {}
                    res_ev = real_lrn.get("reserved_eval") or {}
                    evo_comp = bool(res_ev.get("comparable_pair"))
                    _record_action({
                        "mode": "evolution",
                        "ok": evo.get("ok"),
                        "smoke_ok": evo.get("smoke_ok"),
                        "learning_verified": bool(evo.get("learning_verified")),
                        "real_learning_counted": bool(real_lrn.get("counted_as_learning")),
                        "comparable_pair": evo_comp,
                        "transport_errors": int(res_ev.get("transport_errors") or 0),
                        "role": res_ev.get("role") if evo_comp else None,
                        "attempted_role": res_ev.get("role"),
                        "family": res_ev.get("family"),
                        "observed_gain": bool(res_ev.get("observed_gain")),
                        "regression": bool(res_ev.get("regression")),
                    })
                    files_produced.append("learning/evolution_report.json")
                    if res_ev.get("deliverable_rel_path"):
                        files_produced.append(str(res_ev["deliverable_rel_path"]))
                    consecutive_failures = 0 if evo.get("ok") else (consecutive_failures + 1)
                    did_work = True
                    continue

                # Avoid running a second consecutive project_build in the same session when production
                # already exceeds its daily share and another category is ready.
                proj_done_this_session = sum(1 for a in actions_log if a.get("mode") == "project_build")
                selection_pool = list(eligible)
                if (
                    not resume_id
                    and proj_done_this_session >= 1
                    and _daily_shares().get("production", 0.0) > 0.45
                    and any(x.get("domain") != "project_build" for x in selection_pool)
                ):
                    selection_pool = [x for x in selection_pool if x.get("domain") != "project_build"]

                selected = min(selection_pool, key=lambda x: (
                    x["id"] != resume_id,
                    last_scheduled.get(x.get("domain"), 0.0) > 0.0,
                    round(-_category_deficit(_classify_category("project_build" if x.get("domain") == "project_build" else "proactivity_curiosity", x)), 4),
                    last_scheduled.get(x.get("domain"), 0.0),
                    x.get("status") == "BLOCKED",
                    -float(x.get("priority") or 0.0),
                    min((last_role_scheduled.get(role, 0.0) for role in x.get("roles") or ()
                         if isinstance(role, str)), default=0.0),
                ), default=None)
                if selected and selected["id"] in learning_missions.MISSION_IDS:
                    mission_id = selected["id"]
                    evolution_attempted.add(mission_id)
                    _begin_action("learning_evolution", selected)
                    try:
                        evidence = learning_missions.execute(
                            self.state_root, selected, model_call, pinned_model_call=pinned_model_call,
                        )
                    except Exception as exc:
                        if _is_critical_session_error(exc):
                            raise
                        evidence = {"ok": False, "status": "FAILED_EXECUTION", "reason": type(exc).__name__}
                        _record_recoverable_mission_error(
                            mission_id=mission_id, category="VERIFICATION_ERROR",
                            context_summary="learning_evolution", err_msg=str(exc),
                        )
                    if evidence["ok"]:
                        self._mark_queue_item_status(mission_id, "DONE")
                    elif evidence.get("status") != "DEFERRED":
                        # Detect deterministic stagnation (identical failing response_sha256) to avoid endless identical replays
                        session_blocked_ids.add(mission_id)
                        contribs = evidence.get("contributions") or []
                        last_sha = str(contribs[-1].get("response_sha256") or "") if contribs and isinstance(contribs[-1], dict) else ""
                        q_cur = self.load_mission_queue()
                        stagnant = False
                        for qi in q_cur.get("items") or []:
                            if qi.get("id") == mission_id:
                                prev_sha = str(qi.get("last_failed_sha256") or "")
                                if last_sha and prev_sha == last_sha:
                                    stagnant = True
                                    qi["stagnation_cooldown_until"] = time.time() + 12 * 3600.0
                                    qi["stagnation_reason"] = f"identical_deterministic_failure:{last_sha[:12]}"
                                qi["last_failed_sha256"] = last_sha
                                qi["updated_at"] = _now_iso()
                                break
                        self.save_mission_queue(q_cur)
                        if stagnant:
                            _record_recoverable_mission_error(
                                mission_id=mission_id, category="VERIFICATION_ERROR",
                                context_summary=f"learning_evolution_stagnation:{mission_id}",
                                err_msg=f"Identical deterministic failure sha={last_sha[:12]}; cooling down 12h to pivot to pedagogical learning.",
                            )
                    if evidence.get("deliverable_rel_path"):
                        files_produced.append(evidence["deliverable_rel_path"])
                    _record_action({"mode": "learning_evolution", "id": mission_id, "ok": evidence["ok"],
                                    "status": evidence["status"], "reason": evidence.get("reason")})
                    if evidence["ok"] or evidence["status"] != "DEFERRED":
                        _notify_owner_local(
                            self.state_root, kind="learning_evolution",
                            title=f"Mission d’évolution · {evidence['status']}",
                            message=mission_id,
                            dedupe_key=f"learning:{mission_id}:{evidence['status']}",
                        )
                    continue

                pending_proj = selected if selected and selected.get("domain") == "project_build" else None
                prefer_project_now = pending_proj is not None

                if not prefer_project_now:
                    _begin_action("proactivity_curiosity", selected)
                    _update_live_status(
                        self.state_root, active=True, status="RUNNING", agent="tel99-analyst/council",
                        role="quant", model="router-auto", mission="Exploration libre & conseil proactif G8",
                        started_at=started_iso, started_monotonic=t0,
                        deliverables=files_produced, lessons_learned=lessons_learned,
                    )
                    snap_open = dict(authorized_snapshot or {})
                    snap_open["enable_open_curiosity"] = len(pending_all) < 5 and not refill_attempted
                    refill_attempted = refill_attempted or snap_open["enable_open_curiosity"]
                    if selected:
                        snap_open["scheduled_queue_id"] = selected["id"]
                    try:
                        pro = self.run_proactive_cycle(
                            authorized_snapshot=snap_open,
                            trigger=trigger,
                            model_call=model_call,
                            probe_engines=probe_engines,
                            allow_multiple_per_day=True,
                        )
                    except Exception as exc:
                        if _is_critical_session_error(exc):
                            raise
                        err_txt = f"{type(exc).__name__}: {str(exc)[:180]}"
                        head_np = selected
                        if head_np:
                            session_blocked_ids.add(str(head_np["id"]))
                            cycles_np = self._mark_queue_item_status(
                                str(head_np["id"]), "BLOCKED", increment_repairs=True, last_error=err_txt
                            )
                            if cycles_np >= 2:
                                self._mark_queue_item_status(str(head_np["id"]), "BLOCKED_SKIPPED", last_error=err_txt)
                        _record_recoverable_mission_error(
                            mission_id=str((head_np or {}).get("id") or "proactivity-curiosity"),
                            category="ENGINE_ERROR",
                            context_summary="run_proactive_cycle",
                            err_msg=err_txt,
                        )
                        _notify_owner_local(
                            self.state_root,
                            kind="problem",
                            title="Initiative proactive isolée après erreur",
                            message=err_txt[:160],
                            urgency="normal",
                        )
                        _record_action({"mode": "proactivity_curiosity", "ok": False, "error": err_txt})
                        consecutive_failures += 1
                        did_work = True
                        continue
                    if pro.get("status") in {"DONE", "PARTIAL", "PROPOSAL"}:
                        _record_action({
                            "mode": "proactivity_curiosity",
                            "ok": pro.get("ok"),
                            "brief_id": pro.get("brief_id"),
                            "title": pro.get("title"),
                        })
                        if pro.get("deliverable_rel_path"):
                            files_produced.append(str(pro["deliverable_rel_path"]))
                        if not pro.get("reconciled"):
                            _notify_owner_local(
                                self.state_root,
                                kind="opportunity_brief",
                                title=str(pro.get("title") or "Nouveau brief proactif"),
                                message=f"Livrable prêt : {pro.get('deliverable_rel_path') or pro.get('brief_id')}",
                            )
                        consecutive_failures = 0 if pro.get("ok") else (consecutive_failures + 1)
                        did_work = True
                        continue

                # 3. Transform queued project_build goals into tested & documented projects (max 2 repair cycles, strict bwrap)
                if pending_proj is not None and build_queued_projects:
                    from scripts.agents.automation import autonomous_project_runner as runner
                    mid = str(pending_proj["id"])
                    _begin_action("project_build", pending_proj)
                    pdir = self.state_root / "projects" / mid
                    _update_live_status(
                        self.state_root, active=True, status="RUNNING", agent="tel99-coordination/team",
                        role="coordination", model="router-auto",
                        mission=f"Construction projet autonome : {pending_proj.get('title')}",
                        started_at=started_iso, started_monotonic=t0,
                        deliverables=files_produced, lessons_learned=lessons_learned,
                    )
                    use_bwrap = (not runner.check_docker_sandbox_ready()[0]) and runner.check_bwrap_sandbox_ready()[0]
                    proj_err_txt = ""
                    try:
                        with runner.project_bwrap_backend(use_bwrap):
                            res_proj = runner.run_autonomous_project(
                                goal_text=str(pending_proj.get("objective") or pending_proj.get("title")),
                                project_dir=pdir,
                                resume_rejected=(pending_proj.get("status") == "BLOCKED"),
                                require_sandbox=True,
                                max_replan_rounds=2,
                                preserve_accepted=True,
                                repair_invalid_plan=True,
                                shared_memory_dir=self.memory_root,
                            )
                    except Exception as exc:
                        if _is_critical_session_error(exc):
                            raise
                        proj_err_txt = f"{type(exc).__name__}: {str(exc)[:200]}"
                        _record_recoverable_mission_error(
                            mission_id=mid,
                            category="PLANNING_ERROR" if "plan" in proj_err_txt.lower() or "cycle" in proj_err_txt.lower() else "ENGINE_ERROR",
                            context_summary=f"project_build:{mid}",
                            err_msg=proj_err_txt,
                        )
                        res_proj = {
                            "ok": False,
                            "status": "BLOCKED",
                            "missions_accepted": 0,
                            "missions_total": 0,
                            "deliverables": [],
                            "error": proj_err_txt,
                        }
                    cycles = 0
                    if res_proj.get("ok"):
                        self._mark_queue_item_status(mid, "DONE")
                        consecutive_failures = 0
                    else:
                        session_blocked_ids.add(mid)
                        err_reason = proj_err_txt or str(res_proj.get("error") or res_proj.get("reason") or "project_blocked")
                        cycles = self._mark_queue_item_status(
                            mid, "BLOCKED", increment_repairs=True, last_error=err_reason
                        )
                        if cycles >= 2 or res_proj.get("requires_plan_revision"):
                            self._mark_queue_item_status(mid, "BLOCKED_SKIPPED", last_error=err_reason)
                        if not proj_err_txt:
                            _record_recoverable_mission_error(
                                mission_id=mid,
                                category="VERIFICATION_ERROR",
                                context_summary=f"project_build:{mid}",
                                err_msg=err_reason,
                            )
                        consecutive_failures += 1
                    _record_action({
                        "mode": "project_build",
                        "ok": bool(res_proj.get("ok")),
                        "project": str(pdir),
                        **({"error": proj_err_txt} if proj_err_txt else {}),
                    })
                    if res_proj.get("ok"):
                        files_produced.extend(f"projects/{mid}/{d['file']}" for d in res_proj.get("deliverables") or []
                                              if d.get("file") and d.get("status") == "ACCEPTED")
                        lessons_learned.extend(res_proj.get("promoted_lesson_ids") or [])
                        for mission in (res_proj.get("missions") or {}).values():
                            measured = mission.get("accepted_decode_seconds")
                            if type(measured) in (float, int) and math.isfinite(measured) and measured >= 0:
                                accepted_decode_times.append(measured)
                        errors_repaired += sum(bool(m.get("repaired")) for m in (res_proj.get("missions") or {}).values()
                                               if m.get("status") == "ACCEPTED")
                    _notify_owner_local(
                        self.state_root,
                        kind="project_completed" if res_proj.get("ok") else "project_blocked",
                        title=f"Projet {mid} : {'LIVRÉ' if res_proj.get('ok') else 'BLOQUÉ'}",
                        message=(
                            f"Dossier : {pdir} ({res_proj.get('missions_accepted')}/{res_proj.get('missions_total')})"
                            + (f" — {proj_err_txt[:90]}" if proj_err_txt else "")
                        ),
                        urgency="normal" if res_proj.get("ok") else ("critical" if cycles >= 2 else "normal"),
                    )
                    did_work = True
                    continue

                # 4. Bounded Evolution cycle once per session (with real model_call when budget permits)
                if not any(a["mode"] == "evolution" for a in actions_log):
                    _begin_action("evolution")
                    _update_live_status(
                        self.state_root, active=True, status="RUNNING", agent="tel99-evolution",
                        role="evaluation", model="router-auto", mission="Cycle évolution réel (épreuve réservée + Champion-Challenger)",
                        started_at=started_iso, started_monotonic=t0,
                        deliverables=files_produced, lessons_learned=lessons_learned,
                    )
                    evo_model_call = model_call if (model_call is not None and (stop_at - time.monotonic()) >= 90.0) else None
                    try:
                        evo = self.run_evolution_cycle(
                            model_call=evo_model_call,
                            pinned_model_call=pinned_model_call,
                            probe_engines=probe_engines,
                        )
                    except Exception as exc:
                        if _is_critical_session_error(exc):
                            raise
                        err_txt = f"{type(exc).__name__}: {str(exc)[:180]}"
                        _record_recoverable_mission_error(
                            mission_id="evolution-cycle",
                            category="ENGINE_ERROR",
                            context_summary="run_evolution_cycle",
                            err_msg=err_txt,
                        )
                        _record_action({"mode": "evolution", "ok": False, "comparable_pair": False, "transport_errors": 1, "error": err_txt})
                        consecutive_failures += 1
                        did_work = True
                        continue
                    real_lrn = evo.get("real_learning_verified") or {}
                    res_ev = real_lrn.get("reserved_eval") or {}
                    evo_comp = bool(res_ev.get("comparable_pair"))
                    _record_action({
                        "mode": "evolution",
                        "ok": evo.get("ok"),
                        "smoke_ok": evo.get("smoke_ok"),
                        "learning_verified": bool(evo.get("learning_verified")),
                        "real_learning_counted": bool(real_lrn.get("counted_as_learning")),
                        "comparable_pair": evo_comp,
                        "transport_errors": int(res_ev.get("transport_errors") or 0),
                        "role": res_ev.get("role") if evo_comp else None,
                        "attempted_role": res_ev.get("role"),
                        "family": res_ev.get("family"),
                        "observed_gain": bool(res_ev.get("observed_gain")),
                        "regression": bool(res_ev.get("regression")),
                    })
                    files_produced.append("learning/evolution_report.json")
                    if res_ev.get("deliverable_rel_path"):
                        files_produced.append(str(res_ev["deliverable_rel_path"]))
                    consecutive_failures = 0 if evo.get("ok") else (consecutive_failures + 1)
                    did_work = True
                    continue

                # 5. Exploit remaining availability instead of going idle when backlog is empty or temporarily blocked:
                # pivot to additional bounded pedagogical learning (12-role rotation / due retention) or offline capitalization.
                if not did_work:
                    rem_after_s = max(0.0, stop_at - time.monotonic())
                    if model_call is not None and rem_after_s >= 120.0 and reserved_eval_slots_done < 3:
                        reserved_eval_slots_done += 1
                        _begin_action("learning_reserved_eval")
                        _update_live_status(
                            self.state_root, active=True, status="RUNNING", agent="tel99-academy/12-roles",
                            role="evaluation", model="router-auto",
                            mission="Bascule cognitive (boucle pédagogique / rotation 12 rôles sur disponibilité)",
                            started_at=started_iso, started_monotonic=t0,
                            deliverables=files_produced, lessons_learned=lessons_learned,
                        )
                        try:
                            res_extra = self._run_due_retention_check(
                                model_call=model_call, pinned_model_call=pinned_model_call,
                            )
                            if res_extra is None:
                                res_extra = self.run_pedagogical_learning_cycle(
                                    model_call=model_call,
                                    pinned_model_call=pinned_model_call,
                                    critic_model_call=effective_critic_call,
                                    adaptive=academy_v3_adaptive,
                                    run_due_retention=False,
                                )
                        except Exception as exc:
                            if _is_critical_session_error(exc):
                                raise
                            err_txt = f"{type(exc).__name__}: {str(exc)[:180]}"
                            _record_action({
                                "mode": "learning_reserved_eval",
                                "academy_v3": bool(academy_v3_adaptive),
                                "ok": False,
                                "comparable_pair": False, "transport_errors": 1, "error": err_txt,
                            })
                            consecutive_failures += 1
                            did_work = True
                            continue
                        is_comp_ex = bool(res_extra.get("comparable_pair"))
                        ped_ex = res_extra.get("pedagogical_cycle") if isinstance(res_extra.get("pedagogical_cycle"), dict) else {}
                        _record_action({
                            "mode": "learning_reserved_eval",
                            "academy_v3": bool(academy_v3_adaptive),
                            "ok": bool(res_extra.get("ok")),
                            "role": res_extra.get("role") if is_comp_ex else None,
                            "attempted_role": res_extra.get("role"),
                            "family": res_extra.get("family"),
                            "difficulty_level": ped_ex.get("difficulty_level") or res_extra.get("difficulty_level"),
                            "selection_reason": ped_ex.get("selection_reason") or res_extra.get("selection_reason"),
                            "model_diversity_achieved": bool(ped_ex.get("model_diversity_achieved")),
                            "cognitive_context_used": ped_ex.get("cognitive_context_used"),
                            "case_id": res_extra.get("case_id"),
                            "paired_model": bool(res_extra.get("paired_model")),
                            "comparable_pair": is_comp_ex,
                            "transport_errors": int(res_extra.get("transport_errors") or 0),
                            "already_competent": bool(res_extra.get("already_competent")),
                            "observed_gain": bool(res_extra.get("observed_gain")),
                            "regression": bool(res_extra.get("regression")),
                            "acquisition_verified": bool(res_extra.get("acquisition_verified")),
                            "retention_scheduled": [x.get("horizon") for x in (res_extra.get("retention_scheduled") or [])],
                        })
                        if res_extra.get("deliverable_rel_path"):
                            files_produced.append(str(res_extra["deliverable_rel_path"]))
                        if res_extra.get("promoted_memory_id"):
                            lessons_learned.append(str(res_extra["promoted_memory_id"]))
                        consecutive_failures = 0 if is_comp_ex else (consecutive_failures + 1)
                        did_work = True
                        continue
                    if not capitalization_done:
                        capitalization_done = True
                        _begin_action("local_capitalization")
                        cap_rep = self.run_local_capitalization()
                        _record_action({
                            "mode": "local_capitalization",
                            "ok": bool(cap_rep.get("ok")),
                            "failures_analyzed": cap_rep.get("failures_analyzed"),
                            "comparable_reserved_pairs": cap_rep.get("comparable_reserved_pairs"),
                            "retention_due_now": (cap_rep.get("retention") or {}).get("due_now"),
                        })
                        if cap_rep.get("deliverable_rel_path"):
                            files_produced.append(str(cap_rep["deliverable_rel_path"]))
                        consecutive_failures = 0
                        did_work = True
                        continue
                    stop_reason = "no_more_useful_tasks"
                    break
            else:
                stop_reason = "initiative_budget_reached"
            in_flight = None
            if actions_log and local_deterministic_tools.bounded_timeout(10.0) >= 10.0:
                try:
                    from scripts.agents.automation import refresh_passports
                    refresh_passports.refresh_linux_passports(self.state_root)
                except (OSError, ValueError):
                    pass
        except local_deterministic_tools.SessionDeadlineReached:
            stop_reason = "time_budget_exhausted"
        except local_deterministic_tools.SessionYielded as exc:
            stop_reason = str(exc)
        except KeyboardInterrupt:
            stop_reason = sig_flag[-1] if sig_flag else ("stopped_by_owner" if self.stop_flag.exists() else "interrupted_recoverable")
        except Exception as exc:
            is_crit = _is_critical_session_error(exc)
            stop_reason = f"{'critical_stop' if is_crit else 'error_recoverable'}:{type(exc).__name__}"
            _notify_owner_local(
                self.state_root,
                kind="problem",
                title="Arrêt critique session autonome" if is_crit else "Incident session autonome (repris possible)",
                message=f"{type(exc).__name__}: {str(exc)[:160]}",
                urgency="critical",
            )
        finally:
            budget_context.__exit__(None, None, None)
            try:
                if old_sigterm is not None:
                    signal.signal(signal.SIGTERM, old_sigterm)
                if old_sigint is not None:
                    signal.signal(signal.SIGINT, old_sigint)
            except (ValueError, OSError):
                pass
            _checkpoint()
            summary = _write_summary(stop_reason)
            _update_live_status(
                self.state_root,
                active=False,
                status="IDLE" if summary["ok"] else "INTERRUPTED",
                blocked_reason=None if summary["ok"] else stop_reason,
                deliverables=summary["files_produced"],
                lessons_learned=summary["lessons_learned"],
            )
            if actions_log:
                _notify_owner_local(
                    self.state_root,
                    kind="morning_brief",
                    title="Bilan session autonome TEL99",
                    message=f"{len(actions_log)} action(s), {len(files_produced)} livrable(s), arrêt={stop_reason}",
                )
        return summary


def _verify_callable_contract(
    code: str,
    func_name: str,
    valid_cases: list[tuple[Any, Any]],
    invalid_inputs: list[Any],
) -> tuple[bool, str]:
    gate = local_deterministic_tools.deterministic_security_gate(code, kind="python")
    if not gate.get("ok"):
        return False, f"security_gate_failed:{gate.get('violations')}"
    ns: dict[str, Any] = {}
    try:
        exec(compile(code, f"<{func_name}>", "exec"), ns)
    except Exception as exc:
        return False, f"exec_error:{type(exc).__name__}"
    fn = ns.get(func_name)
    if not callable(fn):
        return False, f"missing_{func_name}"
    for inp, exp in valid_cases:
        try:
            got = fn(inp)
            if got != exp:
                return False, f"wrong_val:{inp!r}->{got!r}"
        except Exception as exc:
            return False, f"raised_valid:{inp!r}:{type(exc).__name__}"
    for bad in invalid_inputs:
        try:
            fn(bad)
            return False, f"accepted_invalid:{bad!r}"
        except (ValueError, TypeError):
            pass
        except Exception as exc:
            return False, f"wrong_exc:{bad!r}:{type(exc).__name__}"
    return True, "ok"


def _recent_practice_remediation(history_path, *, role, family):
    """Use only the last independently reviewed outcome for this exact slot.

    Static instructions avoid copying historical model prose or reserved answers.
    Infrastructure/model-routing failures are not intellectual deficiencies.
    """
    axes = {
        "contract": "Reformule les contraintes, types, bornes et sorties exactes; vérifie chaque exigence avec un cas limite.",
        "reasoning": "Décompose le raisonnement, vérifie chaque étape par un contre-exemple et refais le calcul indépendamment.",
        "context": "Distingue les faits disponibles des hypothèses et identifie les données manquantes avant de conclure.",
    }
    last = None
    try:
        with history_path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or row.get("role") != role or row.get("family") != family:
                    continue
                producer, critic = row.get("producer_family"), row.get("critic_family")
                if (row.get("model_diversity_achieved") is not True
                        or not isinstance(producer, str) or not producer
                        or not isinstance(critic, str) or not critic or producer == critic):
                    continue
                if row.get("practice_review_status") in ("pass", "revise"):
                    last = row
    except OSError:
        return ""
    if not last or last["practice_review_status"] != "revise":
        return ""
    axis = last.get("causal_diagnosis")
    return axes.get(axis, "") if isinstance(axis, str) else ""


def _select_practice_item(items, history_path, *, role, family, offset):
    """Reuse the existing practice bank, avoiding recently overused items.

    Count attempts, not successes: a failed exercise must not monopolize
    the role. The independent reserved transfer remains unchanged.
    """
    from collections import Counter, deque

    items = list(dict.fromkeys(items))
    if not items:
        raise ValueError("Empty practice bank")
    recent = deque(maxlen=32)
    try:
        with history_path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("role") == role and row.get("family") == family:
                    recent.append(row.get("practice_prompt_sha256"))
    except OSError:
        pass
    counts = Counter(value for value in recent if isinstance(value, str))
    hashes = [hashlib.sha256(item.encode("utf-8")).hexdigest() for item in items]
    last = recent[-1] if recent else None
    return min(
        enumerate(items),
        key=lambda pair: (
            counts[hashes[pair[0]]],
            hashes[pair[0]] == last,
            (pair[0] - offset) % len(items),
        ),
    )[1]


class _OllamaReply(str):
    def __new__(cls, text: str, model: str, *, request_settings_sha256: str | None = None):
        reply = super().__new__(cls, text)
        reply.model = model
        reply.request_settings_sha256 = request_settings_sha256
        return reply


_RESERVED_ARM_FIELDS = (
    "status", "ok", "model", "failed_checks", "seconds", "response_sha256",
    "prompt_sha256", "request_settings_sha256", "confidence",
)


def _reserved_request_parity(control: dict[str, Any], assisted: dict[str, Any]) -> str:
    a = control.get("request_settings_sha256")
    b = assisted.get("request_settings_sha256")
    if a is None and b is None:
        return "unattested"
    if isinstance(a, str) and a == b and re.fullmatch(r"[a-f0-9]{64}", a):
        return "matched"
    return "mismatched"


def _recall_verified_methods(prompt: str, *, state_root: Path | None = None, max_chars: int = 800) -> str:
    """Recall top relevant verified general cognitive methods from shared MemoryStore via HybridMemoryIndex (zero answer leakage)."""
    low = (prompt or "").lower()
    # Preserve pure A/B control arm integrity on BOTH RTX and non-RTX hosts (whether or not JSON header precedes 'Dossier XXXXXXX.')
    if "normalize_sample_rate" in low and "relevant verified procedure:" not in low:
        return ""
    if "dossier " in low[:260] and "procédure à appliquer :" not in low:
        return ""
    try:
        from scripts.agents.automation import context_engine
        from scripts.agents.intelligence.memory import COMMON_PROJECT
        mem_dir = (state_root or ide_coordination.default_coordination_state_root()) / "learning" / "memory"
        if not mem_dir.is_dir():
            return ""
        idx = context_engine.HybridMemoryIndex(mem_dir)
        hits = idx.search(COMMON_PROJECT, prompt, limit=4, verified_only=True, include_common=True)
        snippets: list[str] = []
        for h in hits:
            if h.get("kind") != "procedure" and "method" not in str(h.get("id") or ""):
                continue
            snippets.append(f"- {h['title']}: {h['body']}")
            if len(snippets) >= 2:
                break
        if not snippets:
            return ""
        out = ""
        for snippet in snippets:
            cand = (out + "\n" + snippet).strip()
            if len(cand) <= max_chars:
                out = cand
            elif not out:
                out = snippet[:max_chars]
        return out
    except Exception:
        return ""


def _ollama_model_call(
    role: str,
    prompt: str,
    *,
    model: str | None = None,
    force_no_think: bool = False,
    exclude_models: Sequence[str] = (),
    exclude_families: Sequence[str] = (),
    state_root: Path | None = None,
) -> str:
    from scripts.agents.automation import intellectual_evaluation, mentor_curriculum, provider_router

    station = os.environ.get("TEL99_STATION_RTX") == "1"
    chosen_model = model
    explicit = bool(chosen_model and chosen_model != "auto")
    low_p = prompt.lower()
    reserved_family = intellectual_evaluation.RESERVED_FAMILY.get()
    base_plan = ollama_native.plan_academy_inference_budget(
        prompt,
        model=str(chosen_model or "auto"),
        role=role,
        force_no_think=force_no_think,
        state_root=state_root,
        station_rtx=station,
    )
    if reserved_family is not None:
        is_json_discovery = reserved_family not in intellectual_evaluation.CODE_FAMILIES
        is_test_repair = reserved_family == "test_repair"
        explicit_code_req = reserved_family in intellectual_evaluation.CODE_FAMILIES
        is_code = explicit_code_req
        is_concise_council = False
        needs_deep_r1 = False
    else:
        is_json_discovery = bool(base_plan["critique"] or base_plan["reserved"] or base_plan["prompt_kind"] == "json_generic" or force_no_think)
        is_test_repair = bool(base_plan["test_repair"])
        explicit_code_req = bool(base_plan["coding"])
        is_code = (not is_json_discovery) and (not base_plan["practice"]) and (
            explicit_code_req or (mentor_curriculum.is_code_objective(prompt, role) and "en français" not in low_p)
        )
        is_concise_council = bool(base_plan["prompt_kind"] == "concise_council") and (not is_json_discovery)
        needs_deep_r1 = (
            (not is_json_discovery)
            and (not is_concise_council)
            and role in ("tel99-security", "security", "tel99-evaluation", "evaluation")
            and any(tok in low_p for tok in ("vulnérab", "exploit", "injection", "audit sécurité", "confidenti", "trading", "backtest"))
        )
    base_excl = list(exclude_models)
    if not explicit and not station and not needs_deep_r1 and "deepseek-r1:14b" not in base_excl:
        base_excl.append("deepseek-r1:14b")
    if not explicit:
        route_kwargs: dict[str, Any] = {"exclude": tuple(base_excl)}
        if exclude_families:
            route_kwargs["exclude_families"] = tuple(exclude_families)
        try:
            chosen_model, _ = provider_router.resolve_local_model_for_role(role, **route_kwargs)
        except TypeError:
            chosen_model, _ = provider_router.resolve_local_model_for_role(role, exclude=tuple(base_excl))
        if not station:
            # Legacy laptop CPU-only safety override (never applied on RTX 5060 Ti station)
            cpu_only = str(os.environ.get("TEL99_OLLAMA_NUM_GPU", "")).strip() == "0"
            if is_json_discovery and chosen_model in ("nemotron-3.5-bolt:e4b", "mimo-v2.6:9b-q4_K_M"):
                chosen_model = "ministral-3:8b"
            elif (is_code or cpu_only) and chosen_model in ("nemotron-3.5-bolt:e4b", "mimo-v2.6:9b-q4_K_M"):
                chosen_model = "ministral-3:8b"
    # STATION_RTX_JSON_SCHEMA
    reserved = bool(
        (reserved_family is not None and is_json_discovery and station)
        or (station and base_plan["reserved"] and base_plan["has_dossier_prefix"])
    )

    # Never inject implicit MemoryStore recall during any reserved A/B or autonomous retention trial!
    method_hint = (
        _recall_verified_methods(prompt, state_root=state_root)
        if (reserved_family is None and not reserved and (is_json_discovery or is_code) and "Procédure à appliquer :" not in prompt)
        else ""
    )
    if is_json_discovery:
        sys_msg = (
            f"Tu es {role}, agent TEL99 autonome. "
            "Réponds STRICTEMENT en JSON RFC 8259 valide (true/false en minuscules), sans prose ni bloc markdown ni fuite de secret."
        )
        if method_hint:
            sys_msg += "\nMéthodes générales vérifiées :\n" + method_hint
    elif is_code:
        sys_msg = f"You are {role}, a strict Python engineer. Return only clean, complete, executable Python code."
        if method_hint:
            sys_msg += "\nVerified engineering methods:\n" + method_hint
    elif is_concise_council:
        sys_msg = (
            f"Tu es {role}, agent TEL99 autonome en lecture seule. "
            "Réponds directement de façon factuelle et synthétique en français, sans code Python non sollicité ni fuite de secret. "
            "Termine par une ligne contenant uniquement FIN_CONTRIBUTION."
        )
    else:
        sys_msg = (
            f"Tu es {role}, agent TEL99 autonome en lecture seule. "
            "Réponds de façon factuelle, structurée et concise (<= 22 lignes) dans la langue demandée, sans code Python non sollicité ni fuite de secret."
        )

    candidates = [chosen_model]
    if not explicit and reserved_family is None:
        fb_excl = [chosen_model, *base_excl]
        fb_model, _ = provider_router.resolve_local_model_for_role(role, exclude=tuple(fb_excl))
        if fb_model and fb_model not in candidates:
            candidates.append(fb_model)

    last_exc: Exception | None = None
    for cand in candidates:
        cand_plan = ollama_native.plan_academy_inference_budget(
            prompt,
            model=str(cand),
            role=role,
            force_no_think=force_no_think,
            state_root=state_root,
            station_rtx=station,
        )
        # Preserve mentor_curriculum code classification on non-RTX when prompt lacks explicit "Return only..." marker
        if not station and is_code and (reserved_family is not None or not cand_plan["coding"]):
            cand_profile = "large_module" if any(tag in str(cand) for tag in ("12b", "14b")) else "module"
            cand_budget = ollama_native.compute_adaptive_budget(
                str(cand),
                task_profile=cand_profile,
                estimated_lines=95 if cand_profile == "module" else 140,
                state_root=state_root,
                station_rtx=False,
            )
            cand_max_tok = 2048 if cand_profile == "module" else cand_budget["max_tokens"]
            cand_timeout = cand_budget["timeout"]
            cand_num_ctx = cand_budget["num_ctx"]
            cand_num_thread = cand_budget["num_thread"]
        else:
            cand_profile = (
                "academy_test_repair" if (station and is_test_repair)
                else ("agent_text" if (reserved_family is not None and is_json_discovery) else cand_plan["task_profile"])
            )
            cand_max_tok = cand_plan["max_tokens"]
            cand_timeout = cand_plan["timeout"]
            cand_num_ctx = cand_plan["num_ctx"]
            cand_num_thread = cand_plan["num_thread"]
        is_deep_prompt = (not is_code) and (not is_json_discovery) and (not is_concise_council) and (needs_deep_r1 or "diagnostic" in low_p)
        cand_think: bool | str | None = cand_plan["think"] if station else (None if is_deep_prompt else False)
        resp_fmt = (
            ollama_native.ACADEMY_RESERVED_SCHEMA
            if (reserved and is_json_discovery)
            else (
                cand_plan["response_format"]
                if (reserved_family is None and station and cand_plan["critique"])
                else ("json" if is_json_discovery else None)
            )
        )
        try:
            provider = ollama_native.OllamaNativeProvider(
                model=cand,
                max_tokens=cand_max_tok,
                timeout=cand_timeout,
                num_ctx=cand_num_ctx,
                num_thread=cand_num_thread,
                keep_alive=ollama_native.default_keep_alive(str(cand), station_rtx=station),
                task_profile=cand_profile,
                priority="background",
                think=cand_think,
                coordination_state_root=state_root,
            )
            out = str(provider.complete(
                system=sys_msg,
                prompt=prompt,
                response_format=resp_fmt,
            ) or "")
            meta = dict(provider.last_metadata or {})
            if meta.get("thinking_incomplete") or meta.get("done_reason") in ("length", "incomplete_think") or not out.strip():
                raise RuntimeError(f"incomplete_or_truncated_reply:{meta.get('done_reason')}")
            if reserved_family is not None and meta.get("done_reason") != "stop":
                raise RuntimeError("reserved_reply_completion_unconfirmed")
            if is_concise_council:
                body, separator, terminal = out.rstrip().rpartition("\n")
                if not separator or terminal.strip() != "FIN_CONTRIBUTION" or not body.strip():
                    raise RuntimeError("incomplete_or_truncated_reply:missing_terminal_marker")
                out = body.rstrip()
            return _OllamaReply(
                out,
                cand,
                request_settings_sha256=(
                    (getattr(provider, "last_request_settings_sha256", None) or "")
                    if reserved_family is not None else None
                ),
            )
        except Exception as exc:
            if "thermal_headroom_unconfirmed" in str(exc) or "thermal_sensor_unavailable" in str(exc):
                raise
            last_exc = exc
            continue
    if last_exc is not None:
        raise last_exc
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TEL99 continuous learning (G5/G6) & proactive council (G8).")
    parser.add_argument("--state-root", type=Path, default=ide_coordination.default_coordination_state_root())
    parser.add_argument(
        "--action",
        choices=("status", "pause", "resume", "resume-guarded", "run-academy-live", "academy-dashboard", "run-g6-live", "run-proactive-live", "feedback", "queue-add", "queue-list", "run-evolution-live", "run-idle-auto", "run-session-live", "run-radar"),
        default="status",
    )
    parser.add_argument("--trigger", default="scheduled_idle")
    parser.add_argument("--daily-key", default=None)
    parser.add_argument("--brief-id", default="")
    parser.add_argument("--feedback", default="")
    parser.add_argument("--title", default="")
    parser.add_argument("--domain", default="general_projects")
    parser.add_argument("--objective", default="")
    parser.add_argument("--minutes", type=float, default=60)
    parser.add_argument("--max-initiatives", type=int, default=6)
    parser.add_argument("--radar-input", type=Path, help="Local reviewed JSON export from the authorized public-source collector.")
    parser.add_argument("--multi", action="store_true", help="Allow multiple distinct proactive initiatives in the same UTC day.")
    parser.add_argument("--open-curiosity", action="store_true", help="Enable LLM free curiosity discovery during proactive cycle.")
    parser.add_argument("--model", default="auto")
    parser.add_argument("--no-llm", action="store_true", help="Run proactive/evolution diagnostic without LLM synthesis.")
    parser.add_argument("--publish-g7", action="store_true", help="Automatically publish updated G7 status report.")
    args = parser.parse_args(argv)

    worker = ContinuousLearningWorker(args.state_root)
    if args.action in ("resume-guarded", "run-academy-live", "academy-dashboard"):
        from scripts.agents.automation import codex_academy
        if args.action == "academy-dashboard":
            report = codex_academy.dashboard(worker)
        elif args.action == "resume-guarded":
            report = codex_academy.resume_guarded(worker)
        else:
            if not math.isfinite(args.minutes) or not 0 < args.minutes <= 120:
                parser.error("--minutes must be within (0, 120]")
            try:
                batch_turns = int(os.environ.get("TEL99_ACADEMY_BATCH_TURNS", "1"))
            except ValueError:
                parser.error("TEL99_ACADEMY_BATCH_TURNS must be 1..4")
            if not 1 <= batch_turns <= 4:
                parser.error("TEL99_ACADEMY_BATCH_TURNS must be 1..4")
            try:
                with local_deterministic_tools.session_deadline(
                    time.monotonic() + args.minutes * 60, enforce_wall_clock=True,
                ):
                    report = codex_academy.run_session(worker, max_turns=batch_turns)
            except (local_deterministic_tools.SessionDeadlineReached,
                    local_deterministic_tools.SessionYielded):
                report = {"ok": True, "status": "yielded_or_deadline"}
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0 if report.get("ok") else 1
    if args.action == "queue-add":
        print(json.dumps(worker.enqueue_mission(args.title, domain=args.domain, objective=args.objective), indent=2, ensure_ascii=False))
        return 0
    if args.action == "queue-list":
        print(json.dumps(worker.list_mission_queue(), indent=2, ensure_ascii=False))
        return 0
    if args.action == "pause":
        print(json.dumps(worker.pause(), indent=2, ensure_ascii=False))
        return 0
    if args.action == "resume":
        print(json.dumps(worker.resume(), indent=2, ensure_ascii=False))
        return 0
    if args.action == "feedback":
        print(json.dumps(worker.record_brief_feedback(args.brief_id, args.feedback), indent=2, ensure_ascii=False))
        return 0
    if args.action == "run-g6-live":
        res = worker.run_verified_g6_chain(
            model_call=lambda role, prompt: _ollama_model_call(role, prompt, model=args.model),
            probe_engines=True,
            diagnostic_if_clean=True,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    if args.action == "run-evolution-live":
        res = worker.run_evolution_cycle(
            model_call=None if args.no_llm else (lambda role, prompt: _ollama_model_call(role, prompt, model=args.model)),
            probe_engines=True,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    if args.action == "run-idle-auto":
        from scripts.agents.automation import publish_status_report as psr
        snap = psr.build_status_report(state_root=args.state_root, probe_live=True)
        res = worker.run_idle_cycle(
            authorized_snapshot=snap,
            trigger=args.trigger,
            model_call=None if args.no_llm else (lambda role, prompt: _ollama_model_call(role, prompt, model=args.model)),
            probe_engines=True,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    if args.action == "run-radar":
        with local_deterministic_tools.session_deadline(time.monotonic() + 40, enforce_wall_clock=True):
            result = technology_watch.run_daily(
                worker.learning_dir, day=datetime.now(timezone.utc).date(), source=args.radar_input,
                collector=technology_watch.collect_release_batch, notify=worker._notify_radar,
            )
            if result.get("ok"):
                technology_watch.export_benchmark_candidates(worker.state_root)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    if args.action == "run-session-live":
        from scripts.agents.automation import publish_status_report as psr

        if not math.isfinite(args.minutes) or not 0 < args.minutes <= 120:
            parser.error("--minutes must be within (0, 120]")
        deadline = time.monotonic() + args.minutes * 60.0
        service_deadline = os.environ.get("TEL99_SESSION_DEADLINE_MONOTONIC")
        if service_deadline is not None:
            external_limit = float(service_deadline)
            if not math.isfinite(external_limit):
                parser.error("invalid TEL99_SESSION_DEADLINE_MONOTONIC")
            deadline = min(deadline, external_limit)
        try:
            with local_deterministic_tools.session_deadline(deadline, enforce_wall_clock=True):
                local_deterministic_tools.bounded_timeout(1.0)
                snap = psr.build_status_report(state_root=args.state_root, probe_live=not args.no_llm)
        except local_deterministic_tools.SessionDeadlineReached:
            print(json.dumps({"ok": True, "stop_reason": "time_budget_exhausted_during_preflight"}))
            return 0
        def _cli_pinned_call(role: str, prompt: str, **kw: Any) -> str:
            kw.setdefault("state_root", args.state_root)
            return _ollama_model_call(role, prompt, **kw)

        res = worker.run_autonomous_session(
            authorized_snapshot=snap,
            max_minutes=args.minutes,
            max_initiatives=args.max_initiatives,
            radar_source=args.radar_input,
            radar_collector=None if args.no_llm else technology_watch.collect_release_batch,
            stop_at=deadline,
            trigger=args.trigger,
            model_call=None if args.no_llm else (lambda role, prompt: _ollama_model_call(role, prompt, model=args.model, state_root=args.state_root)),
            pinned_model_call=None if args.no_llm else _cli_pinned_call,
            academy_v3_adaptive=True,
            probe_engines=not args.no_llm,
            build_queued_projects=not args.no_llm,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    if args.action == "run-proactive-live":
        from scripts.agents.automation import publish_status_report as psr
        snap = psr.build_status_report(state_root=args.state_root, probe_live=True)
        if args.open_curiosity:
            snap["enable_open_curiosity"] = True
        res = worker.run_proactive_cycle(
            authorized_snapshot=snap,
            trigger=args.trigger,
            daily_key=args.daily_key,
            model_call=None if args.no_llm else (lambda role, prompt: _ollama_model_call(role, prompt, model=args.model)),
            probe_engines=True,
            allow_multiple_per_day=bool(args.multi),
        )
        if args.publish_g7:
            try:
                updated_snap = psr.build_status_report(probe_live=True)
                res["g7_publish"] = psr.publish_status_to_branch(updated_snap, push=True)
            except Exception as exc:
                res["g7_publish"] = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    active_status_p = worker.learning_dir / "active_task_status.json"
    sess_p = worker.learning_dir / "session_summary.json"
    notif_p = worker.learning_dir / "notifications.jsonl"
    live_act = json.loads(active_status_p.read_text(encoding="utf-8")) if active_status_p.is_file() else {"active": False, "status": "IDLE"}
    latest_sess = json.loads(sess_p.read_text(encoding="utf-8")) if sess_p.is_file() else None
    recent_notifs: list[dict[str, Any]] = []
    if notif_p.is_file():
        for ln in notif_p.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]:
            if ln.strip():
                try:
                    recent_notifs.append(json.loads(ln))
                except ValueError:
                    pass
    print(json.dumps({
        "live_activity": live_act,
        "latest_session": latest_sess,
        "recent_notifications": recent_notifs,
        "learning": worker.load_state(),
        "proactive": worker.load_proactive_state(),
        "dynamic_queue": worker.list_mission_queue(),
    }, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
