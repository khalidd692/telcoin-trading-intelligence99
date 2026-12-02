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

ADAPTIVE_READY_CPU_MAX_C = 74.0
ADAPTIVE_READY_GPU_MAX_C = 70.0
ADAPTIVE_MIN_FREE_RAM_MIB = 2800.0
ADAPTIVE_NORMAL_COOLDOWN_S = 180
ADAPTIVE_BACKOFF_SCHEDULE_S = (300, 600, 1200, 1800, 3600)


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
    return (
        read_hwmon_temp("k10temp", "Tctl", hwmon_root=hwmon_root),
        read_hwmon_temp("amdgpu", "edge", hwmon_root=hwmon_root),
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
            loaded = [
                m.get("name") for m in ollama.get("loaded_models") or []
                if isinstance(m, dict) and m.get("name")
            ]
            if loaded:
                ide_coordination.unload_ollama_models(loaded)
                eng = ide_coordination.probe_local_engines()
                ollama = eng.get("ollama") or {}
                if not ollama.get("reachable"):
                    return False
            remaining = [
                m.get("name") for m in ollama.get("loaded_models") or []
                if isinstance(m, dict) and m.get("name")
            ]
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
    probe_fn: Callable[[], dict] | None = None,
    unload_fn: Callable[[], bool] = _confirm_ollama_unloaded,
    min_free_ram_mib: float = ADAPTIVE_MIN_FREE_RAM_MIB,
) -> tuple[bool, str, dict]:
    """Verify RAM, temperatures, AC power, Ollama lease, and owner availability before launching a session."""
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
        if not ac_fn():
            return False, "battery_power_deferred", {"ac": False}
    except Exception as exc:
        return False, f"ac_sensor_error:{type(exc).__name__}", {}

    try:
        cpu, gpu = temp_fn()
    except Exception as exc:
        return False, f"thermal_sensor_error:{type(exc).__name__}", {}
    if cpu >= ADAPTIVE_READY_CPU_MAX_C or gpu >= ADAPTIVE_READY_GPU_MAX_C:
        return False, f"thermal_not_cooled_cpu{cpu:.1f}_gpu{gpu:.1f}", {"cpu": cpu, "gpu": gpu}

    try:
        from scripts.agents.automation import ide_coordination
        probe = probe_fn if probe_fn is not None else ide_coordination.probe_local_engines
        eng = probe()
    except Exception as exc:
        return False, f"engine_probe_error:{type(exc).__name__}", {"cpu": cpu, "gpu": gpu}

    leases = int(eng.get("active_inference_leases_count") or 0)
    if leases > 0:
        return False, f"ollama_lease_busy_{leases}", {"cpu": cpu, "gpu": gpu, "leases": leases}
    ollama = eng.get("ollama") or {}
    if not ollama.get("reachable"):
        return False, "ollama_unreachable", {"cpu": cpu, "gpu": gpu}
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
    return True, "ready", {"cpu": cpu, "gpu": gpu, "ram_mib": avail, "leases": 0}


