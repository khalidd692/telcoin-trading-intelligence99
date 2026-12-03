"""Offline tests for no-sudo thermal-guarded night_service_runner."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

from scripts.agents.automation import night_service_runner as nsr


class NightServiceRunnerTests(unittest.TestCase):
    def test_precheck_aborts_if_too_hot_without_sudo(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            rc = nsr.run_guarded_worker(
                worker_cmd=[sys.executable, "-c", "print('should not run')"],
                temp_fn=lambda: (86.0, 60.0),
                ac_fn=lambda: True,
                lock_path=td_p / "profile.lock",
                log_path=td_p / "router.log",
            )
            self.assertEqual(rc, 3)
            self.assertIn("ABORT_THERMAL_PRECHECK", (td_p / "router.log").read_text(encoding="utf-8"))

    def test_runs_worker_cleanly_under_thermal_limits(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            rc = nsr.run_guarded_worker(
                worker_cmd=[
                    sys.executable, "-c",
                    "import os; assert 'TEL99_DISABLE_INFERENCE_LEASE' not in os.environ; "
                    "assert os.environ.get('TEL99_OLLAMA_NUM_GPU') == '0'",
                ],
                temp_fn=lambda: (58.0, 52.0),
                ac_fn=lambda: True,
                lock_path=td_p / "profile.lock",
                log_path=td_p / "router.log",
                poll_interval_s=0.1,
            )
            self.assertEqual(rc, 0)
            self.assertIn("MODE=ia_nosudo", (td_p / "router.log").read_text(encoding="utf-8"))

    def test_watchdog_aborts_on_sustained_overheat(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            calls = iter([(60.0, 50.0), (86.0, 70.0), (86.5, 71.0), (87.0, 72.0), (87.0, 72.0)])
            rc = nsr.run_guarded_worker(
                worker_cmd=[sys.executable, "-c", "import time; time.sleep(5)"],
                temp_fn=lambda: next(calls, (87.0, 72.0)),
                ac_fn=lambda: True,
                lock_path=td_p / "profile.lock",
                log_path=td_p / "router.log",
                poll_interval_s=0.05,
            )
            self.assertEqual(rc, 3)
            self.assertIn("THERMAL_ABORT", (td_p / "router.log").read_text(encoding="utf-8"))

    def test_watchdog_bounded_thermal_cooldown_resumes_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            marker = td_p / "runs.txt"
            # Cycle 1: precheck ok -> 3 hot readings -> SIGTERM -> cooldown cools to 58/55 -> Cycle 2 exits 0
            seq = iter([
                (60.0, 50.0), (86.0, 70.0), (86.5, 71.0), (87.0, 72.0),  # cycle 1 overheat
                (58.0, 55.0),  # cooldown check passes (<65/<60)
                (58.0, 55.0), (60.0, 55.0),  # cycle 2 precheck + clean exit
            ])
            cmd = [
                sys.executable, "-c",
                f"from pathlib import Path; import time; p=Path({str(marker)!r}); "
                "n=len(p.read_text().splitlines()) if p.exists() else 0; "
                "p.write_text((p.read_text() if p.exists() else '') + 'run\\n'); "
                "time.sleep(5 if n == 0 else 0.05)",
            ]
            rc = nsr.run_guarded_worker(
                worker_cmd=cmd,
                temp_fn=lambda: next(seq, (58.0, 55.0)),
                ac_fn=lambda: True,
                lock_path=td_p / "profile.lock",
                log_path=td_p / "router.log",
                poll_interval_s=0.05,
                max_thermal_resumes=1,
                cooldown_wait_s=5.0,
                unload_fn=lambda: True,
            )
            self.assertEqual(rc, 0)
            log_txt = (td_p / "router.log").read_text(encoding="utf-8")
            self.assertIn("THERMAL_COOLDOWN_DONE", log_txt)
            self.assertEqual(len(marker.read_text().splitlines()), 2)

    def test_thermal_resume_fails_closed_when_unload_unconfirmed(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            marker = td_p / "runs.txt"
            seq = iter([(60.0, 50.0), (86.0, 70.0), (86.5, 71.0), (87.0, 72.0), (58.0, 55.0)])
            cmd = [
                sys.executable, "-c",
                f"from pathlib import Path; import time; p=Path({str(marker)!r}); "
                "p.write_text((p.read_text() if p.exists() else '') + 'run\\n'); time.sleep(5)",
            ]
            rc = nsr.run_guarded_worker(
                worker_cmd=cmd,
                temp_fn=lambda: next(seq, (58.0, 55.0)),
                ac_fn=lambda: True,
                lock_path=td_p / "profile.lock",
                log_path=td_p / "router.log",
                poll_interval_s=0.05,
                max_thermal_resumes=2,
                cooldown_wait_s=5.0,
                unload_fn=lambda: False,
            )
            self.assertEqual(rc, 3)
            self.assertIn("THERMAL_UNLOAD_UNCONFIRMED", (td_p / "router.log").read_text(encoding="utf-8"))
            self.assertEqual(len(marker.read_text().splitlines()), 1)

    def test_confirm_ollama_unloaded_verifies_empty_models_and_zero_leases(self):
        from unittest import mock
        from scripts.agents.automation import ide_coordination

        # 1. Loaded model gets unloaded and post-probe confirms empty + 0 leases -> True
        probes = iter([
            {"ollama": {"reachable": True, "loaded_models": [{"name": "ministral-3:8b"}]}, "active_inference_leases_count": 0},
            {"ollama": {"reachable": True, "loaded_models": []}, "active_inference_leases_count": 0},
        ])
        with mock.patch.object(ide_coordination, "probe_local_engines", side_effect=lambda: next(probes)), \
             mock.patch.object(ide_coordination, "unload_ollama_models", return_value=["ministral-3:8b"]) as u_mock:
            self.assertTrue(nsr._confirm_ollama_unloaded())
            u_mock.assert_called_once_with(["ministral-3:8b"])

        # 2. Active CAS lease remaining -> False
        with mock.patch.object(
            ide_coordination, "probe_local_engines",
            return_value={"ollama": {"reachable": True, "loaded_models": []}, "active_inference_leases_count": 1},
        ):
            self.assertFalse(nsr._confirm_ollama_unloaded(retries=2, delay_s=0.05))

        # 3. Model still loaded after unload -> False
        with mock.patch.object(
            ide_coordination, "probe_local_engines",
            return_value={"ollama": {"reachable": True, "loaded_models": [{"name": "stuck:8b"}]}, "active_inference_leases_count": 0},
        ), mock.patch.object(ide_coordination, "unload_ollama_models", return_value=[]):
            self.assertFalse(nsr._confirm_ollama_unloaded(retries=2, delay_s=0.05))

        # 4. Probe exception -> False
        with mock.patch.object(ide_coordination, "probe_local_engines", side_effect=OSError("down")):
            self.assertFalse(nsr._confirm_ollama_unloaded(retries=1, delay_s=0.05))

    def test_standalone_script_invocation_has_repo_root_on_sys_path(self):
        import subprocess
        script = Path(nsr.__file__).resolve()
        res = subprocess.run(
            [sys.executable, "-B", "-c",
             f"import importlib.util, sys; "
             f"spec=importlib.util.spec_from_file_location('nsr_sa', {str(script)!r}); "
             f"mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
             f"from scripts.agents.automation import ide_coordination; print('OK')"],
            cwd=str(script.parent),
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("OK", res.stdout)

    def test_adaptive_readiness_checks_ram_temps_lease_ac_and_owner_flags(self):
        from unittest import mock
        from scripts.agents.automation import ide_coordination

        with tempfile.TemporaryDirectory() as td:
            state_root = Path(td)
            (state_root / "learning").mkdir(parents=True, exist_ok=True)
            ok_probe = lambda: {
                "available_memory_mib": 6000,
                "active_inference_leases_count": 0,
                "ollama": {"reachable": True, "loaded_models": []},
            }
            with mock.patch.object(ide_coordination, "owner_interactive_priority_active", return_value=False):
                # Ready when all checks pass
                ok, reason, _ = nsr.check_adaptive_readiness(
                    state_root=state_root, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: True, probe_fn=ok_probe,
                )
                self.assertTrue(ok)
                self.assertEqual(reason, "ready")

                # Deferred on low RAM
                ok, reason, _ = nsr.check_adaptive_readiness(
                    state_root=state_root, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: True,
                    probe_fn=lambda: {**ok_probe(), "available_memory_mib": 1900},
                )
                self.assertFalse(ok)
                self.assertIn("ram_low", reason)

                # Deferred on hot temperature
                ok, reason, _ = nsr.check_adaptive_readiness(
                    state_root=state_root, temp_fn=lambda: (76.0, 60.0), ac_fn=lambda: True, probe_fn=ok_probe,
                )
                self.assertFalse(ok)
                self.assertIn("thermal_not_cooled", reason)

                # Deferred on active Ollama CAS lease
                ok, reason, _ = nsr.check_adaptive_readiness(
                    state_root=state_root, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: True,
                    probe_fn=lambda: {**ok_probe(), "active_inference_leases_count": 1},
                )
                self.assertFalse(ok)
                self.assertIn("ollama_lease_busy", reason)

                # Allowed on battery >= 35% in energy-adapted mode
                ok, reason, info = nsr.check_adaptive_readiness(
                    state_root=state_root, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: False,
                    battery_fn=lambda: {"present": True, "capacity": 75, "status": "Discharging"},
                    probe_fn=ok_probe,
                )
                self.assertTrue(ok)
                self.assertEqual(reason, "ready_battery_adapted")
                self.assertEqual(info.get("power_mode"), "BATTERY_ADAPTED")

                # Deferred on low battery (< 35%)
                ok, reason, _ = nsr.check_adaptive_readiness(
                    state_root=state_root, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: False,
                    battery_fn=lambda: {"present": True, "capacity": 20, "status": "Discharging"},
                    probe_fn=ok_probe,
                )
                self.assertFalse(ok)
                self.assertIn("battery_low_20pct", reason)

                # Deferred when battery adapted is explicitly disabled
                ok, reason, _ = nsr.check_adaptive_readiness(
                    state_root=state_root, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: False,
                    probe_fn=ok_probe, allow_battery_adapted=False,
                )
                self.assertFalse(ok)
                self.assertEqual(reason, "battery_power_deferred")

                # Owner STOP_AUTONOMY respected
                (state_root / "learning" / "STOP_AUTONOMY").write_text("stop", encoding="utf-8")
                ok, reason, _ = nsr.check_adaptive_readiness(
                    state_root=state_root, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: True, probe_fn=ok_probe,
                )
                self.assertFalse(ok)
                self.assertEqual(reason, "stopped_by_owner")

    def test_adaptive_progressive_backoff_and_recovery_reset(self):
        import json

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            state_p = td_p / "adaptive_cadence_state.json"
            log_p = td_p / "router.log"
            marker = td_p / "ran.txt"
            clock = [1000.0]

            cmd = [
                sys.executable, "-c",
                f"from pathlib import Path; p=Path({str(marker)!r}); "
                "p.write_text((p.read_text() if p.exists() else '') + 'run\\n')",
            ]

            # Block #1 -> 300s backoff, worker not spawned
            rc1 = nsr.run_guarded_worker(
                worker_cmd=cmd, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: True,
                lock_path=td_p / "profile.lock", log_path=log_p,
                adaptive_state_path=state_p, readiness_fn=lambda: (False, "ram_low_2000mib", {}),
                now_fn=lambda: clock[0], unload_fn=lambda: True,
            )
            self.assertEqual(rc1, 0)
            self.assertFalse(marker.exists())
            st1 = json.loads(state_p.read_text(encoding="utf-8"))
            self.assertEqual(st1["consecutive_blocks"], 1)
            self.assertEqual(st1["backoff_seconds"], nsr.ADAPTIVE_BACKOFF_SCHEDULE_S[0])

            # Call during backoff window (100s later) while still blocked -> skips cleanly without incrementing blocks
            clock[0] += 100.0
            rc_wait = nsr.run_guarded_worker(
                worker_cmd=cmd, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: True,
                lock_path=td_p / "profile.lock", log_path=log_p,
                adaptive_state_path=state_p, readiness_fn=lambda: (False, "ram_low_2000mib", {}),
                now_fn=lambda: clock[0], unload_fn=lambda: True,
            )
            self.assertEqual(rc_wait, 0)
            self.assertIn("ADAPTIVE_BACKOFF_WAIT", log_p.read_text(encoding="utf-8"))
            self.assertEqual(json.loads(state_p.read_text(encoding="utf-8"))["consecutive_blocks"], 1)

            # Block #2 after backoff expires -> escalates to schedule[1]
            clock[0] += 250.0
            nsr.run_guarded_worker(
                worker_cmd=cmd, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: True,
                lock_path=td_p / "profile.lock", log_path=log_p,
                adaptive_state_path=state_p, readiness_fn=lambda: (False, "ollama_lease_busy_1", {}),
                now_fn=lambda: clock[0], unload_fn=lambda: True,
            )
            st2 = json.loads(state_p.read_text(encoding="utf-8"))
            self.assertEqual(st2["consecutive_blocks"], 2)
            self.assertEqual(st2["backoff_seconds"], nsr.ADAPTIVE_BACKOFF_SCHEDULE_S[1])

            # Ready after backoff expires -> runs worker and resets consecutive_blocks to 0 (180s cooldown)
            clock[0] += 650.0
            rc_ok = nsr.run_guarded_worker(
                worker_cmd=cmd, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: True,
                lock_path=td_p / "profile.lock", log_path=log_p,
                adaptive_state_path=state_p, readiness_fn=lambda: (True, "ready", {}),
                now_fn=lambda: clock[0], unload_fn=lambda: True,
            )
            self.assertEqual(rc_ok, 0)
            self.assertTrue(marker.exists())
            st3 = json.loads(state_p.read_text(encoding="utf-8"))
            self.assertEqual(st3["consecutive_blocks"], 0)
            self.assertEqual(st3["backoff_seconds"], nsr.ADAPTIVE_NORMAL_COOLDOWN_S)

    def test_fail_closed_on_sensor_error_and_profile_lock_and_thermal_headroom(self):
        import fcntl
        from scripts.agents.automation import ollama_native
        from scripts.agents.native.provider import ProviderError

        # 1. _wait_for_thermal_headroom fails closed on sensor error and on unconfirmed hot timeout
        with self.assertRaises(ProviderError):
            ollama_native._wait_for_thermal_headroom(max_wait_s=0.1, temp_fn=lambda: (_ for _ in ()).throw(OSError("no sensor")))
        with self.assertRaises(ProviderError):
            ollama_native._wait_for_thermal_headroom(max_wait_s=0.1, temp_fn=lambda: (82.0, 75.0))

        # 2. Watchdog fails closed on 3 consecutive sensor errors and calls unload_fn
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            unloaded = []
            calls = iter([(55.0, 50.0)])

            def flaky_temp():
                try:
                    return next(calls)
                except StopIteration:
                    raise RuntimeError("hwmon read failed")

            rc = nsr.run_guarded_worker(
                worker_cmd=[sys.executable, "-c", "import time; time.sleep(5)"],
                temp_fn=flaky_temp,
                ac_fn=lambda: True,
                lock_path=td_p / "profile.lock",
                log_path=td_p / "router.log",
                poll_interval_s=0.05,
                unload_fn=lambda: unloaded.append(True),
            )
            self.assertEqual(rc, 3)
            self.assertTrue(unloaded)
            self.assertIn("THERMAL_SENSOR_ABORT", (td_p / "router.log").read_text(encoding="utf-8"))

            # 3. Profile lock timeout returns 4 instead of blocking forever
            lock_p = td_p / "busy.lock"
            with lock_p.open("a", encoding="utf-8") as held:
                fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                rc_lock = nsr.run_guarded_worker(
                    worker_cmd=[sys.executable, "-c", "print('never')"],
                    temp_fn=lambda: (55.0, 50.0),
                    ac_fn=lambda: True,
                    lock_path=lock_p,
                    log_path=td_p / "router.log",
                    lock_wait_s=0.15,
                )
            self.assertEqual(rc_lock, 4)

    def test_fail_closed_ac_missing_ram_unavailable_and_reprobe_error(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as td:
            state_root = Path(td)
            (state_root / "learning").mkdir(parents=True, exist_ok=True)
            empty_ps = state_root / "empty_power_supply"
            empty_ps.mkdir(parents=True, exist_ok=True)

            # 1. read_ac_online fails closed when no Mains sensor exists
            orig_path = nsr.Path
            with patch.object(nsr, "Path", side_effect=lambda p: empty_ps if str(p) == "/sys/class/power_supply" else orig_path(p)):
                self.assertFalse(nsr.read_ac_online(ac_path=state_root / "missing_online"))

            # 2. check_adaptive_readiness fails closed on missing RAM metric
            ok_probe = {
                "available_memory_mib": None,
                "active_inference_leases_count": 0,
                "ollama": {"reachable": True, "loaded_models": []},
            }
            from scripts.agents.automation import ide_coordination
            with patch.object(ide_coordination, "owner_interactive_priority_active", return_value=False):
                ok, reason, _ = nsr.check_adaptive_readiness(
                    state_root=state_root, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: True,
                    probe_fn=lambda: dict(ok_probe),
                )
                self.assertFalse(ok)
                self.assertEqual(reason, "ram_metric_unavailable")

                # 3. check_adaptive_readiness fails closed when reprobe after unload raises
                calls = {"n": 0}

                def flaky_probe():
                    calls["n"] += 1
                    if calls["n"] == 1:
                        return {
                            "available_memory_mib": 9000,
                            "active_inference_leases_count": 0,
                            "ollama": {"reachable": True, "loaded_models": ["ministral-3:8b"]},
                        }
                    raise RuntimeError("reprobe socket reset")

                ok2, reason2, _ = nsr.check_adaptive_readiness(
                    state_root=state_root, temp_fn=lambda: (50.0, 48.0), ac_fn=lambda: True,
                    probe_fn=flaky_probe, unload_fn=lambda: True,
                )
                self.assertFalse(ok2)
                self.assertIn("engine_reprobe_error:", reason2)

    def test_battery_adapted_mode_fast_recovery_and_inactivity_alert(self):
        import json

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            (td_p / "learning").mkdir(parents=True, exist_ok=True)
            state_p = td_p / "learning" / "adaptive_cadence_state.json"
            summ_p = td_p / "learning" / "session_summary.json"
            log_p = td_p / "router.log"
            env_dump = td_p / "env_dump.json"
            clock = [10000.0]

            # 1. Deferred on RAM -> 15s later resource recovers -> FAST RECOVERY resumes immediately!
            nsr.run_guarded_worker(
                worker_cmd=[sys.executable, "-c", "pass"], temp_fn=lambda: (50.0, 45.0), ac_fn=lambda: False,
                battery_fn=lambda: {"present": True, "capacity": 80, "status": "Discharging"},
                lock_path=td_p / "p.lock", log_path=log_p, adaptive_state_path=state_p,
                readiness_fn=lambda: (False, "ram_low_2000mib", {}), now_fn=lambda: clock[0],
                unload_fn=lambda: True, state_root=td_p,
            )
            clock[0] += 15.0  # well inside 180s backoff!
            cmd_bat = [
                sys.executable, "-c",
                f"import json, os, sys; from pathlib import Path; "
                f"Path({str(env_dump)!r}).write_text(json.dumps({{'mode': os.environ.get('TEL99_POWER_MODE'), 'argv': sys.argv[1:]}})); "
                f"Path({str(summ_p)!r}).write_text(json.dumps({{'ok': True, 'stop_reason': 'completed', 'initiatives_executed': 1, 'session_classification': 'PRODUCTIVE', 'productive_evidence': {{'comparable_pairs': 1}}}}))",
                "--minutes", "65", "--max-initiatives", "8",
            ]
            rc = nsr.run_guarded_worker(
                worker_cmd=cmd_bat, temp_fn=lambda: (50.0, 45.0), ac_fn=lambda: False,
                battery_fn=lambda: {"present": True, "capacity": 80, "status": "Discharging"},
                lock_path=td_p / "p.lock", log_path=log_p, adaptive_state_path=state_p,
                readiness_fn=lambda: (True, "ready_battery_adapted", {"ac": False, "power_mode": "BATTERY_ADAPTED", "battery_pct": 80}),
                now_fn=lambda: clock[0], unload_fn=lambda: True, summary_path=summ_p, state_root=td_p,
                session_budget_s=3900.0,
            )
            self.assertEqual(rc, 0)
            self.assertIn("ADAPTIVE_FAST_RECOVERY", log_p.read_text(encoding="utf-8"))
            dumped = json.loads(env_dump.read_text(encoding="utf-8"))
            self.assertEqual(dumped["mode"], "BATTERY_ADAPTED")
            self.assertEqual(dumped["argv"][dumped["argv"].index("--minutes") + 1], str(nsr.BATTERY_MAX_SESSION_MINUTES))
            self.assertEqual(dumped["argv"][dumped["argv"].index("--max-initiatives") + 1], str(nsr.BATTERY_MAX_INITIATIVES))
            st_ok = json.loads(state_p.read_text(encoding="utf-8"))
            self.assertEqual(st_ok["last_session_classification"], "PRODUCTIVE")
            self.assertFalse(st_ok["inactivity_alert"]["active"])

            # 2. Empty rc=0 sessions with ZERO verified progress are classified FAILED and trigger inactivity_alert after 3 runs
            cmd_empty = [
                sys.executable, "-c",
                f"import json; from pathlib import Path; "
                f"Path({str(summ_p)!r}).write_text(json.dumps({{'ok': True, 'stop_reason': 'completed_backlog', 'initiatives_executed': 1, 'actions': [{{'mode': 'project_build', 'ok': False}}]}}))",
            ]
            for _ in range(3):
                clock[0] += 4000.0
                nsr.run_guarded_worker(
                    worker_cmd=cmd_empty, temp_fn=lambda: (50.0, 45.0), ac_fn=lambda: True,
                    lock_path=td_p / "p.lock", log_path=log_p, adaptive_state_path=state_p,
                    readiness_fn=lambda: (True, "ready", {"ac": True, "power_mode": "AC"}),
                    now_fn=lambda: clock[0], unload_fn=lambda: True, summary_path=summ_p, state_root=td_p,
                )
            st_bad = json.loads(state_p.read_text(encoding="utf-8"))
            self.assertEqual(st_bad["last_session_classification"], "FAILED")
            self.assertTrue(st_bad["inactivity_alert"]["active"])
            self.assertGreaterEqual(st_bad["consecutive_non_productive_runs"], 3)
            notif_path = td_p / "learning" / "notifications.jsonl"
            self.assertTrue(notif_path.is_file())
            self.assertIn("inactivity_alert", notif_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
