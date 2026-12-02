"""Google AI Pro, Colab CLI, Hardware Profiles, and Gemini API (simulation-first) integration for TEL99.

Reuses TEL99's existing `provider_router.py` security gates (`validate_cloud_egress_safe`,
`scrubbed_env`, `CloudBudgetLedger`) and never creates a competing router.

Key safety invariants:
- Local-first & fail-closed: Ollama remains priority #1.
- Paid Gemini API generations are DISABLED by default (`allow_paid_api=False`).
- Google's EUR 5 project cap is NOT treated as a hard stop; local ledger + safety margin enforce limits.
- GPU/TPU Colab allocations are DISABLED by default until explicitly validated; 503 triggers cooldown.
- Colab CLI OAuth workaround (`OAUTHLIB_RELAX_TOKEN_SCOPE=1`) is scoped strictly to Colab subprocesses.
- Only mission-owned Colab sessions (`tel99-mission-*`) may ever be stopped; foreign sessions are untouched.
- API keys use OS keyring (`SecretService`) and fail closed if locked; never stored in plaintext.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any, Callable


# --------------------------------------------------------------------------- #
# Hardware profiles (CPU + GPU/TPU prepared, GPU/TPU disabled by default)
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class ColabHardwareProfile:
    name: str
    accelerator: str          # "cpu" | "gpu" | "tpu"
    variant: str              # e.g. "STANDARD", "HIGHMEM", "T4", "L4", "A100", "H100", "G4", "V5E1", "V6E1"
    cli_args: tuple[str, ...]
    ram_gb: float
    vram_gb: float
    rate_units_hr: float
    enabled: bool = False
    disabled_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "accelerator": self.accelerator,
            "variant": self.variant,
            "cli_args": list(self.cli_args),
            "ram_gb": self.ram_gb,
            "vram_gb": self.vram_gb,
            "rate_units_hr": self.rate_units_hr,
            "enabled": self.enabled,
            "disabled_reason": self.disabled_reason,
        }


COLAB_HARDWARE_PROFILES: dict[str, ColabHardwareProfile] = {
    "cpu-standard": ColabHardwareProfile(
        name="cpu-standard", accelerator="cpu", variant="STANDARD",
        cli_args=(), ram_gb=12.7, vram_gb=0.0, rate_units_hr=0.08, enabled=True,
    ),
    "cpu-highmem": ColabHardwareProfile(
        name="cpu-highmem", accelerator="cpu", variant="HIGHMEM",
        cli_args=("--high-mem",), ram_gb=51.0, vram_gb=0.0, rate_units_hr=0.16, enabled=True,
    ),
    "gpu-t4": ColabHardwareProfile(
        name="gpu-t4", accelerator="gpu", variant="T4",
        cli_args=("--gpu", "T4"), ram_gb=12.7, vram_gb=16.0, rate_units_hr=1.10,
        enabled=False, disabled_reason="GPU allocations disabled until validated",
    ),
    "gpu-l4": ColabHardwareProfile(
        name="gpu-l4", accelerator="gpu", variant="L4",
        cli_args=("--gpu", "L4"), ram_gb=53.0, vram_gb=24.0, rate_units_hr=2.40,
        enabled=False, disabled_reason="503 Service Unavailable observed; disabled until validated",
    ),
    "gpu-a100": ColabHardwareProfile(
        name="gpu-a100", accelerator="gpu", variant="A100",
        cli_args=("--gpu", "A100"), ram_gb=83.5, vram_gb=40.0, rate_units_hr=7.00,
        enabled=False, disabled_reason="503 Service Unavailable observed; disabled until validated",
    ),
    "gpu-h100": ColabHardwareProfile(
        name="gpu-h100", accelerator="gpu", variant="H100",
        cli_args=("--gpu", "H100"), ram_gb=167.0, vram_gb=80.0, rate_units_hr=12.00,
        enabled=False, disabled_reason="GPU allocations disabled until validated",
    ),
    "gpu-g4": ColabHardwareProfile(
        name="gpu-g4", accelerator="gpu", variant="G4",
        cli_args=("--gpu", "G4"), ram_gb=64.0, vram_gb=24.0, rate_units_hr=3.00,
        enabled=False, disabled_reason="503 Service Unavailable (G4 Blackwell); disabled until validated",
    ),
    "tpu-v5e1": ColabHardwareProfile(
        name="tpu-v5e1", accelerator="tpu", variant="V5E1",
        cli_args=("--tpu", "V5E1"), ram_gb=48.0, vram_gb=16.0, rate_units_hr=2.00,
        enabled=False, disabled_reason="TPU allocations disabled until validated",
    ),
    "tpu-v6e1": ColabHardwareProfile(
        name="tpu-v6e1", accelerator="tpu", variant="V6E1",
        cli_args=("--tpu", "V6E1"), ram_gb=64.0, vram_gb=32.0, rate_units_hr=3.50,
        enabled=False, disabled_reason="TPU allocations disabled until validated",
    ),
}


class AcceleratorCooldownStore:
    """Tracks 503 Service Unavailable cooldowns per hardware profile (no infinite retries)."""

    def __init__(self, path: Path | str | None = None):
        if path is None:
            from scripts.agents.automation import ide_coordination
            path = ide_coordination.default_coordination_state_root() / "colab_503_cooldowns.json"
        self.path = Path(path)

    def _load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"schema_version": 1, "profiles": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("profiles"), dict):
                return data
        except (OSError, ValueError):
            pass
        return {"schema_version": 1, "profiles": {}}

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.parent / f"{self.path.name}.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def record_503(self, profile_name: str, *, cooldown_seconds: float = 1800.0, reason: str = "503 Service Unavailable") -> dict[str, Any]:
        data = self._load()
        now = time.time()
        entry = data["profiles"].get(profile_name, {"count_503": 0})
        entry["count_503"] = int(entry.get("count_503", 0)) + 1
        entry["cooldown_until_epoch"] = now + max(60.0, float(cooldown_seconds))
        entry["last_503_utc"] = datetime.now(timezone.utc).isoformat()
        entry["reason"] = str(reason)[:200]
        data["profiles"][profile_name] = entry
        self._save(data)
        return entry

    def is_in_cooldown(self, profile_name: str, *, now: float | None = None) -> tuple[bool, str | None]:
        data = self._load()
        entry = data["profiles"].get(profile_name)
        if not isinstance(entry, dict):
            return False, None
        until = float(entry.get("cooldown_until_epoch") or 0.0)
        cur = time.time() if now is None else float(now)
        if cur < until:
            rem = int(until - cur)
            return True, f"{profile_name} in 503 cooldown ({rem}s remaining): {entry.get('reason', '503')}"
        return False, None


def select_colab_hardware(
    *,
    required_ram_gb: float = 0.0,
    required_vram_gb: float = 0.0,
    needs_tpu: bool = False,
    allow_gpu: bool = False,
    allow_tpu: bool = False,
    preferred_profile: str | None = None,
    cooldown_store: AcceleratorCooldownStore | None = None,
    profiles: dict[str, ColabHardwareProfile] | None = None,
) -> dict[str, Any]:
    """Select an eligible Colab hardware profile based on real mission requirements."""
    catalog_profiles = profiles or COLAB_HARDWARE_PROFILES
    rejected: list[dict[str, str]] = []
    candidates: list[ColabHardwareProfile] = []

    ordered = (
        [catalog_profiles[preferred_profile]] if preferred_profile and preferred_profile in catalog_profiles else []
    ) + [p for k, p in catalog_profiles.items() if k != preferred_profile]

    for prof in ordered:
        if prof.accelerator == "gpu" and not allow_gpu:
            rejected.append({"profile": prof.name, "reason": "GPU allocations disabled (allow_gpu=False)"})
            continue
        if prof.accelerator == "tpu" and not allow_tpu:
            rejected.append({"profile": prof.name, "reason": "TPU allocations disabled (allow_tpu=False)"})
            continue
        if not prof.enabled:
            rejected.append({"profile": prof.name, "reason": prof.disabled_reason or "profile disabled"})
            continue
        if cooldown_store is not None:
            cooling, reason = cooldown_store.is_in_cooldown(prof.name)
            if cooling:
                rejected.append({"profile": prof.name, "reason": reason or "in 503 cooldown"})
                continue
        if prof.ram_gb < required_ram_gb:
            rejected.append({"profile": prof.name, "reason": f"RAM {prof.ram_gb}GB < {required_ram_gb}GB"})
            continue
        if prof.vram_gb < required_vram_gb:
            rejected.append({"profile": prof.name, "reason": f"VRAM {prof.vram_gb}GB < {required_vram_gb}GB"})
            continue
        if needs_tpu and prof.accelerator != "tpu":
            rejected.append({"profile": prof.name, "reason": "TPU required"})
            continue
        candidates.append(prof)

    if not candidates:
        return {"ok": False, "selected": None, "rejected": rejected}

    # Prefer lowest compute-unit burn rate among eligible profiles (unless preferred_profile matched)
    if preferred_profile and candidates[0].name == preferred_profile:
        chosen = candidates[0]
    else:
        chosen = sorted(candidates, key=lambda p: (p.rate_units_hr, p.ram_gb))[0]
    return {"ok": True, "selected": chosen.to_dict(), "rejected": rejected}


# --------------------------------------------------------------------------- #
# Colab CLI Provider (scoped OAuth workaround, session ownership, cleanup)
# --------------------------------------------------------------------------- #

COLAB_MIN_RESERVE_UNITS = 10.0
COLAB_SESSION_PREFIX = "tel99-mission-"


def resolve_colab_cli() -> str | None:
    candidate = Path.home() / ".local" / "bin" / "colab"
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    return shutil.which("colab")


def colab_subprocess_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return scrubbed env with temporary OAUTHLIB_RELAX_TOKEN_SCOPE=1 scoped ONLY to Colab CLI."""
    from scripts.agents.automation import provider_router
    env = provider_router.scrubbed_env(base_env)
    # Preserve DBus/XDG runtime vars needed by SecretService keyring
    src = os.environ if base_env is None else base_env
    for key in ("DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR"):
        if key in src and src[key]:
            env[key] = src[key]
    # Temporary documented OAuth scope relaxation workaround limited strictly to Colab CLI
    env["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"
    return env


def check_keyring_unlocked() -> tuple[bool, str]:
    """Verify OS keyring is accessible without falling back to plaintext storage."""
    try:
        import keyring
        kr = keyring.get_keyring()
        name = f"{type(kr).__module__}.{type(kr).__name__}"
        if "fail" in name.lower() or "null" in name.lower():
            return False, f"No usable OS keyring backend ({name})"
        # Probe read without exposing secrets
        kr.get_password("tel99-healthcheck", "probe")
        return True, name
    except Exception as exc:
        return False, f"Keyring locked or unavailable ({type(exc).__name__})"


def _parse_usage_output(text: str) -> dict[str, Any]:
    bal = None
    rate = None
    active = None
    m_bal = re.search(r"Current balance:\s*([0-9]+(?:\.[0-9]+)?)\s*compute units", text, re.I)
    if m_bal:
        bal = float(m_bal.group(1))
    m_rate = re.search(r"Usage rate:\s*([0-9]+(?:\.[0-9]+)?)/hr", text, re.I)
    if m_rate:
        rate = float(m_rate.group(1))
    m_act = re.search(r"Active assignments:\s*(\d+)", text, re.I)
    if m_act:
        active = int(m_act.group(1))
    return {"compute_units_balance": bal, "usage_rate_hr": rate, "active_assignments": active}


def _parse_sessions_output(text: str) -> list[dict[str, str]]:
    sessions: list[dict[str, str]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or "|" not in line:
            continue
        parts = [p.strip() for p in line.split("|")]
        sid = re.sub(r"^\[[^\]]+\]\s*", "", parts[0]).strip()
        if not sid:
            continue
        info: dict[str, str] = {"session_id": sid, "owned_by_tel99": str(sid.startswith(COLAB_SESSION_PREFIX))}
        for part in parts[1:]:
            if ":" in part:
                k, v = part.split(":", 1)
                info[k.strip().lower()] = v.strip()
        sessions.append(info)
    return sessions


def probe_colab(*, runner: Callable[..., subprocess.CompletedProcess] | None = None,
                keyring_check: Callable[[], tuple[bool, str]] | None = None) -> dict[str, Any]:
    """Read-only probe of Colab CLI availability, keyring auth, quota, and sessions."""
    from scripts.agents.automation import provider_router
    exe = resolve_colab_cli()
    if not exe:
        return {
            "provider": "colab",
            "installed": False,
            "available": False,
            "billing_class": provider_router.BILLING_NOT_INSTALLED,
            "quota_status": "NOT_INSTALLED",
            "models": [],
            "reason": "colab CLI not installed",
        }

    kr_ok, kr_info = (keyring_check or check_keyring_unlocked)()
    if not kr_ok:
        return {
            "provider": "colab",
            "installed": True,
            "available": False,
            "billing_class": provider_router.BILLING_UNVERIFIED,
            "quota_status": "KEYRING_LOCKED",
            "models": [],
            "reason": kr_info,
        }

    run_fn = runner or subprocess.run
    env = colab_subprocess_env()
    try:
        u_res = run_fn([exe, "usage"], capture_output=True, text=True, timeout=15, env=env)
        s_res = run_fn([exe, "sessions"], capture_output=True, text=True, timeout=15, env=env)
    except Exception as exc:
        return {
            "provider": "colab",
            "installed": True,
            "available": False,
            "billing_class": provider_router.BILLING_UNVERIFIED,
            "quota_status": "PROBE_ERROR",
            "models": [],
            "reason": f"colab probe failed: {type(exc).__name__}",
        }

    if u_res.returncode != 0:
        return {
            "provider": "colab",
            "installed": True,
            "available": False,
            "billing_class": provider_router.BILLING_UNVERIFIED,
            "quota_status": "AUTH_OR_QUOTA_ERROR",
            "models": [],
            "reason": (u_res.stderr or u_res.stdout or "colab usage failed").strip()[:200],
        }

    usage = _parse_usage_output(u_res.stdout or "")
    sessions = _parse_sessions_output(s_res.stdout or "") if s_res.returncode == 0 else []
    bal = usage.get("compute_units_balance")
    enough_units = bal is not None and bal >= COLAB_MIN_RESERVE_UNITS
    return {
        "provider": "colab",
        "installed": True,
        "available": bool(enough_units),
        "billing_class": provider_router.BILLING_SUBSCRIPTION_OPT_IN,
        "quota_status": "READY" if enough_units else "RESERVE_REACHED",
        "keyring": kr_info,
        "oauth_workaround": "OAUTHLIB_RELAX_TOKEN_SCOPE=1 (scoped to colab CLI)",
        "google_colab_ai_headless": False,
        "compute_units_balance": bal,
        "usage_rate_hr": usage.get("usage_rate_hr"),
        "active_assignments": usage.get("active_assignments"),
        "active_sessions": sessions,
        "hardware_profiles": {k: v.to_dict() for k, v in COLAB_HARDWARE_PROFILES.items()},
        "models": [
            {
                "id": "colab/cpu-python-sandbox",
                "served_model": "cpu-standard",
                "provider": "colab",
                "role_tier": "executor",
                "effort_tier": "medium",
                "quality_prior": 0.70,
                "latency_tier": "slow",
                "supports_tools": False,
                "context_tokens": 32_768,
                "confidential_ok": False,
            }
        ] if enough_units else [],
        "reason": None if enough_units else f"compute units below safety reserve ({COLAB_MIN_RESERVE_UNITS})",
    }


def should_route_to_colab(
    *,
    confidential: bool,
    local_available: bool,
    local_ram_gb: float,
    required_ram_gb: float = 0.0,
    estimated_duration_s: float = 60.0,
    colab_probe: dict[str, Any] | None = None,
) -> tuple[bool, str]:
    """Compare local hardware vs Colab CPU before deciding to offload."""
    if confidential:
        return False, "confidential tasks must stay on local Ollama"
    if not colab_probe or not colab_probe.get("available"):
        return False, "Colab unavailable or below compute-unit reserve; use local Ollama"
    if local_available and required_ram_gb <= local_ram_gb * 0.75:
        return False, "local machine has sufficient RAM; local-first policy keeps task on Ollama"
    if estimated_duration_s <= 10.0 and local_available:
        return False, "short task better served locally without VM spin-up latency"
    return True, "offload authorized: non-confidential compute exceeds local RAM headroom"


class ColabSessionTracker:
    """Tracks ONLY TEL99 mission-owned Colab sessions for guaranteed cleanup & reconciliation."""

    def __init__(self, path: Path | str | None = None):
        if path is None:
            from scripts.agents.automation import ide_coordination
            path = ide_coordination.default_coordination_state_root() / "colab_owned_sessions.json"
        self.path = Path(path)

    def _load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return {"schema_version": 1, "sessions": {}}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("sessions"), dict):
                return data
        except (OSError, ValueError):
            pass
        return {"schema_version": 1, "sessions": {}}

    def _save(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.parent / f"{self.path.name}.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def register(self, session_name: str, *, hardware_profile: str) -> None:
        if not session_name.startswith(COLAB_SESSION_PREFIX):
            raise ValueError(f"Refusing to track non-TEL99 session: {session_name!r}")
        data = self._load()
        data["sessions"][session_name] = {
            "hardware_profile": hardware_profile,
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "status": "ACTIVE",
        }
        self._save(data)

    def mark_stopped(self, session_name: str) -> None:
        data = self._load()
        if session_name in data["sessions"]:
            data["sessions"][session_name]["status"] = "STOPPED"
            data["sessions"][session_name]["stopped_utc"] = datetime.now(timezone.utc).isoformat()
            self._save(data)

    def active_owned_sessions(self) -> list[str]:
        data = self._load()
        return [
            k for k, v in data["sessions"].items()
            if isinstance(v, dict) and v.get("status") == "ACTIVE" and k.startswith(COLAB_SESSION_PREFIX)
        ]


def reconcile_colab_sessions(
    *,
    tracker: ColabSessionTracker | None = None,
    runner: Callable[..., subprocess.CompletedProcess] | None = None,
) -> dict[str, Any]:
    """Stop any orphaned TEL99-owned sessions without ever touching foreign sessions."""
    exe = resolve_colab_cli()
    tr = tracker or ColabSessionTracker()
    owned = tr.active_owned_sessions()
    if not exe or not owned:
        return {"reconciled": [], "skipped_foreign": True}
    run_fn = runner or subprocess.run
    env = colab_subprocess_env()
    stopped: list[str] = []
    errors: list[dict[str, str]] = []
    for sname in owned:
        res = run_fn([exe, "stop", "-s", sname], capture_output=True, text=True, timeout=20, env=env)
        if res.returncode == 0 or "not found" in (res.stderr or res.stdout or "").lower():
            tr.mark_stopped(sname)
            stopped.append(sname)
        else:
            errors.append({"session": sname, "error": (res.stderr or res.stdout or "stop failed")[:160]})
    return {"reconciled": stopped, "errors": errors, "skipped_foreign": True}


class ColabAdapter:
    """Authorized remote Python execution adapter via Colab CLI with guaranteed cleanup."""

    def __init__(
        self,
        *,
        hardware_profile: str = "cpu-standard",
        confidential: bool = True,
        allow_gpu: bool = False,
        allow_tpu: bool = False,
        tracker: ColabSessionTracker | None = None,
        cooldown_store: AcceleratorCooldownStore | None = None,
        runner: Callable[..., subprocess.CompletedProcess] | None = None,
        log_path: Path | str | None = None,
    ):
        self.confidential = confidential
        self.allow_gpu = allow_gpu
        self.allow_tpu = allow_tpu
        self.tracker = tracker or ColabSessionTracker()
        self.cooldown_store = cooldown_store or AcceleratorCooldownStore()
        self.runner = runner or subprocess.run
        if log_path is None:
            from scripts.agents.automation import ide_coordination
            log_path = ide_coordination.default_coordination_state_root() / "colab_runs.jsonl"
        self.log_path = Path(log_path)

        sel = select_colab_hardware(
            preferred_profile=hardware_profile,
            allow_gpu=allow_gpu,
            allow_tpu=allow_tpu,
            cooldown_store=self.cooldown_store,
        )
        if not sel["ok"]:
            raise PermissionError(f"Hardware profile {hardware_profile!r} not authorized: {sel['rejected']}")
        self.profile = COLAB_HARDWARE_PROFILES[sel["selected"]["name"]]

    def _log_run(self, record: dict[str, Any]) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")

    def run_python_mission(
        self,
        *,
        script_path: Path | str,
        input_files: dict[str, Path | str] | None = None,
        output_remote_path: str = "content/result.json",
        output_local_path: Path | str | None = None,
        timeout_s: float = 60.0,
    ) -> dict[str, Any]:
        from scripts.agents.automation import provider_router

        sp = Path(script_path)
        script_text = sp.read_text(encoding="utf-8")
        safe, reason = provider_router.validate_cloud_egress_safe("", script_text, confidential=self.confidential)
        if not safe:
            raise PermissionError(reason or "Colab egress blocked")

        if input_files:
            for _, lpath in input_files.items():
                txt = Path(lpath).read_text(encoding="utf-8", errors="ignore")
                ok_in, r_in = provider_router.validate_cloud_egress_safe("", txt, confidential=self.confidential)
                if not ok_in:
                    raise PermissionError(r_in or "Colab input file blocked")

        exe = resolve_colab_cli()
        if not exe:
            raise RuntimeError("Colab CLI not installed")

        env = colab_subprocess_env()
        session_name = f"{COLAB_SESSION_PREFIX}{os.getpid()}-{int(time.time())}"
        t0 = time.monotonic()
        outcome = "error"
        try:
            new_cmd = [exe, "new", "-s", session_name, *self.profile.cli_args]
            res_new = self.runner(new_cmd, capture_output=True, text=True, timeout=60, env=env)
            if res_new.returncode != 0:
                err_blob = (res_new.stderr or res_new.stdout or "").strip()
                if "503" in err_blob or "Service Unavailable" in err_blob:
                    self.cooldown_store.record_503(self.profile.name, reason=err_blob[:160])
                    raise RuntimeError(f"Colab 503 on {self.profile.name}; cooldown activated (no retry loop)")
                raise RuntimeError(f"Colab session creation failed: {err_blob[:160]}")

            self.tracker.register(session_name, hardware_profile=self.profile.name)

            for remote_rel, lpath in (input_files or {}).items():
                r_path = remote_rel if remote_rel.startswith("content/") else f"content/{remote_rel.lstrip('/')}"
                res_up = self.runner([exe, "upload", "-s", session_name, str(lpath), r_path], capture_output=True, text=True, timeout=30, env=env)
                if res_up.returncode != 0:
                    raise RuntimeError(f"Colab upload failed: {(res_up.stderr or res_up.stdout)[:160]}")

            res_ex = self.runner(
                [exe, "exec", "-s", session_name, "-f", str(sp), "--timeout", str(timeout_s)],
                capture_output=True, text=True, timeout=max(30, int(timeout_s) + 30), env=env,
            )
            if res_ex.returncode != 0:
                raise RuntimeError(f"Colab exec failed: {(res_ex.stderr or res_ex.stdout)[:200]}")

            downloaded_payload = None
            if output_local_path is not None:
                r_out = output_remote_path if output_remote_path.startswith("content/") else f"content/{output_remote_path.lstrip('/')}"
                res_dl = self.runner([exe, "download", "-s", session_name, r_out, str(output_local_path)], capture_output=True, text=True, timeout=30, env=env)
                if res_dl.returncode != 0:
                    raise RuntimeError(f"Colab download failed: {(res_dl.stderr or res_dl.stdout)[:160]}")
                downloaded_payload = Path(output_local_path).read_text(encoding="utf-8", errors="ignore")

            outcome = "ok"
            elapsed = round(time.monotonic() - t0, 3)
            est_units = round((elapsed / 3600.0) * self.profile.rate_units_hr, 6)
            return {
                "ok": True,
                "session": session_name,
                "hardware_profile": self.profile.name,
                "duration_seconds": elapsed,
                "estimated_compute_units": est_units,
                "stdout": res_ex.stdout,
                "downloaded_output": downloaded_payload,
            }
        finally:
            # Guaranteed cleanup ONLY for our mission-owned session
            if session_name in self.tracker.active_owned_sessions():
                self.runner([exe, "stop", "-s", session_name], capture_output=True, text=True, timeout=20, env=env)
                self.tracker.mark_stopped(session_name)
            elapsed = round(time.monotonic() - t0, 3)
            self._log_run({
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "session": session_name,
                "hardware_profile": self.profile.name,
                "duration_seconds": elapsed,
                "estimated_compute_units": round((elapsed / 3600.0) * self.profile.rate_units_hr, 6),
                "outcome": outcome,
            })


# --------------------------------------------------------------------------- #
# Gemini API (Keyring-only, simulation-first, paid generation DISABLED)
# --------------------------------------------------------------------------- #

GEMINI_KEYRING_SERVICE = "tel99-gemini-api"
GEMINI_KEYRING_ACCOUNT = "api_key"
GEMINI_LOCAL_EUR_HARD_CAP = 4.00  # Safety margin below Google's EUR 5 project cap (not a hard guarantee)

GEMINI_MODEL_CATALOG: dict[str, dict[str, Any]] = {
    "google/gemini-3.5-flash-lite": {
        "listed": True, "tested_colab_ui": True, "authorized_paid_api": False,
        "role_tier": "executor", "effort_tier": "low", "hard_only": False,
        "quality_prior": 0.78, "latency_tier": "fast", "context_tokens": 1_000_000,
        "est_eur_per_1k_tokens": 0.0002,
    },
    "google/gemini-3.6-flash": {
        "listed": True, "tested_colab_ui": True, "authorized_paid_api": False,
        "role_tier": "executor", "effort_tier": "medium", "hard_only": False,
        "quality_prior": 0.84, "latency_tier": "fast", "context_tokens": 1_000_000,
        "est_eur_per_1k_tokens": 0.0004,
    },
    "google/gemini-3.8-flash": {
        "listed": True, "tested_colab_ui": True, "authorized_paid_api": False,
        "role_tier": "executor", "effort_tier": "medium", "hard_only": False,
        "quality_prior": 0.86, "latency_tier": "fast", "context_tokens": 1_000_000,
        "est_eur_per_1k_tokens": 0.0005,
    },
    "google/gemini-3.1-pro-preview": {
        "listed": True, "tested_colab_ui": True, "authorized_paid_api": False,
        "role_tier": "hard_only", "effort_tier": "high", "hard_only": True,
        "quality_prior": 0.91, "latency_tier": "medium", "context_tokens": 1_000_000,
        "est_eur_per_1k_tokens": 0.0030,
    },
    "google/gemini-4-hydrogen": {
        "listed": True, "tested_colab_ui": False, "authorized_paid_api": False,
        "role_tier": "executor", "effort_tier": "medium", "hard_only": False,
        "quality_prior": 0.85, "latency_tier": "fast", "context_tokens": 128_000,
        "est_eur_per_1k_tokens": 0.0010,
    },
    "google/gemini-4-neon": {
        "listed": True, "tested_colab_ui": False, "authorized_paid_api": False,
        "role_tier": "hard_only", "effort_tier": "high", "hard_only": True,
        "quality_prior": 0.94, "latency_tier": "medium", "context_tokens": 128_000,
        "est_eur_per_1k_tokens": 0.0050,
    },
    "google/gemini-4-argon": {
        "listed": True, "tested_colab_ui": False, "authorized_paid_api": False,
        "role_tier": "executor", "effort_tier": "medium", "hard_only": False,
        "quality_prior": 0.84, "latency_tier": "fast", "context_tokens": 128_000,
        "est_eur_per_1k_tokens": 0.0010,
    },
    "google/gemini-4-carbon": {
        "listed": True, "tested_colab_ui": False, "authorized_paid_api": False,
        "role_tier": "executor", "effort_tier": "medium", "hard_only": False,
        "quality_prior": 0.83, "latency_tier": "fast", "context_tokens": 128_000,
        "est_eur_per_1k_tokens": 0.0008,
    },
    "google/gemma-4": {
        "listed": True, "tested_colab_ui": False, "authorized_paid_api": False,
        "role_tier": "executor", "effort_tier": "low", "hard_only": False,
        "quality_prior": 0.75, "latency_tier": "fast", "context_tokens": 128_000,
        "est_eur_per_1k_tokens": 0.0002,
    },
}


class GeminiKeyringError(RuntimeError):
    """Raised when OS keyring is locked or unavailable (fail-closed, no plaintext fallback)."""


class GeminiKeyringStore:
    """Securely stores/loads Gemini API key exclusively via OS keyring."""

    def __init__(self, keyring_mod: Any = None):
        self._keyring = keyring_mod

    def _backend(self):
        if self._keyring is not None:
            return self._keyring
        import keyring
        return keyring

    def get_key(self) -> str | None:
        try:
            kr = self._backend()
            backend_name = type(kr.get_keyring()).__name__.lower()
            if "fail" in backend_name or "null" in backend_name:
                raise GeminiKeyringError(f"Unlocked OS keyring required (got {backend_name}); refusing plaintext fallback")
            val = kr.get_password(GEMINI_KEYRING_SERVICE, GEMINI_KEYRING_ACCOUNT)
            return val.strip() if isinstance(val, str) and val.strip() else None
        except GeminiKeyringError:
            raise
        except Exception as exc:
            raise GeminiKeyringError(f"Keyring locked or inaccessible: {type(exc).__name__}") from exc

    def set_key(self, api_key: str) -> None:
        if not api_key or not api_key.strip():
            raise ValueError("Empty API key refused")
        try:
            kr = self._backend()
            backend_name = type(kr.get_keyring()).__name__.lower()
            if "fail" in backend_name or "null" in backend_name:
                raise GeminiKeyringError(f"Unlocked OS keyring required (got {backend_name}); refusing plaintext fallback")
            kr.set_password(GEMINI_KEYRING_SERVICE, GEMINI_KEYRING_ACCOUNT, api_key.strip())
        except GeminiKeyringError:
            raise
        except Exception as exc:
            raise GeminiKeyringError(f"Failed to store API key in keyring: {type(exc).__name__}") from exc


def probe_gemini_api(*, keyring_store: GeminiKeyringStore | None = None, allow_paid_api: bool = False) -> dict[str, Any]:
    """Read-only probe of Gemini API readiness (paid generations remain disabled by default)."""
    from scripts.agents.automation import provider_router
    store = keyring_store or GeminiKeyringStore()
    try:
        key_present = store.get_key() is not None
        kr_status = "KEYRING_READY" if key_present else "KEY_NOT_SET"
    except GeminiKeyringError as exc:
        return {
            "provider": "gemini_api",
            "installed": True,
            "available": False,
            "billing_class": provider_router.BILLING_PAID_API_DISABLED,
            "quota_status": "KEYRING_LOCKED",
            "models": [],
            "reason": str(exc),
        }

    models_out = []
    for mid, meta in GEMINI_MODEL_CATALOG.items():
        models_out.append({
            "id": mid,
            "served_model": mid.split("/", 1)[-1],
            "provider": "gemini_api",
            **meta,
            "confidential_ok": False,
        })

    return {
        "provider": "gemini_api",
        "installed": True,
        "available": False if not allow_paid_api else key_present,
        "billing_class": provider_router.BILLING_PAID_API_DISABLED,
        "quota_status": "SIMULATION_ONLY_PAID_DISABLED" if not allow_paid_api else kr_status,
        "local_eur_hard_cap": GEMINI_LOCAL_EUR_HARD_CAP,
        "key_in_keyring": key_present,
        "models": models_out,
        "reason": "Paid Gemini API generations disabled pending owner validation (simulation mode active)",
    }


class GeminiAPIAdapter:
    """Gemini API adapter with strict simulation-only guard, CloudBudgetLedger, and Ollama fallback."""

    def __init__(
        self,
        *,
        model: str = "google/gemini-3.5-flash-lite",
        confidential: bool = True,
        simulation_mode: bool = True,
        allow_paid_api: bool = False,
        max_tokens: int = 2048,
        local_eur_cap: float = GEMINI_LOCAL_EUR_HARD_CAP,
        budget_ledger: Any = None,
        keyring_store: GeminiKeyringStore | None = None,
        fallback_ollama_model: str | None = "gemma4:e4b-tel99-8k",
        simulated_responder: Callable[[str, str], str] | None = None,
    ):
        if model not in GEMINI_MODEL_CATALOG:
            raise PermissionError(f"Model {model!r} not in GEMINI_MODEL_CATALOG")
        meta = GEMINI_MODEL_CATALOG[model]
        if not simulation_mode and (not allow_paid_api or not meta["authorized_paid_api"]):
            raise PermissionError("Paid Gemini API generations are disabled until explicit owner validation")

        self.model = model
        self.meta = meta
        self.confidential = confidential
        self.simulation_mode = simulation_mode
        self.allow_paid_api = allow_paid_api
        self.max_tokens = min(int(max_tokens), 8192)
        self.local_eur_cap = float(local_eur_cap)
        self.keyring_store = keyring_store or GeminiKeyringStore()
        self.fallback_ollama_model = fallback_ollama_model
        self.simulated_responder = simulated_responder
        self.spent_eur = 0.0

        from scripts.agents.automation import provider_router
        self.budget_ledger = budget_ledger or provider_router.CloudBudgetLedger(
            budgets={"gemini_api": {"max_requests_per_day": 100, "max_tokens_per_day": 150_000}}
        )

    def estimate_cost_eur(self, tokens: int) -> float:
        return round((max(1, tokens) / 1000.0) * float(self.meta["est_eur_per_1k_tokens"]), 6)

    def chat(self, system: str, prompt: str, *, difficulty: str = "medium",
             force_error: str | None = None) -> dict[str, Any]:
        from scripts.agents.automation import provider_router

        safe, reason = provider_router.validate_cloud_egress_safe(system, prompt, confidential=self.confidential)
        if not safe:
            raise PermissionError(reason or "Gemini egress blocked")

        if self.meta.get("hard_only") and difficulty != "hard":
            raise PermissionError(f"Model {self.model!r} (hard_only) cannot be used for difficulty={difficulty!r}")

        est_tokens = provider_router.estimate_cloud_tokens(system, prompt, self.max_tokens)
        est_eur = self.estimate_cost_eur(est_tokens)
        if self.spent_eur + est_eur > self.local_eur_cap:
            return self._fallback_ollama(system, prompt, reason=f"local EUR hard cap ({self.local_eur_cap}) reached")

        ok_budget, b_reason = self.budget_ledger.can_call("gemini_api", estimated_tokens=est_tokens)
        if not ok_budget:
            return self._fallback_ollama(system, prompt, reason=b_reason or "CloudBudgetLedger limit reached")

        if force_error in ("503", "429", "network"):
            cooldown = 1800.0 if force_error == "503" else 60.0
            self.budget_ledger.record_rate_limit("gemini_api", retry_after_s=cooldown)
            return self._fallback_ollama(system, prompt, reason=f"Gemini {force_error} error; cooldown + Ollama fallback")

        if not self.simulation_mode:
            # Paid live calls remain strictly blocked unless explicitly unlocked
            raise PermissionError("Live paid Gemini API calls are disabled")

        # Controlled simulation mode (0 real spend)
        ok_res, res_reason, _ = self.budget_ledger.reserve_budget("gemini_api", estimated_tokens=est_tokens)
        if not ok_res:
            return self._fallback_ollama(system, prompt, reason=res_reason or "CloudBudgetLedger reserve refused")
        self.spent_eur = round(self.spent_eur + est_eur, 6)
        text = (
            self.simulated_responder(system, prompt)
            if self.simulated_responder
            else f"[SIMULATION:{self.model}] {prompt[:120]}"
        )
        return {
            "ok": True,
            "provider": "gemini_api",
            "model": self.model,
            "simulation": True,
            "estimated_tokens": est_tokens,
            "estimated_cost_eur": est_eur,
            "text": text,
        }

    def _fallback_ollama(self, system: str, prompt: str, *, reason: str) -> dict[str, Any]:
        from scripts.agents.automation import provider_router
        if not self.fallback_ollama_model:
            raise RuntimeError(reason)
        adapter = provider_router.OllamaAdapter(model=self.fallback_ollama_model)
        out = adapter.complete(system=system, prompt=prompt)
        return {
            "ok": True,
            "provider": "ollama",
            "model": self.fallback_ollama_model,
            "fallback_from": "gemini_api",
            "fallback_reason": reason,
            "text": out,
        }