def run_guarded_worker(
    *,
    worker_cmd: list[str],
    temp_fn: Callable[[], tuple[float, float]] = read_temps,
    ac_fn: Callable[[], bool] = read_ac_online,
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
) -> int:
    def _record_adaptive(blocks: int, delay_s: int, outcome: str, reason: str) -> None:
        if adaptive_state_path is None:
            return
        now_ts = float(now_fn())
        nxt = now_ts + max(0, int(delay_s))
        _save_adaptive_state(adaptive_state_path, {
            "consecutive_blocks": int(blocks),
            "last_outcome": outcome,
            "last_reason": reason,
            "backoff_seconds": int(delay_s),
            "updated_at": datetime.fromtimestamp(now_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
            "next_allowed_at": nxt,
            "next_allowed_iso": datetime.fromtimestamp(nxt, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
        })

    if adaptive_state_path is not None:
        prev = _load_adaptive_state(adaptive_state_path)
        prev_blocks = max(0, int(prev.get("consecutive_blocks") or 0))
        next_allowed = float(prev.get("next_allowed_at") or 0.0)
        now_ts = float(now_fn())
        if next_allowed > now_ts:
            rem = int(round(next_allowed - now_ts))
            _log_line(
                f"ADAPTIVE_BACKOFF_WAIT remaining={rem}s blocks={prev_blocks} reason={prev.get('last_reason') or 'backoff'}",
                log_path,
            )
            return 0
        if readiness_fn is not None:
            ready, r_reason, _r_info = readiness_fn()
            if not ready:
                blocks = prev_blocks + 1
                delay_s = _backoff_delay_seconds(blocks)
                _record_adaptive(blocks, delay_s, "DEFERRED", r_reason)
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
                _record_adaptive(blocks, _backoff_delay_seconds(blocks), "BLOCKED", "profile_lock_busy")
            return 4

        resumes_done = 0

        while True:
            try:
                cpu, gpu = temp_fn()
            except Exception as exc:
                _log_line(f"ABORT_SENSOR_PRECHECK error={type(exc).__name__}", log_path)
                return 3
            sector = ac_fn()
            if cpu >= CPU_MAX_C or gpu >= GPU_MAX_C:
                _log_line(f"ABORT_THERMAL_PRECHECK CPU={cpu} GPU={gpu}", log_path)
                return 3

            _log_line(f"MODE=ia_nosudo CPU={cpu} GPU={gpu} SECTEUR={sector} cycle={resumes_done + 1}", log_path)

            env = dict(os.environ)
            env.pop("TEL99_DISABLE_INFERENCE_LEASE", None)
            env.setdefault("TEL99_BWRAP_SANDBOX", "1")
            env.setdefault("TEL99_LINUX_LOCAL", "1")
            env.setdefault("TEL99_OLLAMA_NUM_GPU", "0")
            env.setdefault("PYTHONUNBUFFERED", "1")

            cmd = list(worker_cmd)
            if session_budget_s is not None and "--minutes" in cmd:
                rem_min = max(1, int((session_budget_s - (time.monotonic() - t_start)) // 60))
                idx = cmd.index("--minutes")
                if idx + 1 < len(cmd):
                    cmd[idx + 1] = str(rem_min)

            proc = subprocess.Popen(cmd, env=env)
            stop_event = threading.Event()
            thermal_tripped = False
            sensor_failed = False

            def _watchdog() -> None:
                nonlocal thermal_tripped, sensor_failed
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
                    if c_cur >= CPU_MAX_C or g_cur >= GPU_MAX_C:
                        hot_streak += 1
                        if hot_streak >= 3:
                            thermal_tripped = True
                            _log_line(f"THERMAL_ABORT CPU={c_cur} GPU={g_cur} streak={hot_streak} sending SIGTERM", log_path)
                            proc.send_signal(signal.SIGTERM)
                            break
                    else:
                        hot_streak = 0
                    if not warned and (c_cur >= CPU_WARN_C or g_cur >= GPU_WARN_C or not ac_fn()):
                        warned = True
                        _log_line(f"THERMAL_OR_AC_WARN CPU={c_cur} GPU={g_cur}", log_path)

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
                    _record_adaptive(blocks, _backoff_delay_seconds(blocks), "BLOCKED", "thermal_sensor_abort")
                return 3
            if not thermal_tripped:
                rc_int = int(rc)
                if adaptive_state_path is not None:
                    # Reclaim RAM after session ends and decide normal short cooldown vs progressive backoff
                    unload_fn()
                    prev_blocks = max(0, int(_load_adaptive_state(adaptive_state_path).get("consecutive_blocks") or 0))
                    stop_reason = ""
                    initiatives = 0
                    if summary_path is not None and summary_path.is_file():
                        try:
                            summ = json.loads(summary_path.read_text(encoding="utf-8"))
                            stop_reason = str(summ.get("stop_reason") or "")
                            initiatives = int(summ.get("initiatives_executed") or 0)
                        except (OSError, ValueError, TypeError):
                            pass
                    blocked_stops = {
                        "circuit_breaker_consecutive_failures",
                        "yielded_to_owner_priority",
                        "stopped_by_owner",
                        "paused_by_owner",
                        "yielded_to_active_inference_lease",
                        "no_more_useful_tasks",
                    }
                    is_blocked = (
                        rc_int != 0
                        or stop_reason in blocked_stops
                        or stop_reason.startswith("critical_stop:")
                        or stop_reason.startswith("error_recoverable:")
                        or (initiatives == 0 and stop_reason.startswith("ram_guard_"))
                    )
                    if is_blocked:
                        blocks = prev_blocks + 1
                        delay_s = _backoff_delay_seconds(blocks)
                        _record_adaptive(blocks, delay_s, "BLOCKED", stop_reason or f"exit_{rc_int}")
                        _log_line(
                            f"ADAPTIVE_POST_BACKOFF rc={rc_int} stop_reason={stop_reason or 'none'} blocks={blocks} backoff_s={delay_s}",
                            log_path,
                        )
                    else:
                        _record_adaptive(0, ADAPTIVE_NORMAL_COOLDOWN_S, "READY", stop_reason or "session_completed")
                        _log_line(
                            f"ADAPTIVE_POST_READY rc={rc_int} initiatives={initiatives} stop_reason={stop_reason or 'ok'} cooldown_s={ADAPTIVE_NORMAL_COOLDOWN_S}",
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
    )


if __name__ == "__main__":
    raise SystemExit(main())
