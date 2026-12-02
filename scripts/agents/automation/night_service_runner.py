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
from datetime import datetime
import fcntl
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from typing import Callable


BASE_DIR = Path.home() / "TEL99-LINUX"
DEFAULT_STATE_ROOT = BASE_DIR / "state"
DEFAULT_LOG_PATH = BASE_DIR / "logs" / "router.log"
DEFAULT_LOCK_PATH = BASE_DIR / "profile.lock"
AC_ONLINE_PATH = Path("/sys/class/power_supply/ADP0/online")

CPU_WARN_C = 78.0
GPU_WARN_C = 73.0
CPU_MAX_C = 85.0
GPU_MAX_C = 80.0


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


def read_ac_online(ac_path: Path = AC_ONLINE_PATH) -> bool:
    if not ac_path.is_file():
        return True
    return ac_path.read_text(encoding="utf-8", errors="ignore").strip() == "1"


def _log_line(message: str, log_path: Path = DEFAULT_LOG_PATH) -> None:
    line = f"{datetime.now().isoformat()} [night_service_runner] {message}"
    print(line, flush=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def run_guarded_worker(
    *,
    worker_cmd: list[str],
    temp_fn: Callable[[], tuple[float, float]] = read_temps,
    ac_fn: Callable[[], bool] = read_ac_online,
    lock_path: Path = DEFAULT_LOCK_PATH,
    log_path: Path = DEFAULT_LOG_PATH,
    poll_interval_s: float = 2.0,
) -> int:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a", encoding="utf-8") as lock_fh:
        fcntl.flock(lock_fh, fcntl.LOCK_EX)

        cpu, gpu = temp_fn()
        sector = ac_fn()
        if cpu >= CPU_MAX_C or gpu >= GPU_MAX_C:
            _log_line(f"ABORT_THERMAL_PRECHECK CPU={cpu} GPU={gpu}", log_path)
            return 3

        _log_line(f"MODE=ia_nosudo CPU={cpu} GPU={gpu} SECTEUR={sector}", log_path)

        env = dict(os.environ)
        env.pop("TEL99_DISABLE_INFERENCE_LEASE", None)
        env.setdefault("TEL99_BWRAP_SANDBOX", "1")
        env.setdefault("TEL99_LINUX_LOCAL", "1")
        env.setdefault("PYTHONUNBUFFERED", "1")

        proc = subprocess.Popen(worker_cmd, env=env)
        stop_event = threading.Event()
        thermal_tripped = False

        def _watchdog() -> None:
            nonlocal thermal_tripped
            warned = False
            hot_streak = 0
            while not stop_event.wait(poll_interval_s):
                if proc.poll() is not None:
                    break
                try:
                    c_cur, g_cur = temp_fn()
                except Exception:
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

        if thermal_tripped:
            return 3
        return int(rc)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--minutes", type=int, default=65)
    ap.add_argument("--max-initiatives", type=int, default=8)
    ap.add_argument("--state-root", type=Path, default=DEFAULT_STATE_ROOT)
    ap.add_argument("--trigger", default="systemd_user_timer")
    ap.add_argument("--radar-input", type=Path, default=None)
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
    return run_guarded_worker(worker_cmd=cmd)


if __name__ == "__main__":
    raise SystemExit(main())
