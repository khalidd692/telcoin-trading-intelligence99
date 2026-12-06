"""No-sudo thermal-guarded launcher for `tel99-proactive.service` (preserves NoNewPrivileges=yes).

Reads world-readable sysfs hwmon sensors (`k10temp` Tctl, `amdgpu` edge) and AC status
without calling `sudo` or modifying adaptive energy profiles/sudoers. Preserves:
- `NoNewPrivileges=yes` in systemd
- Thermal pre-launch and continuous watchdog guards (85C CPU / 80C GPU abort via SIGTERM)
- `profile.lock` coordination with `tel99-run`
- Ollama CAS lease (`TEL99_DISABLE_INFERENCE_LEASE` unset)
- Bubblewrap isolation (`TEL99_BWRAP_SANDBOX=1`)
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from typing import Callable

_REPO_ROOT = str(Path(__file__).resolve().parents[3])
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)


BASE_DIR = Path.home() / "TEL99-LINUX"
DEFAULT_STATE_ROOT = BASE_DIR / "state"
DEFAULT_LOG_PATH = BASE_DIR / "logs" / "router.log"
DEFAULT_LOCK_PATH = BASE_DIR / "profile.lock"
AC_ONLINE_PATH = Path("/sys/class/power_supply/ADP0/online")

CPU_WARN_C = 78.0
GPU_WARN_C = 73.0
CPU_MAX_C = 85.0
GPU_MAX_C = 80.0

BATTERY_CPU_MAX_C = 80.0
BATTERY_GPU_MAX_C = 75.0
BATTERY_READY_CPU_MAX_C = 68.0
BATTERY_READY_GPU_MAX_C = 62.0
BATTERY_MIN_START_PCT = 35
BATTERY_MIN_RUN_PCT = 25
BATTERY_MAX_SESSION_MINUTES = 20
BATTERY_MAX_INITIATIVES = 3

ADAPTIVE_READY_CPU_MAX_C = 74.0
ADAPTIVE_READY_GPU_MAX_C = 70.0
ADAPTIVE_MIN_FREE_RAM_MIB = 2800.0
ADAPTIVE_NORMAL_COOLDOWN_S = 180
ADAPTIVE_BACKOFF_SCHEDULE_S = (180, 300, 600, 900, 1800)
INACTIVITY_ALERT_NON_PRODUCTIVE_RUNS = 3
INACTIVITY_ALERT_IDLE_SECONDS = 7200

_RESOURCE_DEFER_PREFIXES = (
    "battery_",
    "ram_low_",
    "ram_guard_",
    "thermal_not_cooled",
    "ollama_lease_busy",
    "ollama_unreachable",
    "yielded_to_owner_priority",
    "yielded_to_active_inference_lease",
)


def read_hwmon_temp(driver: str, label: str, *, hwmon_root: Path = Path("/sys/class/hwmon")) -> float:
    for h in hwmon_root.glob("hwmon*"):
        name_p = h / "name"
        if not name_p.is_file() or name_p.read_text(encoding="utf-8", errors="ignore").strip() != driver:
            continue
        for p in h.glob("temp*_label"):
            if p.read_text(encoding="utf-8", errors="ignore").strip() == label:
                inp = Path(str(p).replace("_label", "_input"))
                return int(inp.read_text(encoding="utf-8").strip()) / 1000.0
    raise RuntimeError(f"Capteur indisponible : {driver}/{label}")


def read_temps(*, hwmon_root: Path = Path("/sys/class/hwmon")) -> tuple[float, float]:
    # STATION_RTX_THERMAL
    cpu = read_hwmon_temp("k10temp", "Tctl", hwmon_root=hwmon_root)

    if os.environ.get("TEL99_STATION_RTX") == "1":
        result = subprocess.run(
            ["/usr/bin/nvidia-smi",
             "--query-gpu=temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )

        temps = [
            float(line.strip())
            for line in result.stdout.splitlines()
            if line.strip()
        ]

        if not temps or not all(
            math.isfinite(t) and 0 < t <= 120
            for t in temps
        ):
            raise RuntimeError("Capteur NVIDIA invalide")

        gpu = max(temps)

        if not math.isfinite(cpu) or not 0 < cpu <= 125:
            raise RuntimeError("Capteur CPU invalide")

        return cpu, gpu

    return cpu, read_hwmon_temp(
        "amdgpu", "edge", hwmon_root=hwmon_root
    )


def read_ac_online(ac_path: Path = AC_ONLINE_PATH, *, power_supply_root: Path = Path("/sys/class/power_supply")) -> bool:
    """Return True ONLY when a real Mains/AC power sensor confirms online=1 (fail-closed if missing/unreadable)."""
    if ac_path.is_file():
        try:
            return ac_path.read_text(encoding="utf-8", errors="ignore").strip() == "1"
        except OSError:
            return False
    if ac_path == AC_ONLINE_PATH and power_supply_root.is_dir():
        for ps in sorted(power_supply_root.iterdir()):
            try:
                if (ps / "type").is_file() and (ps / "type").read_text(encoding="utf-8", errors="ignore").strip() == "Mains":
                    if (ps / "online").is_file():
                        return (ps / "online").read_text(encoding="utf-8", errors="ignore").strip() == "1"
            except OSError:
                continue
    return False


def read_battery_status(*, power_supply_root: Path = Path("/sys/class/power_supply")) -> dict:
    """Read Linux battery capacity (%) and status fail-closed (returns capacity=None if unreadable)."""
    if not power_supply_root.is_dir():
        return {"present": False, "capacity": None, "status": "unknown"}
    for ps in sorted(power_supply_root.iterdir()):
        try:
            if not ((ps / "type").is_file() and (ps / "type").read_text(encoding="utf-8", errors="ignore").strip() == "Battery"):
                continue
            cap_p = ps / "capacity"
            st_p = ps / "status"
            cap = int(cap_p.read_text(encoding="utf-8", errors="ignore").strip()) if cap_p.is_file() else None
            if cap is not None and not (0 <= cap <= 100):
                cap = None
            status = st_p.read_text(encoding="utf-8", errors="ignore").strip() if st_p.is_file() else "unknown"
            return {"present": True, "capacity": cap, "status": status, "device": ps.name}
        except (OSError, ValueError):
            continue
    return {"present": False, "capacity": None, "status": "unknown"}


def _is_resource_defer_reason(reason: str) -> bool:
    r = str(reason or "").strip().lower()
    return any(r.startswith(pref) for pref in _RESOURCE_DEFER_PREFIXES)


def _emit_inactivity_notification(state_root: Path, *, title: str, message: str, dedupe_key: str, urgency: str = "normal") -> None:
    try:
        from scripts.agents.automation import continuous_learning_worker as clw
        clw._notify_owner_local(
            state_root,
            kind="inactivity_alert",
            title=title,
            message=message,
            urgency=urgency,
            dedupe_key=dedupe_key,
        )
    except Exception:
        pass


def _log_line(message: str, log_path: Path = DEFAULT_LOG_PATH) -> None:
    line = f"{datetime.now().isoformat()} [night_service_runner] {message}"
    print(line, flush=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def _acquire_profile_lock_bounded(lock_fh, *, timeout_s: float = 60.0) -> bool:
    deadline = time.monotonic() + max(0.1, float(timeout_s))
    while True:
        try:
            fcntl.flock(lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(min(0.5, max(0.05, deadline - time.monotonic())))


def _confirm_ollama_unloaded(*, retries: int = 4, delay_s: float = 1.5) -> bool:
    """Unload resident Ollama models and verify fail-closed that no model or CAS lease remains active."""
    try:
        from scripts.agents.automation import ide_coordination
    except Exception:
        return False

    attempts = max(1, int(retries))
    for attempt in range(attempts):
        try:
            eng = ide_coordination.probe_local_engines()
            ollama = eng.get("ollama") or {}
            if not ollama.get("reachable"):
                return False
            def _extract_names(items: list) -> list[str]:
                names: list[str] = []
                for m in items or []:
                    if isinstance(m, str) and m.strip():
                        names.append(m.strip())
                    elif isinstance(m, dict) and m.get("name"):
                        names.append(str(m["name"]).strip())
                return names

            loaded = _extract_names(ollama.get("loaded_models") or [])
            if loaded:
                ide_coordination.unload_ollama_models(loaded)
                eng = ide_coordination.probe_local_engines()
                ollama = eng.get("ollama") or {}
                if not ollama.get("reachable"):
                    return False
            remaining = _extract_names(ollama.get("loaded_models") or [])
            leases = int(eng.get("active_inference_leases_count") or 0)
            if (not remaining) and leases == 0:
                return True
        except Exception:
            return False
        if attempt + 1 < attempts:
            time.sleep(max(0.05, float(delay_s)))
    return False


def _load_adaptive_state(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_adaptive_state(path: Path, payload: dict) -> None:
    try:
        from scripts.agents.automation import local_deterministic_tools
        local_deterministic_tools.write_json_atomic_locked(path, payload)
    except Exception:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(path)


def _backoff_delay_seconds(consecutive_blocks: int) -> int:
    idx = min(max(1, int(consecutive_blocks)) - 1, len(ADAPTIVE_BACKOFF_SCHEDULE_S) - 1)
    return int(ADAPTIVE_BACKOFF_SCHEDULE_S[idx])


def check_adaptive_readiness(
    *,
    state_root: Path = DEFAULT_STATE_ROOT,
    temp_fn: Callable[[], tuple[float, float]] = read_temps,
    ac_fn: Callable[[], bool] = read_ac_online,
    battery_fn: Callable[[], dict] | None = None,
    probe_fn: Callable[[], dict] | None = None,
    unload_fn: Callable[[], bool] = _confirm_ollama_unloaded,
    min_free_ram_mib: float = ADAPTIVE_MIN_FREE_RAM_MIB,
    allow_battery_adapted: bool = True,
) -> tuple[bool, str, dict]:
    """Verify RAM, temperatures, AC/battery energy policy, Ollama lease, and owner availability before launching."""
    learning_dir = state_root / "learning"
    if (learning_dir / "STOP_AUTONOMY").exists():
        return False, "stopped_by_owner", {}
    if (learning_dir / "PAUSE_AUTONOMY").exists():
        return False, "paused_by_owner", {}
    try:
        from scripts.agents.automation import ide_coordination
        shared_root = ide_coordination.default_coordination_state_root()
        if (
            ide_coordination.owner_interactive_priority_active(state_root)
            or (shared_root != state_root and ide_coordination.owner_interactive_priority_active(shared_root))
        ):
            return False, "yielded_to_owner_priority", {}
    except Exception as exc:
        return False, f"coordination_error:{type(exc).__name__}", {}

    try:
        ac_online = bool(ac_fn())
    except Exception as exc:
        return False, f"ac_sensor_error:{type(exc).__name__}", {}

    power_mode = "AC"
    battery_pct: int | None = None
    ready_cpu_max = ADAPTIVE_READY_CPU_MAX_C
    ready_gpu_max = ADAPTIVE_READY_GPU_MAX_C
    if not ac_online:
        if not allow_battery_adapted:
            return False, "battery_power_deferred", {"ac": False, "power_mode": "BATTERY_BLOCKED"}
        try:
            bat = (battery_fn or read_battery_status)()
            cap = bat.get("capacity") if isinstance(bat, dict) else None
            battery_pct = int(cap) if isinstance(cap, int) and not isinstance(cap, bool) and 0 <= cap <= 100 else None
        except Exception as exc:
            return False, f"battery_sensor_error:{type(exc).__name__}", {"ac": False}
        if battery_pct is None:
            return False, "battery_sensor_unavailable", {"ac": False, "power_mode": "BATTERY_BLOCKED"}
        if battery_pct < BATTERY_MIN_START_PCT:
            return False, f"battery_low_{battery_pct}pct_lt_{BATTERY_MIN_START_PCT}pct", {
                "ac": False, "battery_pct": battery_pct, "power_mode": "BATTERY_BLOCKED",
            }
        power_mode = "BATTERY_ADAPTED"
        ready_cpu_max = BATTERY_READY_CPU_MAX_C
        ready_gpu_max = BATTERY_READY_GPU_MAX_C

    try:
        cpu, gpu = temp_fn()
    except Exception as exc:
        return False, f"thermal_sensor_error:{type(exc).__name__}", {"ac": ac_online, "power_mode": power_mode}
    if cpu >= ready_cpu_max or gpu >= ready_gpu_max:
        return False, f"thermal_not_cooled_cpu{cpu:.1f}_gpu{gpu:.1f}", {
            "cpu": cpu, "gpu": gpu, "ac": ac_online, "power_mode": power_mode, "battery_pct": battery_pct,
        }

    try:
        from scripts.agents.automation import ide_coordination
        probe = probe_fn if probe_fn is not None else ide_coordination.probe_local_engines
        eng = probe()
    except Exception as exc:
        return False, f"engine_probe_error:{type(exc).__name__}", {"cpu": cpu, "gpu": gpu, "power_mode": power_mode}

    leases = int(eng.get("active_inference_leases_count") or 0)
    if leases > 0:
        return False, f"ollama_lease_busy_{leases}", {"cpu": cpu, "gpu": gpu, "leases": leases, "power_mode": power_mode}
    ollama = eng.get("ollama") or {}
    if not ollama.get("reachable"):
        return False, "ollama_unreachable", {"cpu": cpu, "gpu": gpu, "power_mode": power_mode}
    loaded = [
        (m.get("name") if isinstance(m, dict) else str(m))
        for m in ollama.get("loaded_models") or []
        if (isinstance(m, dict) and m.get("name")) or (isinstance(m, str) and m.strip())
    ]
    if loaded:
        # No lease active: safely reclaim RAM from any leftover resident model, then re-probe fail-closed
        if not unload_fn():
            return False, "ollama_residual_model_unload_failed", {"cpu": cpu, "gpu": gpu, "loaded": loaded}
        try:
            eng = probe()
        except Exception as exc:
            return False, f"engine_reprobe_error:{type(exc).__name__}", {"cpu": cpu, "gpu": gpu}
        ollama_after = eng.get("ollama") or {}
        if not ollama_after.get("reachable"):
            return False, "ollama_unreachable_after_unload", {"cpu": cpu, "gpu": gpu}
        if int(eng.get("active_inference_leases_count") or 0) > 0:
            return False, "ollama_lease_busy_after_unload", {"cpu": cpu, "gpu": gpu}

    avail = eng.get("available_memory_mib")
    if not isinstance(avail, (int, float)) or isinstance(avail, bool) or not math.isfinite(avail):
        return False, "ram_metric_unavailable", {"cpu": cpu, "gpu": gpu, "ram_mib": avail}
    if avail < min_free_ram_mib:
        return False, f"ram_low_{avail:.0f}mib_lt_{min_free_ram_mib:.0f}mib", {"cpu": cpu, "gpu": gpu, "ram_mib": avail}
    return True, "ready" if power_mode == "AC" else "ready_battery_adapted", {
        "cpu": cpu, "gpu": gpu, "ram_mib": avail, "leases": 0,
        "ac": ac_online, "power_mode": power_mode, "battery_pct": battery_pct,
    }


def _classify_session_summary(rc_int: int, summ: dict | None) -> tuple[str, str, dict]:
    """Classify a completed worker run strictly from real verified evidence (never from rc==0 alone)."""
    if rc_int != 0:
        return "FAILED", f"exit_{rc_int}", {"exit_code": rc_int}
    if not isinstance(summ, dict) or not summ:
        return "FAILED", "missing_session_summary", {"exit_code": rc_int}

    stop_reason = str(summ.get("stop_reason") or "")
    initiatives = int(summ.get("initiatives_executed") or 0)
    explicit_cls = str(summ.get("session_classification") or "").upper()
    evidence = summ.get("productive_evidence") if isinstance(summ.get("productive_evidence"), dict) else {}

    # Derive real verified evidence even for legacy summaries lacking session_classification
    if not evidence:
        vls = summ.get("verified_learning_summary") or {}
        actions = summ.get("actions") or []
        evidence = {
            "comparable_pairs": int(vls.get("comparable_pairs") or vls.get("reserved_eval_pairs") or 0),
            "verified_learning_actions": int(vls.get("verified_learning_actions") or 0),
            "acquisitions_verified": int(vls.get("acquisitions_verified") or 0),
            "projects_delivered": sum(1 for a in actions if a.get("mode") == "project_build" and a.get("ok")),
            "verified_briefs": sum(1 for a in actions if a.get("mode") == "proactivity_curiosity" and a.get("ok")),
            "errors_repaired": int(summ.get("errors_repaired") or 0),
            "lessons_learned": len(summ.get("lessons_learned") or []),
            "files_produced": len(summ.get("files_produced") or []),
        }

    defer_stops = {
        "yielded_to_owner_priority",
        "stopped_by_owner",
        "paused_by_owner",
        "yielded_to_active_inference_lease",
        "battery_power_deferred",
    }
    if explicit_cls in ("PRODUCTIVE", "DEFERRED", "FAILED"):
        return explicit_cls, stop_reason or explicit_cls.lower(), evidence
    if initiatives == 0 and (
        stop_reason in defer_stops
        or stop_reason.startswith("ram_guard_")
        or stop_reason.startswith("battery_")
    ):
        return "DEFERRED", stop_reason, evidence

    has_real_progress = bool(
        evidence.get("comparable_pairs", 0) > 0
        or evidence.get("verified_learning_actions", 0) > 0
        or evidence.get("acquisitions_verified", 0) > 0
        or evidence.get("projects_delivered", 0) > 0
        or evidence.get("verified_briefs", 0) > 0
        or evidence.get("errors_repaired", 0) > 0
        or evidence.get("lessons_learned", 0) > 0
        or evidence.get("reflection_capitalized", 0) > 0
    )
    bad_stops = {
        "circuit_breaker_consecutive_failures",
        "no_more_useful_tasks",
    }
    if (
        not summ.get("ok", True)
        or stop_reason in bad_stops
        or stop_reason.startswith("critical_stop:")
        or stop_reason.startswith("error_recoverable:")
    ):
        return "FAILED", stop_reason or "session_failed", evidence
    if has_real_progress:
        return "PRODUCTIVE", stop_reason or "verified_progress", evidence
    return "FAILED", f"no_verified_progress:{stop_reason or 'empty'}", evidence


def run_guarded_worker(
    *,
    worker_cmd: list[str],
    temp_fn: Callable[[], tuple[float, float]] = read_temps,
    ac_fn: Callable[[], bool] = read_ac_online,
    battery_fn: Callable[[], dict] = read_battery_status,
    lock_path: Path = DEFAULT_LOCK_PATH,
    log_path: Path = DEFAULT_LOG_PATH,
    poll_interval_s: float = 2.0,
    max_thermal_resumes: int = 0,
    cooldown_wait_s: float = 180.0,
    session_budget_s: float | None = None,
    lock_wait_s: float = 60.0,
    unload_fn: Callable[[], bool] = _confirm_ollama_unloaded,
    adaptive_state_path: Path | None = None,
    readiness_fn: Callable[[], tuple[bool, str, dict]] | None = None,
    now_fn: Callable[[], float] = time.time,
    summary_path: Path | None = None,
    state_root: Path | None = None,
) -> int:
    effective_state_root = state_root or (adaptive_state_path.parents[1] if adaptive_state_path is not None and len(adaptive_state_path.parents) >= 2 else DEFAULT_STATE_ROOT)

    def _record_adaptive(
        blocks: int,
        delay_s: int,
        outcome: str,
        reason: str,
        *,
        session_classification: str | None = None,
        power_mode: str = "AC",
        battery_pct: int | None = None,
        productive_evidence: dict | None = None,
    ) -> None:
        if adaptive_state_path is None:
            return
        prev_st = _load_adaptive_state(adaptive_state_path)
        now_ts = float(now_fn())
        now_iso = datetime.fromtimestamp(now_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        nxt = now_ts + max(0, int(delay_s))
        cls = (session_classification or outcome or "UNKNOWN").upper()

        last_prod_ts = prev_st.get("last_productive_ts")
        last_prod_iso = prev_st.get("last_productive_at")
        non_prod_runs = max(0, int(prev_st.get("consecutive_non_productive_runs") or 0))
        if cls == "PRODUCTIVE":
            last_prod_ts = now_ts
            last_prod_iso = now_iso
            non_prod_runs = 0
        elif reason not in ("stopped_by_owner", "paused_by_owner"):
            non_prod_runs += 1

        idle_s = round(now_ts - float(last_prod_ts), 1) if isinstance(last_prod_ts, (int, float)) else None
        owner_paused = reason in ("stopped_by_owner", "paused_by_owner")
        inactivity_active = (not owner_paused) and (
            non_prod_runs >= INACTIVITY_ALERT_NON_PRODUCTIVE_RUNS
            or (idle_s is not None and idle_s >= INACTIVITY_ALERT_IDLE_SECONDS)
        )
        inactivity_alert = {
            "active": inactivity_active,
            "consecutive_non_productive_runs": non_prod_runs,
            "idle_seconds": idle_s,
            "reason": reason if inactivity_active else None,
            "detected_at": now_iso if inactivity_active else None,
        }
        if inactivity_active:
            _emit_inactivity_notification(
                effective_state_root,
                title=f"Inactivité anormale détectée ({cls})",
                message=(
                    f"{non_prod_runs} cycle(s) sans progrès vérifié "
                    f"(dernier motif : {reason}; inactivité={int(idle_s)}s)."
                    if idle_s is not None else
                    f"{non_prod_runs} cycle(s) sans progrès vérifié (dernier motif : {reason})."
                ),
                dedupe_key=f"inactivity:{cls}:{reason}:{non_prod_runs // 3}",
                urgency="critical" if cls in ("FAILED", "ABORTED") else "normal",
            )

        _save_adaptive_state(adaptive_state_path, {
            "consecutive_blocks": int(blocks),
            "last_outcome": outcome,
            "last_session_classification": cls,
            "last_reason": reason,
            "power_mode": power_mode,
            "battery_pct": battery_pct,
            "productive_evidence": productive_evidence or {},
            "last_productive_ts": last_prod_ts,
            "last_productive_at": last_prod_iso,
            "consecutive_non_productive_runs": non_prod_runs,
            "inactivity_alert": inactivity_alert,
            "backoff_seconds": int(delay_s),
            "updated_at": now_iso,
            "next_allowed_at": nxt,
            "next_allowed_iso": datetime.fromtimestamp(nxt, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
        })

    readiness_info: dict = {}
    if adaptive_state_path is not None:
        prev = _load_adaptive_state(adaptive_state_path)
        prev_blocks = max(0, int(prev.get("consecutive_blocks") or 0))
        prev_reason = str(prev.get("last_reason") or "")
        next_allowed = float(prev.get("next_allowed_at") or 0.0)
        now_ts = float(now_fn())
        if next_allowed > now_ts:
            # Fast recovery: if deferred due to a transient resource condition, re-probe immediately!
            if readiness_fn is not None and _is_resource_defer_reason(prev_reason):
                ready_now, r_reason_now, readiness_info = readiness_fn()
                if ready_now:
                    _log_line(
                        f"ADAPTIVE_FAST_RECOVERY prev_reason={prev_reason} new_reason={r_reason_now} cleared_blocks={prev_blocks}",
                        log_path,
                    )
                else:
                    rem = int(round(next_allowed - now_ts))
                    _log_line(
                        f"ADAPTIVE_BACKOFF_WAIT remaining={rem}s blocks={prev_blocks} reason={r_reason_now or prev_reason or 'backoff'}",
                        log_path,
                    )
                    return 0
            else:
                rem = int(round(next_allowed - now_ts))
                _log_line(
                    f"ADAPTIVE_BACKOFF_WAIT remaining={rem}s blocks={prev_blocks} reason={prev_reason or 'backoff'}",
                    log_path,
                )
                return 0
        elif readiness_fn is not None:
            ready, r_reason, readiness_info = readiness_fn()
            if not ready:
                blocks = prev_blocks + 1
                delay_s = _backoff_delay_seconds(blocks)
                _record_adaptive(
                    blocks, delay_s, "DEFERRED", r_reason,
                    session_classification="DEFERRED",
                    power_mode=str(readiness_info.get("power_mode") or ("AC" if readiness_info.get("ac", True) else "BATTERY_BLOCKED")),
                    battery_pct=readiness_info.get("battery_pct"),
                )
                _log_line(f"ADAPTIVE_DEFERRED reason={r_reason} blocks={blocks} backoff_s={delay_s}", log_path)
                return 0

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    t_start = time.monotonic()
    with lock_path.open("a", encoding="utf-8") as lock_fh:
        eff_lock_wait = min(lock_wait_s, session_budget_s / 4.0) if session_budget_s is not None else lock_wait_s
        if not _acquire_profile_lock_bounded(lock_fh, timeout_s=eff_lock_wait):
            _log_line("ABORT_PROFILE_LOCK_TIMEOUT", log_path)
            if adaptive_state_path is not None:
                prev_blocks = max(0, int(_load_adaptive_state(adaptive_state_path).get("consecutive_blocks") or 0))
                blocks = prev_blocks + 1
                _record_adaptive(blocks, _backoff_delay_seconds(blocks), "DEFERRED", "profile_lock_busy", session_classification="DEFERRED")
            return 4

        resumes_done = 0

        while True:
            try:
                cpu, gpu = temp_fn()
            except Exception as exc:
                _log_line(f"ABORT_SENSOR_PRECHECK error={type(exc).__name__}", log_path)
                return 3
            sector = bool(ac_fn())
            bat_info = {} if sector else (battery_fn() if callable(battery_fn) else {})
            bat_pct = bat_info.get("capacity") if isinstance(bat_info, dict) else None
            power_mode = "AC" if sector else "BATTERY_ADAPTED"
            cpu_limit = CPU_MAX_C if sector else BATTERY_CPU_MAX_C
            gpu_limit = GPU_MAX_C if sector else BATTERY_GPU_MAX_C

            if (not sector) and (bat_pct is None or bat_pct < BATTERY_MIN_RUN_PCT):
                _log_line(f"ABORT_BATTERY_PRECHECK BATTERY_PCT={bat_pct}", log_path)
                if adaptive_state_path is not None:
                    prev_blocks = max(0, int(_load_adaptive_state(adaptive_state_path).get("consecutive_blocks") or 0))
                    blocks = prev_blocks + 1
                    _record_adaptive(
                        blocks, _backoff_delay_seconds(blocks), "DEFERRED",
                        f"battery_low_{bat_pct}pct" if bat_pct is not None else "battery_sensor_unavailable",
                        session_classification="DEFERRED", power_mode="BATTERY_BLOCKED", battery_pct=bat_pct,
                    )
                return 0
            if cpu >= cpu_limit or gpu >= gpu_limit:
                _log_line(f"ABORT_THERMAL_PRECHECK CPU={cpu} GPU={gpu}", log_path)
                return 3

            _log_line(
                f"MODE=ia_nosudo POWER={power_mode} BAT={bat_pct if bat_pct is not None else 'AC'} "
                f"CPU={cpu} GPU={gpu} SECTEUR={sector} cycle={resumes_done + 1}",
                log_path,
            )

            env = dict(os.environ)
            env.pop("TEL99_DISABLE_INFERENCE_LEASE", None)
            env.setdefault("TEL99_BWRAP_SANDBOX", "1")
            env.setdefault("TEL99_LINUX_LOCAL", "1")
            if env.get("TEL99_STATION_RTX") != "1":
                env.setdefault("TEL99_OLLAMA_NUM_GPU", "0")
            env["TEL99_POWER_MODE"] = power_mode
            if bat_pct is not None:
                env["TEL99_BATTERY_PCT"] = str(bat_pct)
            env.setdefault("PYTHONUNBUFFERED", "1")

            cmd = list(worker_cmd)
            eff_budget_s = session_budget_s
            if not sector:
                bat_cap_s = float(BATTERY_MAX_SESSION_MINUTES) * 60.0
                eff_budget_s = min(eff_budget_s, bat_cap_s) if eff_budget_s is not None else bat_cap_s
                if "--max-initiatives" in cmd:
                    m_idx = cmd.index("--max-initiatives")
                    if m_idx + 1 < len(cmd):
                        try:
                            cmd[m_idx + 1] = str(min(int(cmd[m_idx + 1]), BATTERY_MAX_INITIATIVES))
                        except ValueError:
                            cmd[m_idx + 1] = str(BATTERY_MAX_INITIATIVES)
            if eff_budget_s is not None and "--minutes" in cmd:
                rem_min = max(1, int(round(max(60.0, eff_budget_s - (time.monotonic() - t_start)) / 60.0)))
                idx = cmd.index("--minutes")
                if idx + 1 < len(cmd):
                    cmd[idx + 1] = str(rem_min)

            run_started_wall_ts = time.time()
            proc = subprocess.Popen(cmd, env=env)
            stop_event = threading.Event()
            thermal_tripped = False
            sensor_failed = False
            battery_tripped = False

            def _watchdog() -> None:
                nonlocal thermal_tripped, sensor_failed, battery_tripped
                warned = False
                hot_streak = 0
                err_streak = 0
                while not stop_event.wait(poll_interval_s):
                    if proc.poll() is not None:
                        break
                    try:
                        c_cur, g_cur = temp_fn()
                        err_streak = 0
                    except Exception as exc:
                        err_streak += 1
                        if err_streak >= 3:
                            sensor_failed = True
                            _log_line(f"THERMAL_SENSOR_ABORT error={type(exc).__name__} streak={err_streak} sending SIGTERM", log_path)
                            proc.send_signal(signal.SIGTERM)
                            break
                        continue
                    cur_ac = True
                    try:
                        cur_ac = bool(ac_fn())
                    except Exception:
                        cur_ac = False
                    cur_cpu_max = CPU_MAX_C if cur_ac else BATTERY_CPU_MAX_C
                    cur_gpu_max = GPU_MAX_C if cur_ac else BATTERY_GPU_MAX_C
                    if not cur_ac:
                        try:
                            b_cur = battery_fn() if callable(battery_fn) else {}
                            b_cap = b_cur.get("capacity") if isinstance(b_cur, dict) else None
                        except Exception:
                            b_cap = None
                        if b_cap is None or b_cap < BATTERY_MIN_RUN_PCT:
                            battery_tripped = True
                            _log_line(f"BATTERY_LOW_ABORT battery_pct={b_cap} sending SIGTERM", log_path)
                            proc.send_signal(signal.SIGTERM)
                            break
                    if c_cur >= cur_cpu_max or g_cur >= cur_gpu_max:
                        hot_streak += 1
                        if hot_streak >= 3:
                            thermal_tripped = True
                            _log_line(f"THERMAL_ABORT CPU={c_cur} GPU={g_cur} streak={hot_streak} sending SIGTERM", log_path)
                            proc.send_signal(signal.SIGTERM)
                            break
                    else:
                        hot_streak = 0
                    if not warned and (c_cur >= CPU_WARN_C or g_cur >= GPU_WARN_C or not cur_ac):
                        warned = True
                        _log_line(f"THERMAL_OR_AC_WARN CPU={c_cur} GPU={g_cur} AC={cur_ac}", log_path)

            wd = threading.Thread(target=_watchdog, daemon=True)
            wd.start()
            try:
                rc = proc.wait()
            finally:
                stop_event.set()
                wd.join(timeout=2.0)

            if sensor_failed:
                unload_fn()
                if adaptive_state_path is not None:
                    prev_blocks = max(0, int(_load_adaptive_state(adaptive_state_path).get("consecutive_blocks") or 0))
                    blocks = prev_blocks + 1
                    _record_adaptive(
                        blocks, _backoff_delay_seconds(blocks), "ABORTED", "thermal_sensor_abort",
                        session_classification="ABORTED", power_mode=power_mode, battery_pct=bat_pct,
                    )
                return 3
            if battery_tripped:
                unload_fn()
                if adaptive_state_path is not None:
                    prev_blocks = max(0, int(_load_adaptive_state(adaptive_state_path).get("consecutive_blocks") or 0))
                    blocks = prev_blocks + 1
                    _record_adaptive(
                        blocks, _backoff_delay_seconds(blocks), "DEFERRED", "battery_low_runtime_abort",
                        session_classification="DEFERRED", power_mode="BATTERY_BLOCKED", battery_pct=bat_pct,
                    )
                return 0
            if not thermal_tripped:
                rc_int = int(rc)
                if adaptive_state_path is not None:
                    # Reclaim RAM after session ends and classify strictly from real verified summary evidence
                    unload_fn()
                    prev_blocks = max(0, int(_load_adaptive_state(adaptive_state_path).get("consecutive_blocks") or 0))
                    summ_obj: dict | None = None
                    stale_summary = False
                    if summary_path is not None and summary_path.is_file():
                        try:
                            if summary_path.stat().st_mtime < (run_started_wall_ts - 1.0):
                                stale_summary = True
                            else:
                                parsed = json.loads(summary_path.read_text(encoding="utf-8"))
                                if isinstance(parsed, dict):
                                    summ_obj = parsed
                        except (OSError, ValueError, TypeError):
                            summ_obj = None
                    if summary_path is not None:
                        if stale_summary:
                            cls, cls_reason, evidence = "FAILED", "stale_session_summary", {"exit_code": rc_int, "stale_summary": True}
                        else:
                            cls, cls_reason, evidence = _classify_session_summary(rc_int, summ_obj)
                    else:
                        cls = "PRODUCTIVE" if rc_int == 0 else "FAILED"
                        cls_reason = "ok" if rc_int == 0 else f"exit_{rc_int}"
                        evidence = {"exit_code": rc_int}
                    initiatives = int((summ_obj or {}).get("initiatives_executed") or 0)
                    if cls == "PRODUCTIVE":
                        _record_adaptive(
                            0, ADAPTIVE_NORMAL_COOLDOWN_S, "READY", cls_reason,
                            session_classification="PRODUCTIVE", power_mode=power_mode,
                            battery_pct=bat_pct, productive_evidence=evidence,
                        )
                        _log_line(
                            f"ADAPTIVE_POST_READY class=PRODUCTIVE rc={rc_int} initiatives={initiatives} "
                            f"power={power_mode} stop_reason={cls_reason} cooldown_s={ADAPTIVE_NORMAL_COOLDOWN_S}",
                            log_path,
                        )
                    else:
                        blocks = prev_blocks + 1
                        delay_s = _backoff_delay_seconds(blocks)
                        _record_adaptive(
                            blocks, delay_s, cls, cls_reason,
                            session_classification=cls, power_mode=power_mode,
                            battery_pct=bat_pct, productive_evidence=evidence,
                        )
                        _log_line(
                            f"ADAPTIVE_POST_BACKOFF class={cls} rc={rc_int} stop_reason={cls_reason} blocks={blocks} backoff_s={delay_s}",
                            log_path,
                        )
                return rc_int

            # Ensure Ollama model is confirmed unloaded & no CAS lease active before cooling down / resuming
            if not bool(unload_fn()):
                _log_line("THERMAL_UNLOAD_UNCONFIRMED stopping fail-closed", log_path)
                if adaptive_state_path is not None:
                    prev_blocks = max(0, int(_load_adaptive_state(adaptive_state_path).get("consecutive_blocks") or 0))
                    blocks = prev_blocks + 1
                    _record_adaptive(blocks, _backoff_delay_seconds(blocks), "BLOCKED", "thermal_unload_unconfirmed")
                return 3

            if resumes_done >= max_thermal_resumes:
                if adaptive_state_path is not None:
                    prev_blocks = max(0, int(_load_adaptive_state(adaptive_state_path).get("consecutive_blocks") or 0))
                    blocks = prev_blocks + 1
                    _record_adaptive(blocks, _backoff_delay_seconds(blocks), "BLOCKED", "thermal_resumes_exhausted")
                return 3
            global_deadline = (t_start + session_budget_s - 60.0) if session_budget_s is not None else None
            if global_deadline is not None and time.monotonic() >= global_deadline:
                return 3

            # Bounded cooldown pause strictly clamped by global session deadline
            resumes_done += 1
            _log_line(f"THERMAL_COOLDOWN_PAUSE resume={resumes_done}/{max_thermal_resumes}", log_path)
            cool_deadline = time.monotonic() + max(5.0, float(cooldown_wait_s))
            if global_deadline is not None:
                cool_deadline = min(cool_deadline, global_deadline)
            cooled = False
            while time.monotonic() < cool_deadline:
                time.sleep(min(5.0, max(0.2, cool_deadline - time.monotonic())))
                try:
                    c_cool, g_cool = temp_fn()
                except Exception as exc:
                    _log_line(f"THERMAL_COOLDOWN_SENSOR_ERROR {type(exc).__name__}", log_path)
                    return 3
                if c_cool < 65.0 and g_cool < 60.0:
                    _log_line(f"THERMAL_COOLDOWN_DONE CPU={c_cool} GPU={g_cool} resuming", log_path)
                    cooled = True
                    break
            if not cooled:
                _log_line("THERMAL_COOLDOWN_TIMEOUT stopping cleanly", log_path)
                return 3


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--minutes", type=int, default=65)
    ap.add_argument("--max-initiatives", type=int, default=8)
    ap.add_argument("--state-root", type=Path, default=DEFAULT_STATE_ROOT)
    ap.add_argument("--trigger", default="systemd_user_timer")
    ap.add_argument("--radar-input", type=Path, default=None)
    ap.add_argument("--adaptive", action="store_true", help="Enable adaptive readiness check and progressive backoff.")
    args = ap.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[3]
    worker_script = repo_root / "scripts" / "agents" / "automation" / "continuous_learning_worker.py"
    cmd = [
        sys.executable, "-B", str(worker_script),
        "--action", "run-session-live",
        "--minutes", str(args.minutes),
        "--max-initiatives", str(args.max_initiatives),
        "--state-root", str(args.state_root),
        "--trigger", str(args.trigger),
    ]
    if args.radar_input is not None:
        cmd.extend(["--radar-input", str(args.radar_input)])
    adaptive_on = bool(args.adaptive or os.environ.get("TEL99_ADAPTIVE_CADENCE", "").strip() == "1")
    return run_guarded_worker(
        worker_cmd=cmd,
        max_thermal_resumes=3,
        cooldown_wait_s=180.0,
        session_budget_s=float(args.minutes) * 60.0,
        adaptive_state_path=(args.state_root / "learning" / "adaptive_cadence_state.json") if adaptive_on else None,
        readiness_fn=(lambda: check_adaptive_readiness(state_root=args.state_root)) if adaptive_on else None,
        summary_path=(args.state_root / "learning" / "session_summary.json") if adaptive_on else None,
        state_root=args.state_root,
    )


if __name__ == "__main__":
    raise SystemExit(main())
