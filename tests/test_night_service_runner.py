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
                worker_cmd=[sys.executable, "-c", "import os; assert 'TEL99_DISABLE_INFERENCE_LEASE' not in os.environ"],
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


if __name__ == "__main__":
    unittest.main()
